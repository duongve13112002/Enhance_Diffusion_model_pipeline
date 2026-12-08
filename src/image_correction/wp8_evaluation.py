"""WP8 run preparation, create-only run store, row receipts and the sealed manifest.

Everything here is offline: it reads the strict WP8 profile, the frozen fixtures and
the PM's selected single-route runtime profiles, derives the per-run runtime profiles,
freezes the expanded matrix, its shared planning units and the call sheet, and keeps
every later record create-only under the run root. Live phases (``wp8_live``) only
append receipts through this store.

Durable correction jobs are never edited here: the store holds WP8 receipts beside a
run-local correction database that only the correction service and the operator CLI
write through their own typed transitions. A row is never regenerated; a cancelled or
ambiguous generation stays debited.

Planning is shared: one Qwen planning job per case (and per thinking arm) is planned
without references; each generation row then forks a reviewer-authored child for its
own route profile, so N/W rows and every route share the same SOURCE-only planning
evidence through explicit lineage instead of repeated Qwen calls.

Decision 131 makes Qwen-Image-2.1 a separate, later phase: the freeze generates only
the SDXL/FLUX ("base") profiles; ``seal_editor_families`` freezes every base row, debit
and run file; ``admit_qwen`` then validates the Qwen profile and its fresh evidence and
records the admission or the refusal. No base row changes after the family seal, and a
refused Qwen admission closes the Qwen rows ``not_run`` without touching the others.
"""

from __future__ import annotations

import copy
import hashlib
import ipaddress
import itertools
import math
import os
import platform
import re
import stat
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    ValidationError,
)

import image_correction
from image_correction import wp8_grounding
from image_correction.config import (
    MAX_CONFIG_BYTES,
    ConfigurationError,
    LocalEditorSettings,
    ResolvedRuntimeSettings,
    canonical_ip_host,
    correction_store_identity_payload,
    load_profile_yaml,
    load_runtime_settings,
)
from image_correction.contracts import (
    CorrectionPolicy,
    CorrectionRequest,
    CorrectionRequestV06,
    ImageSize,
    PromptEvidenceIdentity,
)
from image_correction.correction_review_operator import (
    HumanPlanReview,
    OperatorReviewError,
    ReviewedForkPacketFile,
    _parent_failure_outcome,
    parse_operator_review_decision,
    parse_reviewed_fork_packet,
)
from image_correction.evaluation_cases import (
    EvaluationCase,
    EvaluationSuite,
    build_correction_request,
    parse_evaluation_suite,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.prompts import PromptEnvelope, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import CoverageVerdict, LedgerStatus
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.reviewed_ledger import require_qwen_failure_proof
from image_correction.reviewed_plan_lineage import ReviewedPlanSource
from image_correction.safe_artifact_io import read_at_most
from image_correction.wp8_contracts import (
    CANONICAL_JSON_REVISION,
    DILATION_SELECTION_SCHEMA,
    FAMILY_SEAL_SCHEMA,
    FREEZE_SCHEMA,
    MANIFEST_SCHEMA,
    MAX_SETTINGS_BYTES,
    OWNER_SCHEMA,
    PHASE_NOT_REACHED,
    PHASE_SCHEMA,
    PLANNER_ONLY_ROUTE,
    QWEN_ADMISSION_SCHEMA,
    QWEN_REQUALIFICATION_FAILED,
    ROW_SCHEMA,
    STALE_QWEN_REASON,
    STEP_BASELINE_MISSING,
    SUITE_ID,
    SUPPLEMENT_SUITE_ID,
    ActualLane,
    ArtifactRef,
    C2Disposition,
    CallSheet,
    Debit,
    Disposition,
    EditorFamily,
    GenerationLedger,
    GenerationPhase,
    Lane,
    MatrixSlot,
    Outcome,
    PlacementPhase,
    ReferenceCapability,
    ReferenceVariant,
    RouteSettings,
    RowKey,
    RowRecord,
    ScoreRecord,
    ServeCommand,
    Stratum,
    ThinkingArm,
    WP8ContractError,
    WP8Settings,
    build_call_sheet,
    canonical_json,
    canonical_sha256,
    expand_linked_strata,
    expand_main_matrix,
    load_strict_json,
    load_strict_yaml,
    matrix_sha256,
    outcome_for_state,
    parse_wp8_rubric,
    parse_wp8_settings,
    require_unique_slots,
)

# Protocol-bound run-root layout. Every name is fixed so a validator can find each file.
OWNER_NAME = "owner.json"
FREEZE_NAME = "freeze.json"
STORE_DIRECTORY = "store"
PROFILES_DIRECTORY = "profiles"
PLAN_DIRECTORY = "plan"
FORKS_DIRECTORY = "forks"
COMPARISONS_DIRECTORY = "comparisons"
REVIEW_REQUESTS_DIRECTORY = "review-requests"
REVIEW_DIRECTORY = "review"
RECEIPTS_DIRECTORY = "receipts"
DEBITS_DIRECTORY = "debits"
PHASES_DIRECTORY = "phases"
BASELINES_DIRECTORY = "baselines"
JOBS_DIRECTORY = "jobs"
DILATION_SELECTION_NAME = "dilation-selection.json"
FAMILY_SEAL_NAME = "family-seal.json"
QWEN_ADMISSION_NAME = "qwen-admission.json"
# Protocol-bound record schema identifiers owned by this module.
PROFILE_RECORD_SCHEMA = "r2-wp8-profile-v1"
UNIT_PLAN_SCHEMA = "r2-wp8-unit-plan-v1"
REVIEW_REQUEST_SCHEMA = "r2-wp8-review-request-v1"
FORK_RECORD_SCHEMA = "r2-wp8-fork-v1"
CANDIDATE_REVIEW_SCHEMA = "r2-wp8-candidate-review-v1"
SUPPLEMENT_SCHEMA = "r2-wp9-diagnostic-cases-v1"
# Protocol-bound reason codes this module writes.
FORKABLE_REVIEW_REASON = "planning_requires_review"
PLAN_DECISION_ABSENT = "plan_review_decision_absent"
PLAN_NOT_AUTHORIZED = "plan_ready_not_authorized_for_frozen_disposition"
UNMAPPED_JOB_STATE = "unmapped_job_state"
NO_ELIGIBLE_DEFECT = "no_eligible_defect"
# Decision 131 Qwen admission outcomes besides ``requalification_failed``.
QWEN_PROFILE_INVALID = "qwen_profile_invalid"
QWEN_PLANNING_IDENTITY_DIFFERS = "qwen_planning_identity_differs"
QWEN_ADMISSION_NOT_REACHED = "qwen_admission_not_reached"
# Protocol-bound bound of the stored refusal detail (the checker's redacted message).
MAX_REFUSAL_DETAIL_CHARACTERS = 512
# Bounded parser limits of WP8-owned inputs (protocol-bound).
MAX_SOURCE_IMAGE_PIXELS = 67_108_864
MAX_RECEIPTS_PER_ROW = 8
# Only the freeze is read before its WP8 profile can supply the operational read budget.
MAX_FREEZE_BYTES = 4_194_304
_DIGEST_CHUNK_BYTES = 1_048_576
# Implementation closure bound into every freeze (artifact-bound layout): every module
# of the running image_correction package, the harness entry point and the prompts.
HARNESS_SCRIPT = "scripts/wp8_editor_comparison.py"
PROMPTS_DIRECTORY = "prompts"
MAX_CLOSURE_FILES = 2_048
# Directories whose every file the sealed manifest digests (protocol-bound layout).
SEALED_DIRECTORIES: tuple[str, ...] = (
    PROFILES_DIRECTORY,
    PLAN_DIRECTORY,
    FORKS_DIRECTORY,
    COMPARISONS_DIRECTORY,
    REVIEW_REQUESTS_DIRECTORY,
    REVIEW_DIRECTORY,
    PHASES_DIRECTORY,
    BASELINES_DIRECTORY,
)
_PROFILE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,95}$")
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_RECEIPT_NAME = re.compile(r"^(\d{2})-(prepare|plan|execute|review)\.json$")
_DEBIT_NAME = re.compile(r"^(\d{4})-([A-Za-z0-9._-]{1,200})\.json$")
_PHASE_NAME = re.compile(r"^(\d{3})-([a-z][a-z-]{0,31})\.json$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# Allowed receipt stage transitions (protocol-bound): a row moves forward only.
_NEXT_STAGES: Mapping[str | None, frozenset[str]] = {
    None: frozenset({"prepare", "plan"}),
    "plan": frozenset({"execute"}),
    "execute": frozenset({"review"}),
}


class WP8EvaluationError(RuntimeError):
    """A WP8 run cannot be prepared, recorded or sealed without weakening a gate."""


class WP8DependencyError(WP8EvaluationError):
    """An unowned or unlaunchable dependency; fixed, non-sensitive refusal code."""

    # Protocol-bound: reports must never expose an endpoint or exception message.
    reason_code = "loopback_dependency_invalid"

    def __init__(self) -> None:
        super().__init__(self.reason_code)


class ProfileRole(StrEnum):
    """Generated runtime-profile roles; each binds one exact derivation."""

    PLAN = "plan"
    REFERENCE = "reference"
    DILATION = "dilation"
    THINKING = "thinking"


class _RecordModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class ProfileRecord(_RecordModel):
    """Create-only identity of one generated per-run runtime profile."""

    schema_version: Literal["r2-wp8-profile-v1"]
    profile_id: str = Field(pattern=_PROFILE_ID.pattern)
    role: ProfileRole
    route_id: str = Field(min_length=1, max_length=128)
    source_profile: str = Field(min_length=1, max_length=512)
    source_bytes_sha256: str = Field(pattern=_SHA256.pattern)
    relative_path: str = Field(min_length=1, max_length=512)
    bytes_sha256: str = Field(pattern=_SHA256.pattern)
    config_sha256: str = Field(pattern=_SHA256.pattern)
    thinking_arm: ThinkingArm | None
    mask_dilation_px: StrictInt = Field(ge=0)
    development_actor_id: str = Field(min_length=1, max_length=128)
    planning_identity_sha256: str = Field(pattern=_SHA256.pattern)
    # The profile's correction.service.max_metadata_bytes: the bound every reviewer file
    # for this profile is read with, so the harness and the operator CLI agree.
    max_metadata_bytes: StrictInt = Field(ge=1)


class DebitRecord(_RecordModel):
    schema_version: Literal["r2-wp8-debit-v1"]
    run_id: str
    sequence: StrictInt = Field(ge=1)
    row_slug: str = Field(min_length=1, max_length=256)
    family: EditorFamily
    phase: GenerationPhase
    job_id: str = Field(min_length=1, max_length=128)
    authorization_id: str = Field(min_length=1, max_length=128)
    profile_id: str = Field(pattern=_PROFILE_ID.pattern)
    created_at: str = Field(min_length=20, max_length=40)

    def debit(self) -> Debit:
        return Debit(self.sequence, self.row_slug, self.family, self.phase)


class UnitPlanRecord(_RecordModel):
    """What one shared Qwen planning job produced, read back through the job API."""

    schema_version: Literal["r2-wp8-unit-plan-v1"]
    run_id: str
    unit_id: str = Field(min_length=1, max_length=200)
    job_id: str = Field(min_length=1, max_length=128)
    profile_id: str = Field(pattern=_PROFILE_ID.pattern)
    state: str = Field(min_length=1, max_length=64)
    reason_code: str | None = Field(min_length=1, max_length=128)
    etag: str = Field(pattern=_SHA256.pattern)
    bundle_sha256: str | None = Field(pattern=_SHA256.pattern)
    bundle_path: str | None = Field(min_length=1, max_length=512)
    # The job's planning_evidence artifact (PreEditorOutcome JSON) and its stored copy;
    # the C2 grounding gate reads its placement reason codes from that copy.
    planning_evidence_sha256: str | None = Field(pattern=_SHA256.pattern)
    planning_evidence_path: str | None = Field(min_length=1, max_length=512)
    audit_plan_sha256: str | None = Field(pattern=_SHA256.pattern)
    recommendation: Literal["unchanged", "edit", "review"] | None
    expectation_status: Literal["scored", "not_frozen", "no_plan"]
    missing_expectations: tuple[str, ...] = Field(max_length=256)
    mismatched_expectations: tuple[str, ...] = Field(max_length=256)
    route_safe: StrictBool | None
    planning_seconds: StrictFloat = Field(ge=0.0)
    submitted_at: str = Field(min_length=20, max_length=40)
    settled_at: str = Field(min_length=20, max_length=40)

    def model_post_init(self, __context: Any) -> None:
        if not math.isfinite(self.planning_seconds):
            raise ValueError("planning time must be finite")
        if (self.bundle_sha256 is None) != (self.bundle_path is None):
            raise ValueError("a plan bundle digest and its stored copy go together")
        if (self.planning_evidence_sha256 is None) != (self.planning_evidence_path is None):
            raise ValueError("a planning evidence digest and its stored copy go together")


class ForkRecord(_RecordModel):
    """The operator CLI's typed import result for one reviewed child job."""

    schema_version: Literal["r2-wp8-fork-v1"]
    run_id: str
    row_slug: str = Field(min_length=1, max_length=256)
    unit_id: str = Field(min_length=1, max_length=200)
    profile_id: str = Field(pattern=_PROFILE_ID.pattern)
    parent_job_id: str = Field(min_length=1, max_length=128)
    child_job_id: str = Field(min_length=1, max_length=128)
    child_etag: str = Field(pattern=_SHA256.pattern)
    child_state: str = Field(min_length=1, max_length=64)
    review_bundle_sha256: str = Field(pattern=_SHA256.pattern)
    plan_sha256: str = Field(pattern=_SHA256.pattern)
    semantic_content_sha256: str = Field(pattern=_SHA256.pattern)
    lineage_sha256: str = Field(pattern=_SHA256.pattern)
    plan_source: ReviewedPlanSource
    planner_model_id: str = Field(min_length=1, max_length=128)
    reviewer_id: str = Field(min_length=1, max_length=128)
    packet_sha256: str = Field(pattern=_SHA256.pattern)
    created_at: str = Field(min_length=20, max_length=40)


class CandidateReviewFile(_RecordModel):
    """A reviewer's explicit accept/reject of one candidate, bound to its job state."""

    schema_version: Literal["r2-wp8-candidate-review-v1"]
    run_id: str
    row_slug: str = Field(min_length=1, max_length=256)
    job_id: str = Field(min_length=1, max_length=128)
    expected_etag: str = Field(pattern=_SHA256.pattern)
    decision: Literal["accept", "reject"]
    reviewer_id: str = Field(min_length=1, max_length=128)
    reviewed_at: datetime
    rationale: str = Field(min_length=1, max_length=65_536)


@dataclass(frozen=True, slots=True)
class SupplementCase:
    """One diagnostic appendix case with its source identity frozen at preparation."""

    case_id: str
    role: str
    source_path: str
    prompt: str
    source_sha256: str | None
    media_type: str | None
    width: int | None
    height: int | None


@dataclass(frozen=True, slots=True)
class StoredFile:
    relative_path: str
    sha256: str
    byte_count: int


@dataclass(frozen=True, slots=True)
class PlanningUnit:
    """One shared Qwen planning job; every listed row derives from its evidence."""

    unit_id: str
    suite_id: str
    case_id: str
    thinking_arm: ThinkingArm
    profile_id: str
    job_id: str
    output_dir: str
    row_slugs: tuple[str, ...]

    def as_json(self) -> dict[str, object]:
        return {
            "unit_id": self.unit_id,
            "suite_id": self.suite_id,
            "case_id": self.case_id,
            "thinking_arm": self.thinking_arm.value,
            "profile_id": self.profile_id,
            "job_id": self.job_id,
            "output_dir": self.output_dir,
            "row_slugs": list(self.row_slugs),
        }

    @classmethod
    def from_json(cls, value: object) -> PlanningUnit:
        if not isinstance(value, dict) or set(value) != {
            "unit_id",
            "suite_id",
            "case_id",
            "thinking_arm",
            "profile_id",
            "job_id",
            "output_dir",
            "row_slugs",
        }:
            raise WP8EvaluationError("frozen planning unit is invalid")
        slugs = value["row_slugs"]
        if not isinstance(slugs, list) or not all(isinstance(item, str) for item in slugs):
            raise WP8EvaluationError("frozen planning unit rows are invalid")
        try:
            return cls(
                unit_id=str(value["unit_id"]),
                suite_id=str(value["suite_id"]),
                case_id=str(value["case_id"]),
                thinking_arm=ThinkingArm(value["thinking_arm"]),
                profile_id=str(value["profile_id"]),
                job_id=str(value["job_id"]),
                output_dir=str(value["output_dir"]),
                row_slugs=tuple(slugs),
            )
        except ValueError as error:
            raise WP8EvaluationError("frozen planning unit is invalid") from error


def utc_text(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise WP8EvaluationError("WP8 times must be timezone-aware")
    return value.astimezone(UTC).isoformat()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_link(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    junction = getattr(path, "is_junction", None)
    return bool(junction()) if callable(junction) else False


def _segments(relative: str) -> tuple[str, ...]:
    path = PurePosixPath(relative)
    if (
        not relative
        or "\\" in relative
        or path.is_absolute()
        or path.as_posix() != relative
        or any(part in {"", ".", ".."} or ":" in part for part in path.parts)
    ):
        raise WP8EvaluationError("WP8 run paths are normalized relative paths")
    return path.parts


class RunStore:
    """Create-only files below one contained run root; never follows links or overwrites."""

    def __init__(self, project_root: Path, run_root: Path, *, max_record_bytes: int) -> None:
        self.project_root = project_root
        self.run_root = run_root
        self.max_record_bytes = max_record_bytes
        try:
            self.relative_root = run_root.relative_to(project_root).as_posix()
        except ValueError as error:
            raise WP8EvaluationError("WP8 run root escaped the project") from error

    @classmethod
    def open(cls, project_root: Path, run_root_relative: str, *, max_record_bytes: int) -> RunStore:
        try:
            resolved = resolve_project_path(
                project_root, run_root_relative, approved_directories={"runs"}, require_exists=True
            )
        except (ProjectPathError, OSError) as error:
            raise WP8EvaluationError("WP8 run root is missing or outside runs/") from error
        if not resolved.is_dir() or _is_link(resolved):
            raise WP8EvaluationError("WP8 run root must be a real directory")
        return cls(project_root, resolved, max_record_bytes=max_record_bytes)

    def project_relative(self, relative: str) -> str:
        """The project-relative path of a run-root file (for CLI and packet paths)."""

        return f"{self.relative_root}/{'/'.join(_segments(relative))}"

    def path(self, relative: str) -> Path:
        current = self.run_root
        for part in _segments(relative):
            current = current / part
            if _is_link(current):
                raise WP8EvaluationError("WP8 run paths never traverse links or junctions")
        return current

    def exists(self, relative: str) -> bool:
        return self.path(relative).exists()

    def _directory(self, relative: str) -> Path:
        current = self.run_root
        for part in _segments(relative):
            current = current / part
            if _is_link(current):
                raise WP8EvaluationError("WP8 run paths never traverse links or junctions")
            if not current.exists():
                current.mkdir()
            elif not current.is_dir():
                raise WP8EvaluationError("WP8 run directory is not a directory")
        return current

    def create_bytes(self, relative: str, data: bytes) -> StoredFile:
        parts = _segments(relative)
        parent = self._directory("/".join(parts[:-1])) if len(parts) > 1 else self.run_root
        target = parent / parts[-1]
        _write_exclusive(target, data)
        return StoredFile(relative, _sha256_bytes(data), len(data))

    def create_json(self, relative: str, value: object) -> StoredFile:
        return self.create_bytes(relative, canonical_json(value))

    def read_bytes(self, relative: str, *, max_bytes: int) -> bytes:
        target = self.path(relative)
        try:
            with target.open("rb") as handle:
                data = read_at_most(handle, max_bytes + 1)
        except OSError as error:
            raise WP8EvaluationError(f"WP8 record {relative} is unreadable") from error
        if len(data) > max_bytes:
            raise WP8EvaluationError(f"WP8 record {relative} exceeds its byte bound")
        return data

    def read_json(
        self, relative: str, *, max_bytes: int | None = None, canonical: bool = True
    ) -> tuple[Any, str]:
        byte_budget = self.max_record_bytes if max_bytes is None else max_bytes
        data = self.read_bytes(relative, max_bytes=byte_budget)
        try:
            value = load_strict_json(data, max_bytes=byte_budget)
        except WP8ContractError as error:
            raise WP8EvaluationError(f"WP8 record {relative} is malformed") from error
        if canonical and canonical_json(value) != data:
            raise WP8EvaluationError(f"WP8 record {relative} is not canonical")
        return value, _sha256_bytes(data)

    def digest(self, relative: str) -> tuple[str, int]:
        """Stream one file's SHA-256 without loading it whole (bundles may be large)."""

        target = self.path(relative)
        digest = hashlib.sha256()
        size = 0
        try:
            with target.open("rb") as handle:
                while chunk := handle.read(_DIGEST_CHUNK_BYTES):
                    digest.update(chunk)
                    size += len(chunk)
        except OSError as error:
            raise WP8EvaluationError(f"WP8 file {relative} is unreadable") from error
        return digest.hexdigest(), size

    def list(self, relative: str) -> tuple[str, ...]:
        directory = self.path(relative)
        if not directory.exists():
            return ()
        if not directory.is_dir():
            raise WP8EvaluationError("WP8 run listing target is not a directory")
        names = []
        for entry in directory.iterdir():
            if _is_link(entry):
                raise WP8EvaluationError("WP8 run directories never contain links")
            names.append(entry.name)
        return tuple(sorted(names))


def _write_exclusive(target: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(target, flags, 0o600)
    except FileExistsError as error:
        raise WP8EvaluationError(f"WP8 record {target.name} already exists") from error
    try:
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def read_project_file(root: Path, relative: str, *, directories: set[str], max_bytes: int) -> bytes:
    """Read one bounded project file below an approved top-level directory."""

    try:
        resolved = resolve_project_path(
            root, relative, approved_directories=directories, require_exists=True
        )
        if not resolved.is_file():
            raise WP8EvaluationError(f"{relative} is not a file")
        with resolved.open("rb") as handle:
            data = read_at_most(handle, max_bytes + 1)
    except (ProjectPathError, OSError) as error:
        raise WP8EvaluationError(f"{relative} is missing or outside its directory") from error
    if len(data) > max_bytes:
        raise WP8EvaluationError(f"{relative} exceeds its byte bound")
    return data


def load_supplement(
    root: Path,
    settings: WP8Settings,
    *,
    verify_fixture_bytes: bool,
) -> tuple[SupplementCase, ...]:
    """Load the frozen diagnostic appendix, its order and (optionally) its sources."""

    data = read_project_file(
        root,
        settings.suite.supplement_path,
        directories={"configs"},
        max_bytes=settings.limits.max_supplement_bytes,
    )
    if _sha256_bytes(data) != settings.suite.supplement_sha256:
        raise WP8EvaluationError("diagnostic supplement digest differs from the profile")
    try:
        raw = load_strict_yaml(data, max_bytes=settings.limits.max_supplement_bytes)
    except WP8ContractError as error:
        raise WP8EvaluationError("diagnostic supplement is malformed") from error
    if not isinstance(raw, dict) or set(raw) != {"schema", "cases"}:
        raise WP8EvaluationError("diagnostic supplement shape is invalid")
    if raw["schema"] != SUPPLEMENT_SCHEMA or not isinstance(raw["cases"], list):
        raise WP8EvaluationError("diagnostic supplement schema is unsupported")
    cases: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    if len(raw["cases"]) > settings.limits.max_supplement_cases:
        raise WP8EvaluationError("diagnostic supplement exceeds max_supplement_cases")
    for item in raw["cases"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"case_id", "role", "source", "prompt", "verification"}
            or not all(
                isinstance(item[key], str) for key in ("case_id", "role", "source", "prompt")
            )
            or item["role"] not in {"finding", "control"}
            or not 0 < len(item["prompt"]) <= 4_096
        ):
            raise WP8EvaluationError("diagnostic supplement case is invalid")
        if item["case_id"] in cases:
            raise WP8EvaluationError("diagnostic supplement repeats a case")
        cases[item["case_id"]] = item
        order.append(item["case_id"])
    selected = list(settings.suite.supplement_case_ids)
    if any(item not in cases for item in selected) or selected != [
        item for item in order if item in selected
    ]:
        raise WP8EvaluationError("diagnostic case list must name supplement cases in file order")
    result: list[SupplementCase] = []
    for case_id in selected:
        item = cases[case_id]
        source = item["source"].removeprefix("./")
        digest = media = None
        width = height = None
        if verify_fixture_bytes:
            image = read_project_file(
                root,
                source,
                directories={"runs", "outputs"},
                max_bytes=settings.limits.max_source_image_bytes,
            )
            try:
                header = read_encoded_image_header(image, max_image_pixels=MAX_SOURCE_IMAGE_PIXELS)
            except ValueError as error:
                raise WP8EvaluationError(f"diagnostic source {case_id} is invalid") from error
            digest, media = _sha256_bytes(image), header.media_type
            width, height = header.width, header.height
        result.append(
            SupplementCase(
                case_id=case_id,
                role=item["role"],
                source_path=source,
                prompt=item["prompt"],
                source_sha256=digest,
                media_type=media,
                width=width,
                height=height,
            )
        )
    return tuple(result)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise WP8EvaluationError(message)


def url_origin(url: str) -> str:
    """``scheme://host:port`` of a URL, or empty when it has no explicit valid port."""

    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return ""
    if parsed.hostname is None or port is None:
        return ""
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return f"{parsed.scheme}://{host}:{port}"


def _bind_origin(host: str, port: int) -> str:
    bracketed = f"[{host}]" if ":" in host else host
    return f"http://{bracketed}:{port}"


def owned_listener(resolved: ResolvedRuntimeSettings, service_id: str) -> LocalEditorSettings:
    """The editor listener ``editor-serve --service-id`` selects (managed_service_server)."""

    editor = resolved.settings.editor
    named = [
        local
        for local in editor.local_services.values()
        if local.service is not None and local.service.service_id == service_id
    ]
    if len(named) > 1:
        raise WP8EvaluationError("the owned editor service ID is ambiguous in its profile")
    if named:
        return named[0]
    if editor.local_services:
        raise WP8EvaluationError("the owned editor service has no named listener binding")
    local = editor.local
    _require(
        local is not None and local.service is not None and local.service.service_id == service_id,
        "the owned editor service is not the profile's managed listener",
    )
    assert local is not None
    return local


def _loopback_endpoint(url: str) -> bool:
    host = urlsplit(url).hostname
    if host is not None and host.rstrip(".") == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped.is_loopback
    return address.is_loopback


def _dependency_origin(url: str) -> str:
    """Compare equivalent literal IP spellings without changing stored endpoints."""

    parsed = urlsplit(url)
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
    except ValueError:
        return url_origin(url)
    literal = canonical_ip_host(address)
    host = f"[{literal}]" if address.version == 6 else literal
    return f"{parsed.scheme}://{host}:{parsed.port}"


def validate_loopback_dependencies(resolved: ResolvedRuntimeSettings, route: RouteSettings) -> None:
    """Own every loopback dependency before dispatch, without probing ambient servers.

    Managed Qwen is owned by the correction child's leased supervisor pool. Knowledge
    bundles are read locally; the knowledge embedding binding is read by no owned child.
    Remote HTTPS bindings retain their configured transport and credential policy.
    """

    runtime = resolved.settings
    correction = runtime.correction
    if correction is None:
        raise WP8DependencyError()
    editors = [item for item in route.owned_services if item.command is ServeCommand.EDITOR]
    for service_id in correction.candidate_policy.route_chain:
        binding = runtime.editor.openai_images_for_route(service_id)
        if binding is not None and _loopback_endpoint(binding.base_url):
            if len(editors) != 1 or editors[0].service_id is None:
                raise WP8DependencyError()
            try:
                listener = owned_listener(resolved, editors[0].service_id)
            except WP8EvaluationError as error:
                raise WP8DependencyError() from error
            service = listener.service
            if (
                listener.deployment_mode != "managed_local"
                or service is None
                or _dependency_origin(binding.base_url) != editors[0].readiness_base_url
                or _bind_origin(service.bind_host, service.port) != editors[0].readiness_base_url
                or service.tls.mode != "none"
                or service.inbound_api_key_file is not None
            ):
                raise WP8DependencyError()
    sam = runtime.segmentation
    if sam is None:
        raise WP8DependencyError()
    owners = [item for item in route.owned_services if item.command is ServeCommand.SAM3]
    if _loopback_endpoint(sam.base_url):
        service = sam.service
        if (
            len(owners) != 1
            or sam.deployment_mode != "managed_local"
            or service is None
            or _dependency_origin(sam.base_url) != owners[0].readiness_base_url
            or _bind_origin(service.bind_host, service.port) != owners[0].readiness_base_url
            or service.tls.mode != "none"
            or service.inbound_api_key_file is not None
        ):
            raise WP8DependencyError()
    elif owners:
        # sam3-serve cannot launch a configured external SAM endpoint.
        raise WP8DependencyError()

    vision = runtime.require_vision()
    # vlm-serve would compete with the correction-owned managed supervisor, and it
    # cannot launch an external profile. Never accept a second, nominal owner.
    if any(item.command is ServeCommand.VLM for item in route.owned_services):
        raise WP8DependencyError()
    if vision.deployment_mode == "external" and any(
        _loopback_endpoint(entry.url) for entry in vision.endpoints
    ):
        raise WP8DependencyError()
    # ``knowledge.embedding`` is not a dependency of any owned child: only knowledge-serve, the
    # curator CLI and the embedding probe read it, and WP8 launches none of them.


def validate_route_profile(
    resolved: ResolvedRuntimeSettings,
    route: RouteSettings,
    settings: WP8Settings,
    *,
    reference: bool,
) -> None:
    """Refuse a runtime profile that is not this route's selected-B single route.

    The warm pool is already schema-bound to false by the runtime configuration. Images
    Edit transport retries are a profile value since Batch 5, so the binding must match
    ``generation.images_edit_retries``.
    """

    runtime = resolved.settings
    correction = runtime.correction
    _require(correction is not None, "WP8 route profile has no correction service")
    assert correction is not None
    route_id = route.route_id
    policy = correction.candidate_policy
    _require(
        policy.mode == "single" and policy.ordered_service_ids == (route_id,),
        f"{route_id} profile must select exactly its own single candidate route",
    )
    _require(
        correction.review.mode in {"always_review", "policy_selectable"},
        "WP8 keeps candidate review human; automatic candidate acceptance is refused",
    )
    selected = runtime.editor.services.get(route_id)
    _require(
        selected is not None and selected.enabled and selected.protocol == "openai_images_edit",
        f"{route_id} profile must enable its own Images Edit route",
    )
    _require(
        set(runtime.editor.openai_images_routes) <= {route_id},
        f"{route_id} profile must bind only its own Images route",
    )
    binding = runtime.editor.openai_images_for_route(route_id)
    _require(binding is not None, f"{route_id} profile has no Images Edit binding")
    assert binding is not None
    _require(
        binding.transport_retries == settings.generation.images_edit_retries,
        f"{route_id} Images Edit binding retries disagree with generation.images_edit_retries",
    )
    if reference:
        _require(
            route.reference_capability is ReferenceCapability.REQUIRES_REFERENCE_PROFILE
            and binding.max_reference_images >= 1,
            f"{route_id} reference profile must admit reference images",
        )
    else:
        _require(
            binding.max_reference_images == 0,
            f"{route_id} base profile must send no reference images",
        )
    qwen_route = route.family is EditorFamily.QWEN_IMAGE_2_1
    _require(
        not qwen_route or settings.qwen_included,
        "decision 125 keeps the Qwen-Image-2.1 route inactive unless decision 131 includes it",
    )
    for name, service in runtime.editor.services.items():
        if not service.enabled:
            continue
        # Only the decision-131 Qwen route profile may enable a Qwen-Image-2.1 editor.
        _require(
            service.backend != "qwen_image_2_1" or qwen_route,
            "decision 125 excludes every Qwen-Image-2.1 editor service from SDXL/FLUX profiles",
        )
        if service.protocol == "openai_images_edit":
            _require(name == route_id, f"{route_id} profile enables another Images route")
    editors = [item for item in route.owned_services if item.command is ServeCommand.EDITOR]
    _require(len(editors) == 1, f"{route_id} must own exactly one editor-serve listener")
    assert editors[0].service_id is not None
    listener = owned_listener(resolved, editors[0].service_id)
    if qwen_route:
        # Decision 46/131: the Qwen identity is the micro-batch 1536x1024 listener, never
        # the historical capacity-one 2048 route.
        _require(
            listener.backend == "qwen_image_2_1" and listener.concurrency_mode == "micro_batch",
            "decision 131 admits only the 1536x1024 micro-batch Qwen-Image-2.1 listener",
        )
    else:
        _require(
            listener.backend != "qwen_image_2_1",
            "decision 125 excludes Qwen listeners from SDXL/FLUX routes",
        )
    assert listener.service is not None
    _require(
        _bind_origin(listener.service.bind_host, listener.service.port)
        == editors[0].readiness_base_url
        and url_origin(binding.base_url) == editors[0].readiness_base_url,
        f"{route_id} Images route and owned listener origins differ",
    )
    _require(
        listener.service.tls.mode == "none" and listener.service.inbound_api_key_file is None,
        "the WP8 harness drives only plain, keyless loopback owned editor listeners",
    )
    correction_service = correction.service
    if qwen_route:
        # Configurable budgets: the coordinator subtracts cleanup before executing.
        # Never silently extend a frozen profile or confuse generation with the job.
        candidate_floor = (
            correction_service.support_timeout_seconds
            + correction_service.reference_timeout_seconds
            + max(settings.generation.generation_timeout_seconds, binding.request_timeout_seconds)
            + runtime.require_vision().request_timeout_seconds
            + correction_service.cleanup_timeout_seconds
        )
        _require(
            correction_service.candidate_timeout_seconds >= candidate_floor,
            "Qwen candidate deadline must cover support, reference, "
            "generation/transport, verification and cleanup",
        )
        _require(
            correction_service.job_timeout_seconds
            >= correction_service.planning_timeout_seconds
            + correction_service.candidate_timeout_seconds
            # The pre-debit deadline guard also reserves the bounded local dispatch.
            + correction_service.cleanup_timeout_seconds
            + settings.resources.local_http_timeout_seconds,
            "Qwen job deadline must cover planning, dispatch and cleanup",
        )
    correction_owned = route.owned_services[-1]
    _require(
        _bind_origin(correction_service.bind_host, correction_service.port)
        == correction_owned.readiness_base_url,
        f"{route_id} correction-serve origin differs from the profile listener",
    )
    _require(
        correction_service.enabled
        and correction_service.tls.mode == "none"
        and correction_service.inbound_api_key_file is None
        and not correction_service.trusted_gateway_required
        and correction_service.development_actor_id is not None,
        "the WP8 harness drives only a loopback development-actor correction service",
    )
    _require(
        set(correction.preservation) == {route_id}
        and set(correction.technical_verification) == {route_id},
        f"{route_id} profile must configure preservation and checks for its route only",
    )
    preservation = correction.preservation[route_id]
    _require(
        preservation.strategy == "deterministic_composite"
        and preservation.inner_feather_px == settings.dilation.inner_feather_px
        and preservation.mask_dilation_px == settings.dilation.baseline_mask_dilation_px,
        f"{route_id} baseline must be a deterministic composite with the configured "
        "dilation.baseline_mask_dilation_px and dilation.inner_feather_px",
    )
    _require(
        not runtime.policy.allow_cloud
        and runtime.policy.placement_approval == settings.c2.initial_placement_policy,
        "WP8 route profiles are cloud-off and review-required",
    )
    vision = runtime.vision
    _require(vision is not None and not vision.thinking, "WP8 base profiles keep thinking off")
    assert vision is not None
    for stage in (
        vision.stage_overrides.planner,
        vision.stage_overrides.audit,
        vision.stage_overrides.verification,
    ):
        _require(stage is None or stage.thinking is not True, "base stage thinking must be off")
    planner = runtime.requirement_planner
    _require(planner is not None and planner.enabled, "WP8 requires the enabled Qwen planner")
    validate_loopback_dependencies(resolved, route)
    # Decision 636: every heavy phase's owned services must fit the residency cap.
    from image_correction.wp8_residency import ResidencyError, require_route_residency

    try:
        require_route_residency(resolved, route, settings.resources.max_resident_heavy_models)
    except (ResidencyError, ProjectPathError) as error:
        raise WP8EvaluationError(f"{route.route_id} residency: {error}") from error


def planning_identity(resolved: ResolvedRuntimeSettings, *, include_store: bool) -> str:
    """Digest of everything that decides a shared planning job's evidence and owner.

    Every non-thinking route profile must share it, so a child forked under another
    route's profile inherits planning produced by an identical planner configuration.
    Source profiles are compared without the store, which each run relocates.
    """

    settings = resolved.settings
    correction = settings.correction
    if correction is None or settings.vision is None or settings.requirement_planner is None:
        raise WP8EvaluationError("WP8 profile lacks its planning configuration")
    return canonical_sha256(
        {
            "vision": settings.vision.model_dump(mode="json"),
            "segmentation": (
                None
                if settings.segmentation is None
                else settings.segmentation.model_dump(mode="json")
            ),
            "requirement_planner": settings.requirement_planner.model_dump(mode="json"),
            # C2 placement settings decide the audit's placement call and its reason
            # codes (placement_not_configured versus placement_not_permitted).
            "placement_planning": (
                None
                if settings.placement_planning is None
                else settings.placement_planning.model_dump(mode="json")
            ),
            "development_actor_id": correction.service.development_actor_id,
            "store": correction_store_identity_payload(correction) if include_store else None,
            "policy": settings.policy.model_dump(mode="json"),
        }
    )


class _NoAliasDumper(yaml.SafeDumper):  # type: ignore[misc]  # PyYAML ships untyped
    """Dump derived profiles without anchors so later loads are alias-free."""

    def ignore_aliases(self, data: Any) -> bool:
        return True


def derive_profile_raw(
    base: Mapping[str, Any],
    *,
    run_root_relative: str,
    route_id: str,
    thinking_stage: str | None = None,
    thinking_budget_tokens: int | None = None,
    max_output_tokens: int | None = None,
    mask_dilation_px: int | None = None,
) -> dict[str, Any]:
    """Return a deep copy changing only the documented per-run fields."""

    raw = copy.deepcopy(dict(base))
    correction = raw.get("correction")
    if not isinstance(correction, dict) or not isinstance(correction.get("store"), dict):
        raise WP8EvaluationError("route profile has no correction store to relocate")
    correction["store"]["database_path"] = f"./{run_root_relative}/{STORE_DIRECTORY}/jobs.sqlite3"
    correction["store"]["artifact_root"] = f"./{run_root_relative}/{STORE_DIRECTORY}/artifacts"
    if thinking_stage is not None:
        vision = raw.get("vision")
        overrides = vision.get("stage_overrides") if isinstance(vision, dict) else None
        if not isinstance(overrides, dict) or thinking_stage not in overrides:
            raise WP8EvaluationError("route profile has no explicit stage override slot")
        current = overrides[thinking_stage]
        merged = dict(current) if isinstance(current, dict) else {}
        merged.update(
            thinking=True,
            thinking_budget_tokens=thinking_budget_tokens,
            max_output_tokens=max_output_tokens,
        )
        overrides[thinking_stage] = merged
    if mask_dilation_px is not None:
        preservation = correction.get("preservation", {}).get(route_id)
        if not isinstance(preservation, dict):
            raise WP8EvaluationError("route profile has no preservation block to dilate")
        preservation["mask_dilation_px"] = mask_dilation_px
    return raw


def generated_profile_path(run_id: str, profile_id: str) -> str:
    if not _PROFILE_ID.fullmatch(profile_id):
        raise WP8EvaluationError("generated profile ID is invalid")
    return f"configs/evaluation/wp8-{run_id}-{profile_id}.local.yaml"


def load_profile_source(
    root: Path, relative: str
) -> tuple[ResolvedRuntimeSettings, dict[str, Any], bytes]:
    data = read_project_file(root, relative, directories={"configs"}, max_bytes=MAX_CONFIG_BYTES)
    try:
        # The raw profile is re-dumped into per-run profiles: the strict loader keeps an empty call
        # limit from becoming "no limit" on the way.
        raw = load_profile_yaml(data.decode("utf-8"))
        resolved = load_runtime_settings(relative, root, encoded=data)
    except (UnicodeError, yaml.YAMLError, ConfigurationError, ValidationError, ValueError) as error:
        raise WP8EvaluationError(f"runtime profile {relative} is invalid") from error
    if not isinstance(raw, dict):
        raise WP8EvaluationError(f"runtime profile {relative} is not a mapping")
    return resolved, raw, data


def profile_identifier(
    role: ProfileRole,
    route_id: str,
    *,
    arm: ThinkingArm | None = None,
    px: int | None = None,
) -> str:
    if role is ProfileRole.THINKING:
        if arm is None:
            raise WP8EvaluationError("a thinking profile names its arm")
        return f"thinking-{arm.value.replace('_', '-')}"
    if role is ProfileRole.DILATION:
        if px is None:
            raise WP8EvaluationError("a dilation profile names its width")
        return f"{route_id}-dilation-{px}px"
    return f"{route_id}-{role.value}"


def write_generated_profile(
    root: Path,
    store: RunStore,
    *,
    run_id: str,
    profile_id: str,
    role: ProfileRole,
    route_id: str,
    source_profile: str,
    source_bytes: bytes,
    raw: Mapping[str, Any],
    thinking_arm: ThinkingArm | None = None,
    mask_dilation_px: int = 0,
) -> tuple[ProfileRecord, ResolvedRuntimeSettings]:
    """Create one per-run profile under configs/evaluation and its run-root receipt."""

    relative = generated_profile_path(run_id, profile_id)
    encoded = yaml.dump(
        dict(raw), Dumper=_NoAliasDumper, sort_keys=False, allow_unicode=True
    ).encode("utf-8")
    try:
        target = resolve_project_path(root, relative, approved_directories={"configs"})
    except ProjectPathError as error:
        raise WP8EvaluationError("generated profile path escaped configs/") from error
    _write_exclusive(target, encoded)
    try:
        resolved = load_runtime_settings(relative, root)
    except (ConfigurationError, ValidationError, ValueError) as error:
        raise WP8EvaluationError(f"generated profile {profile_id} is invalid") from error
    correction = resolved.settings.correction
    if correction is None or correction.service.development_actor_id is None:
        raise WP8EvaluationError(f"generated profile {profile_id} has no development actor")
    preservation = correction.preservation.get(route_id)
    if preservation is None or preservation.mask_dilation_px != mask_dilation_px:
        raise WP8EvaluationError(f"generated profile {profile_id} did not take its dilation")
    record = ProfileRecord(
        schema_version="r2-wp8-profile-v1",
        profile_id=profile_id,
        role=role,
        route_id=route_id,
        source_profile=source_profile,
        source_bytes_sha256=_sha256_bytes(source_bytes),
        relative_path=relative,
        bytes_sha256=_sha256_bytes(encoded),
        config_sha256=runtime_config_sha256(resolved),
        thinking_arm=thinking_arm,
        mask_dilation_px=mask_dilation_px,
        development_actor_id=correction.service.development_actor_id,
        planning_identity_sha256=planning_identity(resolved, include_store=True),
        max_metadata_bytes=correction.service.max_metadata_bytes,
    )
    store.create_json(f"{PROFILES_DIRECTORY}/{profile_id}.json", record.model_dump(mode="json"))
    return record, resolved


def load_profile_record(store: RunStore, profile_id: str, root: Path) -> ProfileRecord:
    if not _PROFILE_ID.fullmatch(profile_id):
        raise WP8EvaluationError("profile ID is invalid")
    value, _ = store.read_json(f"{PROFILES_DIRECTORY}/{profile_id}.json")
    try:
        record = ProfileRecord.model_validate(value)
    except ValidationError as error:
        raise WP8EvaluationError(f"profile receipt {profile_id} is invalid") from error
    if record.profile_id != profile_id:
        raise WP8EvaluationError(f"profile receipt {profile_id} names another profile")
    data = read_project_file(
        root, record.relative_path, directories={"configs"}, max_bytes=MAX_CONFIG_BYTES
    )
    if _sha256_bytes(data) != record.bytes_sha256:
        raise WP8EvaluationError(f"generated profile {profile_id} changed after its receipt")
    return record


def implementation_closure(root: Path, *, package_dir: Path | None = None) -> dict[str, str | None]:
    """Hash the code and prompts a run depends on; a changed byte stops later phases.

    Every ``image_correction`` module is hashed where it is actually imported from (the
    harness drives the correction, planning, placement and editor code, not only its own
    files); the harness script and every prompt file are hashed under the project root. An
    absent script is recorded as null, never invented. The entry point asserts that
    the package is imported from this project's ``src``.
    """

    package = (package_dir or Path(image_correction.__file__).parent).resolve()
    result: dict[str, str | None] = {}
    for path in sorted(package.glob("*.py")):
        if _is_link(path) or not path.is_file():
            raise WP8EvaluationError("the image_correction package holds a linked module")
        result[f"image_correction/{path.name}"] = _sha256_bytes(path.read_bytes())
    script = root / HARNESS_SCRIPT
    result[HARNESS_SCRIPT] = _sha256_bytes(script.read_bytes()) if script.is_file() else None
    prompts = root / PROMPTS_DIRECTORY
    if _is_link(prompts):
        raise WP8EvaluationError("the prompts directory must not be a link")
    if prompts.is_dir():
        for path in sorted(prompts.rglob("*")):
            if _is_link(path):
                raise WP8EvaluationError("prompt files never include links")
            if path.is_file():
                result[path.relative_to(root).as_posix()] = _sha256_bytes(path.read_bytes())
            if len(result) > MAX_CLOSURE_FILES:
                raise WP8EvaluationError("the implementation closure exceeds its file bound")
    return result


def git_head(root: Path) -> str | None:
    """Read HEAD without running git; a detached or unreadable head is null."""

    git = root / ".git"
    try:
        if git.is_file():
            pointer = git.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir: "):
                return None
            git = Path(pointer.removeprefix("gitdir: "))
            if not git.is_absolute():
                git = (root / git).resolve()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if re.fullmatch(r"[0-9a-f]{40}", head):
            return head
        if head.startswith("ref: "):
            ref = head.removeprefix("ref: ")
            for base in (git, git.parent.parent if git.parent.name == "worktrees" else git):
                candidate = base / ref
                if candidate.is_file():
                    value = candidate.read_text(encoding="utf-8").strip()
                    return value if re.fullmatch(r"[0-9a-f]{40}", value) else None
    except OSError:
        return None
    return None


def row_job_id(run_id: str, slug: str) -> str:
    """Deterministic durable job ID of one row or unit (protocol-bound derivation)."""

    return f"wp8-{run_id}-{hashlib.sha256(slug.encode('utf-8')).hexdigest()[:20]}"


def row_output_dir(run_root_relative: str, name: str) -> str:
    return f"{run_root_relative}/{JOBS_DIRECTORY}/{name}"


def wp8_policy(case_policy: CorrectionPolicy) -> CorrectionPolicy:
    """Decisions 124b/127: cloud-off and review-required, every other permission kept."""

    return case_policy.model_copy(
        update={"allow_cloud": False, "placement_approval": "review_required"}
    )


def _prompt_identity(envelope: PromptEnvelope) -> PromptEvidenceIdentity:
    # Same field mapping as production_prompt_formats.build_verified_prompt_envelope,
    # which re-derives and compares it when the job is planned.
    return PromptEvidenceIdentity.model_validate(
        {
            "prompt_id": envelope.prompt_id,
            "role": envelope.role.value,
            "sha256": envelope.sha256,
            "content_type": envelope.content_type,
            "declared_format": envelope.declared_format.value,
            "detected_format": envelope.detected_format.value,
            "parse_status": envelope.parse_status.value,
            "parser_name": envelope.parser_name,
            "parser_revision": envelope.parser_revision,
            "source_locator_count": len(envelope.source_locators),
            "diagnostic_codes": tuple(item.code for item in envelope.diagnostics),
        }
    )


def case_unit_request(
    case: EvaluationCase, unit: PlanningUnit, *, run_id: str
) -> CorrectionRequestV06:
    """Schema-0.6 parent request of one fixture case, planned without references.

    The fixture declares its prompt format, and a reviewed W child may later add the
    rights-reviewed references; a fork can do that only from a schema-0.6 parent.
    """

    base = build_correction_request(case)
    original = build_prompt_envelope(
        prompt_id=f"{unit.job_id}-original",
        role=PromptRole.ORIGINAL,
        raw_content=case.prompt.original_prompt,
        declared_format=case.prompt.declared_format,
    )
    enhanced = (
        None
        if case.prompt.enhanced_prompt is None
        else build_prompt_envelope(
            prompt_id=f"{unit.job_id}-enhanced",
            role=PromptRole.ENHANCED,
            raw_content=case.prompt.enhanced_prompt,
            declared_format=case.prompt.declared_format,
        )
    )
    payload = base.model_dump(mode="python")
    payload.update(
        schema_version="0.6",
        request_id=unit.job_id,
        explicit_reference_ids=(),
        policy=wp8_policy(case.policy),
        output_dir=unit.output_dir,
        reference_bundle=None,
        prompt_evidence={
            "original": _prompt_identity(original),
            "enhanced": None if enhanced is None else _prompt_identity(enhanced),
        },
        upstream_metadata={
            "evaluation_suite": SUITE_ID,
            "case_id": case.case_id,
            "prompt_format": case.prompt.declared_format.value,
            "wp8_run_id": run_id,
            "wp8_unit_id": unit.unit_id,
        },
    )
    try:
        return CorrectionRequestV06.model_validate(payload)
    except ValidationError as error:
        raise WP8EvaluationError(f"case {case.case_id} request is invalid") from error


def supplement_unit_request(
    case: SupplementCase, settings: WP8Settings, unit: PlanningUnit, *, run_id: str
) -> CorrectionRequest:
    """Schema-0.5 diagnostic request; the server classifies the undeclared format."""

    if case.source_sha256 is None or case.width is None or case.height is None:
        raise WP8EvaluationError("diagnostic sources must be verified before a live request")
    try:
        return CorrectionRequest(
            request_id=unit.job_id,
            original_prompt=case.prompt,
            enhanced_prompt=None,
            source_image_id=f"wp9-{case.case_id}-source",
            source_sha256=case.source_sha256,
            source_size=ImageSize(width=case.width, height=case.height),
            user_selections={},
            explicit_reference_ids=(),
            policy=settings.suite.supplement_policy,
            provider_profile_id="wp8-diagnostic",
            output_dir=unit.output_dir,
            upstream_metadata={
                "evaluation_suite": SUPPLEMENT_SUITE_ID,
                "case_id": case.case_id,
                "wp8_run_id": run_id,
                "wp8_unit_id": unit.unit_id,
            },
        )
    except ValidationError as error:
        raise WP8EvaluationError(f"diagnostic {case.case_id} request is invalid") from error


def slot_json(slot: MatrixSlot) -> dict[str, object]:
    return {
        "key": slot.key.as_json(),
        "slug": slot.key.slug,
        "family": None if slot.family is None else slot.family.value,
        "lane": slot.lane.value,
        "disposition": slot.disposition.value,
        "reason_code": slot.reason_code,
        "capability_annotation": slot.capability_annotation,
        "applicability_annotation": slot.applicability_annotation,
        "generation_phase": None if slot.generation_phase is None else slot.generation_phase.value,
        "seed": slot.seed,
    }


def slot_from_json(value: object) -> MatrixSlot:
    if not isinstance(value, dict):
        raise WP8EvaluationError("frozen slot is invalid")
    try:
        slot = MatrixSlot(
            key=RowKey.from_json(value["key"]),
            family=None if value["family"] is None else EditorFamily(value["family"]),
            lane=Lane(value["lane"]),
            disposition=Disposition(value["disposition"]),
            reason_code=value["reason_code"],
            capability_annotation=value["capability_annotation"],
            applicability_annotation=value["applicability_annotation"],
            generation_phase=(
                None
                if value["generation_phase"] is None
                else GenerationPhase(value["generation_phase"])
            ),
            seed=value["seed"],
        )
    except (KeyError, ValueError, WP8ContractError) as error:
        raise WP8EvaluationError("frozen slot is invalid") from error
    if value.get("slug") != slot.key.slug or set(value) != set(slot_json(slot)):
        raise WP8EvaluationError("frozen slot slug or fields differ from its key")
    return slot


def call_sheet_from_json(value: object) -> CallSheet:
    if not isinstance(value, dict):
        raise WP8EvaluationError("frozen call sheet is invalid")
    try:
        reservations = {
            EditorFamily(family): {
                GenerationPhase(phase): int(count) for phase, count in phases.items()
            }
            for family, phases in value["reservations"].items()
        }
        return CallSheet(
            reservations=reservations,
            total=int(value["total"]),
            max_generation_invocations=int(value["max_generation_invocations"]),
        )
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise WP8EvaluationError("frozen call sheet is invalid") from error


RouteEvidenceChecker = Callable[[str], Mapping[str, object]]
"""Runs the evidence-binding and composition checks on one generated profile path."""


def is_zero_call(slot: MatrixSlot) -> bool:
    """Rows decided at freeze: no planning, no generation, receipt written by prepare."""

    return slot.disposition in {Disposition.NOT_RUN, Disposition.UNSUPPORTED} or (
        slot.disposition is Disposition.REVIEW and slot.applicability_annotation is not None
    )


def qwen_phase_slot(settings: WP8Settings, slot: MatrixSlot) -> bool:
    """Decision 131: a Qwen main row that waits for the separate, later Qwen phase.

    Qwen rows of the other strata are decided ``not_run`` at the freeze; in defer mode
    every Qwen row is decided ``not_run`` there, so no Qwen phase exists.
    """

    return (
        settings.qwen_included
        and slot.family is EditorFamily.QWEN_IMAGE_2_1
        and slot.key.experiment_stratum is Stratum.MAIN
    )


def qwen_profile_ids(settings: WP8Settings) -> tuple[str, ...]:
    """The generated profiles the Qwen admission may create (none outside include mode)."""

    route = settings.route_for_family(EditorFamily.QWEN_IMAGE_2_1)
    if not settings.qwen_included or route is None:
        return ()
    ids = [profile_identifier(ProfileRole.PLAN, route.route_id)]
    if route.reference_profile is not None:
        ids.append(profile_identifier(ProfileRole.REFERENCE, route.route_id))
    return tuple(ids)


def unit_id_for(slot: MatrixSlot) -> str:
    """The shared planning unit a row derives from (protocol-bound naming)."""

    key = slot.key
    if key.experiment_stratum is Stratum.THINKING:
        return f"thinking--{key.thinking_arm.value}--{key.suite_id}--{key.case_id}"
    return f"plan--{key.suite_id}--{key.case_id}"


def row_profile_id(slot: MatrixSlot, settings: WP8Settings) -> str:
    """The generated profile a row's child job runs under."""

    key = slot.key
    if key.experiment_stratum is Stratum.THINKING:
        return profile_identifier(ProfileRole.THINKING, PLANNER_ONLY_ROUTE, arm=key.thinking_arm)
    if key.editor_route_id == PLANNER_ONLY_ROUTE:
        raise WP8EvaluationError("only thinking rows use the planner-only route")
    if key.experiment_stratum is Stratum.DILATION:
        return profile_identifier(
            ProfileRole.DILATION, key.editor_route_id, px=key.mask_dilation_px
        )
    if key.reference_variant is ReferenceVariant.WITH:
        return profile_identifier(ProfileRole.REFERENCE, key.editor_route_id)
    return profile_identifier(ProfileRole.PLAN, key.editor_route_id)


def _planning_units(
    settings: WP8Settings, slots: Sequence[MatrixSlot], *, run_id: str, run_root_relative: str
) -> tuple[PlanningUnit, ...]:
    # Shared planning always runs under the first base route's profile: the Qwen route's
    # profile does not exist until its admission (decision 131).
    first_plan = profile_identifier(ProfileRole.PLAN, settings.base_routes[0].route_id)
    grouped: dict[str, list[MatrixSlot]] = {}
    for slot in slots:
        if is_zero_call(slot):
            continue
        grouped.setdefault(unit_id_for(slot), []).append(slot)
    units: list[PlanningUnit] = []
    for unit_id, members in grouped.items():
        first = members[0].key
        thinking = first.experiment_stratum is Stratum.THINKING
        units.append(
            PlanningUnit(
                unit_id=unit_id,
                suite_id=first.suite_id,
                case_id=first.case_id,
                thinking_arm=first.thinking_arm if thinking else ThinkingArm.OFF,
                profile_id=row_profile_id(members[0], settings) if thinking else first_plan,
                job_id=row_job_id(run_id, unit_id),
                output_dir=row_output_dir(run_root_relative, unit_id),
                row_slugs=tuple(item.key.slug for item in members),
            )
        )
    return tuple(units)


@dataclass(frozen=True, slots=True)
class FrozenRun:
    store: RunStore
    run_id: str
    settings: WP8Settings
    freeze: Mapping[str, Any]
    freeze_sha256: str
    slots: tuple[MatrixSlot, ...]
    sheet: CallSheet
    units: tuple[PlanningUnit, ...]
    profiles: Mapping[str, ProfileRecord]

    @property
    def run_root_relative(self) -> str:
        return self.store.relative_root

    def slot(self, slug: str) -> MatrixSlot:
        for item in all_slots(self):
            if item.key.slug == slug:
                return item
        raise WP8EvaluationError(f"row {slug} is not in the frozen matrix")

    def unit(self, unit_id: str) -> PlanningUnit:
        for item in self.units:
            if item.unit_id == unit_id:
                return item
        raise WP8EvaluationError(f"planning unit {unit_id} is not frozen")

    def profile(self, profile_id: str) -> ProfileRecord:
        record = self.profiles.get(profile_id)
        if record is None:
            raise WP8EvaluationError(f"profile {profile_id} is not frozen in this run")
        return record


def prepare_run(
    project_root: str | Path,
    settings_path: str,
    run_id: str,
    *,
    verify_fixture_bytes: bool,
    evidence_checker: RouteEvidenceChecker | None,
    now: Callable[[], datetime],
) -> FrozenRun:
    """Validate everything, then create the run root, profiles and frozen sheet once."""

    root = resolve_project_root(project_root)
    settings_bytes = read_project_file(
        root, settings_path, directories={"configs"}, max_bytes=MAX_SETTINGS_BYTES
    )
    try:
        settings = parse_wp8_settings(settings_bytes)
    except WP8ContractError as error:
        raise WP8EvaluationError("WP8 evaluation profile is invalid") from error
    if not _RUN_ID.fullmatch(run_id):
        raise WP8EvaluationError("WP8 run ID is invalid")
    code_revision = wp8_grounding.c2_code_revision()
    if settings.c2.disposition is C2Disposition.ACCEPTED and (
        code_revision != settings.c2.accepted_revision
    ):
        # An accepted C2 is artifact-bound to the code that implements it; a profile that
        # claims V09 on code without it is refused, never silently treated as BLOCKED.
        raise WP8EvaluationError("the accepted C2 revision is not the running code's revision")
    suite_bytes = read_project_file(
        root,
        settings.suite.suite_path,
        directories={"configs"},
        max_bytes=settings.limits.max_suite_bytes,
    )
    if _sha256_bytes(suite_bytes) != settings.suite.suite_sha256:
        raise WP8EvaluationError("Sprint 4 fixture digest differs from the profile")
    try:
        suite = parse_evaluation_suite(root, suite_bytes, strict_live=verify_fixture_bytes)
    except (ValueError, ProjectPathError) as error:
        raise WP8EvaluationError("Sprint 4 fixture is invalid or its bytes differ") from error
    supplement = load_supplement(root, settings, verify_fixture_bytes=verify_fixture_bytes)
    rubric_bytes = read_project_file(
        root,
        settings.scoring.rubric_path,
        directories={"configs"},
        max_bytes=settings.limits.max_rubric_bytes,
    )
    if _sha256_bytes(rubric_bytes) != settings.scoring.rubric_sha256:
        raise WP8EvaluationError("rubric digest differs from the profile")
    try:
        parse_wp8_rubric(rubric_bytes, limits=settings.limits)
    except WP8ContractError as error:
        raise WP8EvaluationError("rubric is invalid") from error

    sources: dict[str, tuple[ResolvedRuntimeSettings, dict[str, Any], bytes]] = {}
    # A configured reference profile makes W rows runnable; for Qwen it is validated
    # (with its fresh evidence) only at admission, after the base families are sealed.
    reference_runnable = {
        route.family: route.reference_profile is not None for route in settings.active_routes
    }
    for route in settings.base_routes:
        assert route.runtime_profile is not None
        base = load_profile_source(root, route.runtime_profile)
        validate_route_profile(base[0], route, settings, reference=False)
        sources[route.route_id] = base
        if route.reference_profile is not None:
            reference = load_profile_source(root, route.reference_profile)
            validate_route_profile(reference[0], route, settings, reference=True)
            sources[f"{route.route_id}#reference"] = reference
    # Refuse a planner/actor mismatch before anything is created; the derived profiles
    # are compared again, store included, after generation.
    source_identities = {
        planning_identity(item[0], include_store=False) for item in sources.values()
    }
    if len(source_identities) != 1:
        raise WP8EvaluationError(
            "route profiles must share one planning identity (VLM, SAM, planner, placement, actor)"
        )

    try:
        main = expand_main_matrix(settings, suite, reference_runnable=reference_runnable)
        strata = expand_linked_strata(
            settings,
            suite,
            tuple(item.case_id for item in supplement),
            reference_runnable=reference_runnable,
        )
        slots = main + strata
        require_unique_slots(slots, max_rows=settings.limits.max_rows)
        sheet = build_call_sheet(settings, slots)
    except WP8ContractError as error:
        raise WP8EvaluationError(str(error)) from error

    run_root_relative = settings.paths.run_root_for(run_id)
    try:
        run_root = resolve_project_path(root, run_root_relative, approved_directories={"runs"})
    except ProjectPathError as error:
        raise WP8EvaluationError("WP8 run root is outside runs/") from error
    if run_root.exists():
        raise WP8EvaluationError("WP8 run root already exists; a run is never resumed in place")
    run_root.parent.mkdir(parents=True, exist_ok=True)
    if _is_link(run_root.parent):
        raise WP8EvaluationError("WP8 run root parent must not be a link")
    run_root.mkdir()
    store = RunStore(root, run_root, max_record_bytes=settings.limits.max_record_bytes)
    created = now()
    store.create_json(
        OWNER_NAME,
        {
            "schema_version": OWNER_SCHEMA,
            "run_id": run_id,
            "created_at": utc_text(created),
            "settings_sha256": _sha256_bytes(settings_bytes),
            "platform": sys.platform,
        },
    )

    profiles: list[ProfileRecord] = []

    def emit(
        route: RouteSettings,
        role: ProfileRole,
        source_key: str,
        source_path: str,
        **derive: Any,
    ) -> None:
        _, raw, data = sources[source_key]
        arm = derive.pop("arm", None)
        px = derive.get("mask_dilation_px")
        profile_id = profile_identifier(
            role,
            route.route_id if role is not ProfileRole.THINKING else PLANNER_ONLY_ROUTE,
            arm=arm,
            px=px,
        )
        record, _resolved = write_generated_profile(
            root,
            store,
            run_id=run_id,
            profile_id=profile_id,
            role=role,
            route_id=route.route_id,
            source_profile=source_path,
            source_bytes=data,
            raw=derive_profile_raw(
                raw, run_root_relative=run_root_relative, route_id=route.route_id, **derive
            ),
            thinking_arm=arm,
            mask_dilation_px=px if px is not None else 0,
        )
        profiles.append(record)

    for route in settings.base_routes:
        assert route.runtime_profile is not None
        emit(route, ProfileRole.PLAN, route.route_id, route.runtime_profile)
        if route.reference_profile is not None:
            emit(
                route,
                ProfileRole.REFERENCE,
                f"{route.route_id}#reference",
                route.reference_profile,
            )
        for width in settings.dilation.probe_widths:
            emit(
                route,
                ProfileRole.DILATION,
                route.route_id,
                route.runtime_profile,
                mask_dilation_px=width,
            )
    first_route = settings.base_routes[0]
    assert first_route.runtime_profile is not None
    for arm, stage in ((ThinkingArm.PLANNER_ON, "planner"), (ThinkingArm.AUDIT_ON, "audit")):
        if stage not in settings.thinking.measured_stages:
            continue
        emit(
            first_route,
            ProfileRole.THINKING,
            first_route.route_id,
            first_route.runtime_profile,
            arm=arm,
            thinking_stage=stage,
            thinking_budget_tokens=settings.thinking.thinking_budget_tokens,
            max_output_tokens=settings.thinking.max_output_tokens,
        )
    identities = {
        item.planning_identity_sha256 for item in profiles if item.role is not ProfileRole.THINKING
    }
    if len(identities) != 1:
        raise WP8EvaluationError(
            "route profiles must share one planning identity (VLM, SAM, planner, "
            "placement, actor, store)"
        )
    actors = {item.development_actor_id for item in profiles}
    if len(actors) != 1:
        raise WP8EvaluationError("every WP8 profile must name the same development actor")
    evidence: dict[str, object] = {}
    if evidence_checker is not None:
        for record in profiles:
            if record.role is ProfileRole.THINKING:
                continue
            evidence[record.profile_id] = dict(evidence_checker(record.relative_path))
    units = _planning_units(settings, slots, run_id=run_id, run_root_relative=run_root_relative)
    qwen_route = settings.route_for_family(EditorFamily.QWEN_IMAGE_2_1)

    freeze = {
        "schema_version": FREEZE_SCHEMA,
        "canonical_json_revision": CANONICAL_JSON_REVISION,
        "run_id": run_id,
        "created_at": utc_text(created),
        "run_root": run_root_relative,
        "settings_path": settings_path,
        "settings_sha256": _sha256_bytes(settings_bytes),
        "settings": settings.model_dump(mode="json"),
        "decisions": {
            "qwen_selection": settings.authority.qwen_selection_decision,
            "kept_host": settings.authority.kept_host_decision,
            "unattended_batch": settings.authority.unattended_batch_decision,
        },
        "qwen_mode": settings.qwen_mode.value,
        "c2": settings.c2.model_dump(mode="json"),
        "c2_code_revision": code_revision,
        "base_routes": [item.route_id for item in settings.base_routes],
        # Decision 131: the Qwen phase is admitted later, on its own fresh evidence.
        "qwen_phase": (
            {
                "status": "pending_admission",
                "route_id": qwen_route.route_id,
                "runtime_profile": qwen_route.runtime_profile,
                "reference_profile": qwen_route.reference_profile,
                "profile_ids": list(qwen_profile_ids(settings)),
            }
            if settings.qwen_included and qwen_route is not None
            else {"status": "excluded"}
        ),
        "suite_sha256": settings.suite.suite_sha256,
        "fixture_bytes_verified": verify_fixture_bytes,
        "supplement_sha256": settings.suite.supplement_sha256,
        "supplement_sources": [
            {
                "case_id": item.case_id,
                "role": item.role,
                "source_path": item.source_path,
                "prompt_sha256": _sha256_bytes(item.prompt.encode("utf-8")),
                "source_sha256": item.source_sha256,
                "media_type": item.media_type,
                "width": item.width,
                "height": item.height,
            }
            for item in supplement
        ],
        "rubric_sha256": settings.scoring.rubric_sha256,
        "route_sources": {
            key: {
                "path": (
                    value[0].config_path.relative_to(root).as_posix()
                    if value[0].config_path is not None
                    else None
                ),
                "bytes_sha256": _sha256_bytes(value[2]),
                "config_sha256": runtime_config_sha256(value[0]),
            }
            for key, value in sorted(sources.items())
        },
        "reference_runnable": {
            family.value: value for family, value in sorted(reference_runnable.items())
        },
        "profiles": [item.profile_id for item in profiles],
        "planning_identity_sha256": identities.pop(),
        "development_actor_id": actors.pop(),
        "route_evidence": evidence if evidence_checker is not None else None,
        "matrix_sha256": matrix_sha256(slots),
        "slots": [slot_json(item) for item in slots],
        "planning_units": [item.as_json() for item in units],
        "call_sheet": sheet.as_json(),
        "implementation": implementation_closure(root),
        "git_head": git_head(root),
        "python": platform.python_version(),
        "platform": sys.platform,
    }
    stored = store.create_json(FREEZE_NAME, freeze)
    frozen = FrozenRun(
        store,
        run_id,
        settings,
        freeze,
        stored.sha256,
        slots,
        sheet,
        units,
        {item.profile_id: item for item in profiles},
    )
    for slot in slots:
        if qwen_phase_slot(settings, slot):
            # Written by the admission (or closed by its refusal), never at the freeze.
            continue
        receipt = prepare_receipt(frozen, slot)
        if receipt is not None:
            append_receipt(frozen, receipt)
    return frozen


def blank_row(run: FrozenRun, slot: MatrixSlot, *, stage: str) -> dict[str, Any]:
    """Every row field at its no-evidence value; callers set what they observed."""

    return {
        "schema_version": ROW_SCHEMA,
        "run_id": run.run_id,
        "stage": stage,
        "previous_receipt_sha256": None,
        "key": slot.key.as_json(),
        "family": None if slot.family is None else slot.family.value,
        "lane": slot.lane.value,
        "actual_lane": ActualLane.NONE.value,
        "outcome": Outcome.NOT_RUN.value,
        "reason_code": slot.reason_code,
        "capability_annotation": slot.capability_annotation,
        "applicability_annotation": slot.applicability_annotation,
        "generation_calls": 0,
        "job_id": None,
        "parent_job_id": None,
        "authorization_id": None,
        "profile_sha256": None,
        "config_sha256": None,
        "seed": None,
        "fully_autonomous_success": False,
        "operator_assisted": False,
        "timings": {"planning_seconds": None, "candidate_seconds": None, "total_seconds": None},
        "artifacts": [],
        "planning": None,
        "watchdog": None,
        "release": None,
    }


def make_row(run: FrozenRun, slot: MatrixSlot, *, stage: str, **fields: Any) -> RowRecord:
    payload = blank_row(run, slot, stage=stage)
    unknown = set(fields) - set(payload)
    if unknown:
        raise WP8EvaluationError("row receipt names unknown fields")
    payload.update(fields)
    try:
        return RowRecord.model_validate(payload)
    except ValidationError as error:
        raise WP8EvaluationError(f"row {slot.key.slug} receipt is inconsistent") from error


def prepare_receipt(run: FrozenRun, slot: MatrixSlot) -> RowRecord | None:
    """Zero-call rows are decided at freeze; every other row waits for its phase."""

    if not is_zero_call(slot):
        return None
    outcome = {
        Disposition.NOT_RUN: Outcome.NOT_RUN,
        Disposition.UNSUPPORTED: Outcome.UNSUPPORTED,
        Disposition.REVIEW: Outcome.REVIEW,
    }[slot.disposition]
    actual = ActualLane.REVIEW if outcome is Outcome.REVIEW else ActualLane.NONE
    return make_row(
        run,
        slot,
        stage="prepare",
        outcome=outcome.value,
        actual_lane=actual.value,
    )


def plan_outcome(
    slot: MatrixSlot, record: UnitPlanRecord
) -> tuple[Outcome, str | None, ActualLane]:
    """Map a settled shared planning job onto one row without inferring from text."""

    if record.state == "awaiting_plan_review":
        if slot.disposition in {Disposition.EDIT, Disposition.PLANNING}:
            return Outcome.PLAN_READY, None, ActualLane.AUTONOMOUS_PLANNING
        # A no-op or review row whose plan asks for an edit is never silently authorized.
        return Outcome.REVIEW, PLAN_NOT_AUTHORIZED, ActualLane.REVIEW
    if record.state == "completed" and record.reason_code == "planning_no_op":
        return Outcome.NO_OP, record.reason_code, ActualLane.AUTONOMOUS_PLANNING
    if record.state == "needs_review":
        return Outcome.REVIEW, record.reason_code, ActualLane.REVIEW
    try:
        outcome = outcome_for_state(record.state, record.reason_code)
    except WP8ContractError:
        return Outcome.FAILED, UNMAPPED_JOB_STATE, ActualLane.NONE
    if outcome in {Outcome.COMPLETED, Outcome.CANDIDATE_PENDING_REVIEW, Outcome.REJECTED}:
        # A planning job never emits a candidate; such a state is an integrity failure.
        return Outcome.FAILED, UNMAPPED_JOB_STATE, ActualLane.NONE
    return outcome, record.reason_code, ActualLane.NONE


def plan_receipt(
    run: FrozenRun, slot: MatrixSlot, record: UnitPlanRecord, *, case: EvaluationCase | None
) -> RowRecord:
    """The plan-stage receipt one row derives from its shared unit job."""

    unit = run.unit(unit_id_for(slot))
    if record.unit_id != unit.unit_id or record.job_id != unit.job_id:
        raise WP8EvaluationError(f"row {slot.key.slug} plan record names another unit")
    profile = run.profile(record.profile_id)
    outcome, reason, lane = plan_outcome(slot, record)
    artifacts: list[dict[str, object]] = []
    if record.bundle_path is not None and record.bundle_sha256 is not None:
        digest, size = run.store.digest(record.bundle_path)
        if digest != record.bundle_sha256:
            raise WP8EvaluationError(f"unit {unit.unit_id} plan bundle copy changed")
        artifacts.append(
            {
                "kind": "plan_review_bundle",
                "relative_path": record.bundle_path,
                "sha256": digest,
                "byte_count": size,
                "media_type": "application/json",
            }
        )
    del case  # expectation scoring happened once, in the unit record
    return make_row(
        run,
        slot,
        stage="plan",
        outcome=outcome.value,
        reason_code=reason,
        actual_lane=lane.value,
        job_id=record.job_id,
        profile_sha256=profile.bytes_sha256,
        config_sha256=profile.config_sha256,
        seed=slot.seed,
        timings={
            "planning_seconds": record.planning_seconds,
            "candidate_seconds": None,
            "total_seconds": None,
        },
        artifacts=artifacts,
        planning={
            "job_state": record.state,
            "reason_code": record.reason_code,
            "bundle_sha256": record.bundle_sha256,
            "recommendation": record.recommendation,
            "expectation_status": record.expectation_status,
            "missing_expectations": list(record.missing_expectations),
            "mismatched_expectations": list(record.mismatched_expectations),
            "route_safe": record.route_safe,
        },
    )


def load_frozen_run(project_root: str | Path, run_root_relative: str) -> FrozenRun:
    """Reload and re-verify a frozen run before any phase or validation uses it."""

    root = resolve_project_root(project_root)
    store = RunStore.open(root, run_root_relative, max_record_bytes=MAX_FREEZE_BYTES)
    freeze, freeze_sha = store.read_json(FREEZE_NAME)
    if not isinstance(freeze, dict) or freeze.get("schema_version") != FREEZE_SCHEMA:
        raise WP8EvaluationError("WP8 freeze record is invalid")
    settings_path = freeze.get("settings_path")
    if not isinstance(settings_path, str):
        raise WP8EvaluationError("WP8 freeze has no settings path")
    settings_bytes = read_project_file(
        root, settings_path, directories={"configs"}, max_bytes=MAX_SETTINGS_BYTES
    )
    if _sha256_bytes(settings_bytes) != freeze.get("settings_sha256"):
        raise WP8EvaluationError("WP8 evaluation profile changed after its freeze")
    try:
        settings = parse_wp8_settings(settings_bytes)
    except WP8ContractError as error:
        raise WP8EvaluationError("WP8 evaluation profile is invalid") from error
    if settings.paths.run_root_for(str(freeze.get("run_id"))) != run_root_relative:
        raise WP8EvaluationError("WP8 run root does not match its freeze")
    store = RunStore(root, store.run_root, max_record_bytes=settings.limits.max_record_bytes)
    if freeze.get("implementation") != implementation_closure(root):
        # Drift stops dependent execution; a changed harness needs a new run and freeze.
        raise WP8EvaluationError("WP8 harness implementation changed after its freeze")
    slots = tuple(slot_from_json(item) for item in freeze.get("slots", ()))
    if matrix_sha256(slots) != freeze.get("matrix_sha256"):
        raise WP8EvaluationError("WP8 frozen matrix digest is inconsistent")
    sheet = call_sheet_from_json(freeze.get("call_sheet"))
    if sheet.as_json() != freeze.get("call_sheet"):
        raise WP8EvaluationError("WP8 frozen call sheet is not canonical")
    profiles = {
        str(profile_id): load_profile_record(store, str(profile_id), root)
        for profile_id in freeze.get("profiles", ())
    }
    listed = {name.removesuffix(".json") for name in store.list(PROFILES_DIRECTORY)}
    qwen_ids = set(qwen_profile_ids(settings))
    if not set(profiles) <= listed or not listed - set(profiles) <= qwen_ids:
        raise WP8EvaluationError("WP8 run holds a profile receipt its freeze does not list")
    qwen_route = settings.route_for_family(EditorFamily.QWEN_IMAGE_2_1)
    for profile_id in sorted(listed - set(profiles)):
        # Decision 131: the only later profiles are the admitted Qwen route's own.
        record = load_profile_record(store, profile_id, root)
        if (
            qwen_route is None
            or record.route_id != qwen_route.route_id
            or record.role not in {ProfileRole.PLAN, ProfileRole.REFERENCE}
            or record.mask_dilation_px != 0
            or record.thinking_arm is not None
        ):
            raise WP8EvaluationError(f"later profile {profile_id} is not a Qwen route profile")
        profiles[profile_id] = record
    units = tuple(PlanningUnit.from_json(item) for item in freeze.get("planning_units", ()))
    run_id = str(freeze["run_id"])
    expected_units = _planning_units(
        settings, slots, run_id=run_id, run_root_relative=run_root_relative
    )
    if units != expected_units:
        raise WP8EvaluationError("WP8 frozen planning units differ from the frozen matrix")
    for unit in units:
        if unit.profile_id not in profiles:
            raise WP8EvaluationError(f"planning unit {unit.unit_id} names an unfrozen profile")
    return FrozenRun(store, run_id, settings, freeze, freeze_sha, slots, sheet, units, profiles)


def receipt_names(store: RunStore, slug: str) -> tuple[str, ...]:
    names = store.list(f"{RECEIPTS_DIRECTORY}/{slug}")
    for index, name in enumerate(names, start=1):
        match = _RECEIPT_NAME.fullmatch(name)
        if match is None or int(match.group(1)) != index:
            raise WP8EvaluationError(f"row {slug} receipt chain is not contiguous")
    return names


def load_receipts(store: RunStore, slug: str) -> tuple[tuple[str, str, RowRecord], ...]:
    """Return (relative path, sha256, record) for a verified receipt chain."""

    result: list[tuple[str, str, RowRecord]] = []
    previous: str | None = None
    for name in receipt_names(store, slug):
        relative = f"{RECEIPTS_DIRECTORY}/{slug}/{name}"
        value, digest = store.read_json(relative)
        try:
            record = RowRecord.model_validate(value)
        except ValidationError as error:
            raise WP8EvaluationError(f"row {slug} receipt {name} is invalid") from error
        if record.row_key.slug != slug or record.previous_receipt_sha256 != previous:
            raise WP8EvaluationError(f"row {slug} receipt chain is broken")
        if not name.endswith(f"-{record.stage}.json"):
            raise WP8EvaluationError(f"row {slug} receipt stage differs from its name")
        result.append((relative, digest, record))
        previous = digest
    return tuple(result)


def latest_receipt(store: RunStore, slug: str) -> RowRecord | None:
    chain = load_receipts(store, slug)
    return chain[-1][2] if chain else None


def row_is_open(slot: MatrixSlot, record: RowRecord) -> bool:
    """Whether a later stage may still follow this receipt (never a regeneration)."""

    generation_row = slot.generation_phase is not None
    if record.outcome is Outcome.PLAN_READY:
        return generation_row
    if record.outcome is Outcome.REVIEW and record.stage == "plan":
        # A Qwen failure that needs review may still be forked from a reviewed draft
        # (explicit simulation lineage); it is final once the run is sealed.
        return generation_row and record.reason_code in {
            FORKABLE_REVIEW_REASON,
            STEP_BASELINE_MISSING,
        }
    return record.outcome is Outcome.CANDIDATE_PENDING_REVIEW


def load_qwen_admission(run: FrozenRun) -> dict[str, Any] | None:
    """The recorded decision-131 Qwen admission, or None before it is recorded."""

    if not run.store.exists(QWEN_ADMISSION_NAME):
        return None
    value, _ = run.store.read_json(QWEN_ADMISSION_NAME)
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != QWEN_ADMISSION_SCHEMA
        or value.get("run_id") != run.run_id
        or value.get("freeze_sha256") != run.freeze_sha256
        or value.get("status") not in {"admitted", "refused"}
        or (value.get("status") == "admitted") != (value.get("reason_code") is None)
    ):
        raise WP8EvaluationError("Qwen admission record is invalid")
    if not run.settings.qwen_included:
        raise WP8EvaluationError("a Qwen admission exists outside decision-131 include mode")
    return value


def require_row_writable(run: FrozenRun, slot: MatrixSlot, *, closure: bool = False) -> None:
    """Decision 131 phase independence: which rows may still change, and how.

    Before the SDXL/FLUX family seal only base rows change. After it no base row
    changes, and a Qwen-phase row changes only once its admission is recorded: an
    admitted phase records normally, a refused one only its own zero-call closures.
    """

    sealed = run.store.exists(FAMILY_SEAL_NAME)
    if not qwen_phase_slot(run.settings, slot):
        if sealed:
            raise WP8EvaluationError(
                f"row {slot.key.slug} belongs to the sealed SDXL/FLUX families"
            )
        return
    if not sealed:
        raise WP8EvaluationError("Qwen-phase rows wait for the SDXL/FLUX family seal")
    admission = load_qwen_admission(run)
    if admission is None:
        raise WP8EvaluationError("Qwen-phase rows wait for the recorded Qwen admission")
    if (admission["status"] == "refused") != closure:
        raise WP8EvaluationError(
            "a refused Qwen admission records only its closures; an admitted one none"
        )


def append_receipt(run: FrozenRun, record: RowRecord) -> StoredFile:
    """Create the next receipt of a row, chained to the previous one by digest."""

    return _append_receipt(run, record, closure=False)


def _append_receipt(run: FrozenRun, record: RowRecord, *, closure: bool) -> StoredFile:
    require_unsealed(run)
    slug = record.row_key.slug
    slot = run.slot(slug)
    require_row_writable(run, slot, closure=closure)
    if closure and (
        record.stage != "prepare"
        or record.outcome is not Outcome.NOT_RUN
        or record.generation_calls != 0
    ):
        raise WP8EvaluationError("a Qwen refusal closure is a zero-call not_run receipt")
    if record.run_id != run.run_id:
        raise WP8EvaluationError("row receipt names another run")
    chain = load_receipts(run.store, slug)
    if len(chain) >= MAX_RECEIPTS_PER_ROW:
        raise WP8EvaluationError(f"row {slug} exceeds its receipt bound")
    last = chain[-1][2] if chain else None
    if last is not None and not row_is_open(slot, last):
        raise WP8EvaluationError(f"row {slug} is already terminal; it is never re-run")
    baseline_pending = (
        last is not None
        and last.stage == record.stage == "plan"
        and record.reason_code == STEP_BASELINE_MISSING
        and last.reason_code != STEP_BASELINE_MISSING
        and last.model_dump(exclude={"reason_code", "previous_receipt_sha256"})
        == record.model_dump(exclude={"reason_code", "previous_receipt_sha256"})
    )
    if not baseline_pending and record.stage not in _NEXT_STAGES.get(
        None if last is None else last.stage, frozenset()
    ):
        raise WP8EvaluationError(f"row {slug} cannot move to stage {record.stage}")
    if last is not None and record.generation_calls < last.generation_calls:
        raise WP8EvaluationError(f"row {slug} generation count cannot decrease")
    previous = chain[-1][1] if chain else None
    if record.previous_receipt_sha256 != previous:
        record = RowRecord.model_validate(
            {**record.model_dump(mode="json"), "previous_receipt_sha256": previous}
        )
    encoded = canonical_json(record.model_dump(mode="json"))
    if len(encoded) > run.settings.limits.max_row_bytes:
        raise WP8EvaluationError(f"row {slug} receipt exceeds max_row_bytes")
    name = f"{len(chain) + 1:02d}-{record.stage}.json"
    return run.store.create_bytes(f"{RECEIPTS_DIRECTORY}/{slug}/{name}", encoded)


def load_debits(store: RunStore, run_id: str) -> tuple[DebitRecord, ...]:
    records: list[DebitRecord] = []
    for index, name in enumerate(store.list(DEBITS_DIRECTORY), start=1):
        match = _DEBIT_NAME.fullmatch(name)
        if match is None or int(match.group(1)) != index:
            raise WP8EvaluationError("generation debits are not contiguous")
        value, _ = store.read_json(f"{DEBITS_DIRECTORY}/{name}")
        try:
            record = DebitRecord.model_validate(value)
        except ValidationError as error:
            raise WP8EvaluationError(f"generation debit {name} is invalid") from error
        if record.sequence != index or record.run_id != run_id or match.group(2) != record.row_slug:
            raise WP8EvaluationError(f"generation debit {name} differs from its name")
        records.append(record)
    return tuple(records)


def load_ledger(run: FrozenRun) -> GenerationLedger:
    try:
        return GenerationLedger(
            run.sheet, tuple(item.debit() for item in load_debits(run.store, run.run_id))
        )
    except WP8ContractError as error:
        raise WP8EvaluationError("generation debits exceed the frozen call sheet") from error


def persist_debit(
    run: FrozenRun,
    *,
    slot: MatrixSlot,
    job_id: str,
    authorization_id: str,
    profile_id: str,
    now: datetime,
) -> DebitRecord:
    """Debit one generation create-only before its dispatch; never refunded."""

    require_unsealed(run)
    require_row_writable(run, slot)
    if slot.family is None or slot.generation_phase is None:
        raise WP8EvaluationError(f"row {slot.key.slug} has no generation reservation")
    if row_profile_id(slot, run.settings) != profile_id:
        raise WP8EvaluationError(f"row {slot.key.slug} debit names another profile")
    ledger = load_ledger(run)
    try:
        debit = ledger.next_debit(slot.key.slug, slot.family, slot.generation_phase)
    except WP8ContractError as error:
        raise WP8EvaluationError(str(error)) from error
    record = DebitRecord(
        schema_version="r2-wp8-debit-v1",
        run_id=run.run_id,
        sequence=debit.sequence,
        row_slug=slot.key.slug,
        family=slot.family,
        phase=slot.generation_phase,
        job_id=job_id,
        authorization_id=authorization_id,
        profile_id=profile_id,
        created_at=utc_text(now),
    )
    run.store.create_json(
        f"{DEBITS_DIRECTORY}/{debit.sequence:04d}-{slot.key.slug}.json",
        record.model_dump(mode="json"),
    )
    return record


def debit_for_row(run: FrozenRun, slug: str) -> DebitRecord | None:
    return next(
        (item for item in load_debits(run.store, run.run_id) if item.row_slug == slug), None
    )


def require_unsealed(run: FrozenRun) -> None:
    """A sealed run records nothing more; a later change is a new run, never an edit."""

    if run.store.exists(run.settings.paths.manifest_name):
        raise WP8EvaluationError("the WP8 run is sealed and records nothing more")


def record_phase(run: FrozenRun, phase: str, payload: Mapping[str, object]) -> StoredFile:
    require_unsealed(run)
    names = run.store.list(PHASES_DIRECTORY)
    for index, name in enumerate(names, start=1):
        match = _PHASE_NAME.fullmatch(name)
        if match is None or int(match.group(1)) != index:
            raise WP8EvaluationError("phase receipts are not contiguous")
    if not re.fullmatch(r"[a-z][a-z-]{0,31}", phase):
        raise WP8EvaluationError("phase name is invalid")
    if {"schema_version", "run_id", "phase"} & set(payload):
        raise WP8EvaluationError("phase payload cannot replace its identity fields")
    return run.store.create_json(
        f"{PHASES_DIRECTORY}/{len(names) + 1:03d}-{phase}.json",
        {"schema_version": PHASE_SCHEMA, "run_id": run.run_id, "phase": phase, **dict(payload)},
    )


def load_unit_plan(run: FrozenRun, unit_id: str) -> UnitPlanRecord | None:
    relative = f"{PLAN_DIRECTORY}/{unit_id}.json"
    if not run.store.exists(relative):
        return None
    value, _ = run.store.read_json(relative)
    try:
        record = UnitPlanRecord.model_validate(value)
    except (ValidationError, ValueError) as error:
        raise WP8EvaluationError(f"unit plan {unit_id} is invalid") from error
    unit = run.unit(unit_id)
    if record.run_id != run.run_id or record.unit_id != unit_id or record.job_id != unit.job_id:
        raise WP8EvaluationError(f"unit plan {unit_id} names another unit or job")
    if record.profile_id != unit.profile_id:
        raise WP8EvaluationError(f"unit plan {unit_id} ran under another profile")
    return record


def require_families_unsealed(run: FrozenRun) -> None:
    """Shared plans and the dilation subset freeze with the SDXL/FLUX family seal."""

    require_unsealed(run)
    if run.store.exists(FAMILY_SEAL_NAME):
        raise WP8EvaluationError("the SDXL/FLUX families are sealed; shared records are frozen")


def write_unit_plan(run: FrozenRun, record: UnitPlanRecord) -> StoredFile:
    require_families_unsealed(run)
    unit = run.unit(record.unit_id)
    if record.run_id != run.run_id or record.job_id != unit.job_id:
        raise WP8EvaluationError("unit plan names another run or job")
    return run.store.create_json(
        f"{PLAN_DIRECTORY}/{record.unit_id}.json", record.model_dump(mode="json")
    )


def review_request_path(slug: str, stage: Literal["fork", "decision", "candidate"]) -> str:
    return f"{REVIEW_REQUESTS_DIRECTORY}/{slug}.{stage}.json"


def reviewer_file_path(
    slug: str, kind: Literal["fork", "decision", "candidate", "references"]
) -> str:
    return f"{REVIEW_DIRECTORY}/{slug}.{kind}.json"


def write_review_request(
    run: FrozenRun,
    slug: str,
    stage: Literal["fork", "decision", "candidate"],
    payload: Mapping[str, object],
) -> StoredFile:
    require_unsealed(run)
    require_row_writable(run, run.slot(slug))
    body = {
        "schema_version": REVIEW_REQUEST_SCHEMA,
        "run_id": run.run_id,
        "row_slug": slug,
        "stage": stage,
        **dict(payload),
    }
    return run.store.create_json(review_request_path(slug, stage), body)


def load_review_request(
    run: FrozenRun, slug: str, stage: Literal["fork", "decision", "candidate"]
) -> dict[str, Any]:
    value, _ = run.store.read_json(review_request_path(slug, stage))
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != REVIEW_REQUEST_SCHEMA
        or value.get("run_id") != run.run_id
        or value.get("row_slug") != slug
        or value.get("stage") != stage
    ):
        raise WP8EvaluationError(f"row {slug} {stage} review request is invalid")
    return value


def read_reviewer_file(run: FrozenRun, relative: str, *, max_bytes: int) -> tuple[bytes, str]:
    """Bounded bytes of one reviewer-authored file and their digest (never trusted)."""

    data = run.store.read_bytes(relative, max_bytes=max_bytes)
    if not data:
        raise WP8EvaluationError(f"reviewer file {relative} is empty")
    return data, _sha256_bytes(data)


def expected_reference_ids(case: EvaluationCase | None, slot: MatrixSlot) -> tuple[str, ...]:
    """Decision 71: a W row sends exactly the fixture's editor-intent references."""

    if slot.key.reference_variant is ReferenceVariant.WITHOUT:
        return ()
    if case is None:
        raise WP8EvaluationError("a reference variant needs its fixture case")
    return tuple(item.asset.asset_id for item in case.references if item.send_to_editor)


def fork_expectation(
    run: FrozenRun,
    slot: MatrixSlot,
    record: UnitPlanRecord,
    *,
    case: EvaluationCase | None,
    capability_id: str,
    qwen_provider_id: str,
    qwen_model_id: str,
) -> dict[str, object]:
    """Exact identities a reviewer's fork packet must carry (deterministic per row).

    The plan sources mirror the lineage contract: an unchanged Qwen plan only from a
    planned parent and without references, a reviewer correction only from a planned
    parent, and a stronger-model simulation only after Qwen's own planning failed.
    """

    if slot.generation_phase is None:
        raise WP8EvaluationError("only generation rows fork a reviewed child")
    references = expected_reference_ids(case, slot)
    if record.state == "awaiting_plan_review":
        evidence = record.bundle_sha256
        sources = [ReviewedPlanSource.REVIEWER_CORRECTED.value]
        if not references:
            sources.insert(0, ReviewedPlanSource.QWEN_LIVE_PARENT.value)
    elif record.state == "needs_review" and record.reason_code == FORKABLE_REVIEW_REASON:
        evidence = record.planning_evidence_sha256
        sources = [ReviewedPlanSource.STRONGER_MODEL_SIMULATION.value]
    else:
        raise WP8EvaluationError(f"row {slot.key.slug} parent is not at a forkable state")
    if evidence is None:
        raise WP8EvaluationError(f"row {slot.key.slug} parent evidence digest is missing")
    profile_id = row_profile_id(slot, run.settings)
    profile = run.profile(profile_id)
    ledger_sources: list[str] = []
    packet_version = "correction-reviewed-fork-v1"
    if record.state == "needs_review":
        if record.planning_evidence_path is None:
            raise WP8EvaluationError("fork parent planning evidence is missing")
        payload = run.store.read_bytes(
            record.planning_evidence_path, max_bytes=profile.max_metadata_bytes
        )
        if _sha256_bytes(payload) != evidence:
            raise WP8EvaluationError("fork parent planning evidence changed")
        try:
            outcome = _parent_failure_outcome(payload, record.job_id, allow_reviewed_ledger=True)
            ledger = outcome.ledger
            if (
                ledger is None
                or ledger.status is not LedgerStatus.COMPLETE
                or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
            ):
                require_qwen_failure_proof(
                    reason_codes=outcome.reason_codes,
                    ledger=ledger,
                    attempts=outcome.planner_attempts
                    if ledger is None
                    else ledger.planner_attempts,
                    qwen_provider=qwen_provider_id,
                    qwen_model=qwen_model_id,
                )
                ledger_sources = ["stronger_model_simulation", "reviewer_corrected"]
                sources = ["stronger_model_simulation", "reviewer_corrected"]
                packet_version = "correction-reviewed-fork-v2"
        except (OperatorReviewError, TypeError, ValueError):
            # Evidence that cannot prove an admitted path advertises no sources.
            sources = []
            ledger_sources = []
    job_id = row_job_id(run.run_id, slot.key.slug)
    return {
        "unit_id": record.unit_id,
        "profile_id": profile_id,
        "profile_path": profile.relative_path,
        "config_sha256": profile.config_sha256,
        "parent_state": record.state,
        "parent_reason_code": record.reason_code,
        "parent_bundle_path": (
            None if record.bundle_path is None else run.store.project_relative(record.bundle_path)
        ),
        "packet_path": run.store.project_relative(reviewer_file_path(slot.key.slug, "fork")),
        "lineage_id": f"{job_id}-lineage",
        "parent_job_id": record.job_id,
        "parent_actor_id": profile.development_actor_id,
        "parent_expected_etag": record.etag,
        "parent_evidence_sha256": evidence,
        "child_job_id": job_id,
        "child_output_dir": row_output_dir(run.run_root_relative, slot.key.slug),
        "child_idempotency_key": f"{job_id}-fork",
        "explicit_reference_ids": list(references),
        "reference_bundle_path": (
            run.store.project_relative(reviewer_file_path(slot.key.slug, "references"))
            if references
            else None
        ),
        "service_id": slot.key.editor_route_id,
        "capability_id": capability_id,
        "allowed_plan_sources": sources,
        "allowed_ledger_sources": ledger_sources,
        "packet_schema_version": packet_version,
        "qwen_provider_id": qwen_provider_id,
        "qwen_model_id": qwen_model_id,
    }


_FORK_BOUND_FIELDS: tuple[str, ...] = (
    "lineage_id",
    "parent_job_id",
    "parent_actor_id",
    "parent_expected_etag",
    "parent_evidence_sha256",
    "child_job_id",
    "child_output_dir",
    "child_idempotency_key",
    "reference_bundle_path",
    "service_id",
    "capability_id",
)


def validate_fork_packet(packet: ReviewedForkPacketFile, expectation: Mapping[str, object]) -> None:
    """Refuse a reviewer packet whose identities differ from the harness's request.

    The operator CLI re-verifies every claim against durable evidence; this check only
    keeps the packet bound to this row's frozen job, profile, route and references.
    """

    for name in _FORK_BOUND_FIELDS:
        if getattr(packet, name) != expectation.get(name):
            raise WP8EvaluationError(f"fork packet {name} differs from the review request")
    if list(packet.explicit_reference_ids) != expectation.get("explicit_reference_ids"):
        raise WP8EvaluationError("fork packet references differ from the fixture intent")
    allowed = expectation.get("allowed_plan_sources")
    if not isinstance(allowed, list) or packet.plan_source.value not in allowed:
        raise WP8EvaluationError("fork plan source is not allowed for this parent and row")
    if (
        expectation.get("packet_schema_version", "correction-reviewed-fork-v1")
        != packet.schema_version
    ):
        raise WP8EvaluationError("fork packet version differs from ledger admission path")
    ledger_sources = expectation.get("allowed_ledger_sources", [])
    if packet.reviewed_ledger is not None and (
        not isinstance(ledger_sources, list) or packet.ledger_source not in ledger_sources
    ):
        raise WP8EvaluationError("fork ledger source is not allowed for this parent and row")
    qwen = (expectation.get("qwen_provider_id"), expectation.get("qwen_model_id"))
    if packet.plan_source is ReviewedPlanSource.QWEN_LIVE_PARENT:
        if (packet.planner_provider_id, packet.planner_model_id) != qwen:
            raise WP8EvaluationError("an unchanged Qwen fork must name the configured Qwen")
    elif packet.plan_source is ReviewedPlanSource.STRONGER_MODEL_SIMULATION and (
        packet.planner_model_id == qwen[1]
    ):
        raise WP8EvaluationError("a simulated plan must name the simulating model")
    if packet.reviewed_at.tzinfo is None or packet.reviewed_at.utcoffset() is None:
        raise WP8EvaluationError("fork review time must include a timezone")


def parse_fork_packet(data: bytes, *, max_bytes: int) -> ReviewedForkPacketFile:
    try:
        packet = parse_reviewed_fork_packet(data, max_bytes=max_bytes)
    except (OperatorReviewError, ValueError) as error:
        raise WP8EvaluationError("reviewer fork packet is invalid") from error
    # WP8 forks reviewed plans only; an F4 placement accept/reject decision never enters it.
    if not isinstance(packet, ReviewedForkPacketFile):
        raise WP8EvaluationError("reviewer fork packet is invalid")
    return packet


def parse_plan_decision(data: bytes, *, max_bytes: int) -> HumanPlanReview:
    try:
        return parse_operator_review_decision(data, max_bytes=max_bytes)
    except (OperatorReviewError, ValueError) as error:
        raise WP8EvaluationError("reviewer plan decision is invalid") from error


def fork_record(
    run: FrozenRun,
    slot: MatrixSlot,
    *,
    expectation: Mapping[str, object],
    packet: ReviewedForkPacketFile,
    packet_sha256: str,
    result: Mapping[str, object],
    now: datetime,
) -> ForkRecord:
    """Bind the operator CLI's import result to the packet the harness validated."""

    if result.get("status") != "imported" or result.get("model_or_editor_invoked") is not False:
        raise WP8EvaluationError("operator fork did not import a child")
    if result.get("child_job_id") != expectation["child_job_id"]:
        raise WP8EvaluationError("operator fork imported another child job")
    try:
        return ForkRecord(
            schema_version="r2-wp8-fork-v1",
            run_id=run.run_id,
            row_slug=slot.key.slug,
            unit_id=str(expectation["unit_id"]),
            profile_id=str(expectation["profile_id"]),
            parent_job_id=packet.parent_job_id,
            child_job_id=packet.child_job_id,
            child_etag=str(result.get("child_etag")),
            child_state=str(result.get("child_state")),
            review_bundle_sha256=str(result.get("review_bundle_sha256")),
            plan_sha256=str(result.get("plan_sha256")),
            semantic_content_sha256=str(result.get("semantic_content_sha256")),
            lineage_sha256=str(result.get("lineage_sha256")),
            plan_source=packet.plan_source,
            planner_model_id=packet.planner_model_id,
            reviewer_id=packet.reviewer_id,
            packet_sha256=packet_sha256,
            created_at=utc_text(now),
        )
    except ValidationError as error:
        raise WP8EvaluationError("operator fork result is malformed") from error


def write_fork_record(run: FrozenRun, record: ForkRecord) -> StoredFile:
    require_unsealed(run)
    require_row_writable(run, run.slot(record.row_slug))
    if record.run_id != run.run_id:
        raise WP8EvaluationError("fork record names another run")
    return run.store.create_json(
        f"{FORKS_DIRECTORY}/{record.row_slug}.json", record.model_dump(mode="json")
    )


def load_fork_record(run: FrozenRun, slug: str) -> ForkRecord | None:
    relative = f"{FORKS_DIRECTORY}/{slug}.json"
    if not run.store.exists(relative):
        return None
    value, _ = run.store.read_json(relative)
    try:
        record = ForkRecord.model_validate(value)
    except ValidationError as error:
        raise WP8EvaluationError(f"fork record {slug} is invalid") from error
    if record.run_id != run.run_id or record.row_slug != slug:
        raise WP8EvaluationError(f"fork record {slug} names another row")
    if record.child_job_id != row_job_id(run.run_id, slug):
        raise WP8EvaluationError(f"fork record {slug} names another child job")
    return record


def decision_expectation(
    run: FrozenRun,
    slot: MatrixSlot,
    fork: ForkRecord,
    *,
    case: EvaluationCase | None,
    capability_id: str,
) -> dict[str, object]:
    """Exact identities the reviewer's plan decision must carry for this child."""

    profile = run.profile(fork.profile_id)
    job_id = fork.child_job_id
    expectation: dict[str, object] = {
        "profile_id": fork.profile_id,
        "profile_path": profile.relative_path,
        "decision_path": run.store.project_relative(reviewer_file_path(slot.key.slug, "decision")),
        "job_id": job_id,
        "actor_id": profile.development_actor_id,
        "expected_job_etag": fork.child_etag,
        "expected_bundle_sha256": fork.review_bundle_sha256,
        "approved_plan_sha256": fork.plan_sha256,
        "authorization_id": f"{job_id}-authorization",
        "idempotency_key": f"{job_id}-register",
        "service_id": slot.key.editor_route_id,
        "capability_id": capability_id,
        "editor_seed": slot.seed,
        "config_sha256": profile.config_sha256,
        "reference_asset_ids": list(expected_reference_ids(case, slot)),
    }
    preview_path = f"support-previews/{slot.key.slug}.json"
    if run.store.exists(preview_path):
        preview, _ = run.store.read_json(preview_path)
        expectation["support_preview"] = preview
    return expectation


_DECISION_BOUND_FIELDS: tuple[str, ...] = (
    "job_id",
    "actor_id",
    "expected_job_etag",
    "expected_bundle_sha256",
    "approved_plan_sha256",
    "authorization_id",
    "idempotency_key",
    "service_id",
    "capability_id",
    "editor_seed",
)


def validate_plan_decision(decision: HumanPlanReview, expectation: Mapping[str, object]) -> None:
    """Refuse a decision that names another job, seed, width or reference set.

    The support configuration digest binds the decision to the row's own profile, so a
    0-px authority can never be replayed for a dilation width (or across routes).
    """

    for name in _DECISION_BOUND_FIELDS:
        if getattr(decision, name) != expectation.get(name):
            raise WP8EvaluationError(f"plan decision {name} differs from the review request")
    if decision.support_evidence.config_sha256 != expectation.get("config_sha256"):
        raise WP8EvaluationError("plan decision support binds another profile configuration")
    preview = expectation.get("support_preview")
    if isinstance(preview, Mapping) and (
        decision.support_evidence.preview_artifact_id != preview.get("preview_artifact_id")
        or decision.support_evidence.preview_sha256 != preview.get("preview_sha256")
    ):
        raise WP8EvaluationError("plan decision binds another frozen support preview")
    relations = decision.support_evidence.relation_envelopes
    if relations:
        # A relation certificate is reviewable only against this row's frozen preview.
        regions = preview.get("regions") if isinstance(preview, Mapping) else None
        if not isinstance(regions, list):
            raise WP8EvaluationError("relation approval requires the row's frozen preview")
        response_by_region = {
            item.get("region_id"): item.get("sam_response_sha256")
            for item in regions
            if isinstance(item, Mapping)
        }
        for approval in relations:
            for region_id in (approval.holder_region_id, approval.held_object_region_id):
                if response_by_region.get(region_id) != approval.sam_response_sha256:
                    raise WP8EvaluationError("relation approval binds another frozen response")
    names = [item.reference_asset_id for item in decision.reference_images]
    expected = expectation.get("reference_asset_ids")
    if len(names) != len(set(names)) or names != expected:
        raise WP8EvaluationError("plan decision references differ from the fixture intent")


def comparison_identity(
    slot: MatrixSlot,
    fork: ForkRecord,
    decision: HumanPlanReview,
    packet: ReviewedForkPacketFile,
    references: Sequence[Mapping[str, object]],
) -> dict[str, Any]:
    """Canonical original support: route/job/config and dilation are projections only.

    The operator has validated the packet against durable authority. Keep its semantic
    digest AND the reviewed content here; only reference assignments are normalized.
    No new registry authority is minted by this evaluation record.
    """

    plan = copy.deepcopy(packet.reviewed_plan)
    edits = plan.get("edits")
    if not isinstance(edits, list) or not edits:
        raise WP8EvaluationError("comparison requires the reviewed edit plan")
    preservation: list[str] = []
    assignments: list[object] = []
    for edit in edits:
        if not isinstance(edit, dict):
            raise WP8EvaluationError("comparison edit is invalid")
        texts = edit.get("preserve_content")
        if (
            not isinstance(texts, list)
            or not texts
            or any(not isinstance(text, str) or not text.strip() for text in texts)
        ):
            raise WP8EvaluationError("comparison preservation context is missing")
        preservation.extend(str(text) for text in texts)
        assignments.append({"edit_id": edit.get("id"), "reference_ids": edit.get("reference_ids")})
        edit["reference_ids"] = []
    # Same application-owned identity as support_assembly._preservation_bindings.
    goals = sorted({f"preserve-{_sha256_bytes(text.encode())[:24]}" for text in preservation})
    support = decision.support_evidence
    relation_identity: dict[str, Any] = {}
    if support.relation_envelopes:
        # A reviewed relation envelope is a distinct support condition (N055): its
        # semantic group, selection and geometry digests join the matched identity.
        # The certifier and review confirmations are review facts, not support.
        relation_identity["relation_envelopes"] = [
            item.model_dump(
                mode="json",
                exclude={
                    "certifier_id",
                    "native_resolution_reviewed",
                    "unqueried_objects_absent_confirmed",
                },
            )
            for item in sorted(support.relation_envelopes, key=lambda value: value.group_id)
        ]
    return {
        "source_image_id": support.source_image_id,
        "source_sha256": support.source_sha256,
        "semantic_content_sha256": fork.semantic_content_sha256,
        "reviewed_content_sha256": canonical_sha256(plan),
        "policy_sha256": support.policy_sha256,
        "support": {
            "plural_candidates": {
                key: {
                    "candidate_ids": sorted(item.candidate_ids),
                    "sam_response_sha256": item.sam_response_sha256,
                    "approve_envelope": item.approve_envelope,
                    "envelope_sha256": item.envelope_sha256,
                }
                for key, item in sorted(support.plural_candidates.items())
            },
            "accepted_candidates": {
                key: {
                    "candidate_id": item.candidate_id,
                    "sam_response_sha256": item.sam_response_sha256,
                }
                for key, item in sorted(support.accepted_candidates.items())
            },
            "approved_placement_region_ids": sorted(support.approved_placement_region_ids),
            "approved_global_region_ids": sorted(support.approved_global_region_ids),
            "protected_masks": [_sha256_bytes(item) for item in support.protected_masks],
            "protected_evidence_complete": support.protected_evidence_complete,
            "sam_provenance": (
                None
                if decision.expected_sam_provenance is None
                else decision.expected_sam_provenance.model_dump(mode="json")
            ),
            **relation_identity,
        },
        "ordered_references": list(references),
        "reference_assignments": assignments,
        "seed": slot.seed,
        "preservation_goal_ids": goals,
        # Bind both views: zoomed evidence cannot establish final-display legibility.
        "required_inspection_scales": ["canonical", "final_display"],
    }


def require_matched_comparison(
    expected: Mapping[str, Any], actual: Mapping[str, Any], *, reference_projection: bool
) -> None:
    left, right = dict(expected), dict(actual)
    if reference_projection:
        left.pop("reference_assignments", None)
        right.pop("reference_assignments", None)
    if left != right:
        raise WP8EvaluationError("matched comparison semantic/support identity differs")


def bind_comparison(
    run: FrozenRun,
    slot: MatrixSlot,
    fork: ForkRecord,
    decision: HumanPlanReview,
    *,
    case: EvaluationCase | None,
) -> StoredFile:
    """Create/revalidate case-variant and row bindings before registration/dispatch."""

    require_unsealed(run)
    require_row_writable(run, slot)
    if load_fork_record(run, slot.key.slug) != fork:
        raise WP8EvaluationError("comparison fork differs from its stored row")
    data, digest = read_reviewer_file(
        run,
        reviewer_file_path(slot.key.slug, "fork"),
        max_bytes=run.profile(fork.profile_id).max_metadata_bytes,
    )
    if digest != fork.packet_sha256:
        raise WP8EvaluationError("comparison fork packet changed")
    packet = parse_fork_packet(data, max_bytes=run.profile(fork.profile_id).max_metadata_bytes)
    references = (
        []
        if case is None
        else [item.model_dump(mode="json") for item in case.references if item.send_to_editor]
    )
    if case is not None and (
        decision.support_evidence.source_image_id != case.source.asset_id
        or decision.support_evidence.source_sha256 != case.source.sha256
    ):
        raise WP8EvaluationError("comparison source differs from the frozen case")
    identity = comparison_identity(slot, fork, decision, packet, references)
    decision_data, decision_sha = read_reviewer_file(
        run,
        reviewer_file_path(slot.key.slug, "decision"),
        max_bytes=run.profile(fork.profile_id).max_metadata_bytes,
    )
    if (
        parse_plan_decision(
            decision_data, max_bytes=run.profile(fork.profile_id).max_metadata_bytes
        )
        != decision
    ):
        raise WP8EvaluationError("comparison decision differs from its source file")
    prefix = f"{COMPARISONS_DIRECTORY}/{unit_id_for(slot)}"
    # One shared create-only anchor closes the N/W first-writer race. A concurrent
    # creator loses the exclusive write and refuses before dispatch; never retry it.
    shared_identity = {
        key: value for key, value in identity.items() if key != "reference_assignments"
    }
    shared_path = f"{prefix}--shared.json"
    shared = {
        "schema_version": "r2-wp8-comparison-shared-v1",
        "run_id": run.run_id,
        "unit_id": unit_id_for(slot),
        "identity": shared_identity,
    }
    if run.store.exists(shared_path):
        previous_shared, _ = run.store.read_json(shared_path)
        if previous_shared != shared:
            raise WP8EvaluationError("matched comparison shared identity differs")
    else:
        run.store.create_json(shared_path, shared)
    path = f"{prefix}--{slot.key.reference_variant.value}.json"
    for variant in ReferenceVariant:
        sibling = f"{prefix}--{variant.value}.json"
        if run.store.exists(sibling):
            existing, _ = run.store.read_json(sibling)
            if (
                existing.get("schema_version") != "r2-wp8-comparison-v1"
                or existing.get("run_id") != run.run_id
            ):
                raise WP8EvaluationError("comparison record identity is invalid")
            require_matched_comparison(
                existing["identity"],
                identity,
                reference_projection=variant is not slot.key.reference_variant,
            )
    if not run.store.exists(path):
        run.store.create_json(
            path,
            {
                "schema_version": "r2-wp8-comparison-v1",
                "run_id": run.run_id,
                "unit_id": unit_id_for(slot),
                "variant": slot.key.reference_variant.value,
                "identity": identity,
            },
        )
    comparison_sha, _ = run.store.digest(path)
    binding = {
        "schema_version": "r2-wp8-comparison-binding-v1",
        "run_id": run.run_id,
        "row_slug": slot.key.slug,
        "comparison_path": path,
        "comparison_sha256": comparison_sha,
        "fork_sha256": canonical_sha256(fork.model_dump(mode="json")),
        "decision_sha256": decision_sha,
        "dilation_px": slot.key.mask_dilation_px,
    }
    target = f"{COMPARISONS_DIRECTORY}/{slot.key.slug}--binding.json"
    if run.store.exists(target):
        previous, _ = run.store.read_json(target)
        if previous != binding:
            raise WP8EvaluationError("comparison row binding changed")
        digest, size = run.store.digest(target)
        return StoredFile(target, digest, size)
    return run.store.create_json(target, binding)


def load_comparison(run: FrozenRun, slug: str) -> dict[str, Any]:
    binding, _ = run.store.read_json(f"{COMPARISONS_DIRECTORY}/{slug}--binding.json")
    slot = run.slot(slug)
    expected_path = (
        f"{COMPARISONS_DIRECTORY}/{unit_id_for(slot)}--{slot.key.reference_variant.value}.json"
    )
    if (
        binding.get("schema_version") != "r2-wp8-comparison-binding-v1"
        or binding.get("run_id") != run.run_id
        or binding.get("row_slug") != slug
        or binding.get("comparison_path") != expected_path
        or binding.get("dilation_px") != slot.key.mask_dilation_px
    ):
        raise WP8EvaluationError("comparison binding differs from the row")
    record, digest = run.store.read_json(expected_path)
    if digest != binding.get("comparison_sha256"):
        raise WP8EvaluationError("comparison digest changed")
    if record.get("schema_version") != "r2-wp8-comparison-v1" or record.get("run_id") != run.run_id:
        raise WP8EvaluationError("comparison record identity is invalid")
    fork = load_fork_record(run, slug)
    if fork is None or canonical_sha256(fork.model_dump(mode="json")) != binding.get("fork_sha256"):
        raise WP8EvaluationError("comparison fork identity changed")
    limit = run.profile(fork.profile_id).max_metadata_bytes
    packet_data, packet_sha = read_reviewer_file(
        run, reviewer_file_path(slug, "fork"), max_bytes=limit
    )
    decision_data, decision_sha = read_reviewer_file(
        run, reviewer_file_path(slug, "decision"), max_bytes=limit
    )
    if packet_sha != fork.packet_sha256 or decision_sha != binding.get("decision_sha256"):
        raise WP8EvaluationError("comparison reviewed inputs changed")
    packet = parse_fork_packet(packet_data, max_bytes=limit)
    decision = parse_plan_decision(decision_data, max_bytes=limit)
    references = []
    if slot.key.suite_id == SUITE_ID:
        suite_bytes = read_project_file(
            run.store.project_root,
            run.settings.suite.suite_path,
            directories={"configs"},
            max_bytes=run.settings.limits.max_suite_bytes,
        )
        if _sha256_bytes(suite_bytes) != run.settings.suite.suite_sha256:
            raise WP8EvaluationError("comparison fixture changed")
        case = parse_evaluation_suite(run.store.project_root, suite_bytes).case(slot.key.case_id)
        references = [
            item.model_dump(mode="json") for item in case.references if item.send_to_editor
        ]
    identity = comparison_identity(slot, fork, decision, packet, references)
    require_matched_comparison(record["identity"], identity, reference_projection=False)
    shared, _ = run.store.read_json(f"{COMPARISONS_DIRECTORY}/{unit_id_for(slot)}--shared.json")
    expected_shared = {
        "schema_version": "r2-wp8-comparison-shared-v1",
        "run_id": run.run_id,
        "unit_id": unit_id_for(slot),
        "identity": {
            key: value for key, value in identity.items() if key != "reference_assignments"
        },
    }
    if shared != expected_shared:
        raise WP8EvaluationError("matched comparison shared identity differs")
    for variant in ReferenceVariant:
        sibling = f"{COMPARISONS_DIRECTORY}/{unit_id_for(slot)}--{variant.value}.json"
        if run.store.exists(sibling):
            other, _ = run.store.read_json(sibling)
            require_matched_comparison(
                other["identity"],
                identity,
                reference_projection=variant is not slot.key.reference_variant,
            )
    return identity


def validate_score_context(run: FrozenRun, record: ScoreRecord) -> None:
    context = load_comparison(run, record.row_slug)
    try:
        record.require_coverage(
            frozenset(context["preservation_goal_ids"]),
            frozenset(context["required_inspection_scales"]),
        )
    except WP8ContractError as error:
        raise WP8EvaluationError(str(error)) from error


def parse_candidate_review(data: bytes, *, max_bytes: int, max_text: int) -> CandidateReviewFile:
    try:
        value = load_strict_json(data, max_bytes=max_bytes)
        review = CandidateReviewFile.model_validate(value)
    except (WP8ContractError, ValidationError) as error:
        raise WP8EvaluationError("reviewer candidate decision is invalid") from error
    if review.reviewed_at.tzinfo is None or review.reviewed_at.utcoffset() is None:
        raise WP8EvaluationError("candidate review time must include a timezone")
    if len(review.rationale) > max_text:
        raise WP8EvaluationError("candidate review rationale exceeds its configured bound")
    return review


def actual_lane_for(fork: ForkRecord, record: UnitPlanRecord) -> ActualLane:
    """Autonomous planning only when the child runs Qwen's own unchanged plan."""

    if (
        fork.plan_source is ReviewedPlanSource.QWEN_LIVE_PARENT
        and record.audit_plan_sha256 is not None
        and fork.plan_sha256 == record.audit_plan_sha256
    ):
        return ActualLane.AUTONOMOUS_PLANNING
    return ActualLane.REVIEWED_PLAN


def dilation_slots(run: FrozenRun) -> tuple[MatrixSlot, ...]:
    """Dilation rows exist only after the sealed post-baseline selection receipt."""

    if not run.store.exists(DILATION_SELECTION_NAME):
        return ()
    value, _ = run.store.read_json(DILATION_SELECTION_NAME)
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != DILATION_SELECTION_SCHEMA
        or value.get("run_id") != run.run_id
        or not isinstance(value.get("rows"), list)
    ):
        raise WP8EvaluationError("dilation selection receipt is invalid")
    rows = tuple(slot_from_json(item) for item in value["rows"])
    for slot in rows:
        if slot.key.experiment_stratum is not Stratum.DILATION or (
            slot.generation_phase is not GenerationPhase.DILATION
        ):
            raise WP8EvaluationError("dilation selection lists a non-dilation row")
    return rows


def all_slots(run: FrozenRun) -> tuple[MatrixSlot, ...]:
    return run.slots + dilation_slots(run)


ScoreRole = Literal["raw", "final"]
# Protocol-bound pairing of a scored image role with its candidate artifact kind.
_SCORED_ROLES: tuple[tuple[ScoreRole, str], ...] = (
    ("raw", "raw_candidate"),
    ("final", "composite_candidate"),
)


def score_path(run: FrozenRun, scorer_id: str, slug: str, role: ScoreRole) -> str:
    return f"{run.settings.paths.score_directory}/{scorer_id}/{slug}--{role}.json"


def load_score(run: FrozenRun, scorer_id: str, slug: str, role: ScoreRole) -> ScoreRecord | None:
    relative = score_path(run, scorer_id, slug, role)
    if not run.store.exists(relative):
        return None
    value, _ = run.store.read_json(relative, max_bytes=run.settings.limits.max_score_bytes)
    try:
        record = ScoreRecord.model_validate(value)
    except ValidationError as error:
        raise WP8EvaluationError(f"score {relative} is invalid") from error
    if (
        record.run_id != run.run_id
        or record.row_slug != slug
        or record.image_role != role
        or record.scorer.scorer_id != scorer_id
        or record.rubric_sha256 != run.settings.scoring.rubric_sha256
    ):
        raise WP8EvaluationError(f"score {relative} binds another row, scorer or rubric")
    validate_score_context(run, record)
    return record


def candidate_artifacts(chain: Sequence[tuple[str, str, RowRecord]]) -> dict[str, ArtifactRef]:
    """The latest receipt's raw and composite candidate artifacts by kind."""

    if not chain:
        return {}
    return {
        item.kind: item
        for item in chain[-1][2].artifacts
        if item.kind in {"raw_candidate", "composite_candidate"}
    }


def select_dilation(run: FrozenRun, *, now: datetime) -> StoredFile:
    """Freeze the post-baseline 2/4-px subset create-only, before any nonzero call.

    Eligible: a 0-px main local-mask candidate (raw and composite retained) whose
    primary-scorer defect severity reaches the frozen minimum. Global, reference,
    review, no-op and unsupported rows are never selected; no forced subset size.
    """

    require_families_unsealed(run)
    if run.store.exists(DILATION_SELECTION_NAME):
        raise WP8EvaluationError("the dilation subset is already frozen")
    settings = run.settings
    scorer = settings.scoring.primary_scorer
    ledger = load_ledger(run)
    rows: list[MatrixSlot] = []
    families: list[dict[str, object]] = []
    # Decision 131: the Qwen route runs main cases only, so it has no dilation stratum.
    for route in settings.base_routes:
        eligible: list[tuple[int, str, str, MatrixSlot, dict[str, object]]] = []
        excluded: list[dict[str, object]] = []
        for slot in run.slots:
            key = slot.key
            if (
                slot.family is not route.family
                or key.experiment_stratum is not Stratum.MAIN
                or slot.generation_phase is not GenerationPhase.INITIAL
            ):
                continue
            reason: str | None = None
            evidence: dict[str, object] = {}
            chain = load_receipts(run.store, key.slug)
            artifacts = candidate_artifacts(chain)
            if not chain or max(item[2].generation_calls for item in chain) != 1:
                reason = "no_generation"
            elif "raw_candidate" not in artifacts or "composite_candidate" not in artifacts:
                reason = "no_local_mask_candidate"
            else:
                bound = run.profile(row_profile_id(slot, settings)).max_metadata_bytes
                decision_data, _ = read_reviewer_file(
                    run, reviewer_file_path(key.slug, "decision"), max_bytes=bound
                )
                decision = parse_plan_decision(decision_data, max_bytes=bound)
                if decision.support_evidence.approved_global_region_ids:
                    reason = "global_edit_excluded"
                else:
                    severities: list[int] = []
                    for role, kind in _SCORED_ROLES:
                        score = load_score(run, scorer.scorer_id, key.slug, role)
                        if score is None:
                            continue
                        if score.candidate_sha256 != artifacts[kind].sha256:
                            raise WP8EvaluationError(
                                f"score for {key.slug} {role} binds another candidate"
                            )
                        evidence[f"{role}_sha256"] = score.candidate_sha256
                        if score.defect_severity is not None:
                            severities.append(score.defect_severity)
                    if not evidence:
                        reason = "score_missing"
                    elif not severities or max(severities) < settings.dilation.defect_min_score:
                        reason = "below_defect_minimum"
                    else:
                        evidence["severity"] = max(severities)
                        if key.reference_variant is ReferenceVariant.WITH:
                            reason = "reference_dilation_unsupported"
            if reason is not None:
                excluded.append({"baseline_slug": key.slug, "reason": reason})
                continue
            severity = evidence["severity"]
            assert isinstance(severity, int)
            eligible.append((-severity, key.case_id, key.reference_variant.value, slot, evidence))
        eligible.sort(key=lambda item: (item[0], item[1], item[2]))
        cap = settings.dilation.max_case_variants_per_editor
        chosen = eligible[:cap]
        for _, _, _, slot, _ in eligible[cap:]:
            excluded.append({"baseline_slug": slot.key.slug, "reason": "beyond_subset_cap"})
        selected: list[dict[str, object]] = []
        for _, _, _, slot, evidence in chosen:
            selected.append({"baseline_slug": slot.key.slug, **evidence})
            for width in settings.dilation.probe_widths:
                key = slot.key
                rows.append(
                    MatrixSlot(
                        RowKey(
                            key.suite_id,
                            key.case_id,
                            key.reference_variant,
                            key.editor_route_id,
                            ThinkingArm.OFF,
                            PlacementPhase.INITIAL,
                            Stratum.DILATION,
                            width,
                        ),
                        slot.family,
                        slot.lane,
                        Disposition.EDIT,
                        None,
                        slot.capability_annotation,
                        slot.applicability_annotation,
                        GenerationPhase.DILATION,
                        slot.seed,
                    )
                )
        calls = len(chosen) * len(settings.dilation.probe_widths)
        if calls > ledger.remaining(route.family, GenerationPhase.DILATION):
            raise WP8EvaluationError(f"{route.family.value} dilation subset exceeds its sheet")
        families.append(
            {
                "family": route.family.value,
                "route_id": route.route_id,
                "status": "selected" if chosen else "not_run",
                "reason": (
                    None
                    if chosen
                    else "reference_dilation_unsupported"
                    if any(item["reason"] == "reference_dilation_unsupported" for item in excluded)
                    else NO_ELIGIBLE_DEFECT
                ),
                "selected": selected,
                "excluded": sorted(excluded, key=lambda item: str(item["baseline_slug"])),
                "calls": calls,
            }
        )
    try:
        require_unique_slots(run.slots + tuple(rows), max_rows=settings.limits.max_rows)
    except WP8ContractError as error:
        raise WP8EvaluationError(str(error)) from error
    return run.store.create_json(
        DILATION_SELECTION_NAME,
        {
            "schema_version": DILATION_SELECTION_SCHEMA,
            "run_id": run.run_id,
            "created_at": utc_text(now),
            "freeze_sha256": run.freeze_sha256,
            "rubric_sha256": settings.scoring.rubric_sha256,
            "scorer": scorer.model_dump(mode="json"),
            "widths": list(settings.dilation.probe_widths),
            "cap": settings.dilation.max_case_variants_per_editor,
            "defect_min_score": settings.dilation.defect_min_score,
            "defect_order": settings.dilation.defect_order,
            "families": families,
            "rows": [slot_json(item) for item in rows],
        },
    )


def final_outcome(
    slot: MatrixSlot, chain: Sequence[tuple[str, str, RowRecord]]
) -> tuple[Outcome, str | None]:
    """The sealed outcome; an open plan stops truthfully instead of passing."""

    if not chain:
        return Outcome.NOT_RUN, PHASE_NOT_REACHED
    record = chain[-1][2]
    if record.reason_code == STEP_BASELINE_MISSING:
        return Outcome.NOT_RUN, STEP_BASELINE_MISSING
    if record.outcome is Outcome.PLAN_READY and slot.generation_phase is not None:
        return Outcome.NOT_RUN, PLAN_DECISION_ABSENT
    return record.outcome, record.reason_code


def _generation_calls(slug: str, chain: Sequence[tuple[str, str, RowRecord]]) -> int:
    calls = [record.generation_calls for _, _, record in chain]
    if any(later < earlier for earlier, later in itertools.pairwise(calls)):
        raise WP8EvaluationError(f"row {slug} generation count decreased along its chain")
    return max(calls, default=0)


def _sealed_files(run: FrozenRun) -> dict[str, list[dict[str, object]]]:
    result: dict[str, list[dict[str, object]]] = {}
    for directory in SEALED_DIRECTORIES:
        entries: list[dict[str, object]] = []
        for name in run.store.list(directory):
            relative = f"{directory}/{name}"
            if run.store.path(relative).is_dir():
                raise WP8EvaluationError(f"sealed directory {directory} holds a subdirectory")
            digest, size = run.store.digest(relative)
            entries.append({"path": relative, "sha256": digest, "byte_count": size})
        result[directory] = entries
    return result


def _manifest_rows(run: FrozenRun, slots: Sequence[MatrixSlot]) -> list[dict[str, object]]:
    admission_absent = run.settings.qwen_included and load_qwen_admission(run) is None
    rows: list[dict[str, object]] = []
    for slot in slots:
        chain = load_receipts(run.store, slot.key.slug)
        outcome, reason = final_outcome(slot, chain)
        if not chain and admission_absent and qwen_phase_slot(run.settings, slot):
            # Decision 131: the separate Qwen phase never reached its admission.
            reason = QWEN_ADMISSION_NOT_REACHED
        rows.append(
            {
                **slot_json(slot),
                "receipts": [{"path": path, "sha256": digest} for path, digest, _ in chain],
                "final_outcome": outcome.value,
                "final_reason_code": reason,
                "generation_calls": _generation_calls(slot.key.slug, chain),
            }
        )
    return rows


def _check_debits(
    rows: Sequence[Mapping[str, object]], debits: Sequence[Mapping[str, object]]
) -> None:
    debited = {str(item["row_slug"]) for item in debits}
    for row in rows:
        if (row["generation_calls"] == 1) != (row["slug"] in debited):
            raise WP8EvaluationError(f"row {row['slug']} generation and debit disagree")


def _selection_sha256(run: FrozenRun) -> str | None:
    if not run.store.exists(DILATION_SELECTION_NAME):
        return None
    return str(run.store.read_json(DILATION_SELECTION_NAME)[1])


def base_slots(run: FrozenRun) -> tuple[MatrixSlot, ...]:
    """Every row the SDXL/FLUX family seal freezes (all rows outside the Qwen phase)."""

    return tuple(item for item in all_slots(run) if not qwen_phase_slot(run.settings, item))


def seal_editor_families(run: FrozenRun, *, now: datetime) -> StoredFile:
    """Decision 131: freeze every SDXL/FLUX row, debit and run file before Qwen starts.

    Create-only. After it no base row, shared plan, dilation selection or base debit can
    change, so a later Qwen failure cannot alter the base results.
    """

    require_unsealed(run)
    if not run.settings.qwen_included:
        raise WP8EvaluationError("the family seal is a decision-131 include-mode step")
    if run.store.exists(FAMILY_SEAL_NAME):
        raise WP8EvaluationError("the SDXL/FLUX families are already sealed")
    debits = [item.model_dump(mode="json") for item in load_debits(run.store, run.run_id)]
    if any(item["family"] == EditorFamily.QWEN_IMAGE_2_1.value for item in debits):
        raise WP8EvaluationError("a Qwen generation was debited before the family seal")
    rows = _manifest_rows(run, base_slots(run))
    _check_debits(rows, debits)
    return run.store.create_json(
        FAMILY_SEAL_NAME,
        {
            "schema_version": FAMILY_SEAL_SCHEMA,
            "run_id": run.run_id,
            "sealed_at": utc_text(now),
            "freeze_sha256": run.freeze_sha256,
            "families": [item.family.value for item in run.settings.base_routes],
            "dilation_selection_sha256": _selection_sha256(run),
            "rows": rows,
            "debits": debits,
            "sealed_files": _sealed_files(run),
        },
    )


def verify_family_seal(run: FrozenRun) -> str | None:
    """Re-verify the family seal against disk; its digest, or None when absent.

    Base rows must equal their sealed receipts, the sealed debits must be the unchanged
    prefix of today's debits, and every sealed run file must still hold its digest
    (later files may only be added, never changed).
    """

    if not run.store.exists(FAMILY_SEAL_NAME):
        return None
    value, digest = run.store.read_json(FAMILY_SEAL_NAME)
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != FAMILY_SEAL_SCHEMA
        or value.get("run_id") != run.run_id
        or value.get("freeze_sha256") != run.freeze_sha256
    ):
        raise WP8EvaluationError("the family seal is invalid")
    if value.get("dilation_selection_sha256") != _selection_sha256(run):
        raise WP8EvaluationError("the dilation selection changed after the family seal")
    if value.get("rows") != _manifest_rows(run, base_slots(run)):
        raise WP8EvaluationError("an SDXL/FLUX row changed after the family seal")
    sealed_debits = value.get("debits")
    debits = [item.model_dump(mode="json") for item in load_debits(run.store, run.run_id)]
    if not isinstance(sealed_debits, list) or debits[: len(sealed_debits)] != sealed_debits:
        raise WP8EvaluationError("a sealed generation debit changed after the family seal")
    later = debits[len(sealed_debits) :]
    if any(item["family"] != EditorFamily.QWEN_IMAGE_2_1.value for item in later):
        raise WP8EvaluationError("an SDXL/FLUX generation was debited after the family seal")
    current = _sealed_files(run)
    sealed_files = value.get("sealed_files")
    if not isinstance(sealed_files, dict) or set(sealed_files) != set(current):
        raise WP8EvaluationError("the family seal file listing is invalid")
    for directory, entries in sealed_files.items():
        present = {str(item["path"]): item for item in current[directory]}
        if not isinstance(entries, list) or any(
            not isinstance(item, dict) or present.get(str(item.get("path"))) != item
            for item in entries
        ):
            raise WP8EvaluationError(f"a file sealed with the families changed in {directory}")
    return str(digest)


def qwen_phase_status(run: FrozenRun) -> str:
    """excluded | not_reached | refused | admitted_no_generation | ran (decision 131)."""

    if not run.settings.qwen_included:
        return "excluded"
    admission = load_qwen_admission(run)
    if admission is None:
        return "not_reached"
    if admission["status"] == "refused":
        return "refused"
    qwen = EditorFamily.QWEN_IMAGE_2_1
    if any(item.family is qwen for item in load_debits(run.store, run.run_id)):
        return "ran"
    return "admitted_no_generation"


def _admission_detail(error: Exception) -> str:
    # The stored detail is the bounded, already redacted exception text only.
    return f"{type(error).__name__}: {str(error)[:MAX_REFUSAL_DETAIL_CHARACTERS]}"


def admit_qwen(
    run: FrozenRun,
    *,
    evidence_checker: RouteEvidenceChecker,
    now: datetime,
) -> dict[str, Any]:
    """Decision 131: admit or refuse the Qwen phase on fresh, bound evidence; record it.

    Requires include mode and the SDXL/FLUX family seal. The Qwen route profile is
    validated like a base profile, its per-run profiles are generated (or, on a resumed
    admission, their receipts are re-verified against today's source bytes), their
    planning identity must equal the frozen one, and the evidence checker must pass on
    every generated profile. A refusal is recorded with its reason and closes every Qwen
    main row ``not_run``; it never touches a base row.
    """

    require_unsealed(run)
    settings = run.settings
    route = settings.route_for_family(EditorFamily.QWEN_IMAGE_2_1)
    if not settings.qwen_included or route is None or route.runtime_profile is None:
        raise WP8EvaluationError("Qwen admission is a decision-131 include-mode step")
    family_seal = verify_family_seal(run)
    if family_seal is None:
        raise WP8EvaluationError("Qwen admission follows the SDXL/FLUX family seal")
    if load_qwen_admission(run) is not None:
        raise WP8EvaluationError("the Qwen admission is already recorded")
    root = run.store.project_root
    reason: str | None = None
    detail: str | None = None
    records: list[ProfileRecord] = []
    evidence: dict[str, object] = {}
    sources: list[tuple[str, str, ProfileRole]] = [
        (route.runtime_profile, "runtime", ProfileRole.PLAN)
    ]
    if route.reference_profile is not None:
        sources.append((route.reference_profile, "reference", ProfileRole.REFERENCE))
    source_digests: dict[str, str] = {}
    try:
        for source_path, _label, role in sources:
            resolved, raw, data = load_profile_source(root, source_path)
            validate_route_profile(
                resolved, route, settings, reference=role is ProfileRole.REFERENCE
            )
            source_digests[source_path] = _sha256_bytes(data)
            profile_id = profile_identifier(role, route.route_id)
            if run.store.exists(f"{PROFILES_DIRECTORY}/{profile_id}.json"):
                # A resumed admission reuses its create-only profile only when the source
                # bytes are unchanged; a changed source needs a new run.
                record = load_profile_record(run.store, profile_id, root)
                if record.source_bytes_sha256 != _sha256_bytes(data) or (
                    record.source_profile != source_path
                ):
                    raise WP8EvaluationError("the Qwen source profile changed after generation")
            else:
                record, _ = write_generated_profile(
                    root,
                    run.store,
                    run_id=run.run_id,
                    profile_id=profile_id,
                    role=role,
                    route_id=route.route_id,
                    source_profile=source_path,
                    source_bytes=data,
                    raw=derive_profile_raw(
                        raw, run_root_relative=run.run_root_relative, route_id=route.route_id
                    ),
                )
            records.append(record)
    except WP8EvaluationError as error:
        reason, detail = QWEN_PROFILE_INVALID, _admission_detail(error)
    if reason is None and any(
        item.planning_identity_sha256 != run.freeze["planning_identity_sha256"]
        or item.development_actor_id != run.freeze["development_actor_id"]
        for item in records
    ):
        reason = QWEN_PLANNING_IDENTITY_DIFFERS
    if reason is None:
        try:
            for record in records:
                evidence[record.profile_id] = dict(evidence_checker(record.relative_path))
        except (WP8EvaluationError, ValueError, OSError) as error:
            # Stale, missing, mismatched or failing evidence: the truthful outcome.
            reason, detail = QWEN_REQUALIFICATION_FAILED, _admission_detail(error)
            evidence = {}
    admission: dict[str, Any] = {
        "schema_version": QWEN_ADMISSION_SCHEMA,
        "run_id": run.run_id,
        "created_at": utc_text(now),
        "freeze_sha256": run.freeze_sha256,
        "family_seal_sha256": family_seal,
        "decision": settings.authority.qwen_selection_decision,
        "route_id": route.route_id,
        "status": "admitted" if reason is None else "refused",
        "reason_code": reason,
        "detail": detail,
        "source_profiles": source_digests,
        "profiles": [
            {
                "profile_id": item.profile_id,
                "bytes_sha256": item.bytes_sha256,
                "config_sha256": item.config_sha256,
            }
            for item in records
        ],
        "evidence": evidence if reason is None else None,
    }
    run.store.create_json(QWEN_ADMISSION_NAME, admission)
    for slot in run.slots:
        if not qwen_phase_slot(settings, slot) or load_receipts(run.store, slot.key.slug):
            continue
        if reason is None:
            receipt = prepare_receipt(run, slot)
            if receipt is not None:
                _append_receipt(run, receipt, closure=False)
        else:
            closure = make_row(run, slot, stage="prepare", reason_code=reason)
            _append_receipt(run, closure, closure=True)
    return admission


def seal_run(run: FrozenRun, *, now: datetime) -> StoredFile:
    """Write the one manifest that lists every row, receipt, debit and phase."""

    if run.store.exists(run.settings.paths.manifest_name):
        raise WP8EvaluationError("WP8 manifest already sealed")
    family_seal = verify_family_seal(run)
    if run.settings.qwen_included and family_seal is None:
        raise WP8EvaluationError("an include-mode run seals the SDXL/FLUX families first")
    slots = all_slots(run)
    rows = _manifest_rows(run, slots)
    debits = [item.model_dump(mode="json") for item in load_debits(run.store, run.run_id)]
    _check_debits(rows, debits)
    selection = _selection_sha256(run)
    status = qwen_phase_status(run)
    admission_sha = (
        run.store.read_json(QWEN_ADMISSION_NAME)[1]
        if run.store.exists(QWEN_ADMISSION_NAME)
        else None
    )
    counts = {
        "main_slots": sum(1 for item in slots if item.key.experiment_stratum is Stratum.MAIN),
        "main_active_slots": sum(
            1
            for item in slots
            if item.key.experiment_stratum is Stratum.MAIN
            and item.family is not None
            and item.reason_code != STALE_QWEN_REASON
        ),
        "main_excluded_slots": sum(
            1
            for item in slots
            if item.key.experiment_stratum is Stratum.MAIN and item.reason_code == STALE_QWEN_REASON
        ),
        "generation_debits": len(debits),
        "call_sheet_total": run.sheet.total,
    }
    manifest = {
        "schema_version": MANIFEST_SCHEMA,
        "canonical_json_revision": CANONICAL_JSON_REVISION,
        "run_id": run.run_id,
        "sealed_at": utc_text(now),
        "freeze_sha256": run.freeze_sha256,
        "matrix_sha256": run.freeze["matrix_sha256"],
        "dilation_selection_sha256": selection,
        "rows": rows,
        "debits": debits,
        "sealed_files": _sealed_files(run),
        "counts": counts,
        "family_seal_sha256": family_seal,
        "qwen_admission_sha256": admission_sha,
        "qwen_phase_status": status,
        # Decision 131 gallery rule: "two_editor" unless the Qwen editor actually ran.
        "delivery_label": "three_editor" if status == "ran" else "two_editor",
        "planner_only_route": PLANNER_ONLY_ROUTE,
    }
    encoded = canonical_json(manifest)
    if len(encoded) > run.settings.limits.max_manifest_bytes:
        raise WP8EvaluationError("WP8 manifest exceeds max_manifest_bytes")
    return run.store.create_bytes(run.settings.paths.manifest_name, encoded)


def validate_run(project_root: str | Path, run_root_relative: str) -> dict[str, object]:
    """Re-verify the freeze, every receipt chain, debit, sealed file and the manifest."""

    run = load_frozen_run(project_root, run_root_relative)
    manifest, manifest_sha = run.store.read_json(
        run.settings.paths.manifest_name, max_bytes=run.settings.limits.max_manifest_bytes
    )
    if not isinstance(manifest, dict) or manifest.get("schema_version") != MANIFEST_SCHEMA:
        raise WP8EvaluationError("WP8 manifest is invalid")
    if manifest.get("freeze_sha256") != run.freeze_sha256:
        raise WP8EvaluationError("WP8 manifest binds another freeze")
    if manifest.get("dilation_selection_sha256") != _selection_sha256(run):
        raise WP8EvaluationError("WP8 dilation selection changed after sealing")
    if manifest.get("family_seal_sha256") != verify_family_seal(run):
        raise WP8EvaluationError("the family seal changed after sealing")
    admission_sha = (
        run.store.read_json(QWEN_ADMISSION_NAME)[1]
        if run.store.exists(QWEN_ADMISSION_NAME)
        else None
    )
    status = qwen_phase_status(run)
    if (
        manifest.get("qwen_admission_sha256") != admission_sha
        or manifest.get("qwen_phase_status") != status
        or manifest.get("delivery_label") != ("three_editor" if status == "ran" else "two_editor")
    ):
        raise WP8EvaluationError("the Qwen phase record changed after sealing")
    slots = all_slots(run)
    rows = manifest.get("rows")
    if rows != _manifest_rows(run, slots):
        raise WP8EvaluationError("WP8 manifest rows differ from the receipts on disk")
    debits = [item.model_dump(mode="json") for item in load_debits(run.store, run.run_id)]
    if manifest.get("debits") != debits:
        raise WP8EvaluationError("generation debits changed after sealing")
    if manifest.get("sealed_files") != _sealed_files(run):
        raise WP8EvaluationError("a sealed run file changed after sealing")
    load_ledger(run)
    assert isinstance(rows, list)
    return {
        "status": "valid",
        "run_id": run.run_id,
        "manifest_sha256": manifest_sha,
        "rows": len(rows),
        "generation_debits": len(debits),
        "qwen_phase_status": status,
    }


def store_artifact_ref(
    kind: str, relative_path: str, sha256: str, byte_count: int, media_type: str
) -> ArtifactRef:
    try:
        return ArtifactRef.model_validate(
            {
                "kind": kind,
                "relative_path": relative_path,
                "sha256": sha256,
                "byte_count": byte_count,
                "media_type": media_type,
            }
        )
    except ValidationError as error:
        raise WP8EvaluationError("row artifact reference is invalid") from error


def case_for_slot(suite: EvaluationSuite, slot: MatrixSlot) -> EvaluationCase | None:
    return suite.case(slot.key.case_id) if slot.key.suite_id == SUITE_ID else None


__all__ = [
    "BASELINES_DIRECTORY",
    "DEBITS_DIRECTORY",
    "DILATION_SELECTION_NAME",
    "FAMILY_SEAL_NAME",
    "FORKABLE_REVIEW_REASON",
    "FORKS_DIRECTORY",
    "FREEZE_NAME",
    "HARNESS_SCRIPT",
    "JOBS_DIRECTORY",
    "NO_ELIGIBLE_DEFECT",
    "OWNER_NAME",
    "PHASES_DIRECTORY",
    "PLAN_DECISION_ABSENT",
    "PLAN_DIRECTORY",
    "PLAN_NOT_AUTHORIZED",
    "PROFILES_DIRECTORY",
    "PROMPTS_DIRECTORY",
    "QWEN_ADMISSION_NAME",
    "QWEN_ADMISSION_NOT_REACHED",
    "QWEN_PLANNING_IDENTITY_DIFFERS",
    "QWEN_PROFILE_INVALID",
    "RECEIPTS_DIRECTORY",
    "REVIEW_DIRECTORY",
    "REVIEW_REQUESTS_DIRECTORY",
    "SEALED_DIRECTORIES",
    "UNMAPPED_JOB_STATE",
    "CandidateReviewFile",
    "DebitRecord",
    "ForkRecord",
    "FrozenRun",
    "PlanningUnit",
    "ProfileRecord",
    "ProfileRole",
    "RouteEvidenceChecker",
    "RunStore",
    "StoredFile",
    "SupplementCase",
    "UnitPlanRecord",
    "WP8DependencyError",
    "WP8EvaluationError",
    "actual_lane_for",
    "admit_qwen",
    "all_slots",
    "append_receipt",
    "base_slots",
    "blank_row",
    "candidate_artifacts",
    "case_for_slot",
    "case_unit_request",
    "debit_for_row",
    "decision_expectation",
    "derive_profile_raw",
    "dilation_slots",
    "expected_reference_ids",
    "final_outcome",
    "fork_expectation",
    "fork_record",
    "implementation_closure",
    "is_zero_call",
    "latest_receipt",
    "load_debits",
    "load_fork_record",
    "load_frozen_run",
    "load_ledger",
    "load_qwen_admission",
    "load_receipts",
    "load_review_request",
    "load_score",
    "load_supplement",
    "load_unit_plan",
    "make_row",
    "owned_listener",
    "parse_candidate_review",
    "parse_fork_packet",
    "parse_plan_decision",
    "persist_debit",
    "plan_outcome",
    "plan_receipt",
    "planning_identity",
    "prepare_receipt",
    "prepare_run",
    "qwen_phase_slot",
    "qwen_phase_status",
    "qwen_profile_ids",
    "read_project_file",
    "read_reviewer_file",
    "record_phase",
    "require_families_unsealed",
    "require_row_writable",
    "require_unsealed",
    "review_request_path",
    "reviewer_file_path",
    "row_is_open",
    "row_job_id",
    "row_output_dir",
    "row_profile_id",
    "score_path",
    "seal_editor_families",
    "seal_run",
    "select_dilation",
    "slot_json",
    "store_artifact_ref",
    "supplement_unit_request",
    "unit_id_for",
    "url_origin",
    "utc_text",
    "validate_fork_packet",
    "validate_loopback_dependencies",
    "validate_plan_decision",
    "validate_route_profile",
    "validate_run",
    "verify_family_seal",
    "write_fork_record",
    "write_review_request",
    "write_unit_plan",
]
