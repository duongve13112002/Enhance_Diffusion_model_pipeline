"""Durable composition bridge for planning, references, review, and candidates."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal

from image_correction.audit_receipt import (
    GeneratedSourceCheck,
    GeneratedSourceDispatch,
    GeneratedSourceGuard,
    GeneratedSourceProof,
)
from image_correction.auto_reference_artifacts import store_replies
from image_correction.automatic_placement import (
    PLACEMENT_REPLAN_UNAVAILABLE,
    active_placement_route,
    automatic_reason_for_codes,
)
from image_correction.automatic_review import (
    AUTOMATIC_ADD_PARENT_UNAVAILABLE,
    AUTOMATIC_AUTHORIZATION_REFUSED,
    AUTOMATIC_AUTHORIZER_UNAVAILABLE,
    AUTOMATIC_GATES,
    AUTOMATIC_NOT_ATTEMPTED,
    AUTOMATIC_REVIEWED_FORK_UNAVAILABLE,
    JOB_DEADLINE_EXCEEDED,
    AutomaticAuthorizationResult,
    AutomaticRefusal,
    GateOutcome,
    settle_automatic_exit,
    write_clarification,
)
from image_correction.call_limits import fits_within, limit_label
from image_correction.candidate_coordinator import (
    PLACEMENT_REPLAN_REQUIRED,
    CandidateCoordinator,
    CandidateReviewDecision,
    RelationCandidateAttestation,
    UnplannedInputs,
)
from image_correction.change_kinds import (
    CHANGE_KIND_ABOVE_CEILING,
    ChangeKindGrant,
    flags_from_pairs,
    grant_pairs,
    validate_grants,
)
from image_correction.contracts import (
    EXTRA_VLM_CALLS_UNRESOLVED,
    CorrectionRequest,
    CorrectionRequestV06,
    ExtraVlmCallsUnresolvedError,
    closed_error_class,
    require_supported_cloud_logical_calls,
)
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    CorrectionReviewBundle,
    DispatchJobFacts,
    PreEditorOutcome,
    PreEditorStatus,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionArtifactRecord,
    CorrectionAuthorizationRecord,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    DurableCorrectionJob,
    correction_request_digest,
)
from image_correction.deliverable_label import (
    REASON_REQUEST_AMBIGUOUS,
    REASON_VERIFIER_VIOLATION_UNPLANNED,
)
from image_correction.image_headers import read_encoded_image_header, validate_encoded_image_header
from image_correction.job_queue import DurableJobQueue, QueueClaim
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    loads_bounded,
    require_json_depth,
    validate_json_bounded,
)
from image_correction.keep_unchanged import KeepUnchangedOverrideError, edit_delivery
from image_correction.named_edit_verification import (
    EditSourceBinding,
    admit_edit_source,
    bind_edit_source,
)
from image_correction.planning_dispatch import (
    KEY_AFTER_UNPLANNED_VIOLATION,
    KEY_UNPLANNED_FROM_GENERATION,
    REFUSED_PLAN_WITHOUT_EDITS,
    REFUSED_REQUEST_UNBOUND,
)
from image_correction.reference_bundles import FrozenReferenceBundle
from image_correction.reference_pipeline import (
    BoundReferenceContext,
    InputRefusalCode,
    ReferencePipelineError,
    bind_schema_05_request,
    bind_schema_06_request,
)
from image_correction.references import StoreReaderPolicy
from image_correction.requirement_ledger import OPERATION_ISSUE_CODES, OPERATION_RETAG_GRANT_REFUSED
from image_correction.requirement_planner import PLANNER_SAFETY_BLOCKED
from image_correction.requirement_runtime import RequirementAuditRuntime
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.reviewed_plan_lineage import (
    LEDGER_LINEAGE_MEDIA_TYPE,
    LINEAGE_MEDIA_TYPE,
    PLACEMENT_LINEAGE_MEDIA_TYPE,
    ReviewedPlanLineage,
    decode_lineage,
    encode_lineage,
    semantic_content_sha256,
)
from image_correction.support_assembly import policy_sha256
from image_correction.user_mask import (
    USER_MASK_FORK_UNSUPPORTED,
    USER_MASK_INTEGRITY,
    USER_MASK_MEDIA_TYPE,
    validate_user_mask,
)
from image_correction.user_supplied_references import (
    UserSuppliedReference,
    read_user_references,
)
from image_correction.wait_limits import bounded_offset, utc_deadline

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings

_LOGGER = logging.getLogger(__name__)
# Protocol-bound: the disposition reason ``planning_gate_exception:<class>`` that says what
# interrupted the planning gate. The class is ``closed_error_class`` of the error (its type
# alone), ``gate_timeout`` for the planning deadline or ``gate_cancelled`` for a cancelled gate.
PLANNING_GATE_EXCEPTION = "planning_gate_exception"
PLANNING_GATE_TIMEOUT = "gate_timeout"
PLANNING_GATE_CANCELLED = "gate_cancelled"


def _is_replan_rest(job: DurableCorrectionJob) -> bool:
    """Decision 287a: an automatic ADD job resting for the re-plan of fallback route k >= 1."""

    return (
        job.state is CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION
        and job.candidate_review_mode == "automatic"
        and job.reason_code == PLACEMENT_REPLAN_REQUIRED
        and job.candidate_index >= 1
    )


class CorrectionRuntimeError(RuntimeError):
    """The durable composition root rejected an unsafe or inconsistent action."""

    def __init__(
        self,
        message: str,
        *,
        reason_code: InputRefusalCode = InputRefusalCode.CORRECTION_RUNTIME_REFUSED,
    ) -> None:
        super().__init__(message)
        self.reason_code = reason_code


class CorrectionRuntimeAdmissionError(CorrectionRuntimeError):
    """The service is closing, so it takes no further operation. Never a count refusal."""


PROMPT_BUDGET_EXCEEDED_CODE = "correction_prompt_budget_exceeded"


class CorrectionPromptBudgetError(CorrectionRuntimeError):
    """A request prompt exceeds the profile's ``max_prompt_characters`` (decision 731).

    A refusal of the request itself: the HTTP door answers it with a named 422
    (:data:`PROMPT_BUDGET_EXCEEDED_CODE`), never a server error; a recovery re-check keeps the
    :class:`CorrectionRuntimeError` family and fails the stored job closed.
    """


class CorrectionPlanningAlreadyActiveError(CorrectionRuntimeError):
    """A duplicate planning start was refused; the active owner keeps the job.

    The refusal is not a failure of the job, so a dispatcher must not record it as a
    background failure (WP12-A1 carried P3).
    """


@dataclass(frozen=True, slots=True)
class CorrectionRuntimeSettings:
    """Operational limits injected from validated correction configuration."""

    max_concurrent_jobs: int
    job_timeout_seconds: float
    planning_timeout_seconds: float
    reference_timeout_seconds: float
    shutdown_timeout_seconds: float
    max_request_bytes: int
    max_metadata_bytes: int
    max_prompt_characters: int
    max_source_image_pixels: int
    max_planner_logical_calls: int
    max_edit_rounds: int
    max_extra_vlm_calls: int | None
    allow_cloud: bool
    allow_pose_change: bool
    allow_layout_change: bool
    allow_global_edit: bool
    allow_partial_result: bool
    preservation_mode: Literal["semantic", "pixel_exact"]
    allow_approved_placement: bool
    require_same_size: bool
    config_sha256: str
    # R-259: the deployment ceiling (profile ``policy.change_kind_ceiling``), no default.
    change_kind_ceiling: tuple[ChangeKindGrant, ...]
    keep_unchanged_refusing_routes: tuple[str, ...]
    # Every route of the chain delivers a local edit as a composite of the source.
    composites_every_local_edit: bool

    def __post_init__(self) -> None:
        if type(self.max_concurrent_jobs) is not int or self.max_concurrent_jobs < 2:
            raise ValueError("correction concurrency must permit independent overlap")
        for label, value in (
            ("job_timeout_seconds", self.job_timeout_seconds),
            ("planning_timeout_seconds", self.planning_timeout_seconds),
            ("reference_timeout_seconds", self.reference_timeout_seconds),
            ("shutdown_timeout_seconds", self.shutdown_timeout_seconds),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{label} must be finite and positive")
        if not self.shutdown_timeout_seconds < self.planning_timeout_seconds:
            raise ValueError("correction shutdown timeout must fit planning timeout")
        if not self.planning_timeout_seconds < self.job_timeout_seconds:
            raise ValueError("correction planning timeout must fit job timeout")
        if not self.reference_timeout_seconds < self.job_timeout_seconds:
            raise ValueError("correction reference timeout must fit job timeout")
        if type(self.max_request_bytes) is not int or self.max_request_bytes < 1:
            raise ValueError("correction request byte bound is invalid")
        if (
            type(self.max_metadata_bytes) is not int
            or not 1 <= self.max_metadata_bytes <= self.max_request_bytes
        ):
            raise ValueError("correction metadata byte bound is invalid")
        if type(self.max_prompt_characters) is not int or self.max_prompt_characters < 1:
            raise ValueError("correction prompt character bound is invalid")
        if type(self.max_source_image_pixels) is not int or self.max_source_image_pixels < 1:
            raise ValueError("correction source-image pixel bound is invalid")
        require_supported_cloud_logical_calls("fallback planner", self.max_planner_logical_calls)
        if type(self.max_edit_rounds) is not int or self.max_edit_rounds < 1:
            raise ValueError("correction edit-round limit is invalid")
        if self.max_extra_vlm_calls is not None and (
            type(self.max_extra_vlm_calls) is not int or self.max_extra_vlm_calls < 0
        ):
            raise ValueError("correction extra-VLM-call limit is invalid")
        for label, value in (
            ("allow_cloud", self.allow_cloud),
            ("allow_pose_change", self.allow_pose_change),
            ("allow_layout_change", self.allow_layout_change),
            ("allow_global_edit", self.allow_global_edit),
            ("allow_partial_result", self.allow_partial_result),
            ("allow_approved_placement", self.allow_approved_placement),
            ("require_same_size", self.require_same_size),
            ("composites_every_local_edit", self.composites_every_local_edit),
        ):
            if type(value) is not bool:
                raise TypeError(f"{label} must be a boolean")
        if self.preservation_mode not in ("semantic", "pixel_exact"):
            raise ValueError("correction preservation mode is invalid")
        if not isinstance(self.change_kind_ceiling, tuple) or not all(
            isinstance(item, ChangeKindGrant) for item in self.change_kind_ceiling
        ):
            raise TypeError("change_kind_ceiling must be a tuple of ChangeKindGrant")
        validate_grants(self.change_kind_ceiling)
        if (
            not isinstance(self.config_sha256, str)
            or len(self.config_sha256) != 64
            or any(character not in "0123456789abcdef" for character in self.config_sha256)
        ):
            raise ValueError("correction runtime config hash is invalid")


@dataclass(frozen=True, slots=True)
class CorrectionSubmission:
    """Admitted durable job plus the exact schema/reference projection used."""

    job: DurableCorrectionJob
    references: BoundReferenceContext
    planning_request: CorrectionRequest
    created: bool


# Protocol-bound: the queue's metadata part of a waiting correction request.
_QUEUED_REQUEST_SCHEMA: Final = "correction-queued-request/1"


@dataclass(frozen=True, slots=True)
class PreparedCorrection:
    """A validated request as the exact bytes its digest binds, ready to wait or to register."""

    job_id: str
    request_sha256: str
    preservation_mode: str
    preservation_mode_source: str
    source_media_type: str
    named_edit: bool
    request_bytes: bytes
    source_bytes: bytes
    bundle_bytes: bytes
    mask_bytes: bytes

    def queue_parts(self, idempotency_key: str) -> tuple[bytes, ...]:
        """Canonical, so a repeated request has the same bytes and replays its receipt."""

        # The queue stores no empty part, so the metadata names the optional ones that follow.
        optional = {"bundle": self.bundle_bytes, "mask": self.mask_bytes}
        present = [name for name, data in optional.items() if data]
        metadata = {
            "schema": _QUEUED_REQUEST_SCHEMA,
            "optional_parts": present,
            "idempotency_key": idempotency_key,
            "job_id": self.job_id,
            "preservation_mode": self.preservation_mode,
            "preservation_mode_source": self.preservation_mode_source,
            "source_media_type": self.source_media_type,
            "named_edit": self.named_edit,
        }
        encoded = json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8")
        extra = (optional[name] for name in present)
        return (encoded, self.request_bytes, self.source_bytes, *extra)

    @classmethod
    def from_queue(cls, claim: QueueClaim) -> tuple[PreparedCorrection, str]:
        """The admitted request and its key, required to be what the receipt binds."""

        try:
            encoded, request, source, *extra = claim.parts
            metadata = loads_bounded(encoded, max_depth=MAX_STORED_JSON_DEPTH)
            if metadata["schema"] != _QUEUED_REQUEST_SCHEMA:
                raise ValueError("queued request schema")
            # The request digest below binds each role, so a wrong name or order is refused.
            optional = dict(zip(metadata["optional_parts"], extra, strict=True))
            bundle, mask = optional.pop("bundle", b""), optional.pop("mask", b"")
            if optional:
                raise ValueError("queued request parts")
            prepared = cls(
                job_id=metadata["job_id"],
                request_sha256=_request_digest(request, source, bundle, mask),
                preservation_mode=metadata["preservation_mode"],
                preservation_mode_source=metadata["preservation_mode_source"],
                source_media_type=metadata["source_media_type"],
                named_edit=metadata["named_edit"],
                request_bytes=request,
                source_bytes=source,
                bundle_bytes=bundle,
                mask_bytes=mask,
            )
            key = metadata["idempotency_key"]
        except (LookupError, RecursionError, TypeError, ValueError):
            raise CorrectionRuntimeError("queued correction request is unreadable") from None
        receipt = claim.receipt
        if (prepared.job_id, prepared.request_sha256) != (receipt.job_id, receipt.request_sha256):
            raise CorrectionRuntimeError("queued correction request differs from its receipt")
        return prepared, key


@dataclass(frozen=True, slots=True)
class CorrectionRequestAssets:
    """Integrity-checked durable request inputs for one destination projection."""

    request: CorrectionRequest | CorrectionRequestV06
    references: BoundReferenceContext
    source_record: CorrectionArtifactRecord
    source_bytes: bytes
    # Decision 384: the verified user edit mask (uploaded PNG bytes), or None when the job has
    # none. Re-verified against the request digest on every load, so a dropped, added or
    # altered mask never reaches an editor.
    user_mask: bytes | None = None
    # E1c: the job's user-supplied references, in declared order, each re-hashed against the
    # request's own declaration (the request bytes are digest-bound). Empty when none declared.
    user_references: tuple[UserSuppliedReference, ...] = ()


class DurableCorrectionRuntime:
    """Compose existing Qwen-first planning and atomic candidate components."""

    def __init__(
        self,
        *,
        store: CorrectionJobStore,
        requirement_runtime: RequirementAuditRuntime,
        candidates: CandidateCoordinator,
        settings: CorrectionRuntimeSettings,
        placement_publisher: Callable[[DurableCorrectionJob, PreEditorOutcome], object]
        | None = None,
        automatic_authorizer: Callable[[DurableCorrectionJob], AutomaticAuthorizationResult]
        | None = None,
        automatic_placement_acceptor: Callable[[DurableCorrectionJob, PreEditorOutcome], object]
        | None = None,
        terminal_observer: Callable[[DurableCorrectionJob], object] | None = None,
        automatic_placement_replanner: Callable[[DurableCorrectionJob], object] | None = None,
        transfer_reader_policy: StoreReaderPolicy | None = None,
        named_edit_runtime: ResolvedRuntimeSettings | None = None,
    ) -> None:
        if not isinstance(store, CorrectionJobStore):
            raise TypeError("correction runtime store is invalid")
        if not isinstance(requirement_runtime, RequirementAuditRuntime):
            raise TypeError("correction runtime requires the Qwen-first requirement runtime")
        if not isinstance(candidates, CandidateCoordinator):
            raise TypeError("correction runtime candidate coordinator is invalid")
        if not isinstance(settings, CorrectionRuntimeSettings):
            raise TypeError("correction runtime settings are invalid")
        self._store = store
        self._requirements = requirement_runtime
        self._candidates = candidates
        self._settings = settings
        self._transfer_reader_policy = transfer_reader_policy
        self._named_edit_runtime = named_edit_runtime
        # R-259: the audit invocations the production builders create carry this ceiling.
        self.change_kind_ceiling: tuple[ChangeKindGrant, ...] = settings.change_kind_ceiling
        # Set by ``generation_entry``: the generation service's answer from its own store. Without
        # that service no picture counts as generated.
        self.generated_source_check: GeneratedSourceCheck | None = None
        self.generated_source_guard: GeneratedSourceGuard | None = None
        self._placement_publisher = placement_publisher
        self._automatic_authorizer = automatic_authorizer
        self._automatic_placement_acceptor = automatic_placement_acceptor
        self._terminal_observer = terminal_observer
        # Decision 287a ``replan``: stores route k's fresh, route-bound selection or raises
        # ``AutomaticRefusal``; ``None`` refuses every re-plan by name.
        self._automatic_placement_replanner = automatic_placement_replanner
        self._planning_slots = asyncio.Semaphore(settings.max_concurrent_jobs)
        # Loop-thread-owned registries. ``_planning_tasks`` holds a planning task only
        # while a cancellation request may still interrupt it; it is released before the
        # task settles the job, so a late request never cancels settling or unrelated
        # work. ``_planning_owners`` holds it until planning returns, for draining.
        self._planning_tasks: dict[str, asyncio.Task[object]] = {}
        self._planning_owners: dict[str, asyncio.Task[object]] = {}
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None

    @property
    def store(self) -> CorrectionJobStore:
        """Expose the durable read/write boundary to the service adapter."""

        return self._store

    def generated_source_current(self, proof: GeneratedSourceProof) -> bool:
        """Whether the generation service still proves this SOURCE (blocking read)."""

        check = self.generated_source_check
        return check is not None and check(proof)

    def guard_generated_source(
        self, proof: GeneratedSourceProof, dispatch: GeneratedSourceDispatch
    ) -> AbstractContextManager[bool]:
        guard = self.generated_source_guard
        return nullcontext(False) if guard is None else guard(proof, dispatch)

    @property
    def max_source_image_pixels(self) -> int:
        """The validated header bound shared by source and durable user samples."""
        return self._settings.max_source_image_pixels

    def recover_submission(
        self,
        job_id: str,
        *,
        evaluated_at: datetime,
    ) -> CorrectionSubmission:
        """Rebuild only a safe queued submission from integrity-checked artifacts."""

        if self._store.placement_for_child(job_id) is not None:
            raise CorrectionRuntimeError("placement children cannot enter ordinary planning")

        job = self._store.get_job(job_id)
        if job is None or job.state is not CorrectionJobState.QUEUED:
            raise CorrectionRuntimeError("only a queued correction job can be resumed")
        assets = self.load_request_assets(
            job_id,
            cloud_editor=False,
            evaluated_at=evaluated_at,
        )
        return CorrectionSubmission(
            job=job,
            references=assets.references,
            planning_request=_planning_request(assets.request),
            created=False,
        )

    def load_request_assets(
        self,
        job_id: str,
        *,
        cloud_editor: bool,
        evaluated_at: datetime,
    ) -> CorrectionRequestAssets:
        """Reload exact request bytes and bind rights for one editor destination."""

        artifacts = self._store.artifacts_for_job(job_id)
        singleton_kinds = {
            CorrectionArtifactKind.REQUEST,
            CorrectionArtifactKind.SOURCE_IMAGE,
            CorrectionArtifactKind.REFERENCE_BUNDLE,
            CorrectionArtifactKind.USER_MASK,
        }
        inputs = [item for item in artifacts if item.kind in singleton_kinds]
        by_kind = {item.kind: item for item in inputs}
        if len(by_kind) != len(inputs):
            raise CorrectionRuntimeError(
                "correction recovery artifacts are ambiguous",
                reason_code=InputRefusalCode.RECOVERY_AMBIGUOUS,
            )
        try:
            request_record = by_kind[CorrectionArtifactKind.REQUEST]
            source_record = by_kind[CorrectionArtifactKind.SOURCE_IMAGE]
            request_bytes = self._store.read_artifact(request_record.artifact_id)
            source_bytes = self._store.read_artifact(source_record.artifact_id)
            raw_request = loads_bounded(request_bytes, max_depth=MAX_STORED_JSON_DEPTH)
            if not isinstance(raw_request, dict):
                raise ValueError("request artifact is not an object")
            schema_version = raw_request.get("schema_version")
            request = (
                CorrectionRequestV06.model_validate(raw_request)
                if schema_version == "0.6"
                else CorrectionRequest.model_validate(raw_request)
            )
            self._require_prompt_budget(request)
            self._require_restore_override(
                request, has_user_mask=CorrectionArtifactKind.USER_MASK in by_kind
            )
            job = self._store.get_job(job_id)
            if job is None or (
                job.effective_preservation_mode is not None
                and request.policy.preservation_mode != job.effective_preservation_mode
            ):
                raise ValueError("stored request preservation differs from durable admission")
            bundle_record = by_kind.get(CorrectionArtifactKind.REFERENCE_BUNDLE)
            bundle_bytes = (
                b""
                if bundle_record is None
                else self._store.read_artifact(bundle_record.artifact_id)
            )
            bundle = (
                None
                if bundle_record is None
                else validate_json_bounded(
                    FrozenReferenceBundle,
                    bundle_bytes,
                    max_depth=MAX_STORED_JSON_DEPTH,
                )
            )
            validate_encoded_image_header(
                source_bytes,
                expected_sha256=request.source_sha256,
                expected_width=request.source_size.width,
                expected_height=request.source_size.height,
                expected_media_type=source_record.media_type,
                max_image_pixels=self._settings.max_source_image_pixels,
            )
            mask_record = by_kind.get(CorrectionArtifactKind.USER_MASK)
            user_mask = (
                None if mask_record is None else self._store.read_artifact(mask_record.artifact_id)
            )
            # The stored inputs must still hash to the digest admission recorded: a dropped,
            # extra or altered mask (or any other input) fails closed before an editor call.
            stored_digest = correction_request_digest(
                request_bytes,
                source_bytes,
                bundle_bytes,
                b"" if user_mask is None else user_mask,
            )
            if stored_digest != job.request_sha256:
                raise ValueError(USER_MASK_INTEGRITY)
            if user_mask is not None:
                validate_user_mask(
                    user_mask,
                    source_width=request.source_size.width,
                    source_height=request.source_size.height,
                    max_image_pixels=self._settings.max_source_image_pixels,
                )
            references = self._bind_references_bounded(
                request,
                bundle,
                cloud_editor=cloud_editor,
                evaluated_at=evaluated_at,
            )
            user_references = read_user_references(
                self._store,
                job_id,
                request.upstream_metadata,
                max_image_pixels=self._settings.max_source_image_pixels,
            )
        except JsonDepthError:
            raise CorrectionJobStoreError(
                "correction recovery artifact nesting is invalid"
            ) from None
        except (KeyError, TypeError, ValueError) as error:
            reason = (
                error.reason_code
                if isinstance(error, ReferencePipelineError)
                else InputRefusalCode.RECOVERY_INVALID
            )
            raise CorrectionRuntimeError(
                "correction recovery artifacts are invalid", reason_code=reason
            ) from error
        return CorrectionRequestAssets(
            request=request,
            references=references,
            source_record=source_record,
            source_bytes=source_bytes,
            user_mask=user_mask,
            user_references=user_references,
        )

    def _named_edit_source(
        self, request: CorrectionRequest | CorrectionRequestV06, source: bytes
    ) -> EditSourceBinding | None:
        resolved = self._named_edit_runtime
        if resolved is None:
            return None
        from image_correction.claude_capabilities import ClaudeSetupError

        block = resolved.settings.named_edit_verification
        if (
            block is None
            or request.edit_job != "edit-v1"
            or request.enhanced_prompt is not None
            or request.provider_profile_id != block.editor_route
        ):
            raise CorrectionRuntimeError("named_edit_request_refused")
        try:
            return admit_edit_source(
                resolved,
                arm="flux",
                owner=request.request_id,
                allow_cloud=request.policy.allow_cloud,
                source=source,
                original_prompt=request.original_prompt,
            )
        except ClaudeSetupError:
            raise CorrectionRuntimeError("named_edit_request_refused") from None

    def _named_edit_for_job(self, job_id: str) -> EditSourceBinding | None:
        stored = self._named_edit_profile_pin(job_id)
        if self._named_edit_runtime is None and stored is None:
            return None
        if self._named_edit_runtime is None or stored != self._settings.config_sha256.encode(
            "ascii"
        ):
            raise CorrectionRuntimeError("named_edit_runtime_binding_refused")
        assets = self.load_request_assets(
            job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        return self._named_edit_source(assets.request, assets.source_bytes)

    def _named_edit_profile_pin(self, job_id: str) -> bytes | None:
        records = [
            record
            for record in self._store.artifacts_for_job(job_id)
            if record.kind is CorrectionArtifactKind.NAMED_EDIT_ADMISSION
        ]
        if len(records) > 1:
            raise CorrectionRuntimeError("named_edit_runtime_binding_refused")
        return None if not records else self._store.read_artifact(records[0].artifact_id)

    def submit(
        self,
        request: CorrectionRequest | CorrectionRequestV06,
        *,
        actor_id: str,
        source_bytes: bytes,
        source_media_type: str,
        reference_bundle: FrozenReferenceBundle | None,
        idempotency_key: str,
        evaluated_at: datetime,
        reviewed_parent: tuple[str, str, CorrectionArtifactKind, str] | None = None,
        user_mask: bytes | None = None,
    ) -> CorrectionSubmission:
        """Validate, bind, and durably register one exact correction request at once.

        The direct path of an in-process child and a reviewed fork; a request over HTTP waits
        in the queue between :meth:`prepare` and :meth:`register`.
        """

        prepared, references, planning = self.prepare(
            request,
            source_bytes=source_bytes,
            source_media_type=source_media_type,
            reference_bundle=reference_bundle,
            evaluated_at=evaluated_at,
            forked=reviewed_parent is not None,
            user_mask=user_mask,
        )
        job, created = self.register(
            prepared,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            deadline_at=utc_deadline(datetime.now(UTC), self.job_seconds, saturate=True),
            reviewed_parent=reviewed_parent,
        )
        return CorrectionSubmission(
            job=job, references=references, planning_request=planning, created=created
        )

    @property
    def job_seconds(self) -> float:
        """The working time of one job. It starts when the job leaves the queue."""

        return bounded_offset(self._settings.job_timeout_seconds)

    @property
    def config_sha256(self) -> str:
        return self._settings.config_sha256

    def prepare(
        self,
        request: CorrectionRequest | CorrectionRequestV06,
        *,
        source_bytes: bytes,
        source_media_type: str,
        reference_bundle: FrozenReferenceBundle | None,
        evaluated_at: datetime,
        forked: bool = False,
        user_mask: bytes | None = None,
    ) -> tuple[PreparedCorrection, BoundReferenceContext, CorrectionRequest]:
        """Every refusal of a request, and the exact bytes its digest binds. Writes nothing.

        ``user_mask`` is the optional decision-384 edit mask in its own role: validated here
        against the source geometry, bound into the request digest and stored as its own
        artifact. It is never a reference and never counted against a reference budget.
        """

        self._require_open()
        if not isinstance(request, (CorrectionRequest, CorrectionRequestV06)):
            raise TypeError("correction request has an unsupported schema")
        self._require_prompt_budget(request)
        self._require_restore_override(request, has_user_mask=user_mask is not None)
        if self._store.placement_for_child(request.request_id) is not None:
            raise CorrectionRuntimeError("placement children require the reviewed fork path")
        if type(source_bytes) is not bytes or not source_bytes:
            raise ValueError("correction source image must be immutable non-empty bytes")
        named_edit = self._named_edit_source(request, source_bytes)
        mode_source = (
            "request"
            if "preservation_mode" in request.policy.model_fields_set
            else "deployment_default"
        )
        # Unset request values follow the deployment (decision 457): the resolved value (an
        # integer, or None when the deployment cap is unlimited) is what the job stores and every
        # downstream budget reads.
        policy_defaults: dict[str, object] = {}
        if mode_source == "deployment_default":
            policy_defaults["preservation_mode"] = self._settings.preservation_mode
        cap = self._settings.max_extra_vlm_calls
        if request.policy.extra_vlm_calls_unlimited and cap is not None:
            # The flag is set only here, from an explicit unlimited deployment cap.
            raise CorrectionRuntimeError(
                "request VLM calls exceed deployment policy: "
                f"{limit_label(None)} requested, deployment allows {limit_label(cap)}"
            )
        unset = request.policy.max_extra_vlm_calls is None
        if unset and not request.policy.extra_vlm_calls_unlimited:
            if cap is None:
                policy_defaults["extra_vlm_calls_unlimited"] = True
            else:
                policy_defaults["max_extra_vlm_calls"] = cap
        if policy_defaults:
            request = request.model_copy(
                update={"policy": request.policy.model_copy(update=policy_defaults)}
            )
        self._validate_request_policy(request)
        request_bytes = request.model_dump_json().encode("utf-8")
        bundle_bytes = (
            b"" if reference_bundle is None else reference_bundle.model_dump_json().encode("utf-8")
        )
        mask_bytes = b"" if user_mask is None else user_mask
        total_request_bytes = (
            len(request_bytes) + len(source_bytes) + len(bundle_bytes) + len(mask_bytes)
        )
        if total_request_bytes > self._settings.max_request_bytes:
            raise ValueError("correction request exceeds its configured byte bound")
        self._require_persistable_json(request_bytes, bundle_bytes)
        validate_encoded_image_header(
            source_bytes,
            expected_sha256=request.source_sha256,
            expected_width=request.source_size.width,
            expected_height=request.source_size.height,
            expected_media_type=source_media_type,
            max_image_pixels=self._settings.max_source_image_pixels,
        )
        if user_mask is not None:
            if forked:
                raise CorrectionRuntimeError(USER_MASK_FORK_UNSUPPORTED)
            validate_user_mask(
                user_mask,
                source_width=request.source_size.width,
                source_height=request.source_size.height,
                max_image_pixels=self._settings.max_source_image_pixels,
            )
        references = self._bind_references_bounded(
            request,
            reference_bundle,
            cloud_editor=False,
            evaluated_at=evaluated_at,
        )
        prepared = PreparedCorrection(
            job_id=request.request_id,
            request_sha256=_request_digest(request_bytes, source_bytes, bundle_bytes, mask_bytes),
            preservation_mode=request.policy.preservation_mode,
            preservation_mode_source=mode_source,
            source_media_type=source_media_type,
            named_edit=named_edit is not None,
            request_bytes=request_bytes,
            source_bytes=source_bytes,
            bundle_bytes=bundle_bytes,
            mask_bytes=mask_bytes,
        )
        return prepared, references, _planning_request(request)

    def register(
        self,
        prepared: PreparedCorrection,
        *,
        actor_id: str,
        idempotency_key: str,
        deadline_at: datetime,
        reviewed_parent: tuple[str, str, CorrectionArtifactKind, str] | None = None,
        queue_claim: tuple[DurableJobQueue, QueueClaim] | None = None,
    ) -> tuple[DurableCorrectionJob, bool]:
        """Write the job row and its inputs. A repeated call completes what a stop cut short."""

        self._require_open()
        request_bytes, source_bytes = prepared.request_bytes, prepared.source_bytes
        source_media_type = prepared.source_media_type
        bundle_bytes, mask_bytes = prepared.bundle_bytes, prepared.mask_bytes
        job, created = self._store.create_job(
            prepared.job_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            request_sha256=prepared.request_sha256,
            deadline_at=deadline_at,
            reviewed_parent=reviewed_parent,
            effective_preservation_mode=prepared.preservation_mode,
            preservation_mode_source=prepared.preservation_mode_source,
            candidate_review_mode=self._candidates.review_mode.value,
            queue_claim=queue_claim,
        )
        if prepared.named_edit:
            profile_pin = self._settings.config_sha256.encode("ascii")
            if created:
                self._store.add_artifact(
                    job.job_id,
                    CorrectionArtifactKind.NAMED_EDIT_ADMISSION,
                    "text/plain",
                    profile_pin,
                )
            elif self._named_edit_profile_pin(job.job_id) != profile_pin:
                raise CorrectionRuntimeError("named_edit_runtime_binding_refused")
        self._store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.REQUEST,
            "application/json",
            request_bytes,
        )
        self._store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.SOURCE_IMAGE,
            source_media_type,
            source_bytes,
        )
        if bundle_bytes:
            self._store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.REFERENCE_BUNDLE,
                "application/json",
                bundle_bytes,
            )
        if mask_bytes:
            self._store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.USER_MASK,
                USER_MASK_MEDIA_TYPE,
                mask_bytes,
            )
        if job.state is CorrectionJobState.SUBMITTED:
            job = self._store.finalize_submission(
                job, idempotency_key=idempotency_key, from_queue=queue_claim is not None
            )
        return job, created

    def store_user_references(
        self, job_id: str, references: Sequence[UserSuppliedReference]
    ) -> None:
        """Store the user-supplied references of a queued in-process job (E1c, decision 497).

        Each is a content-addressed artifact in its own role; their order and digests are bound
        by the request metadata the digest covers, so a repeated call is idempotent. The total
        stays inside the configured request byte bound and every image keeps its declared type."""

        self._require_open()
        if sum(len(item.data) for item in references) > self._settings.max_request_bytes:
            raise ValueError("user reference images exceed the configured request byte bound")
        for item in references:
            header = read_encoded_image_header(
                item.data, max_image_pixels=self._settings.max_source_image_pixels
            )
            if header.media_type != item.media_type:
                raise ValueError("user reference media type does not match its bytes")
        for item in references:
            self._store.add_artifact(
                job_id,
                CorrectionArtifactKind.USER_REFERENCE_IMAGE,
                item.media_type,
                item.data,
            )

    def submit_reviewed_fork(
        self,
        request: CorrectionRequest | CorrectionRequestV06,
        *,
        actor_id: str,
        source_bytes: bytes,
        source_media_type: str,
        reference_bundle: FrozenReferenceBundle | None,
        idempotency_key: str,
        evaluated_at: datetime,
        lineage_payload: bytes,
        review_bundle: CorrectionReviewBundle,
        parent_expected_etag: str | None = None,
    ) -> tuple[DurableCorrectionJob, bool]:
        """Queue a reviewed child job and settle it with lineage instead of planning.

        Only the trusted operator calls this after it re-verified the parent evidence.
        The child is submitted exactly like any request, then moved through the normal
        QUEUED -> PLANNING -> AWAITING_PLAN_REVIEW transitions with create-only
        artifacts; no planner, auditor or provider runs. A repeated identical call
        returns the existing child; any difference refuses.
        """

        self._require_open()
        if not isinstance(review_bundle, CorrectionReviewBundle):
            raise TypeError("reviewed fork bundle is invalid")
        if not isinstance(request, (CorrectionRequest, CorrectionRequestV06)):
            raise TypeError("correction request has an unsupported schema")
        if self._candidates.review_mode.value == "automatic":
            # Refused before any durable write, for ordinary and placement forks alike: a
            # child would freeze the automatic mode and rest at plan review, a human exit
            # that automatic mode never has (R-074).
            raise CorrectionRuntimeError(AUTOMATIC_REVIEWED_FORK_UNAVAILABLE)
        request_bytes = request.model_dump_json().encode("utf-8")
        self._require_persistable_json(
            request_bytes,
            b"" if reference_bundle is None else reference_bundle.model_dump_json().encode("utf-8"),
            lineage_payload,
            review_bundle.model_dump_json().encode("utf-8"),
        )
        # Refuse a lineage that cannot bind this child before any job is created, so a
        # mismatched packet never leaves a queued child behind.
        lineage = self._decode_fork_lineage(lineage_payload)
        child = lineage.child
        if any(
            item.kind is CorrectionArtifactKind.USER_MASK
            for item in self._store.artifacts_for_job(lineage.parent.job_id)
        ):
            # Decision 384: a masked parent is never forked (the child would drop the mask).
            raise CorrectionRuntimeError(USER_MASK_FORK_UNSUPPORTED)
        if (
            lineage.ledger_review is not None
            and parent_expected_etag != lineage.ledger_review.parent_expected_etag
        ):
            raise CorrectionRuntimeError("ledger parent ETag proof is missing or changed")
        if lineage.ledger_review is not None and (
            review_bundle.ledger.sha256 != lineage.admitted_ledger_sha256
            or review_bundle.ledger.ledger_id != lineage.admitted_ledger_id
            or review_bundle.ledger_sha256 != lineage.admitted_ledger_sha256
        ):
            raise CorrectionRuntimeError("reviewed fork ledger differs from its lineage")
        if (lineage.placement_proposal_id is not None or lineage.ledger_review is not None) and (
            len(lineage_payload) > self._settings.max_metadata_bytes
            or len(review_bundle.model_dump_json().encode("utf-8"))
            > self._settings.max_metadata_bytes
        ):
            raise CorrectionRuntimeError("reviewed fork metadata exceeds its configured bound")
        if (
            child.job_id != request.request_id
            or child.actor_id != actor_id
            or child.config_sha256 != self._settings.config_sha256
            or review_bundle.request_id != request.request_id
            or review_bundle.qwen_live_receipt is not None
            or review_bundle.audit_receipt is not None
            or child.request_sha256
            != correction_request_sha256(
                request, source_bytes=source_bytes, reference_bundle=reference_bundle
            )
        ):
            raise CorrectionRuntimeError("reviewed fork lineage does not bind this child request")
        if lineage.placement_proposal_id is not None:
            from image_correction.reviewed_placement import validate_stored_proposal

            proposal = validate_stored_proposal(
                self._store,
                lineage.placement_proposal_id,
                config_sha256=self._settings.config_sha256,
                evaluated_at=evaluated_at,
                max_metadata_bytes=self._settings.max_metadata_bytes,
            )
            claim = self._store.placement_claim(proposal.proposal_id)
            job = self._store.get_job(child.job_id)
            if (
                claim is None
                or job is None
                or claim.child_job_id != child.job_id
                or job.state is not CorrectionJobState.SUBMITTED
                or request != proposal.child_request
                or review_bundle.audit_plan_sha256 != proposal.plan_sha256
            ):
                raise CorrectionRuntimeError("placement fork has no exact reserved child")
            if job.candidate_review_mode == "automatic":
                # The child froze the automatic mode: a person-attested plan would rest at
                # a human exit. It ends failed with a gate-specific reason, never queued.
                self._store.transition(
                    job.job_id,
                    CorrectionJobState.FAILED,
                    expected_etag=job.etag,
                    reason_code=AUTOMATIC_REVIEWED_FORK_UNAVAILABLE,
                )
                raise CorrectionRuntimeError(AUTOMATIC_REVIEWED_FORK_UNAVAILABLE)
            self._store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.REQUEST,
                "application/json",
                request_bytes,
            )
            self._store.add_artifact(
                job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, source_media_type, source_bytes
            )
            job = self._store.transition(
                job.job_id,
                CorrectionJobState.QUEUED,
                expected_etag=job.etag,
                reason_code="reviewed_fork_import",
            )
            return (
                self.import_reviewed_fork(
                    job.job_id,
                    expected_etag=job.etag,
                    lineage_payload=lineage_payload,
                    review_bundle=review_bundle,
                    evaluated_at=evaluated_at,
                ),
                True,
            )
        submission = self.submit(
            request,
            actor_id=actor_id,
            source_bytes=source_bytes,
            source_media_type=source_media_type,
            reference_bundle=reference_bundle,
            idempotency_key=idempotency_key,
            evaluated_at=evaluated_at,
            reviewed_parent=None
            if parent_expected_etag is None
            else (
                lineage.parent.job_id,
                parent_expected_etag,
                CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
                if lineage.parent.evidence_kind == "plan_review_bundle"
                else CorrectionArtifactKind.PLANNING_EVIDENCE,
                lineage.parent.evidence_sha256,
            ),
        )
        job = submission.job
        if job.state is CorrectionJobState.QUEUED and not self._fork_evidence(job.job_id):
            return (
                self.import_reviewed_fork(
                    job.job_id,
                    expected_etag=job.etag,
                    lineage_payload=lineage_payload,
                    review_bundle=review_bundle,
                    evaluated_at=evaluated_at,
                ),
                submission.created,
            )
        if submission.created:
            raise CorrectionRuntimeError("a new reviewed child job was not queued")
        self._require_identical_fork(job, lineage_payload, review_bundle)
        return job, False

    def _require_restore_override(
        self, request: CorrectionRequest | CorrectionRequestV06, *, has_user_mask: bool
    ) -> None:
        # Admission precedes route selection. Any configured fallback could receive the job, so
        # Off is refused here only when every route of the chain would refuse it.
        refusal = edit_delivery(
            composite_route=self._settings.composites_every_local_edit,
            has_user_mask=has_user_mask,
            # Only the plan says whether a permitted whole-picture edit is one; the route then
            # decides with the same function.
            whole_picture=None if request.policy.allow_global_edit else False,
            requested=request.policy.keep_unchanged,
            override_refused=bool(self._settings.keep_unchanged_refusing_routes),
        ).refusal
        if refusal is not None:
            raise KeepUnchangedOverrideError(refusal)

    def _require_prompt_budget(self, request: CorrectionRequest | CorrectionRequestV06) -> None:
        """Refuse a prompt above the profile's ``max_prompt_characters`` (decision 731)."""

        limit = self._settings.max_prompt_characters
        for name in ("original_prompt", "enhanced_prompt"):
            text = getattr(request, name)
            if text is not None and len(text) > limit:
                raise CorrectionPromptBudgetError(
                    f"{name} exceeds the profile prompt budget: {len(text)} characters, "
                    f"limit {limit}"
                )

    @staticmethod
    def _require_persistable_json(*payloads: bytes) -> None:
        """Refuse JSON that recovery cannot read, before any durable submission write."""

        try:
            for payload in payloads:
                if payload:
                    require_json_depth(payload, max_depth=MAX_STORED_JSON_DEPTH, utf8_only=True)
        except ValueError:
            raise CorrectionRuntimeError("correction submission JSON is invalid") from None

    def import_reviewed_fork(
        self,
        job_id: str,
        *,
        expected_etag: str,
        lineage_payload: bytes,
        review_bundle: CorrectionReviewBundle,
        evaluated_at: datetime,
    ) -> DurableCorrectionJob:
        """Settle one queued child with its lineage and reviewed bundle (create-only).

        The runtime rechecks every identity it owns: job, actor, request digest,
        configuration, policy and the exact plan, semantic and ledger digests. The
        bundle must not carry a Qwen receipt; a parent receipt stays with its parent.
        """

        self._require_open()
        if not isinstance(review_bundle, CorrectionReviewBundle):
            raise TypeError("reviewed fork bundle is invalid")
        if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
            raise ValueError("reviewed fork evaluation time must include a timezone")
        lineage = self._decode_fork_lineage(lineage_payload)
        job = self._store.get_job(job_id)
        if lineage.placement_proposal_id is not None and (
            len(lineage_payload) > self._settings.max_metadata_bytes
            or len(review_bundle.model_dump_json().encode("utf-8"))
            > self._settings.max_metadata_bytes
        ):
            raise CorrectionRuntimeError("placement fork metadata exceeds its configured bound")
        if job is None or job.etag != expected_etag:
            raise CorrectionRuntimeError("reviewed fork child ETag is stale")
        if job.state is not CorrectionJobState.QUEUED or job.cancel_requested:
            raise CorrectionRuntimeError("reviewed fork child is not queued")
        if job.deadline_expired:
            raise CorrectionRuntimeError("reviewed fork child deadline has expired")
        if job.candidate_review_mode == "automatic":
            self._store.transition(
                job_id,
                CorrectionJobState.FAILED,
                expected_etag=job.etag,
                reason_code=AUTOMATIC_REVIEWED_FORK_UNAVAILABLE,
            )
            raise CorrectionRuntimeError(AUTOMATIC_REVIEWED_FORK_UNAVAILABLE)
        if self._fork_evidence(job_id):
            raise CorrectionRuntimeError("reviewed fork child already has planning evidence")
        try:
            self._require_fork_binding(job, lineage, review_bundle, evaluated_at=evaluated_at)
        except CorrectionRuntimeError:
            # A child whose binding refuses can never become this fork; settle it so
            # service recovery does not plan it as an ordinary request.
            self._store.transition(
                job_id,
                CorrectionJobState.FAILED,
                expected_etag=job.etag,
                reason_code="reviewed_fork_binding_refused",
            )
            raise
        self._store.transition(
            job_id,
            CorrectionJobState.PLANNING,
            expected_etag=job.etag,
            reason_code="reviewed_fork_import",
        )
        try:
            self._store.add_artifact(
                job_id,
                CorrectionArtifactKind.PLANNING_EVIDENCE,
                PLACEMENT_LINEAGE_MEDIA_TYPE
                if lineage.placement_proposal_id
                else LEDGER_LINEAGE_MEDIA_TYPE
                if lineage.ledger_review is not None
                else LINEAGE_MEDIA_TYPE,
                lineage_payload,
            )
            self._store.add_artifact(
                job_id,
                CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
                "application/json",
                review_bundle.model_dump_json().encode("utf-8"),
            )
            current = self._store.get_job(job_id)
            if current is None:
                raise CorrectionRuntimeError("correction job disappeared")
            return self._store.transition(
                job_id,
                CorrectionJobState.AWAITING_PLAN_REVIEW,
                expected_etag=current.etag,
                reason_code="reviewed_fork_imported",
            )
        except Exception as error:
            # A partial import never stays resumable as PLANNING: settle it fail-closed
            # (or cancelled when requested) and keep whatever evidence was written. The error
            # re-raises to the caller; the log keeps its closed class only.
            _LOGGER.warning("reviewed_fork_import_failed:%s", closed_error_class(error))
            current = self._store.get_job(job_id)
            if current is not None and current.state is CorrectionJobState.PLANNING:
                self._store.transition(
                    job_id,
                    (
                        CorrectionJobState.CANCELLED
                        if current.cancel_requested
                        else CorrectionJobState.FAILED
                    ),
                    expected_etag=current.etag,
                    reason_code=(
                        "cancellation_acknowledged"
                        if current.cancel_requested
                        else "reviewed_fork_import_failed"
                    ),
                )
            raise

    @staticmethod
    def _decode_fork_lineage(lineage_payload: bytes) -> ReviewedPlanLineage:
        try:
            lineage = decode_lineage(lineage_payload)
            canonical = encode_lineage(lineage)
        except (TypeError, ValueError) as error:
            raise CorrectionRuntimeError("reviewed fork lineage is invalid") from error
        if canonical != lineage_payload:
            raise CorrectionRuntimeError("reviewed fork lineage is not canonical")
        return lineage

    def _fork_evidence(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]:
        return tuple(
            item
            for item in self._store.artifacts_for_job(job_id)
            if item.kind
            in {CorrectionArtifactKind.PLANNING_EVIDENCE, CorrectionArtifactKind.PLAN_REVIEW_BUNDLE}
        )

    def _require_fork_binding(
        self,
        job: DurableCorrectionJob,
        lineage: ReviewedPlanLineage,
        review_bundle: CorrectionReviewBundle,
        *,
        evaluated_at: datetime,
    ) -> None:
        child = lineage.child
        publication = self._store.placement_for_child(job.job_id)
        if (publication is None) != (lineage.placement_proposal_id is None):
            raise CorrectionRuntimeError("reviewed fork placement lineage is missing or forged")
        if publication is not None and (
            lineage.placement_proposal_id != publication.proposal_id
            or lineage.placement_proposal_sha256 != publication.proposal_sha256
            or lineage.placement_deadline_at != job.deadline_at
        ):
            raise CorrectionRuntimeError("reviewed fork placement binding changed")
        if (
            child.job_id != job.job_id
            or child.actor_id != job.actor_id
            or child.request_sha256 != job.request_sha256
            or child.config_sha256 != self._settings.config_sha256
        ):
            raise CorrectionRuntimeError("reviewed fork lineage names another child job")
        if review_bundle.qwen_live_receipt is not None or review_bundle.audit_receipt is not None:
            raise CorrectionRuntimeError("a reviewed fork bundle cannot carry an audit receipt")
        try:
            assets = self.load_request_assets(
                job.job_id,
                cloud_editor=False,
                evaluated_at=evaluated_at,
            )
        except CorrectionRuntimeError as error:
            raise CorrectionRuntimeError("reviewed fork child request is invalid") from error
        request = assets.request
        if (
            review_bundle.request_id != job.job_id
            or review_bundle.source_image_id != request.source_image_id
            or review_bundle.source_sha256 != request.source_sha256
            or review_bundle.original_prompt_sha256
            != hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
            or review_bundle.policy_sha256 != policy_sha256(request.policy)
            or review_bundle.policy_sha256 != child.policy_sha256
        ):
            raise CorrectionRuntimeError("reviewed fork bundle differs from the child request")
        if (
            review_bundle.audit_plan_sha256 != lineage.plan_sha256
            or semantic_content_sha256(review_bundle.audit_plan) != lineage.semantic_content_sha256
            or review_bundle.ledger_sha256 != lineage.admitted_ledger_sha256
            or review_bundle.ledger.sha256 != lineage.admitted_ledger_sha256
            or review_bundle.ledger.ledger_id != lineage.admitted_ledger_id
        ):
            raise CorrectionRuntimeError("reviewed fork bundle differs from its lineage")
        if child.reference_bundle_sha256 != assets.references.bundle_sha256 or (
            child.expires_at != assets.references.expires_at
        ):
            raise CorrectionRuntimeError("reviewed fork references differ from the child request")

    def _require_identical_fork(
        self,
        job: DurableCorrectionJob,
        lineage_payload: bytes,
        review_bundle: CorrectionReviewBundle,
    ) -> None:
        if job.state is not CorrectionJobState.AWAITING_PLAN_REVIEW:
            raise CorrectionRuntimeError("existing reviewed child is not awaiting review")
        records = self._fork_evidence(job.job_id)
        expected = {
            (
                CorrectionArtifactKind.PLANNING_EVIDENCE,
                self._lineage_media_type(self._decode_fork_lineage(lineage_payload)),
                hashlib.sha256(lineage_payload).hexdigest(),
            ),
            (
                CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
                "application/json",
                hashlib.sha256(review_bundle.model_dump_json().encode("utf-8")).hexdigest(),
            ),
        }
        if len(records) != 2 or {(r.kind, r.media_type, r.sha256) for r in records} != expected:
            raise CorrectionRuntimeError("existing reviewed child has different evidence")

    @staticmethod
    def _lineage_media_type(lineage: ReviewedPlanLineage) -> str:
        if lineage.placement_proposal_id is not None:
            return PLACEMENT_LINEAGE_MEDIA_TYPE
        return (
            LEDGER_LINEAGE_MEDIA_TYPE if lineage.ledger_review is not None else LINEAGE_MEDIA_TYPE
        )

    @staticmethod
    def bind_references(
        request: CorrectionRequest | CorrectionRequestV06,
        bundle: FrozenReferenceBundle | None,
        *,
        cloud_editor: bool,
        evaluated_at: datetime,
        transfer_reader_policy: StoreReaderPolicy | None = None,
    ) -> BoundReferenceContext:
        """Apply schema 0.5 isolation or exact schema 0.6 rights projection."""

        if isinstance(request, CorrectionRequestV06):
            return bind_schema_06_request(
                request,
                bundle,
                cloud_editor=cloud_editor,
                evaluated_at=evaluated_at,
                transfer_reader_policy=transfer_reader_policy,
            )
        if bundle is not None:
            raise CorrectionRuntimeError(
                "schema 0.5 cannot receive a reference bundle",
                reason_code=InputRefusalCode.LEGACY_REFERENCE_BUNDLE,
            )
        if cloud_editor and not request.policy.allow_cloud:
            raise CorrectionRuntimeError(
                "cloud editor is disallowed by correction policy",
                reason_code=InputRefusalCode.CLOUD_DISALLOWED,
            )
        return bind_schema_05_request(request)

    def _bind_references_bounded(
        self,
        request: CorrectionRequest | CorrectionRequestV06,
        bundle: FrozenReferenceBundle | None,
        *,
        cloud_editor: bool,
        evaluated_at: datetime,
    ) -> BoundReferenceContext:
        started = time.monotonic()
        result = self.bind_references(
            request,
            bundle,
            cloud_editor=cloud_editor,
            evaluated_at=evaluated_at,
            transfer_reader_policy=self._transfer_reader_policy,
        )
        if time.monotonic() - started > self._settings.reference_timeout_seconds:
            raise CorrectionRuntimeError(
                "reference binding exceeded its configured deadline",
                reason_code=InputRefusalCode.BINDING_DEADLINE,
            )
        return result

    async def execute_planning(
        self,
        submission: CorrectionSubmission,
        invocation: CorrectionGateInvocation,
    ) -> tuple[DurableCorrectionJob, PreEditorOutcome | None]:
        """Run the configured Qwen-first gate once and persist its exact evidence."""

        self._require_open()
        if not isinstance(submission, CorrectionSubmission):
            raise TypeError("correction submission is invalid")
        if not isinstance(invocation, CorrectionGateInvocation):
            raise TypeError("correction gate invocation is invalid")
        if invocation.request != submission.planning_request:
            raise CorrectionRuntimeError("planning invocation does not match bound request")
        job_id = submission.job.job_id
        planning_task = asyncio.current_task()
        if planning_task is None:
            raise CorrectionRuntimeError("correction planning task is unavailable")
        async with self._planning_slots:
            if job_id in self._planning_owners:
                raise CorrectionPlanningAlreadyActiveError("correction job is already planning")
            # Registered before the begin thread starts, so a cancellation request
            # that sees the job in PLANNING always finds this task (WP12-A0 QA P3-5).
            self._planning_owners[job_id] = planning_task
            self._planning_tasks[job_id] = planning_task
            try:
                binding = await run_non_abandonable_thread(self._named_edit_for_job, job_id)
                with bind_edit_source(binding):
                    return await self._run_planning(submission, invocation, planning_task)
            finally:
                self._release_planning_cancellation(job_id, planning_task)
                if self._planning_owners.get(job_id) is planning_task:
                    self._planning_owners.pop(job_id, None)

    def _release_planning_cancellation(
        self,
        job_id: str,
        planning_task: asyncio.Task[object],
    ) -> None:
        """Stop routing cancellation requests to ``planning_task``; loop thread only."""

        if self._planning_tasks.get(job_id) is planning_task:
            self._planning_tasks.pop(job_id, None)

    async def _run_planning(
        self,
        submission: CorrectionSubmission,
        invocation: CorrectionGateInvocation,
        planning_task: asyncio.Task[object],
    ) -> tuple[DurableCorrectionJob, PreEditorOutcome | None]:
        # Store I/O runs in worker threads: a synchronous SQLite write on the event
        # loop delays every other coroutine, including request deadlines (WP12-A0 P3-C).
        begin_task = asyncio.create_task(
            asyncio.to_thread(self._begin_planning, submission),
            name=f"correction-planning-begin:{submission.job.job_id}",
        )
        try:
            running, started = await wait_non_abandonable_task(begin_task)
        except asyncio.CancelledError:
            # The thread finished before the cancellation was raised. A job it moved
            # to PLANNING is settled exactly as a cancelled gate would be.
            if begin_task.cancelled() or begin_task.exception() is not None:
                raise
            begun, begun_started = begin_task.result()
            if not begun_started:
                raise
            self._release_planning_cancellation(begun.job_id, planning_task)
            settle_task = asyncio.create_task(
                asyncio.to_thread(self._settle_interrupted_planning, begun.job_id),
                name=f"correction-planning-begin-cleanup:{begun.job_id}",
            )
            try:
                settled = await wait_non_abandonable_task(settle_task)
            except asyncio.CancelledError:
                settled = settle_task.result()
            if settled.state is CorrectionJobState.CANCELLED:
                return settled, None
            raise
        if not started:
            return running, None
        job = running
        timeout_seconds = min(
            self._settings.planning_timeout_seconds,
            max(
                0.0,
                (running.deadline_at - datetime.now(UTC)).total_seconds(),
            ),
        )
        # B4b: the gate's region re-plan starts an attempt only while this instant is ahead.
        gate_task = asyncio.create_task(
            self._requirements.coordinator.run(
                replace(
                    invocation,
                    deadline_monotonic=time.monotonic() + timeout_seconds,
                    # Decision 1048 path A: the profile key and the stored job facts the gate
                    # admits an open-question dispatch against.
                    dispatch_job=DispatchJobFacts(
                        after_open_questions=(
                            self._candidates.planning_dispatch_after_open_questions
                        ),
                        automatic=job.candidate_review_mode == "automatic",
                        request_sha256=job.request_sha256,
                        # Path B alone: the gate only names the open-question stop it may take.
                        unplanned_with_user_scope=(
                            self._candidates.planning_dispatch_unplanned_with_user_scope
                        ),
                    ),
                )
            ),
            name=f"correction-planning-gate:{job.job_id}",
        )
        try:
            done, _pending = await asyncio.wait(
                (gate_task,),
                timeout=timeout_seconds,
            )
            if not done:
                self._release_planning_cancellation(job.job_id, planning_task)
                cleanup_task = asyncio.create_task(
                    self._settle_cancelled_planning(job.job_id, gate_task, PLANNING_GATE_TIMEOUT),
                    name=f"correction-planning-timeout-cleanup:{job.job_id}",
                )
                return await wait_non_abandonable_task(cleanup_task), None
            outcome = await gate_task
        except asyncio.CancelledError as cancellation:
            self._release_planning_cancellation(job.job_id, planning_task)
            cleanup_task = asyncio.create_task(
                self._settle_cancelled_planning(job.job_id, gate_task, PLANNING_GATE_CANCELLED),
                name=f"correction-planning-cancel-cleanup:{job.job_id}",
            )
            try:
                settled = await wait_non_abandonable_task(cleanup_task)
            except asyncio.CancelledError:
                settled = cleanup_task.result()
            if settled.state is CorrectionJobState.CANCELLED:
                return settled, None
            raise cancellation from None
        except Exception as error:
            # Released before the settle awaits its thread: a concurrent cancellation
            # request is absorbed by the settle's re-read, never by cancelling this
            # task mid-settle (WP12-A0 QA P2-3). The settle records the closed class of the
            # error (its type alone, never its text) beside the ambiguous-outcome reason.
            error_class = closed_error_class(error)
            _LOGGER.warning("planning_gate_exception:%s", error_class)
            self._release_planning_cancellation(job.job_id, planning_task)
            return (
                await run_non_abandonable_thread(
                    self._settle_interrupted_planning,
                    job.job_id,
                    error_class,
                ),
                None,
            )
        self._release_planning_cancellation(job.job_id, planning_task)
        prior = invocation.prior
        if prior is not None and prior.generated_source is not None:
            # The prior material ends with planning; the edited picture is verified later.
            outcome = outcome.model_copy(update={"generated_source": prior.generated_source})
        return (
            await run_non_abandonable_thread(
                self._persist_planning_outcome,
                job.job_id,
                outcome,
                # Decision 1050: generation material means the global grant came from the profile.
                generation_leg=prior is not None,
            ),
            outcome,
        )

    def _begin_planning(
        self,
        submission: CorrectionSubmission,
    ) -> tuple[DurableCorrectionJob, bool]:
        """Move a queued job to PLANNING; return ``(job, False)`` when it timed out."""

        if self._store.placement_for_child(submission.job.job_id) is not None:
            raise CorrectionRuntimeError("placement children cannot enter ordinary planning")
        job = self._store.get_job(submission.job.job_id)
        if job is None or job.etag != submission.job.etag:
            raise CorrectionRuntimeError("correction planning submission is stale")
        if job.state is not CorrectionJobState.QUEUED:
            raise CorrectionRuntimeError("correction job is not queued for planning")
        if job.deadline_expired:
            return (
                self._store.transition(
                    job.job_id,
                    CorrectionJobState.TIMED_OUT,
                    expected_etag=job.etag,
                    reason_code="job_deadline_exceeded",
                ),
                False,
            )
        return (
            self._store.transition(
                job.job_id,
                CorrectionJobState.PLANNING,
                expected_etag=job.etag,
            ),
            True,
        )

    def _settle_interrupted_planning(
        self, job_id: str, error_class: str | None = None
    ) -> DurableCorrectionJob:
        """Settle a PLANNING job whose gate failed, was cancelled or never started.

        A cancellation request committed between the read and the transition makes the
        ETag stale; the settle then re-reads and retries exactly once (WP12-A0 QA P2-3).
        ``error_class`` is the closed class of what interrupted the gate, when known.
        """

        try:
            return self._settle_interrupted_planning_once(job_id, error_class)
        except CorrectionJobConflictError:
            return self._settle_interrupted_planning_once(job_id, error_class)

    def _settle_interrupted_planning_once(
        self, job_id: str, error_class: str | None = None
    ) -> DurableCorrectionJob:
        current = self._store.get_job(job_id)
        if current is None:
            raise CorrectionRuntimeError("correction job disappeared")
        if current.cancel_requested:
            return self._store.transition(
                job_id,
                CorrectionJobState.CANCELLED,
                expected_etag=current.etag,
                reason_code="cancellation_acknowledged",
            )
        return self._transition_planning_ambiguous(current, error_class)

    def _persist_planning_outcome(
        self,
        job_id: str,
        outcome: PreEditorOutcome,
        *,
        generation_leg: bool,
    ) -> DurableCorrectionJob:
        """Persist the gate evidence and move the job to its post-planning state.

        ``generation_leg`` says whether the gate held prior material of a generation job. It has
        no default: path B (decisions 1050, 1052) admits the two kinds under different rules.
        """

        payload = outcome.model_dump_json().encode("utf-8")
        if (
            outcome.placement_proposal is not None
            and len(payload) > self._settings.max_metadata_bytes
        ):
            raise CorrectionRuntimeError("placement planning metadata exceeds its configured bound")
        auto = outcome.auto_reference_payload
        if auto is not None and auto.bundle_bytes is not None:
            # R3-A3: the exact received bundle bytes and every member blob, stored
            # before the evidence that names them; route attempts reread and recheck
            # them, and no other process or filesystem path supplies them.
            self._store.add_artifact(
                job_id,
                CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
                "application/json",
                auto.bundle_bytes,
            )
            for blob_id in sorted(auto.blobs):
                media_type, data = auto.blobs[blob_id]
                self._store.add_artifact(
                    job_id, CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, media_type, data
                )
        if auto is not None and (auto.replies or auto.calls):
            # T9: every received audit and placement reply, stored before the evidence
            # names its digest (including the replies of a failed call), and the split
            # repair's call records (Codex delta 2), which the replay reads as the call list.
            store_replies(self._store, job_id, (*auto.replies, *auto.calls))
        self._store.add_artifact(
            job_id,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            "application/json",
            payload,
        )
        if outcome.clarification is not None:
            # R-260: the question is stored before the job settles, so a ``request_ambiguous``
            # job never ends without the question that is its result.
            write_clarification(
                self._store,
                job_id,
                interpretation=outcome.clarification.interpretation,
                question=outcome.clarification.question,
            )
        try:
            settled = self._settle_planning_outcome(job_id, outcome, generation_leg=generation_leg)
            if (
                outcome.placement_proposal is not None
                and settled.state is CorrectionJobState.NEEDS_REVIEW
                and self._placement_publisher is not None
            ):
                self._placement_publisher(settled, outcome)
            return settled
        except CorrectionJobConflictError:
            # One re-read: only a concurrent cancellation request is absorbed, so no
            # artifact is written twice; any other stale write still fails closed.
            current = self._store.get_job(job_id)
            if (
                current is None
                or current.state is not CorrectionJobState.PLANNING
                or not current.cancel_requested
            ):
                raise
            return self._store.transition(
                job_id,
                CorrectionJobState.CANCELLED,
                expected_etag=current.etag,
                reason_code="cancellation_acknowledged",
            )

    def _load_unplanned_inputs(self, job_id: str) -> UnplannedInputs | None:
        """The re-verified stored inputs of a path B candidate job, else ``None``."""

        try:
            assets = self.load_request_assets(
                job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
            )
            editable = (
                None
                if assets.user_mask is None
                else validate_user_mask(
                    assets.user_mask,
                    source_width=assets.request.source_size.width,
                    source_height=assets.request.source_size.height,
                    max_image_pixels=self._settings.max_source_image_pixels,
                ).editable_pixels
            )
        except (CorrectionRuntimeError, CorrectionJobStoreError, OSError, ValueError):
            return None
        return UnplannedInputs(
            request=assets.request,
            source=assets.source_bytes,
            user_mask=assets.user_mask,
            mask_editable_pixels=editable,
            carries_user_references=bool(assets.user_references),
            user_references=assets.user_references,
        )

    def _dispatch_unplanned(
        self,
        job_id: str,
        outcome: PreEditorOutcome,
        reason_codes: tuple[str, ...],
        *,
        generation_leg: bool,
    ) -> tuple[DurableCorrectionJob | None, tuple[str, ...]]:
        """Ask the coordinator for the one plan-less request of this stop (decision 1050)."""

        return self._candidates.dispatch_unplanned(
            job_id,
            reason_codes=reason_codes,
            open_questions_without_edits=(outcome.dispatch_refusal == REFUSED_PLAN_WITHOUT_EDITS),
            generation_leg=generation_leg,
            whole_image_ceiling_entry=flags_from_pairs(
                grant_pairs(self._settings.change_kind_ceiling)
            )[2],
            load_inputs=lambda: self._load_unplanned_inputs(job_id),
        )

    def _settle_planning_outcome(
        self,
        job_id: str,
        outcome: PreEditorOutcome,
        *,
        generation_leg: bool,
    ) -> DurableCorrectionJob:
        current = self._store.get_job(job_id)
        if current is None:
            raise CorrectionRuntimeError("correction job disappeared")
        if current.cancel_requested:
            return self._store.transition(
                job_id,
                CorrectionJobState.CANCELLED,
                expected_etag=current.etag,
                reason_code="cancellation_acknowledged",
            )
        if outcome.status is PreEditorStatus.NO_OP:
            return self._store.transition(
                job_id,
                CorrectionJobState.COMPLETED,
                expected_etag=current.etag,
                reason_code="planning_no_op",
            )
        if outcome.status is PreEditorStatus.NEEDS_REVIEW:
            if current.candidate_review_mode == "automatic":
                if REASON_REQUEST_AMBIGUOUS in outcome.reason_codes:
                    # R-260: no usable reading; the stored question is the result. No plan-less
                    # source-only fallback answers a request that has no reading to edit.
                    return settle_automatic_exit(
                        self._store,
                        job_id,
                        gate_id="G04",
                        reason_code=REASON_REQUEST_AMBIGUOUS,
                    )
                if PLANNER_SAFETY_BLOCKED in outcome.reason_codes:
                    # Decision 1083: the provider refused the request, so no plan-less request and
                    # no source-only answer follows.
                    return settle_automatic_exit(
                        self._store,
                        job_id,
                        gate_id="G01",
                        reason_code=PLANNER_SAFETY_BLOCKED,
                    )
                # Decision 1052: a generation-API edit may go on to its one plan-less request
                # from the two stops below, each only with its key on.
                leg_keys = (
                    self._candidates.planning_dispatch_generation_keys
                    if generation_leg
                    else frozenset()
                )
                refused: tuple[str, ...] = ()
                if REASON_VERIFIER_VIOLATION_UNPLANNED in outcome.reason_codes:
                    if KEY_AFTER_UNPLANNED_VIOLATION in leg_keys:
                        queued, refused = self._dispatch_unplanned(
                            job_id, outcome, outcome.reason_codes, generation_leg=generation_leg
                        )
                        if queued is not None:
                            return queued
                    # Corfix: an attested violation the plan does not carry is its own named
                    # stop (no best-effort source answer, no generic review reason).
                    return settle_automatic_exit(
                        self._store,
                        job_id,
                        gate_id="G01",
                        reason_code=REASON_VERIFIER_VIOLATION_UNPLANNED,
                        extra_reasons=refused,
                    )
                # The ADD parent needs a human F4 placement attestation that automatic
                # mode never mints (decision 148), and its publisher needs a resting
                # NEEDS_REVIEW parent; both would be a human exit, so it ends failed.
                acceptor = self._automatic_placement_acceptor
                if outcome.placement_proposal is not None and acceptor is not None:
                    # R-193: the system selects the placement itself; a refusal is a
                    # precise terminal reason (R-190), never a human exit.
                    try:
                        bundle = acceptor(current, outcome)
                    except AutomaticRefusal as refusal:
                        if KEY_UNPLANNED_FROM_GENERATION in leg_keys:
                            queued, refused = self._dispatch_unplanned(
                                job_id,
                                outcome,
                                (*outcome.reason_codes, refusal.reason_code),
                                generation_leg=generation_leg,
                            )
                            if queued is not None:
                                return queued
                        return settle_automatic_exit(
                            self._store,
                            job_id,
                            gate_id=refusal.gate_id,
                            reason_code=refusal.reason_code,
                            extra_reasons=refused,
                        )
                    if not isinstance(bundle, CorrectionReviewBundle):
                        raise CorrectionRuntimeError("automatic placement acceptor is invalid")
                    return self._await_plan_review(job_id, bundle)
                if outcome.placement_proposal is not None:
                    return settle_automatic_exit(
                        self._store,
                        job_id,
                        gate_id="G02",
                        reason_code=AUTOMATIC_ADD_PARENT_UNAVAILABLE,
                    )
                # Decision 1050 path B: one editor request inside the user's own mask or
                # whole-image grant, before the source-only answer below. A refusal keeps
                # today's outcome and only adds its code; with the key off nothing is read.
                unplanned_job, unplanned_refusal = self._dispatch_unplanned(
                    job_id, outcome, outcome.reason_codes, generation_leg=generation_leg
                )
                if unplanned_job is not None:
                    return unplanned_job
                # R3-ALWAYS-IMAGE E5: no trusted plan (planner or audit down) may still be
                # answered by one plan-less edit; any other stop, or the setting off, keeps G01.
                best_effort_job, effort_refusal = self._candidates.settle_without_plan(
                    job_id, outcome.reason_codes
                )
                if best_effort_job is not None:
                    return best_effort_job
                return settle_automatic_exit(
                    self._store,
                    job_id,
                    gate_id="G01",
                    reason_code=(
                        (
                            automatic_reason_for_codes(outcome.reason_codes, outcome.ledger)
                            if acceptor
                            else None
                        )
                        # Only closed comparison diagnostics can replace the generic reason.
                        # User and model text stays in the scoped planning evidence.
                        or next(
                            (
                                code
                                for code in outcome.reason_codes
                                if code
                                in {
                                    "audit_comparison_binding_mismatch",
                                    "audit_reference_role_ambiguous",
                                }
                            ),
                            "planning_requires_review",
                        )
                    ),
                    extra_reasons=(
                        *effort_refusal,
                        *(
                            code
                            for code in outcome.reason_codes
                            if code in OPERATION_ISSUE_CODES
                            or code == OPERATION_RETAG_GRANT_REFUSED
                        ),
                        # Decision 1048: why path A did not take this open-question stop.
                        *(() if outcome.dispatch_refusal is None else (outcome.dispatch_refusal,)),
                        # Decision 1050: why path B did not take it either.
                        *unplanned_refusal,
                    ),
                )
            return self._store.transition(
                job_id,
                CorrectionJobState.NEEDS_REVIEW,
                expected_etag=current.etag,
                reason_code=(
                    PLANNER_SAFETY_BLOCKED
                    if PLANNER_SAFETY_BLOCKED in outcome.reason_codes
                    else "planning_requires_review"
                ),
            )
        if outcome.review_bundle is None:
            return self._store.transition(
                job_id,
                CorrectionJobState.FAILED,
                expected_etag=current.etag,
                reason_code="planning_review_bundle_missing",
            )
        dispatch = outcome.review_bundle.planning_dispatch
        if dispatch is not None and (
            current.candidate_review_mode != "automatic"
            or dispatch.request_sha256 != current.request_sha256
        ):
            # Decision 1048 path A: the gate admitted the dispatch for an automatic job with this
            # very request; a record minted for another job never reaches the editor.
            if current.candidate_review_mode == "automatic":
                return settle_automatic_exit(
                    self._store,
                    job_id,
                    gate_id="G01",
                    reason_code=REFUSED_REQUEST_UNBOUND,
                    extra_reasons=dispatch.first_stop_reasons,
                )
            return self._store.transition(
                job_id,
                CorrectionJobState.NEEDS_REVIEW,
                expected_etag=current.etag,
                reason_code=REFUSED_REQUEST_UNBOUND,
            )
        return self._await_plan_review(job_id, outcome.review_bundle)

    def _await_plan_review(
        self, job_id: str, bundle: CorrectionReviewBundle
    ) -> DurableCorrectionJob:
        self._store.add_artifact(
            job_id,
            CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            "application/json",
            bundle.model_dump_json().encode("utf-8"),
        )
        current = self._store.get_job(job_id)
        if current is None:
            raise CorrectionRuntimeError("correction job disappeared")
        return self._store.transition(
            job_id,
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            expected_etag=current.etag,
            reason_code="reviewed_replay_required",
        )

    def authorize_registered_candidates(
        self,
        job_id: str,
        *,
        expected_etag: str,
        authorization_id: str,
        automatic_scope: AutomaticAuthorizationResult | None = None,
    ) -> DurableCorrectionJob:
        """Resume from a durable trusted authorization without parsing SkipValidation JSON.

        ``automatic_scope`` is passed only by ``authorize_automatically``; the human path
        keeps its exact bytes. It records who authorized and every covered route.
        """

        self._require_open()
        record = self._store.get_authorization(authorization_id)
        if not isinstance(record, CorrectionAuthorizationRecord):
            raise CorrectionRuntimeError("review authorization is unavailable")
        job = self._store.get_job(job_id)
        if job is None or job.etag != expected_etag:
            raise CorrectionRuntimeError("correction review ETag is stale")
        if job.state not in {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        }:
            raise CorrectionRuntimeError("correction job is not awaiting plan review")
        artifacts = self._store.artifacts_for_job(job_id)
        # Decision 287a: a re-planned fallback route k >= 1 is authorized on its own bundle.
        bundle_kind = (
            CorrectionArtifactKind.REPLAN_PLAN_REVIEW_BUNDLE
            if active_placement_route(
                job,
                frozenset(item.kind for item in artifacts),
                replan=self._automatic_placement_replanner is not None,
            )
            else CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        )
        stored = [
            item
            for item in artifacts
            if item.kind is bundle_kind
            and (
                bundle_kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
                or item.sha256 == record.review_bundle_sha256
            )
        ]
        if (
            record.job_id != job_id
            or record.actor_id != job.actor_id
            or record.request_sha256 != job.request_sha256
            or record.config_sha256 != self._settings.config_sha256
            or len(stored) != 1
            or stored[0].sha256 != record.review_bundle_sha256
        ):
            raise CorrectionRuntimeError("review authorization does not match planning evidence")
        if record.expires_at is not None and datetime.now(UTC) >= record.expires_at:
            raise CorrectionRuntimeError("review authorization destination rights have expired")
        try:
            self._candidates.require_current_route_authorization(
                job_id,
                candidate_index=job.candidate_index,
                service_id=record.service_id,
                capability_id=record.capability_id,
                authorization_id=record.authorization_id,
            )
        except Exception as error:
            raise CorrectionRuntimeError(
                "review authorization does not match the current candidate route"
            ) from error
        self._store.read_artifact(record.payload_artifact_id)
        reviewed_plan: dict[str, object] = {
            "authorization_id": record.authorization_id,
            "authorization_etag": record.etag,
            "capability_id": record.capability_id,
            "service_id": record.service_id,
        }
        if automatic_scope is not None:
            if (
                job.candidate_review_mode != "automatic"
                or automatic_scope.authorization_ids[0] != record.authorization_id
            ):
                raise CorrectionRuntimeError("automatic scope does not match the authorization")
            reviewed_plan["automatic"] = automatic_scope.scope()
        authorization = json.dumps(
            reviewed_plan,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        self._store.add_artifact(
            job_id,
            CorrectionArtifactKind.REVIEWED_PLAN,
            "application/json",
            authorization,
        )
        current = self._store.get_job(job_id)
        if current is None:
            raise CorrectionRuntimeError("correction job disappeared")
        return self._store.transition(
            job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=current.etag,
            candidate_index=job.candidate_index,
        )

    def authorize_automatically(self, job_id: str) -> DurableCorrectionJob:
        """Mint and apply the per-job route authorization of an automatic job.

        The configured authorizer registers the immutable, validated per-route records
        (the same store path as a human grant, actor recorded as automatic). A refusal
        before any candidate ends the job in a terminal non-success state; nothing here
        runs an editor, so a refusal can never double-dispatch (PM rules 2 and 3).
        """

        self._require_open()
        job = self._store.get_job(job_id)
        if job is None:
            raise CorrectionRuntimeError("correction job does not exist")
        if job.candidate_review_mode != "automatic":
            raise CorrectionRuntimeError("only an automatic job authorizes automatically")
        if job.state not in {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        }:
            return job
        replanning = _is_replan_rest(job)
        if job.cancel_requested or job.deadline_expired:
            # A stop that arrived before the mint wins: nothing is minted for a stopped job.
            return self._settle_stopped_mint(job, replanning=replanning)
        if self._automatic_authorizer is None:
            return self._settle_mint_exit(
                job_id,
                replanning=replanning,
                gate_id="G35",
                reason_code=AUTOMATIC_AUTHORIZER_UNAVAILABLE,
            )
        if replanning:
            with bind_edit_source(self._named_edit_for_job(job_id)):
                refused = self._replan_placement(job)
            if refused is not None:
                return refused
            replanned = self._store.get_job(job_id)
            if replanned is None or replanned.state.is_terminal:
                return job if replanned is None else replanned
            if replanned.cancel_requested or replanned.deadline_expired:
                return self._settle_stopped_mint(replanned, replanning=True)
            job = replanned
        try:
            with bind_edit_source(self._named_edit_for_job(job_id)):
                scope = self._automatic_authorizer(job)
        except AutomaticRefusal as refusal:
            return self._settle_mint_exit(
                job_id,
                replanning=replanning,
                gate_id=refusal.gate_id,
                reason_code=refusal.reason_code,
            )
        except Exception as error:
            # Only the class is safe to log; exception text can contain paths or payloads.
            _LOGGER.error(
                "automatic_authorization_failed",
                extra={"exception_class": type(error).__name__},
            )
            return self._settle_mint_exit(
                job_id,
                replanning=replanning,
                gate_id="G36",
                reason_code=AUTOMATIC_AUTHORIZATION_REFUSED,
            )
        current = self._store.get_job(job_id)
        if current is None or current.state.is_terminal:
            return job if current is None else current
        if current.cancel_requested or current.deadline_expired:
            # A stop that arrived during the mint: the unused grant is bounded by the job
            # deadline and no candidate is queued.
            return self._settle_stopped_mint(current, replanning=replanning)
        try:
            return self.authorize_registered_candidates(
                job_id,
                expected_etag=current.etag,
                authorization_id=scope.authorization_ids[0],
                automatic_scope=scope,
            )
        except (CorrectionRuntimeError, CorrectionJobConflictError):
            latest = self._store.get_job(job_id)
            if latest is None or latest.state.is_terminal:
                return current if latest is None else latest
            return self._settle_mint_exit(
                job_id,
                replanning=replanning,
                gate_id="G36",
                reason_code=AUTOMATIC_AUTHORIZATION_REFUSED,
            )

    def _replan_placement(self, job: DurableCorrectionJob) -> DurableCorrectionJob | None:
        """Store route k's fresh selection (decision 287a); a refusal settles the job."""

        if self._automatic_placement_replanner is None:
            return self._settle_mint_exit(
                job.job_id,
                replanning=True,
                gate_id="G25",
                reason_code=PLACEMENT_REPLAN_UNAVAILABLE,
            )
        try:
            self._automatic_placement_replanner(job)
        except AutomaticRefusal as refusal:
            return self._settle_mint_exit(
                job.job_id,
                replanning=True,
                gate_id=refusal.gate_id,
                reason_code=refusal.reason_code,
            )
        except Exception as error:
            # Only the class is safe to log; exception text can contain paths or payloads.
            _LOGGER.error(
                "automatic_placement_replan_failed",
                extra={"exception_class": type(error).__name__},
            )
            return self._settle_mint_exit(
                job.job_id,
                replanning=True,
                gate_id="G25",
                reason_code=PLACEMENT_REPLAN_UNAVAILABLE,
            )
        return None

    def _settle_stopped_mint(
        self, job: DurableCorrectionJob, *, replanning: bool
    ) -> DurableCorrectionJob:
        if replanning:
            # A stop during a re-plan keeps the earlier routes' candidates (cancellation
            # still wins inside the settlement).
            return settle_automatic_exit(
                self._store,
                job.job_id,
                gate_id="G37",
                reason_code=JOB_DEADLINE_EXCEEDED,
                expected_etag=job.etag,
            )
        return settle_automatic_exit(
            self._store,
            job.job_id,
            gate_id="G36",
            reason_code=AUTOMATIC_NOT_ATTEMPTED,
            expected_etag=job.etag,
        )

    def _settle_mint_exit(
        self, job_id: str, *, replanning: bool, gate_id: str, reason_code: str
    ) -> DurableCorrectionJob:
        """Settle a refused mint. A refused fallback re-plan ends like an exhausted chain
        (G25: the earlier routes' best candidate, unverified) under its own named reason;
        hard refusals and deadline or route gates keep their gate."""

        if replanning and AUTOMATIC_GATES[gate_id].outcome is GateOutcome.TERMINAL:
            gate_id = "G25"
        return settle_automatic_exit(self._store, job_id, gate_id=gate_id, reason_code=reason_code)

    def settle_resting_automatic(
        self, job: DurableCorrectionJob, *, allow_work: bool = True
    ) -> DurableCorrectionJob:
        """Move an automatic job found resting at a review pause to its automatic outcome.

        ``allow_work=False`` is the refused-startup path (R-070): only outcomes that need
        no work are settled (a candidate-review rest via G26, a stopped or past-deadline
        job via G36). A plan-review or route-authorization rest would need the authorizer
        (SAM inference, durable grant minting), so it stays untouched, is logged, and is
        settled by the next startup that is not refused.
        """

        if job.candidate_review_mode != "automatic":
            return job
        if job.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW:
            return settle_automatic_exit(
                self._store,
                job.job_id,
                gate_id="G26",
                reason_code=job.reason_code or "candidate_review_required",
            )
        if allow_work:
            return self.authorize_automatically(job.job_id)
        if job.cancel_requested or job.deadline_expired:
            return self._settle_stopped_mint(job, replanning=_is_replan_rest(job))
        _LOGGER.warning(
            "automatic_rest_deferred_startup_refused",
            extra={"job_id": job.job_id, "state": job.state.value},
        )
        return job

    def settle_recovered_automatic(self, job: DurableCorrectionJob) -> DurableCorrectionJob:
        """Restart recovery of an automatic job: never re-dispatch, never rest for review."""

        return settle_automatic_exit(
            self._store,
            job.job_id,
            gate_id="G08",
            reason_code="restart_after_ambiguous_work",
        )

    async def run_candidates(
        self,
        job_id: str,
        *,
        expected_etag: str,
    ) -> DurableCorrectionJob:
        """Delegate to configured candidates while preserving atomic pipelines."""

        settled = await self._run_candidates(job_id, expected_etag=expected_etag)
        settled = await self._run_placement_replans(settled)
        if (
            self._terminal_observer is not None
            and settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
        ):
            try:
                self._terminal_observer(settled)
            except Exception as error:
                # An observer (the review page) never changes a settled job.
                _LOGGER.error(
                    "terminal_observer_failed",
                    extra={"job_id": job_id, "exception_class": type(error).__name__},
                )
        return settled

    async def _run_placement_replans(self, job: DurableCorrectionJob) -> DurableCorrectionJob:
        """Decision 287a: re-plan, mint and run each fallback route an ADD job rests on.

        The route cursor must advance on every pass, so the loop is bounded by the chain.
        """

        while _is_replan_rest(job):
            cursor = job.candidate_index
            queued = await run_non_abandonable_thread(self.authorize_automatically, job.job_id)
            if queued.state is not CorrectionJobState.CANDIDATE_QUEUED:
                return queued
            job = await self._run_candidates(job.job_id, expected_etag=queued.etag)
            if _is_replan_rest(job) and job.candidate_index <= cursor:
                return settle_automatic_exit(
                    self._store,
                    job.job_id,
                    gate_id="G09",
                    reason_code="candidate_route_authorization_required",
                    expected_etag=job.etag,
                )
        return job

    async def _run_candidates(
        self,
        job_id: str,
        *,
        expected_etag: str,
    ) -> DurableCorrectionJob:
        self._require_open()
        try:
            binding = await run_non_abandonable_thread(self._named_edit_for_job, job_id)
            with bind_edit_source(binding):
                return await self._candidates.run_until_pause(job_id, expected_etag=expected_etag)
        except asyncio.CancelledError:
            current = self._store.get_job(job_id)
            if current is not None and not current.state.is_terminal:
                if current.cancel_requested:
                    self._store.transition(
                        job_id,
                        CorrectionJobState.CANCELLED,
                        expected_etag=current.etag,
                        reason_code="cancellation_acknowledged",
                    )
                elif current.state is CorrectionJobState.CANDIDATE_RUNNING:
                    if current.candidate_review_mode == "automatic":
                        settle_automatic_exit(
                            self._store,
                            job_id,
                            gate_id="G07",
                            reason_code="candidate_outcome_ambiguous",
                        )
                    else:
                        self._store.transition(
                            job_id,
                            CorrectionJobState.NEEDS_REVIEW,
                            expected_etag=current.etag,
                            reason_code="candidate_outcome_ambiguous",
                        )
            raise
        except Exception as error:
            # Only the class is safe to log; exception text can contain credentials or paths.
            _LOGGER.error(
                "candidate_coordination_exception",
                extra={"exception_class": type(error).__name__},
            )
            current = self._store.get_job(job_id)
            if (
                current is None
                or current.state.is_terminal
                or (current.state.is_review_pause and current.candidate_review_mode != "automatic")
            ):
                raise
            if current.cancel_requested:
                return self._store.transition(
                    job_id,
                    CorrectionJobState.CANCELLED,
                    expected_etag=current.etag,
                    reason_code="cancellation_acknowledged",
                )
            if current.candidate_review_mode == "automatic":
                # An exception after dispatch is ambiguous: never retried, best candidate
                # returned as unverified, else a precise terminal reason.
                return settle_automatic_exit(
                    self._store,
                    job_id,
                    gate_id="G07",
                    reason_code=(
                        "candidate_outcome_ambiguous"
                        if current.state is CorrectionJobState.CANDIDATE_RUNNING
                        else "candidate_coordination_failed"
                    ),
                )
            target = (
                CorrectionJobState.NEEDS_REVIEW
                if current.state is CorrectionJobState.CANDIDATE_RUNNING
                else CorrectionJobState.FAILED
            )
            reason = (
                "candidate_outcome_ambiguous"
                if target is CorrectionJobState.NEEDS_REVIEW
                else "candidate_coordination_failed"
            )
            return self._store.transition(
                job_id,
                target,
                expected_etag=current.etag,
                reason_code=reason,
            )

    def review_candidate(
        self,
        job_id: str,
        *,
        decision: CandidateReviewDecision,
        expected_etag: str,
        relation_attestation: RelationCandidateAttestation | None = None,
    ) -> DurableCorrectionJob:
        return self._candidates.review_candidate(
            job_id,
            decision=decision,
            expected_etag=expected_etag,
            relation_attestation=relation_attestation,
        )

    def request_cancel(self, job_id: str, *, expected_etag: str) -> DurableCorrectionJob:
        """Persist a cancellation request; callable from the loop or a worker thread."""

        job = self._candidates.request_cancel(job_id, expected_etag=expected_etag)
        if job.state is CorrectionJobState.PLANNING:
            task = self._planning_tasks.get(job_id)
            if task is not None:
                self._interrupt_planning(job_id, task)
        return job

    def _interrupt_planning(self, job_id: str, task: asyncio.Task[object]) -> None:
        """Cancel ``task`` on its own loop while it is still interruptible.

        ``Task.cancel`` is not thread-safe, and the API runs ``request_cancel`` in a
        worker thread (WP12-A0 QA P2-4). The check runs on the loop thread, which owns
        the registry, so a task that already released it is never cancelled.
        """

        loop = task.get_loop()

        def cancel_if_interruptible() -> None:
            if self._planning_tasks.get(job_id) is task and not task.done():
                task.cancel()

        try:
            running_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None
        if running_loop is loop:
            cancel_if_interruptible()
            return
        try:
            loop.call_soon_threadsafe(cancel_if_interruptible)
        except RuntimeError:
            # A closed loop runs no planning; the durable request stands on its own.
            if not loop.is_closed():
                raise

    async def request_cancel_and_interrupt(
        self,
        job_id: str,
        *,
        expected_etag: str,
    ) -> DurableCorrectionJob:
        job = self._store.get_job(job_id)
        if job is None:
            raise CorrectionRuntimeError("correction job does not exist")
        if job.state is CorrectionJobState.PLANNING:
            requested = self.request_cancel(job_id, expected_etag=expected_etag)
            task = self._planning_owners.get(job_id)
            if task is not None:
                # ``wait`` never cancels the planning owner when this caller is
                # cancelled, unlike ``gather`` (WP12-A1 carried P3).
                await asyncio.wait((task,))
            current = self._store.get_job(job_id)
            return requested if current is None else current
        return await self._candidates.request_cancel_and_interrupt(
            job_id,
            expected_etag=expected_etag,
        )

    async def interrupt_cancelled(self, job_id: str) -> None:
        """Drain request-owned planning or editor work after cancellation was persisted."""

        task = self._planning_owners.get(job_id)
        if task is not None:
            # Drain without cancelling the owner if this caller is cancelled.
            await asyncio.wait((task,))
            return
        await self._candidates.interrupt(job_id)

    def record_interrupt_failure(self, job_id: str) -> DurableCorrectionJob | None:
        """Persist an ambiguous stop when request-owned cleanup itself fails."""

        current = self._store.get_job(job_id)
        if current is not None and current.candidate_review_mode == "automatic":
            return (
                current
                if current.state.is_terminal
                else settle_automatic_exit(
                    self._store,
                    job_id,
                    gate_id="G06",
                    reason_code="cancellation_cleanup_failed",
                )
            )
        if current is None or current.state.is_terminal or current.state.is_review_pause:
            return current
        return self._store.transition(
            job_id,
            CorrectionJobState.NEEDS_REVIEW,
            expected_etag=current.etag,
            reason_code="cancellation_cleanup_failed",
        )

    def record_background_failure(self, job_id: str) -> DurableCorrectionJob | None:
        """Map an unexpected task failure to a durable fail-closed state."""

        current = self._store.get_job(job_id)
        automatic = current is not None and current.candidate_review_mode == "automatic"
        if (
            current is None
            or current.state.is_terminal
            or (current.state.is_review_pause and not automatic)
        ):
            return current
        if current.cancel_requested:
            return self._store.transition(
                job_id,
                CorrectionJobState.CANCELLED,
                expected_etag=current.etag,
                reason_code="cancellation_acknowledged",
            )
        ambiguous = current.state in {
            CorrectionJobState.PLANNING,
            CorrectionJobState.CANDIDATE_RUNNING,
        }
        if automatic:
            return settle_automatic_exit(
                self._store,
                job_id,
                gate_id="G05",
                reason_code=(
                    "background_outcome_ambiguous" if ambiguous else "background_task_failed"
                ),
            )
        return self._store.transition(
            job_id,
            CorrectionJobState.NEEDS_REVIEW if ambiguous else CorrectionJobState.FAILED,
            expected_etag=current.etag,
            reason_code=("background_outcome_ambiguous" if ambiguous else "background_task_failed"),
        )

    def end_unstarted(
        self, job_id: str, *, state: CorrectionJobState, reason_code: str
    ) -> DurableCorrectionJob | None:
        """End a registered job none of whose work began. A requested cancel wins."""

        current = self._store.get_job(job_id)
        if current is None or current.state.is_terminal:
            return current
        if current.cancel_requested:
            state, reason_code = CorrectionJobState.CANCELLED, "cancellation_acknowledged"
        elif (
            state is CorrectionJobState.TIMED_OUT and current.state is CorrectionJobState.SUBMITTED
        ):
            # The store lets a job whose inputs are incomplete only fail; the reason stays.
            state = CorrectionJobState.FAILED
        return self._store.transition(
            job_id, state, expected_etag=current.etag, reason_code=reason_code
        )

    def end_profile_changed(self, job: DurableCorrectionJob) -> DurableCorrectionJob | None:
        """End a stopped job that was accepted under another profile. Nothing is dispatched.

        An automatic job past its planning keeps the best candidate it already stored.
        """

        reason = "config_changed"
        if job.candidate_review_mode != "automatic" or job.state is CorrectionJobState.QUEUED:
            return self.end_unstarted(
                job.job_id, state=CorrectionJobState.FAILED, reason_code=reason
            )
        return settle_automatic_exit(self._store, job.job_id, gate_id="G05", reason_code=reason)

    async def close(self) -> None:
        """Stop owned Qwen resources within the configured shutdown bound."""

        if self._closed:
            return
        if self._close_task is None:
            self._close_task = asyncio.create_task(
                self._close_owned(),
                name="correction-runtime-close",
            )
        await wait_non_abandonable_task(self._close_task)

    async def __aenter__(self) -> DurableCorrectionRuntime:
        self._require_open()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    def _require_open(self) -> None:
        if self._closed:
            raise CorrectionRuntimeError("correction runtime is closed")

    def _transition_planning_ambiguous(
        self,
        current: DurableCorrectionJob,
        error_class: str | None = None,
    ) -> DurableCorrectionJob:
        if current.candidate_review_mode == "automatic":
            # The disposition names what interrupted the gate by a closed class, never by text
            # (the human-review transition below stores one reason code and keeps it unchanged).
            return settle_automatic_exit(
                self._store,
                current.job_id,
                gate_id="G04",
                reason_code="planning_outcome_ambiguous",
                extra_reasons=(
                    () if error_class is None else (f"{PLANNING_GATE_EXCEPTION}:{error_class}",)
                ),
            )
        return self._store.transition(
            current.job_id,
            CorrectionJobState.NEEDS_REVIEW,
            expected_etag=current.etag,
            reason_code="planning_outcome_ambiguous",
        )

    async def _settle_cancelled_planning(
        self,
        job_id: str,
        gate_task: asyncio.Task[PreEditorOutcome],
        error_class: str,
    ) -> DurableCorrectionJob:
        gate_task.cancel()
        await run_non_abandonable_thread(self._requirements.cancel, job_id)
        await asyncio.gather(gate_task, return_exceptions=True)
        return await run_non_abandonable_thread(
            self._settle_interrupted_planning, job_id, error_class
        )

    async def _close_owned(self) -> None:
        close_task = asyncio.create_task(
            self._requirements.aclose(),
            name="correction-requirements-close",
        )
        done, _pending = await asyncio.wait(
            (close_task,),
            timeout=self._settings.shutdown_timeout_seconds,
        )
        if not done:
            await wait_non_abandonable_task(close_task)
            self._closed = True
            raise CorrectionRuntimeError(
                "correction requirement runtime did not stop within its deadline"
            )
        await close_task
        self._closed = True

    def _validate_request_policy(
        self,
        request: CorrectionRequest | CorrectionRequestV06,
    ) -> None:
        policy = request.policy
        if (
            policy.max_edit_rounds is not None
            and policy.max_edit_rounds > self._settings.max_edit_rounds
        ):
            raise CorrectionRuntimeError(
                f"request edit rounds exceed deployment policy: {policy.max_edit_rounds} "
                f"requested, deployment allows {self._settings.max_edit_rounds}"
            )
        # Admission resolved an unset value to the deployment cap, or to the explicit unlimited
        # flag; an unresolved policy is refused here and is never read as unlimited.
        try:
            requested = policy.extra_vlm_calls_limit()
        except ExtraVlmCallsUnresolvedError:
            raise CorrectionRuntimeError(
                f"request VLM call limit was not resolved ({EXTRA_VLM_CALLS_UNRESOLVED})"
            ) from None
        if not fits_within(requested, self._settings.max_extra_vlm_calls):
            raise CorrectionRuntimeError(
                "request VLM calls exceed deployment policy: "
                f"{limit_label(requested)} requested, "
                f"deployment allows {limit_label(self._settings.max_extra_vlm_calls)}"
            )
        permission_pairs = (
            (policy.allow_cloud, self._settings.allow_cloud, "cloud"),
            (policy.allow_pose_change, self._settings.allow_pose_change, "pose"),
            (policy.allow_layout_change, self._settings.allow_layout_change, "layout"),
            (policy.allow_global_edit, self._settings.allow_global_edit, "global edit"),
            (policy.allow_partial_result, self._settings.allow_partial_result, "partial result"),
        )
        for requested, allowed, label in permission_pairs:
            if requested and not allowed:
                raise CorrectionRuntimeError(
                    f"request {label} permission exceeds deployment policy"
                )
        # R-259: explicitly requested kinds may never exceed the ceiling. Kinds a wire 0.5
        # client implies through its flags are intersected with the ceiling at the plan gate.
        above = grant_pairs(policy.change_kinds) - grant_pairs(self._settings.change_kind_ceiling)
        if above:
            kind, scope = min(above, key=lambda pair: (pair[0].value, pair[1].value))
            raise CorrectionRuntimeError(
                f"request change kind permission exceeds deployment policy "
                f"({CHANGE_KIND_ABOVE_CEILING}: {kind.value} at {scope.value})"
            )
        if (
            policy.placement_approval == "approved_scope"
            and not self._settings.allow_approved_placement
        ):
            raise CorrectionRuntimeError("request placement scope exceeds deployment policy")
        if self._settings.require_same_size and not policy.require_same_size:
            raise CorrectionRuntimeError("request weakens the deployment canvas invariant")


def correction_store_from_runtime(resolved: object) -> CorrectionJobStore:
    """Construct the durable store from PM-owned validated configuration."""

    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.correction_jobs import CorrectionStoreLimits

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    correction = resolved.settings.correction
    if correction is None:
        raise ValueError("correction runtime is not configured")
    store = correction.store
    return CorrectionJobStore(
        resolved.project_paths.root,
        store.database_path,
        store.artifact_root,
        CorrectionStoreLimits(
            busy_timeout_ms=store.busy_timeout_ms,
            handoff_max_attempts=store.handoff_max_attempts,
            handoff_retry_backoff_seconds=store.handoff_retry_backoff_seconds,
            max_transaction_records=store.max_transaction_records,
            max_recovery_jobs=store.max_recovery_jobs,
            retention_seconds=store.retention_seconds,
        ),
        max_placement_proposal_bytes=correction.service.max_placement_proposal_bytes,
        vlm_backend_sharing=resolved.settings.vlm_backend_sharing(),
        max_stopped_placement_evidence_bytes=(
            correction.service.max_stopped_placement_evidence_bytes
        ),
    )


def correction_request_sha256(
    request: CorrectionRequest | CorrectionRequestV06,
    *,
    source_bytes: bytes,
    reference_bundle: FrozenReferenceBundle | None,
    user_mask: bytes | None = None,
) -> str:
    """Return the job request digest ``submit`` binds for these exact inputs.

    Public so the trusted operator can name a reviewed child's request in its lineage
    before submission; ``submit`` uses the same single protocol implementation.
    """

    if not isinstance(request, (CorrectionRequest, CorrectionRequestV06)):
        raise TypeError("correction request has an unsupported schema")
    if type(source_bytes) is not bytes or not source_bytes:
        raise ValueError("correction source image must be immutable non-empty bytes")
    return _request_digest(
        request.model_dump_json().encode("utf-8"),
        source_bytes,
        b"" if reference_bundle is None else reference_bundle.model_dump_json().encode("utf-8"),
        b"" if user_mask is None else user_mask,
    )


def _request_digest(
    request_bytes: bytes, source_bytes: bytes, bundle_bytes: bytes, mask_bytes: bytes = b""
) -> str:
    return correction_request_digest(request_bytes, source_bytes, bundle_bytes, mask_bytes)


def planning_request(
    request: CorrectionRequest | CorrectionRequestV06,
) -> CorrectionRequest:
    """Return the schema-0.5 request the planning gate receives for a stored request.

    Public seam for evidence drivers (WP10 QA P3-4): they rebuild exactly the request
    durable planning uses instead of importing a private helper.
    """

    return _planning_request(request)


def _planning_request(
    request: CorrectionRequest | CorrectionRequestV06,
) -> CorrectionRequest:
    if isinstance(request, CorrectionRequest):
        return request
    payload = request.model_dump(mode="python")
    payload["schema_version"] = "0.5"
    payload.pop("prompt_evidence", None)
    payload.pop("reference_bundle", None)
    return CorrectionRequest.model_validate(payload)


def correction_settings_from_runtime(resolved: object) -> CorrectionRuntimeSettings:
    """Map runtime-owned limits without silently introducing another default."""

    from image_correction.config import ResolvedRuntimeSettings, runtime_settings_identity_payload

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    correction = resolved.settings.correction
    if correction is None:
        raise ValueError("correction runtime is not configured")
    service = correction.service
    return CorrectionRuntimeSettings(
        max_concurrent_jobs=min(
            service.max_concurrent_jobs,
            resolved.settings.execution.max_concurrent_requests,
        ),
        job_timeout_seconds=service.job_timeout_seconds,
        planning_timeout_seconds=service.planning_timeout_seconds,
        reference_timeout_seconds=service.reference_timeout_seconds,
        shutdown_timeout_seconds=service.cleanup_timeout_seconds,
        max_request_bytes=service.max_request_bytes,
        max_metadata_bytes=service.max_metadata_bytes,
        max_prompt_characters=service.max_prompt_characters,
        max_source_image_pixels=service.max_image_pixels,
        max_planner_logical_calls=correction.cloud_budget.max_planner_logical_calls,
        max_edit_rounds=resolved.settings.execution.max_edit_rounds,
        max_extra_vlm_calls=resolved.settings.execution.max_extra_vlm_calls,
        allow_cloud=resolved.settings.policy.allow_cloud,
        allow_pose_change=resolved.settings.policy.allow_pose_change,
        allow_layout_change=resolved.settings.policy.allow_layout_change,
        allow_global_edit=resolved.settings.policy.allow_global_edit,
        allow_partial_result=resolved.settings.policy.allow_partial_result,
        preservation_mode=resolved.settings.policy.preservation_mode,
        allow_approved_placement=(resolved.settings.policy.placement_approval == "approved_scope"),
        require_same_size=resolved.settings.policy.require_same_size,
        change_kind_ceiling=resolved.settings.policy.change_kind_ceiling,
        keep_unchanged_refusing_routes=correction.keep_unchanged_refusing_routes,
        composites_every_local_edit=correction.composites_every_local_edit,
        config_sha256=hashlib.sha256(
            json.dumps(
                runtime_settings_identity_payload(resolved.settings),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode()
        ).hexdigest(),
    )


__all__ = [
    "CorrectionPlanningAlreadyActiveError",
    "CorrectionRequestAssets",
    "CorrectionRuntimeAdmissionError",
    "CorrectionRuntimeError",
    "CorrectionRuntimeSettings",
    "CorrectionSubmission",
    "DurableCorrectionRuntime",
    "correction_request_sha256",
    "correction_settings_from_runtime",
    "correction_store_from_runtime",
]
