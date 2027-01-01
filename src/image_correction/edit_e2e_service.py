"""In-process correction service of the R3-E2E edit driver (decision 305, R-253, R-249).

``scripts/r3_e2e/run_generation_e2e.py`` runs an edit plan (``r3-e2e-edit-plan/1``: an edit
prompt on a source image per case) through this host's durable correction composition: the
dispatcher, store and automatic pass a ``correction-serve`` process uses, started here through
the app's own lifespan (recovery on entry; drain, cancel and runtime close on exit). Only the
driver imports this module, so it sits outside every qualified evidence scope and adds no
behaviour to the correction service.

Rules:

* one submission per case, never re-sent; a key the store already holds is a refusal
  (``edit_job_exists``), so an earlier job is never reported as this run's;
* a job is settled when terminal or paused for a person (never waited on);
* a pass is read only from the job's stored automatic disposition with no automatic-reference
  cap (``generation_correction.verified_automatic_pass``), exactly as generate-then-correct
  reads it;
* the final images are read from the store, which re-hashes them on read.

The correction runtime and its web app (about 500 modules) are imported on first use, so a
plan check or a generation run of the driver never loads them.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
from collections.abc import Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pydantic import ValidationError

from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.correction_jobs_api import (
        CorrectionJobSubmissionEnvelope,
        CorrectionJobView,
        DurableCorrectionDispatcher,
    )

# Protocol-bound: the artifact kinds that hold a correction job's final image.
_RESULT_KINDS: Final = frozenset(
    {
        CorrectionArtifactKind.RAW_CANDIDATE,
        CorrectionArtifactKind.COMPOSITE_CANDIDATE,
        CorrectionArtifactKind.RESTORED_CANDIDATE,
    }
)
# Protocol-bound: a cancel retries only while the row moves on between read and write
# (an etag conflict); the deadline grace of the driver bounds the whole call.
_CANCEL_ATTEMPTS: Final = 3
_MediaType = Literal["image/png", "image/jpeg", "image/webp"]


class EditRefusedError(RuntimeError):
    """A submission refused before any job of it runs; ``code`` is a fixed reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class EditServiceError(RuntimeError):
    """What a case started cannot be settled (an ambiguous submission, a job that cannot be
    read or cancelled) or no correction service is configured; ``code`` is a fixed reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class EditRequestSettings:
    """The plan-level request fields every edit case of one run sends."""

    provider_profile_id: str
    policy: CorrectionPolicy


@dataclass(frozen=True, slots=True)
class EditSubmission:
    """One edit case as the driver submits it (``request_id`` is also the idempotency key)."""

    request_id: str
    prompt: str
    source_image_id: str
    source_bytes: bytes = field(repr=False)
    source_sha256: str
    output_dir: str
    upstream_metadata: Mapping[str, str]
    settings: EditRequestSettings


@dataclass(frozen=True, slots=True)
class EditJob:
    """A correction job row as the driver records it.

    The in-process store row always has the four row facts below. A job read over HTTP
    (``correction_http_client``) has none of them: the job receipt does not carry them, so they
    are ``None`` there and the evidence says nothing instead of inventing a time or a digest."""

    job_id: str
    actor_id: str
    state: CorrectionJobState
    reason_code: str | None
    version: int
    etag: str
    created_at: datetime | None
    updated_at: datetime | None
    deadline_at: datetime | None
    cancel_requested: bool
    request_sha256: str | None
    candidate_review_mode: str | None
    vlm_backend_sharing: tuple[dict[str, Any], ...] | None = None

    @property
    def terminal(self) -> bool:
        """Settled for the driver: terminal, or paused for a non-automatic review."""

        return self.state.is_terminal or (
            self.state.is_review_pause and self.candidate_review_mode != "automatic"
        )

    @classmethod
    def from_durable(cls, job: CorrectionJobView) -> EditJob:
        return cls(
            job_id=job.job_id,
            actor_id=job.actor_id,
            state=job.state,
            reason_code=job.reason_code,
            version=job.version,
            etag=job.etag,
            created_at=job.created_at,
            updated_at=job.updated_at,
            deadline_at=job.deadline_at,
            cancel_requested=job.cancel_requested,
            request_sha256=job.request_sha256,
            candidate_review_mode=job.candidate_review_mode,
            vlm_backend_sharing=(
                None
                if job.vlm_backend_sharing is None
                else tuple(item.as_json() for item in job.vlm_backend_sharing)
            ),
        )


@dataclass(frozen=True, slots=True)
class EditImage:
    """One stored final image of a job (raw or composite), already re-hashed by the store."""

    kind: str
    sha256: str
    media_type: str
    data: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class EditOutputs:
    """What a settled job stored: the pass, its final images and its stage timings."""

    passed: bool
    unverified_reason: str | None
    cap_reasons: tuple[str, ...]
    delivered_sha256: str | None
    images: tuple[EditImage, ...]
    # One entry per FINAL_REPORT: its digest, its ``stage_timings`` (decision 305.1) and the stored
    # result-gate decision (``stored_gate_decision``; absent from a service that does not carry it).
    final_reports: tuple[Mapping[str, Any], ...]
    error: str | None
    planning: Mapping[str, Any] | None = None


class CorrectionEditService:
    """The driver's ``EditServiceLike`` over this host's durable correction composition."""

    def __init__(
        self,
        composition: Any,
        *,
        max_source_bytes: int,
        max_source_pixels: int,
    ) -> None:
        for label, value in (
            ("max_source_bytes", max_source_bytes),
            ("max_source_pixels", max_source_pixels),
        ):
            if type(value) is not int or value < 1:
                raise ValueError(f"{label} must be a positive integer")
        self._composition = composition
        self._dispatcher: DurableCorrectionDispatcher = composition.app.state.correction_dispatcher
        self._store: CorrectionJobStore = composition.runtime.store
        self._max_source_bytes = max_source_bytes
        self._max_source_pixels = max_source_pixels
        self._stack = AsyncExitStack()

    @classmethod
    def from_resolved(cls, resolved: ResolvedRuntimeSettings) -> CorrectionEditService:
        """Compose the configured correction service; no model starts before a job."""

        # Imported late: the composition module pulls every route executor.
        from image_correction.correction_production import correction_production_from_settings

        correction = resolved.settings.correction
        if correction is None or not correction.service.enabled:
            raise EditServiceError("correction_service_disabled")
        return cls(
            correction_production_from_settings(resolved),
            max_source_bytes=correction.service.max_image_bytes,
            max_source_pixels=correction.service.max_image_pixels,
        )

    async def start(self) -> None:
        """Enter the app lifespan (recovery of the store's open jobs first)."""

        app = self._composition.app
        try:
            await self._stack.enter_async_context(app.router.lifespan_context(app))
        except BaseException:
            await self._composition.runtime.close()
            raise

    async def aclose(self) -> None:
        """Leave the lifespan (drain, cancel owned jobs, close the runtime); idempotent."""

        try:
            await self._stack.aclose()
        finally:
            # Idempotent; also covers a service whose start never entered the lifespan.
            await self._composition.runtime.close()

    async def submit_edit(self, *, actor_id: str, submission: EditSubmission) -> EditJob:
        """Submit one case once; a refusal proven before any job of it runs is raised as
        :class:`EditRefusedError`."""

        from image_correction.correction_jobs_api import CorrectionAuthenticationError
        from image_correction.correction_runtime import (
            CorrectionRuntimeAdmissionError,
            CorrectionRuntimeError,
        )
        from image_correction.keep_unchanged import KeepUnchangedOverrideError

        envelope = self._envelope(submission)
        try:
            admitted = await self._dispatcher.submit(
                envelope, submission.source_bytes, actor_id, edit_entry=True
            )
        except CorrectionAuthenticationError:
            # The key is another actor's job: nothing of this run was started.
            raise EditRefusedError("edit_job_forbidden") from None
        except CorrectionRuntimeAdmissionError:
            await self._require_no_running_job(submission.request_id)
            raise EditRefusedError("edit_admission_refused") from None
        except KeepUnchangedOverrideError as error:
            raise EditRefusedError(error.code) from None
        except CorrectionJobConflictError:
            await self._require_no_running_job(submission.request_id)
            raise EditRefusedError("edit_job_conflict") from None
        except (CorrectionRuntimeError, CorrectionJobStoreError, ValueError):
            await self._require_no_running_job(submission.request_id)
            raise EditRefusedError("edit_submission_refused") from None
        if not admitted.created:
            # The key names an earlier job (a deleted run folder, a reused run id).
            raise EditRefusedError("edit_job_exists")
        return EditJob.from_durable(admitted.job)

    async def get(self, actor_id: str, job_id: str) -> EditJob:
        return EditJob.from_durable(await asyncio.to_thread(self._owned_job, actor_id, job_id))

    async def cancel(self, actor_id: str, job_id: str) -> EditJob:
        """Request a cancel of a job that is not settled; a settled job is returned as is."""

        from image_correction.correction_jobs_api import CorrectionAuthenticationError
        from image_correction.correction_runtime import CorrectionRuntimeError

        for _ in range(_CANCEL_ATTEMPTS):
            current = await self.get(actor_id, job_id)
            if current.terminal:
                return current
            try:
                await self._dispatcher.cancel(job_id, expected_etag=current.etag, actor_id=actor_id)
            except CorrectionJobConflictError:
                continue
            except (CorrectionJobStoreError, CorrectionRuntimeError, CorrectionAuthenticationError):
                # The job may still run: the driver records it and starts no further case.
                raise EditServiceError("edit_cancel_failed") from None
            break
        return await self.get(actor_id, job_id)

    async def outputs(
        self, actor_id: str, job_id: str, *, diagnostics: bool = False
    ) -> EditOutputs:
        return await asyncio.to_thread(
            self._read_outputs, actor_id, job_id, diagnostics=diagnostics
        )

    def _envelope(self, submission: EditSubmission) -> CorrectionJobSubmissionEnvelope:
        from image_correction.correction_jobs_api import CorrectionJobSubmissionEnvelope

        request, media_type = build_edit_request(
            submission,
            max_source_bytes=self._max_source_bytes,
            max_source_pixels=self._max_source_pixels,
        )
        try:
            return CorrectionJobSubmissionEnvelope(
                idempotency_key=submission.request_id,
                request=request,
                source_media_type=cast(_MediaType, media_type),
                source_byte_count=len(submission.source_bytes),
            )
        except ValidationError:
            raise EditRefusedError("edit_request_invalid") from None

    async def _require_no_running_job(self, job_id: str) -> None:
        """A refusal is proven only when no job of the key is left running."""

        try:
            job = await asyncio.to_thread(self._dispatcher.stored_view, job_id)
        except CorrectionJobStoreError:
            raise EditServiceError("edit_submission_ambiguous") from None
        if job is not None and not (
            job.state.is_terminal
            or (job.state.is_review_pause and job.candidate_review_mode != "automatic")
        ):
            raise EditServiceError("edit_submission_ambiguous")

    def _owned_job(self, actor_id: str, job_id: str) -> CorrectionJobView:
        try:
            job = self._dispatcher.stored_view(job_id)
        except CorrectionJobStoreError:
            raise EditServiceError("edit_job_unreadable") from None
        if job is None or job.actor_id != actor_id:
            raise EditServiceError("edit_job_missing")
        return job

    def _read_outputs(self, actor_id: str, job_id: str, *, diagnostics: bool) -> EditOutputs:
        from image_correction.correction_jobs_api import WaitingCorrectionJob, planning_details
        from image_correction.generation_correction import (
            automatic_cap_reasons,
            verified_automatic_pass,
        )

        job = self._owned_job(actor_id, job_id)
        if isinstance(job, WaitingCorrectionJob):
            # It never started, so it stored nothing.
            return EditOutputs(
                passed=False,
                unverified_reason=job.reason_code,
                cap_reasons=(),
                delivered_sha256=None,
                images=(),
                final_reports=(),
                error=None,
            )
        try:
            artifacts = self._store.artifacts_for_job(job_id)
        except CorrectionJobStoreError:
            raise EditServiceError("edit_job_unreadable") from None
        finals = [item for item in artifacts if item.kind in _RESULT_KINDS]
        try:
            caps = automatic_cap_reasons(self._store, artifacts)
            delivered, cause = verified_automatic_pass(self._store, job, job_id, artifacts, finals)
        except CorrectionJobStoreError:
            # A record the store refuses to return (revoked, gone) is never a pass.
            caps, delivered, cause = (), None, "disposition_unreadable"
        if delivered is not None and caps:
            cause = "capped"
        images: list[EditImage] = []
        error: str | None = None
        for item in finals:
            try:
                data = self._store.read_artifact(item.artifact_id)
            except (CorrectionJobStoreError, OSError, ValueError):
                error = "final_image_unreadable"
                continue
            images.append(EditImage(item.kind.value, item.sha256, item.media_type, data))
        reports: list[Mapping[str, Any]] = []
        for item in artifacts:
            if item.kind is not CorrectionArtifactKind.FINAL_REPORT:
                continue
            try:
                document = loads_bounded(
                    self._store.read_artifact(item.artifact_id), max_depth=MAX_STORED_JSON_DEPTH
                )
            except (CorrectionJobStoreError, OSError, ValueError):
                reports.append(
                    {
                        "report_sha256": item.sha256,
                        "stage_timings": None,
                        "gate_decision": None,
                        "error": "unreadable",
                    }
                )
                continue
            timings = document.get("stage_timings") if isinstance(document, Mapping) else None
            reports.append(
                {
                    "report_sha256": item.sha256,
                    "stage_timings": _finite_timings(timings),
                    "gate_decision": stored_gate_decision(document),
                    "error": None,
                }
            )
        return EditOutputs(
            passed=delivered is not None and not caps,
            unverified_reason=cause,
            cap_reasons=caps,
            delivered_sha256=delivered if not caps else None,
            images=tuple(images),
            final_reports=tuple(reports),
            error=error,
            planning=planning_details(self._store, job, diagnostics=diagnostics),
        )


def build_edit_request(
    submission: EditSubmission, *, max_source_bytes: int, max_source_pixels: int
) -> tuple[CorrectionRequest, str]:
    """The typed edit request of one case and the source's media type, or a refusal.

    Shared by the in-process service and the HTTP client, so both send the same request. The byte
    bound is the one the HTTP submit route applies (``correction.service.max_image_bytes``); the
    runtime re-checks the header, digest and pixel bound itself."""

    data = submission.source_bytes
    if len(data) > max_source_bytes:
        raise EditRefusedError("source_too_large")
    if hashlib.sha256(data).hexdigest() != submission.source_sha256:
        raise EditRefusedError("source_digest_mismatch")
    try:
        header = read_encoded_image_header(data, max_image_pixels=max_source_pixels)
    except ValueError:
        raise EditRefusedError("source_image_invalid") from None
    settings = submission.settings
    try:
        request = CorrectionRequest(
            request_id=submission.request_id,
            original_prompt=submission.prompt,
            enhanced_prompt=None,
            source_image_id=submission.source_image_id,
            source_sha256=submission.source_sha256,
            source_size=ImageSize(width=header.width, height=header.height),
            user_selections={},
            explicit_reference_ids=(),
            policy=settings.policy,
            provider_profile_id=settings.provider_profile_id,
            output_dir=submission.output_dir,
            upstream_metadata=dict(submission.upstream_metadata),
            # The Images Edit entry types its job as an edit job (decision 561).
            edit_job="edit-v1",
        )
    except ValidationError:
        raise EditRefusedError("edit_request_invalid") from None
    return request, header.media_type


def _text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _texts(value: object) -> list[str] | None:
    """A list of strings as stored, or None when the field is absent or malformed."""

    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    return list(value)


def _verdicts(value: object, id_key: str) -> list[dict[str, str | None]] | None:
    """``id``, ``status`` and ``evidence`` of each stored check, or None when the list is absent."""

    if not isinstance(value, list):
        return None
    return [
        {
            "id": item[id_key],
            "status": _text_or_none(item.get("status")),
            "evidence": _text_or_none(item.get("evidence")),
        }
        for item in value
        if isinstance(item, Mapping) and isinstance(item.get(id_key), str)
    ]


def stored_gate_decision(document: object) -> dict[str, Any] | None:
    """The result-gate decision a stored FINAL_REPORT already holds (read-only pass-through).

    It restates what ``candidate_coordinator._result_summary`` stored: the attempt's status, its
    terminal stage and reason codes, the gate's final decision and the visual checks'
    per-requirement and per-preservation verdicts. Nothing is recomputed; a part the report does
    not hold is ``None``, never a made-up value. ``None`` as a whole means no readable report.
    """

    if not isinstance(document, Mapping):
        return None
    decision = document.get("final_decision")
    visual = document.get("visual_report")
    payload = visual.get("payload") if isinstance(visual, Mapping) else None
    checks = payload if isinstance(payload, Mapping) else {}
    return {
        "status": _text_or_none(document.get("status")),
        "terminal_stage": _text_or_none(document.get("terminal_stage")),
        "reason_codes": _texts(document.get("reason_codes")),
        "final_decision": (
            {
                "status": _text_or_none(decision.get("status")),
                "reason_codes": _texts(decision.get("reason_codes")),
                "advisory_check_ids": _texts(decision.get("advisory_check_ids")),
            }
            if isinstance(decision, Mapping)
            else None
        ),
        "requirement_checks": _verdicts(checks.get("checks"), "requirement_id"),
        "preservation_checks": _verdicts(checks.get("preservation_checks"), "preservation_id"),
    }


def _finite_timings(value: object) -> list[Any] | None:
    """The stored timing list when every entry is JSON-safe (finite seconds), else None."""

    if not isinstance(value, list):
        return None
    for entry in value:
        seconds = entry.get("seconds") if isinstance(entry, Mapping) else None
        if (
            not isinstance(seconds, int | float)
            or isinstance(seconds, bool)
            or not math.isfinite(seconds)
        ):
            return None
    return list(value)


__all__ = [
    "CorrectionEditService",
    "EditImage",
    "EditJob",
    "EditOutputs",
    "EditRefusedError",
    "EditRequestSettings",
    "EditServiceError",
    "EditSubmission",
    "build_edit_request",
]
