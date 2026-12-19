"""Fail-closed admission for the named edit evaluation calls."""

from __future__ import annotations

import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from image_correction.claude_call_ledger import NAMED_EDIT_CALL_PREFIX, claude_window_budget_hash
from image_correction.claude_capabilities import ClaudePreDispatchError, ClaudeSetupError
from image_correction.claude_settings import (
    CLAUDE_ESCALATION_ROLES,
    CLAUDE_PROVIDER_ID,
    normalized_ledger_path,
)
from image_correction.gemini_vlm_settings import GEMINI_EDIT_VERIFIER_STAGE
from image_correction.image_headers import validate_encoded_image_header
from image_correction.named_edit_manifest import (
    EditArm,
    NamedEditJob,
    ReaderSurface,
    load_edit_manifest,
    sha256,
    window_identity,
)
from image_correction.provider_windows import EDIT_ROUTE_BOUNDARIES
from image_correction.verifier_attestation import verifier_may_attest
from image_correction.vlm_provider_ids import PROVIDER_GEMINI, PROVIDER_LOCAL

if TYPE_CHECKING:
    from image_correction.claude_client import ClaudeStageRequest
    from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings

Phase = Literal["planner", "audit", "reader", "verification"]


def claude_edit_verifier_isolated(settings: RuntimeSettings, *, check_bounds: bool) -> bool:
    """Return whether ``named_edit_verification`` isolates its Claude edit verifier."""
    block = settings.named_edit_verification
    claude = settings.claude
    verification = settings.verification
    gemini_vlm = settings.gemini_vlm
    if block is None or claude is None:
        return False
    if check_bounds and verification.timeout_seconds < claude.request_timeout_seconds:
        return False
    if check_bounds and any(grant.verification < 1 for grant in block.slots):
        return False
    return (
        verification.provider_id == CLAUDE_PROVIDER_ID
        and claude.enabled
        and claude.roles.verification.enabled
        and (gemini_vlm is None or not gemini_vlm.enabled)
        and verification.model_id == claude.model_id
        and verifier_may_attest(CLAUDE_PROVIDER_ID, verification.attesting_providers)
    )


def gemini_edit_verifier_isolated(settings: RuntimeSettings, *, check_bounds: bool) -> bool:
    """Return whether ``named_edit_verification`` isolates its Gemini edit verifier."""
    block = settings.named_edit_verification
    claude = settings.claude
    verification = settings.verification
    gemini_vlm = settings.gemini_vlm
    if block is None or claude is None or gemini_vlm is None:
        return False
    if check_bounds and verification.timeout_seconds < gemini_vlm.timeout_seconds:
        return False
    return (
        verification.provider_id == PROVIDER_GEMINI
        and claude.enabled
        and not claude.roles.verification.enabled
        and gemini_vlm.enabled
        and tuple(gemini_vlm.stages) == (GEMINI_EDIT_VERIFIER_STAGE,)
        and gemini_vlm.images is not None
        and normalized_ledger_path(gemini_vlm.ledger.path)
        != normalized_ledger_path(claude.ledger.path)
        and verification.model_id == gemini_vlm.model
        and verifier_may_attest(PROVIDER_GEMINI, verification.attesting_providers)
        and all(grant.arm != "codex" and grant.verification == 0 for grant in block.slots)
    )


def _named_edit_verifier_isolated(
    settings: RuntimeSettings,
    *,
    phase: Phase | None = None,
    check_bounds: bool = True,
) -> bool:
    """Require Claude verifier for verification calls; Claude or Gemini 976 mode otherwise."""
    if claude_edit_verifier_isolated(settings, check_bounds=check_bounds):
        return True
    if phase == "verification":
        return False
    return gemini_edit_verifier_isolated(settings, check_bounds=check_bounds)


def validate_named_edit_profile(settings: RuntimeSettings) -> None:
    """Allow only hosted surfaces that can enter the named-edit booking path."""
    block = settings.named_edit_verification
    claude = settings.claude
    verification = settings.verification
    planner = settings.requirement_planner
    correction = settings.correction
    if claude is not None and claude.escalation.named_primary_roles is not None:
        raise ValueError("named edit profile cannot grant generation primary roles")
    if (
        block is None
        or settings.policy.allow_cloud is not True
        or claude is None
        or not claude.enabled
        or claude.escalation.primary_vlm_arm.declared
        or claude.escalation.named_sam_concept is not None
        or any(claude.escalation.allows(role) for role in CLAUDE_ESCALATION_ROLES)
        or settings.named_generation_verification is not None
        or (settings.generation_pipeline is not None and settings.generation_pipeline.enabled)
        or block.window.reader_window != claude.ledger.reader_window
        or block.window.ledger_path != normalized_ledger_path(claude.ledger.path)
        or block.window.budget_sha256 != claude_window_budget_hash(claude.ledger)
        or verification.protocol != "observation_first_v1"
        or (settings.vlm_diagnostic is not None and settings.vlm_diagnostic.enabled)
        or (settings.editor.gemini is not None and settings.editor.gemini.enabled)
        or (settings.merged_vlm is not None and settings.merged_vlm.mode != "off")
        or correction is None
        or not correction.service.enabled
        or correction.review.mode != "automatic"
        or planner is None
        or not _named_edit_verifier_isolated(settings, check_bounds=True)
    ):
        route_label = "Gemini" if verification.provider_id == PROVIDER_GEMINI else "Claude"
        raise ValueError(f"named edit profile does not isolate its {route_label} evaluation route")
    for route_id, route in settings.editor.services.items():
        if route.enabled and (
            route.protocol == "gemini_interactions"
            or settings.editor.route_data_boundary(route_id) not in EDIT_ROUTE_BOUNDARIES
        ):
            raise ValueError("named edit profile contains a hosted editor surface")
    editor = settings.editor.services.get(block.editor_route)
    images = settings.editor.openai_images_for_route(block.editor_route)
    if (
        tuple(correction.candidate_policy.route_chain) != (block.editor_route,)
        or editor is None
        or not editor.enabled
        or editor.protocol != "openai_images_edit"
        or images is None
        or images.prompt_contract is None
        or planner.planner_provider_id == PROVIDER_GEMINI
        or planner.audit_provider_id not in {"local", CLAUDE_PROVIDER_ID}
        or claude.roles.audit.enabled != (planner.audit_provider_id == CLAUDE_PROVIDER_ID)
        or planner.edit_fold_check.mode != "off"
    ):
        raise ValueError("named edit profile has an unsupported planning or editor route")
    language = planner.language_fields
    readers = (
        (
            "reviewed_second_reader",
            language.reviewed_second_reader,
            language.reviewed_second_reader.max_calls_per_job,
        ),
        ("image_reader", language.image_reader, language.image_reader.max_total_calls),
        (
            "model_text_reader",
            language.model_text_reader,
            language.model_text_reader.max_total_calls,
        ),
    )
    if any(reader.mode == "judge" and reader.provider_id == "gemini" for _, reader, _ in readers):
        raise ValueError("named edit profile contains a Gemini reader")
    flux = next((grant for grant in block.slots if grant.arm == "flux"), None)
    claude_audit = planner.audit_provider_id == CLAUDE_PROVIDER_ID
    if flux is not None:
        expected = {
            surface: count
            for surface, reader, count in readers
            if reader.mode == "judge" and reader.provider_id == CLAUDE_PROVIDER_ID
        }
        if (
            planner.planner_provider_id != CLAUDE_PROVIDER_ID
            or not claude.roles.planner_primary.enabled
            or flux.planner != claude.roles.planner_primary.calls_per_job
            # A named-edit slot has no name for a further normal call.
            or claude.roles.planner_primary.max_fresh_attempts_after_unusable_reply
            or flux.readers != expected
            or (flux.audit > 0) != claude_audit
        ):
            raise ValueError("named edit slots do not cover the configured planner and readers")
    elif claude_audit or planner.planner_provider_id not in {PROVIDER_LOCAL, CLAUDE_PROVIDER_ID}:
        raise ValueError("named edit profile contains an unsupported planner")


@dataclass(frozen=True, slots=True)
class EditSourceBinding:
    job: NamedEditJob
    manifest_sha256: str
    window: str
    owner: str


@dataclass(frozen=True, slots=True)
class EditCandidateBinding:
    source: EditSourceBinding
    candidate_sha256: str
    plan_sha256: str
    round_index: int
    intake_sha256: str | None = None
    receipt_sha256: str | None = None


_source_binding: ContextVar[EditSourceBinding | None] = ContextVar(
    "named_edit_source", default=None
)
_candidate_binding: ContextVar[EditCandidateBinding | None] = ContextVar(
    "named_edit_candidate", default=None
)
_audit_slot: ContextVar[int | None] = ContextVar("named_edit_audit_slot", default=None)


@contextmanager
def bind_edit_source(binding: EditSourceBinding | None) -> Iterator[None]:
    token = _source_binding.set(binding)
    try:
        yield
    finally:
        _source_binding.reset(token)


@contextmanager
def bind_edit_candidate(binding: EditCandidateBinding | None) -> Iterator[None]:
    token = _candidate_binding.set(binding)
    try:
        yield
    finally:
        _candidate_binding.reset(token)


@contextmanager
def bind_edit_audit_slot(slot: int | None) -> Iterator[None]:
    token = _audit_slot.set(slot)
    try:
        yield
    finally:
        _audit_slot.reset(token)


def current_edit_audit_slot() -> int | None:
    return _audit_slot.get()


def admit_edit_source(
    resolved: ResolvedRuntimeSettings,
    *,
    arm: EditArm,
    owner: str,
    allow_cloud: bool,
    source: bytes,
    original_prompt: str,
    case_id: str | None = None,
    source_path: str | None = None,
) -> EditSourceBinding:
    """Check the exact source and verbatim prompt before entering any paid phase."""
    block = resolved.settings.named_edit_verification
    correction = resolved.settings.correction
    if (
        block is None
        or correction is None
        or resolved.settings.policy.allow_cloud is not True
        or allow_cloud is not True
        or type(source) is not bytes
        or not source
        or len(source) > correction.service.max_image_bytes
    ):
        raise ClaudeSetupError("named_edit_source_refused")
    try:
        manifest, approvals = load_edit_manifest(resolved.project_paths, block)
        source_digest = sha256(source)
        prompt_digest = sha256(original_prompt.encode("utf-8"))
        jobs = [
            job
            for job in manifest.jobs
            if job.arm == arm
            and job.source_sha256 == source_digest
            and job.prompt_sha256 == prompt_digest
            and (case_id is None or case_id == job.case_id)
            and (source_path is None or source_path == approvals[job.case_id][0].source_image)
        ]
    except (ValueError, OSError) as error:
        raise ClaudeSetupError("named_edit_registration_refused") from error
    if len(jobs) != 1:
        raise ClaudeSetupError("named_edit_job_not_registered")
    return EditSourceBinding(jobs[0], block.manifest.sha256, block.window.reader_window, owner)


def current_edit_source() -> EditSourceBinding | None:
    return _source_binding.get()


def named_edit_call_id(
    source: EditSourceBinding, phase: Phase, round_index: int, reader: ReaderSurface | None
) -> str:
    # Candidate bytes bind the transport hash, not the slot. A rerender cannot buy a new slot.
    parts = (
        source.window,
        source.job.arm,
        source.job.case_id,
        phase,
        reader or "",
        str(round_index),
    )
    return f"{NAMED_EDIT_CALL_PREFIX}{sha256(chr(0).join(parts).encode('utf-8'))}"


def named_edit_planner_normal_index(generation: int) -> int:
    """The wire layout reserves even normal and odd repair indices per generation."""
    return 2 * generation


def named_edit_renewed_index(job: NamedEditJob, cap: int, slot: int) -> int:
    """The wire index of a per-case role slot in the job's current grant generation.

    One rerun grant is one fresh attempt of the whole case, so every role that has a fixed
    ``cap`` of slots gets its own block of ``cap`` wire indices per grant. Generation zero keeps
    its original indices; a slot outside ``0 <= slot < cap`` has no index at all.
    """

    if type(slot) is not int or type(cap) is not int or not 0 <= slot < cap:
        raise ClaudePreDispatchError("request_admission", "named_edit_slot_refused")
    return len(job.planner_rerun_grants) * cap + slot


def named_edit_visual_slot(suffix: str) -> int:
    """Map correction's whole and focused checks to distinct registered call slots."""
    if not suffix:
        return 0
    phase, _, ordinal = suffix.partition("-")
    if phase not in {"pass", "whole"} or not ordinal.isascii() or not ordinal.isdecimal():
        raise ClaudeSetupError("named_edit_visual_phase_refused")
    round_number = int(ordinal)
    if round_number < 2:
        raise ClaudeSetupError("named_edit_visual_phase_refused")
    # The initial candidate uses slot zero. Each later correction round has a
    # focused check followed by a separate whole-request check.
    return 2 * (round_number - 2) + (1 if phase == "pass" else 2)


def edit_verification_slot_refusal(resolved: ResolvedRuntimeSettings) -> str | None:
    """Read-only, before the edit runs: the closed refusal code of the verification slot, else None.

    Edf1008: the candidate-independent part of ``admit_edit_call`` for phase ``verification`` (the
    profile isolation, the bound source, the registered job and a first verification slot), so a
    job whose verifier could never be admitted fails before the editor spends anything. The
    candidate binding and the call deadline exist only after the edit and stay checked there.
    """

    settings = resolved.settings
    block = settings.named_edit_verification
    claude = settings.claude
    correction = settings.correction
    source = current_edit_source()
    if (
        block is None
        or claude is None
        or correction is None
        or source is None
        or settings.policy.allow_cloud is not True
        or settings.verification.protocol != "observation_first_v1"
        or source.manifest_sha256 != block.manifest.sha256
        or source.window != block.window.reader_window
        or block.window != window_identity(settings)
        or not _named_edit_verifier_isolated(settings, phase="verification", check_bounds=False)
        or not claude.enabled
        or not claude.roles.allows("verification")
    ):
        return "named_edit_call_refused"
    try:
        manifest, _ = load_edit_manifest(resolved.project_paths, block)
    except (OSError, ValueError):
        return "named_edit_registration_refused"
    if source.job not in manifest.jobs:
        return "named_edit_job_not_registered"
    grant = next((slot for slot in manifest.slots if slot.arm == source.job.arm), None)
    if grant is None or grant.verification < 1:
        return "named_edit_slot_refused"
    return None


def admit_edit_call(
    resolved: ResolvedRuntimeSettings,
    request: ClaudeStageRequest,
    *,
    phase: Phase,
    deadline: float,
    reader: ReaderSurface | None = None,
) -> tuple[str, EditSourceBinding, EditCandidateBinding | None]:
    """Authorize a single stable evaluation slot before opening a ledger or client."""
    settings = resolved.settings
    block = settings.named_edit_verification
    claude = settings.claude
    correction = settings.correction
    candidate = _candidate_binding.get() if phase == "verification" else None
    source = candidate.source if candidate is not None else current_edit_source()
    if (
        block is None
        or claude is None
        or correction is None
        or source is None
        or settings.policy.allow_cloud is not True
        or settings.verification.protocol != "observation_first_v1"
        or source.manifest_sha256 != block.manifest.sha256
        or source.window != block.window.reader_window
        or block.window != window_identity(settings)
        or phase not in {"planner", "audit", "reader", "verification"}
        or not _named_edit_verifier_isolated(settings, phase=phase, check_bounds=False)
        or request.role != phase
        or not claude.enabled
        or not claude.roles.allows(phase)
        or not math.isfinite(deadline)
        or deadline <= time.monotonic()
    ):
        raise ClaudePreDispatchError("request_admission", "named_edit_call_refused")
    try:
        manifest, _ = load_edit_manifest(resolved.project_paths, block)
    except (OSError, ValueError) as error:
        raise ClaudePreDispatchError(
            "request_admission", "named_edit_registration_refused", error
        ) from None
    if source.job not in manifest.jobs:
        raise ClaudePreDispatchError("request_admission", "named_edit_job_not_registered")
    grant = next(slot for slot in manifest.slots if slot.arm == source.job.arm)
    images = request.images
    expected: tuple[tuple[str, str], ...] = ()
    if phase == "verification":
        if (
            candidate is None
            or (
                source.job.arm == "codex"
                and not (candidate.intake_sha256 and candidate.receipt_sha256)
            )
            or (source.job.arm == "flux" and (candidate.intake_sha256 or candidate.receipt_sha256))
            or candidate.candidate_sha256 == source.job.source_sha256
        ):
            raise ClaudePreDispatchError("request_admission", "named_edit_candidate_refused")
        index = named_edit_renewed_index(source.job, grant.verification, candidate.round_index)
        expected = (("SOURCE", source.job.source_sha256), ("CANDIDATE", candidate.candidate_sha256))
    elif source.job.arm != "flux":
        raise ClaudePreDispatchError("request_admission", "named_edit_role_refused")
    elif phase == "planner":
        offset = named_edit_planner_normal_index(len(source.job.planner_rerun_grants))
        cap = offset + grant.planner
        index = offset + int(request.attempt == "repair")
        if type(index) is not int or not 0 <= index < cap:
            raise ClaudePreDispatchError("request_admission", "named_edit_slot_refused")
        if images:
            expected = (("SOURCE", source.job.source_sha256),)
    elif phase == "audit":
        audit_slot = _audit_slot.get()
        index = named_edit_renewed_index(
            source.job, grant.audit, 0 if audit_slot is None else audit_slot
        )
        if images:
            expected = (("SOURCE", source.job.source_sha256),)
    else:
        # Each reader invocation currently issues one call. A second call to the same
        # surface requires its own stable protocol slot before it can be enabled.
        index = named_edit_renewed_index(
            source.job, 0 if reader is None else grant.readers.get(reader, 0), 0
        )
        if images:
            expected = (("SOURCE", source.job.source_sha256),)
    if tuple((image.label, image.sha256) for image in images) != expected:
        raise ClaudePreDispatchError("request_preparation", "named_edit_attachment_refused")
    for image in images:
        if len(image.data) > correction.service.max_image_bytes:
            raise ClaudePreDispatchError("request_preparation", "named_edit_attachment_refused")
        try:
            validate_encoded_image_header(
                image.data,
                expected_sha256=image.sha256,
                expected_width=image.width,
                expected_height=image.height,
                expected_media_type=image.media_type,
                max_image_pixels=correction.service.max_image_pixels,
            )
        except (OSError, ValueError) as error:
            raise ClaudePreDispatchError(
                "request_preparation", "named_edit_attachment_refused", error
            ) from None
    return named_edit_call_id(source, phase, index, reader), source, candidate
