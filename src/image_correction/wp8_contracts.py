"""Strict WP8 editor-comparison contracts: settings, frozen matrix, call sheet and records.

This module is pure. It validates the WP8 evaluation profile and rubric, expands the
frozen case x route x variant matrix and its linked strata, derives the generation call
sheet and keeps the create-only generation ledger arithmetic. It never starts a model,
opens a network connection, reads image bytes or loads a credential.

Decision bindings (user decisions; see ``tasks/archive/closed-20261231/R2_P7_WP8_PLAN.md``):

- 125: ``qwen_mode: defer_stale`` keeps every Qwen-Image-2.1 editor row ``not_run``
  with ``stale_evidence_decision_121`` and zero calls. It stays the fail-closed default.
- 131 (supersedes 125 for the final batch): ``include_after_requalification`` runs the
  main cases on the Qwen route as a separate phase after SDXL and FLUX are sealed. It is
  admitted only on fresh, passing, bound Qwen evidence (``wp8_evaluation.admit_qwen``);
  its diagnostic, placement, cancel-probe and dilation strata are ``not_run``.
- 126: only the anchor host of an ``on``/``in`` relation with IoU >= 0.9 may be partly
  covered, and that overlap still counts toward occlusion (see ``wp8_grounding``).
- 127: the final batch may run unattended; with C2 BLOCKED, C02/C05 stop at
  review/unsupported and no placement continuation is reserved.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from image_correction.contracts import CorrectionPolicy, RegistryId, Sha256Digest
from image_correction.evaluation_cases import (
    EvaluationCase,
    EvaluationSuite,
    ExpectedApplicability,
    ExpectedRoute,
)
from image_correction.json_depth import loads_bounded

# Protocol-bound schema identifiers of every WP8 record. A change is a new version.
SETTINGS_SCHEMA = "r2-wp8-settings-v1"
RUBRIC_SCHEMA = "r2-wp8-rubric-v1"
FREEZE_SCHEMA = "r2-wp8-freeze-v1"
ROW_SCHEMA = "r2-wp8-row-v1"
SCORE_SCHEMA = "r2-wp8-score-v1"
MANIFEST_SCHEMA = "r2-wp8-manifest-v1"
DEBIT_SCHEMA = "r2-wp8-debit-v1"
PHASE_SCHEMA = "r2-wp8-phase-v1"
OWNER_SCHEMA = "r2-wp8-owner-v1"
DILATION_SELECTION_SCHEMA = "r2-wp8-dilation-selection-v1"
STEP_BASELINE_SCHEMA = "r2-wp8-step-baseline-v1"
GROUNDING_SCHEMA = "r2-wp8-grounding-v1"
REPORT_SCHEMA = "r2-wp8-report-v1"
FAMILY_SEAL_SCHEMA = "r2-wp8-family-seal-v1"
QWEN_ADMISSION_SCHEMA = "r2-wp8-qwen-admission-v1"
CANONICAL_JSON_REVISION = "wp8-canonical-json-v1"

# Artifact-bound decision identities this harness implements.
QWEN_SELECTION_DECISION = "125"
QWEN_INCLUDE_DECISION = "131"
KEPT_HOST_DECISION = "126"
UNATTENDED_DECISION = "127"
SUITE_ID = "sprint4-c01-c14"
SUPPLEMENT_SUITE_ID = "wp9-diagnostic"
# Protocol-bound sentinel route of planner-only thinking rows: no editor is involved.
PLANNER_ONLY_ROUTE = "planner-only"

# Protocol-bound reason codes. They are enumerated so a manifest never carries free text.
STALE_QWEN_REASON = "stale_evidence_decision_121"
REFERENCES_UNSUPPORTED = "references_unsupported"
REFERENCES_NOT_QUALIFIED = "references_not_qualified"
REFERENCE_EVIDENCE_STALE = "reference_evidence_stale"
ROUTE_EVIDENCE_STALE = "route_evidence_stale"
C2_BLOCKED_REASON = "c2_blocked_no_continuation"
C2_GATE_NOT_PASSED = "c2_grounding_gate_not_passed"
NO_VERIFICATION_REPLAY_SEAM = "no_verification_replay_seam"
THINKING_STAGE_NOT_MEASURED = "thinking_stage_not_measured"
PHASE_NOT_REACHED = "phase_not_reached"
STEP_BASELINE_MISSING = "step_baseline_missing"
# Decision 131: Qwen runs only the main cases, after its own fresh requalification.
QWEN_MAIN_ONLY_REASON = "qwen_main_cases_only_decision_131"
QWEN_REQUALIFICATION_FAILED = "requalification_failed"
# Bounded parser limits for WP8 input files (protocol-bound, not deployment choices).
MAX_SETTINGS_BYTES = 262_144
MAX_JSON_DEPTH = 64
# The generation deadline and the step slowdown factor are required profile values
# (R3-DAY-CEILING G2): the 900 s and 3x of decision 53 are the committed profile numbers, not
# source ceilings. Runtime deadlines are finite positive profile values.

RunId = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
]
ServiceId = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._-]*$")
]
_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class WP8ContractError(ValueError):
    """A WP8 profile, record or derived sheet violates its frozen contract."""


class QwenMode(StrEnum):
    DEFER_STALE = "defer_stale"
    INCLUDE_AFTER_REQUALIFICATION = "include_after_requalification"


class EditorFamily(StrEnum):
    SDXL = "sdxl"
    FLUX2_KLEIN = "flux2_klein"
    QWEN_IMAGE_2_1 = "qwen_image_2_1"


class ReferenceVariant(StrEnum):
    WITHOUT = "N"
    WITH = "W"


class Lane(StrEnum):
    AUTONOMOUS = "A"
    REVIEWED_PLAN = "P"
    REVIEW = "R"


class ActualLane(StrEnum):
    AUTONOMOUS_PLANNING = "autonomous_planning"
    REVIEWED_PLAN = "reviewed_plan"
    REVIEW = "review"
    NONE = "none"


class ThinkingArm(StrEnum):
    OFF = "off"
    PLANNER_ON = "planner_on"
    AUDIT_ON = "audit_on"
    VERIFICATION_ON = "verification_on"


class PlacementPhase(StrEnum):
    INITIAL = "initial"
    CONTINUATION = "continuation"


class Stratum(StrEnum):
    MAIN = "main"
    DIAGNOSTIC = "diagnostic"
    THINKING = "thinking"
    PLACEMENT = "placement"
    DILATION = "dilation"
    CANCEL_PROBE = "cancel_probe"


class GenerationPhase(StrEnum):
    """Reservation buckets of the generation call sheet (one per stratum that edits)."""

    INITIAL = "initial"
    PLACEMENT = "placement"
    DIAGNOSTIC = "diagnostic"
    CANCEL_PROBE = "cancel_probe"
    DILATION = "dilation"


class C2Disposition(StrEnum):
    BLOCKED = "blocked"
    ACCEPTED = "accepted"


class Outcome(StrEnum):
    # A plan receipt whose job waits for an operator plan review (not terminal).
    PLAN_READY = "plan_ready"
    COMPLETED = "completed"
    CANDIDATE_PENDING_REVIEW = "candidate_pending_review"
    NO_OP = "no_op"
    REVIEW = "review"
    UNSUPPORTED = "unsupported"
    REJECTED = "rejected"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    NOT_RUN = "not_run"


class Disposition(StrEnum):
    """What the frozen fixture and route capability expect before any call."""

    EDIT = "edit"
    PLACEMENT = "placement"
    PLANNING = "planning"
    NO_OP = "no_op"
    REVIEW = "review"
    UNSUPPORTED = "unsupported"
    NOT_RUN = "not_run"


class ReferenceCapability(StrEnum):
    UNSUPPORTED = "unsupported"
    REQUIRES_REFERENCE_PROFILE = "requires_reference_profile"
    NOT_QUALIFIED = "not_qualified"


class ServeCommand(StrEnum):
    """Allowlisted owned service commands and their protocol-bound readiness paths."""

    CORRECTION = "correction-serve"
    EDITOR = "editor-serve"
    SAM3 = "sam3-serve"
    VLM = "vlm-serve"

    @property
    def readiness_path(self) -> str:
        return "/health/live" if self is ServeCommand.CORRECTION else "/health"


_FAMILY_ROUTE_IDS: Mapping[EditorFamily, str] = {
    EditorFamily.SDXL: "sdxl-images-edit",
    EditorFamily.FLUX2_KLEIN: "flux2-klein-images-edit",
    EditorFamily.QWEN_IMAGE_2_1: "qwen-image-images-edit",
}


class _Strict(BaseModel):
    # Numbers and booleans use Strict* types field by field; enumerations accept their
    # YAML/JSON string values.
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


def _require_segment(value: str, label: str) -> str:
    if (
        not _SEGMENT.fullmatch(value)
        or value.rstrip(". ") != value
        or value.split(".", 1)[0].upper() in _WINDOWS_RESERVED
    ):
        raise ValueError(f"{label} must be one portable path segment")
    return value


def _require_relative(value: str, *, first: str, label: str, template: bool = False) -> str:
    path = PurePosixPath(value)
    if (
        "\\" in value
        or path.is_absolute()
        or ".." in path.parts
        or not path.parts
        or path.parts[0] != first
        or path.as_posix() != value
    ):
        raise ValueError(f"{label} must be a normalized relative path below {first}/")
    parts = path.parts[1:]
    if template and value.count("{run_id}") != 1:
        raise ValueError(f"{label} must contain exactly one {{run_id}} placeholder")
    for part in parts:
        _require_segment(part.replace("{run_id}", "run"), label)
    return value


class AuthoritySettings(_Strict):
    # 125 excludes Qwen (defer_stale); 131 includes it after a fresh requalification.
    qwen_selection_decision: Literal["125", "131"]
    unattended_batch_decision: Literal["127"]
    kept_host_decision: Literal["126"]


# Artifact-bound qualification and independently versioned placement wire shapes.
QualifiedPlacementRevision = Literal["PLACEMENT_REFINE_V09"]
PlacementProposalRevision = (
    QualifiedPlacementRevision
    | Literal["PLACEMENT_REFINE_V11", "PLACEMENT_REFINE_V12", "PLACEMENT_REFINE_V13"]
)


class C2Settings(_Strict):
    disposition: C2Disposition
    # Artifact-bound identity of the accepted C2 contract; null when BLOCKED.
    accepted_revision: QualifiedPlacementRevision | None
    # Decision 124b/127: the initial phase always runs review-required placement.
    initial_placement_policy: Literal["review_required"]

    @model_validator(mode="after")
    def bind_revision(self) -> Self:
        if (self.disposition is C2Disposition.ACCEPTED) != (self.accepted_revision is not None):
            raise ValueError("an accepted C2 names its revision and a blocked C2 names none")
        return self


class SuiteSettings(_Strict):
    suite_path: str
    suite_sha256: Sha256Digest
    case_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=14)]
    reference_variant_case_ids: Annotated[tuple[RegistryId, ...], Field(max_length=14)]
    supplement_path: str
    supplement_sha256: Sha256Digest
    supplement_case_ids: tuple[RegistryId, ...]
    # Explicit request policy of the diagnostic appendix; the file carries none.
    supplement_policy: CorrectionPolicy

    @field_validator("suite_path", "supplement_path")
    @classmethod
    def config_paths(cls, value: str) -> str:
        return _require_relative(value, first="configs", label="suite path")

    @model_validator(mode="after")
    def unique_ids(self) -> Self:
        for label, values in (
            ("case_ids", self.case_ids),
            ("reference_variant_case_ids", self.reference_variant_case_ids),
            ("supplement_case_ids", self.supplement_case_ids),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"{label} must be unique")
        if not set(self.reference_variant_case_ids).issubset(self.case_ids):
            raise ValueError("reference variants must name included cases")
        policy = self.supplement_policy
        # The shared request contract has defaults; this strict profile names every
        # permission so an omitted field never takes one silently. The explicit-unlimited flag
        # is admission's marker (omitted from the wire while false), not a permission. The
        # optional R-259 ``change_kinds`` list only refines the flags named here (empty means
        # exactly those flags), so it may stay omitted. The decision-943 removal flag is the
        # generation adapter's marker (omitted from the wire while false), never a diagnostic
        # permission. The decision-1211 ``keep_unchanged`` choice is the requester's optional
        # per-request switch (absent means the profile default), not a permission.
        required = set(type(policy).model_fields) - {
            "extra_vlm_calls_unlimited",
            "change_kinds",
            "attested_global_removal",
            "keep_unchanged",
        }
        if required - policy.model_fields_set:
            raise ValueError("supplement_policy must name every policy field")
        if (
            policy.allow_cloud
            or policy.allow_partial_result
            or policy.placement_approval != "review_required"
            or policy.attested_global_removal
        ):
            raise ValueError(
                "the diagnostic policy is cloud-off, review-required, asks for no partial result "
                "and no attested global removal"
            )
        return self


class OwnedServiceSettings(_Strict):
    command: ServeCommand
    service_id: ServiceId | None
    readiness_base_url: str

    @field_validator("readiness_base_url")
    @classmethod
    def loopback_http(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname not in {"127.0.0.1", "::1"}
            or parsed.port is None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("owned service readiness must be a loopback origin with a port")
        return value.rstrip("/")

    @model_validator(mode="after")
    def service_id_shape(self) -> Self:
        if (self.command is ServeCommand.EDITOR) != (self.service_id is not None):
            raise ValueError("only editor-serve names a service ID")
        return self


class RouteSettings(_Strict):
    route_id: ServiceId
    family: EditorFamily
    runtime_profile: str | None
    reference_profile: str | None
    reference_capability: ReferenceCapability
    owned_services: tuple[OwnedServiceSettings, ...]

    @field_validator("runtime_profile", "reference_profile")
    @classmethod
    def profile_paths(cls, value: str | None) -> str | None:
        if value is not None:
            _require_relative(value, first="configs", label="route profile")
            if not value.endswith(".yaml"):
                raise ValueError("route profile must be a YAML file")
        return value

    @model_validator(mode="after")
    def route_shape(self) -> Self:
        if self.route_id != _FAMILY_ROUTE_IDS[self.family]:
            raise ValueError("route ID does not match its editor family")
        if self.reference_capability is ReferenceCapability.UNSUPPORTED and (
            self.reference_profile is not None
        ):
            raise ValueError("a reference-unsupported route has no reference profile")
        if self.runtime_profile is None:
            if self.reference_profile is not None or self.owned_services:
                raise ValueError("an inactive route owns no profile or service")
            return self
        commands = [item.command for item in self.owned_services]
        if commands.count(ServeCommand.CORRECTION) != 1 or commands[-1] is not (
            ServeCommand.CORRECTION
        ):
            raise ValueError("an active route owns one correction-serve, started last")
        origins = [item.readiness_base_url for item in self.owned_services]
        if len(origins) != len(set(origins)):
            raise ValueError("owned services need distinct readiness origins")
        return self


class PathSettings(_Strict):
    run_root: str
    manifest_name: str
    html_name: str
    artifact_packet_directory: str
    score_directory: str
    scratch_root: str

    @field_validator("run_root")
    @classmethod
    def run_root_path(cls, value: str) -> str:
        return _require_relative(value, first="runs", label="run_root", template=True)

    @field_validator("scratch_root")
    @classmethod
    def scratch_path(cls, value: str) -> str:
        return _require_relative(value, first=".tmp", label="scratch_root", template=True)

    @field_validator("manifest_name", "html_name", "artifact_packet_directory", "score_directory")
    @classmethod
    def segments(cls, value: str) -> str:
        return _require_segment(value, "WP8 output name")

    @model_validator(mode="after")
    def distinct(self) -> Self:
        names = (
            self.manifest_name,
            self.html_name,
            self.artifact_packet_directory,
            self.score_directory,
        )
        if len({item.casefold() for item in names}) != len(names):
            raise ValueError("WP8 output names must be distinct")
        if not self.manifest_name.endswith(".json") or not self.html_name.endswith(".html"):
            raise ValueError("manifest is JSON and the gallery is HTML")
        return self

    def run_root_for(self, run_id: str) -> str:
        return self.run_root.replace("{run_id}", run_id)

    def scratch_root_for(self, run_id: str) -> str:
        return self.scratch_root.replace("{run_id}", run_id)


def _positive_finite(value: float, label: str) -> float:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{label} must be finite and positive")
    return value


class ResourceSettings(_Strict):
    minimum_free_host_ram_bytes: StrictInt = Field(ge=1)
    cooldown_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    resource_wait_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    resource_poll_interval_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Discovery uses the explicitly configured finite positive probe deadline.
    resource_probe_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    progress_poll_interval_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    cancel_release_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    release_poll_interval_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    gpu_return_tolerance_mib: StrictInt = Field(ge=0)
    host_ram_return_tolerance_bytes: StrictInt = Field(ge=0)
    service_readiness_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    service_stop_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    operator_command_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Per-request bound of the harness's loopback reads that have no profile deadline of
    # their own: readiness probes and the editor step-telemetry route.
    local_http_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_telemetry_bytes: StrictInt = Field(ge=1)
    max_operator_output_bytes: StrictInt = Field(ge=1)
    # Decision 636: upper bound of heavy models (editor, SAM 3, Qwen replicas) the owned
    # service trees can hold at once, counted from their frozen profiles under the host GPU
    # lease (wp8_residency). Required, no source ceiling; ``ge=1`` because 0 admits no phase.
    max_resident_heavy_models: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def poll_within_wait(self) -> Self:
        for value in self.model_dump().values():
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("resource settings must be finite")
        if self.resource_poll_interval_seconds > self.resource_wait_timeout_seconds:
            raise ValueError("resource poll interval exceeds the wait bound")
        if self.release_poll_interval_seconds > self.cancel_release_timeout_seconds:
            raise ValueError("release poll interval exceeds the release bound")
        return self


class GenerationSettings(_Strict):
    images_edit_retries: StrictInt = Field(ge=0)
    generation_timeout_seconds: StrictFloat
    step_slowdown_factor: StrictFloat
    # Decision 53: where the frozen per-identity step baseline comes from. ``imported_only``
    # needs an imported calibration receipt; ``first_generation_calibrates`` lets the first
    # generation of each baseline identity (deadline-bounded only) freeze it, at most once.
    step_baseline_policy: Literal["imported_only", "first_generation_calibrates"]
    case_seeds: Mapping[RegistryId, Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]]
    supplement_seeds: Mapping[RegistryId, Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]]

    @model_validator(mode="after")
    def bounded(self) -> Self:
        _positive_finite(
            self.generation_timeout_seconds,
            "generation_timeout_seconds",
        )
        if not math.isfinite(self.step_slowdown_factor) or not self.step_slowdown_factor > 1.0:
            raise ValueError("step_slowdown_factor must be finite and above 1")
        return self


# Per-phase invocation caps are the evaluation's call budget (decision 315): no source ceiling.
# The frozen call sheet must fit them and ``max_generation_invocations`` bounds the total.
PhaseCaps = Mapping[GenerationPhase, Annotated[int, Field(strict=True, ge=0)]]


class BudgetSettings(_Strict):
    max_generation_invocations: StrictInt = Field(ge=1)
    phase_caps: Mapping[EditorFamily, PhaseCaps]
    total_active_runtime_seconds: StrictFloat
    total_wall_runtime_seconds: StrictFloat

    @model_validator(mode="after")
    def bounded(self) -> Self:
        for caps in self.phase_caps.values():
            if set(caps) != set(GenerationPhase):
                raise ValueError("every family names a cap for every generation phase")
        _positive_finite(self.total_active_runtime_seconds, "active runtime")
        _positive_finite(self.total_wall_runtime_seconds, "wall runtime")
        if self.total_wall_runtime_seconds < self.total_active_runtime_seconds:
            raise ValueError("wall runtime bound cannot be below the active runtime bound")
        return self


class DilationSettings(_Strict):
    # The baseline route profile must declare exactly this dilation and feather
    # (validate_route_profile); the committed profile keeps both at 0 (decision 30).
    baseline_mask_dilation_px: StrictInt = Field(ge=0)
    probe_widths: tuple[Annotated[int, Field(strict=True, ge=1)], ...]
    max_case_variants_per_editor: StrictInt = Field(ge=0)
    defect_min_score: StrictInt = Field(ge=1, le=4)
    defect_order: Literal["severity_desc_case_variant_asc"]
    inner_feather_px: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def widths(self) -> Self:
        if list(self.probe_widths) != sorted(set(self.probe_widths)):
            raise ValueError("dilation probe widths must be ascending and unique")
        return self


class ThinkingSettings(_Strict):
    measured_stages: Annotated[tuple[Literal["planner", "audit"], ...], Field(max_length=2)]
    max_time_ratio: StrictFloat
    min_fixed_failures: StrictInt = Field(ge=1)
    # The thinking stage stays off when its regressions exceed this (thinking_summary).
    max_regressions: StrictInt = Field(ge=0)
    # Frozen per-request caps of the one stage a thinking arm switches on; they become
    # that stage's ``vision.stage_overrides`` entry in the generated arm profile.
    thinking_budget_tokens: StrictInt = Field(ge=1)
    max_output_tokens: StrictInt = Field(ge=2)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if len(self.measured_stages) != len(set(self.measured_stages)):
            raise ValueError("thinking stages must be unique")
        if not math.isfinite(self.max_time_ratio) or self.max_time_ratio < 1.0:
            # The profile chooses the ratio (decision 37 chose 2.0 and every profile says so);
            # a ratio under 1 would demand a stage faster than thinking off.
            raise ValueError("thinking max_time_ratio must be finite and at least 1")
        if self.thinking_budget_tokens >= self.max_output_tokens:
            raise ValueError("the thinking budget must stay below max_output_tokens")
        return self


class CancelProbeSettings(_Strict):
    native_case_id: RegistryId
    reference_case_id: RegistryId | None
    cancel_after_running_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)


class ScorerIdentity(_Strict):
    scorer_id: RegistryId
    host: Literal["codex", "claude-code", "human"]
    model_id: RegistryId
    role: Literal["primary", "pm_sample"]


class ScoringSettings(_Strict):
    rubric_path: str
    rubric_sha256: Sha256Digest
    primary_scorer: ScorerIdentity
    pm_scorer: ScorerIdentity
    pm_sample_fraction: StrictFloat
    pm_sample_seed: StrictInt = Field(ge=0, le=2**63 - 1)

    @field_validator("rubric_path")
    @classmethod
    def rubric(cls, value: str) -> str:
        return _require_relative(value, first="configs", label="rubric_path")

    @model_validator(mode="after")
    def scorers(self) -> Self:
        if self.primary_scorer.role != "primary" or self.pm_scorer.role != "pm_sample":
            raise ValueError("scorer roles are primary and pm_sample")
        if self.primary_scorer.scorer_id == self.pm_scorer.scorer_id:
            raise ValueError("primary and PM scorers must be distinct identities")
        if not math.isfinite(self.pm_sample_fraction) or not 0 < self.pm_sample_fraction <= 1:
            raise ValueError("pm_sample_fraction must be in (0, 1]")
        return self


class LimitSettings(_Strict):
    max_manifest_bytes: StrictInt = Field(ge=1_024)
    max_row_bytes: StrictInt = Field(ge=1_024)
    max_score_bytes: StrictInt = Field(ge=256)
    max_report_bytes: StrictInt = Field(ge=1_024)
    max_rows: StrictInt = Field(ge=1)
    max_review_text_characters: StrictInt = Field(ge=16)
    max_rubric_bytes: StrictInt = Field(ge=1)
    max_supplement_bytes: StrictInt = Field(ge=1)
    max_source_image_bytes: StrictInt = Field(ge=1)
    max_suite_bytes: StrictInt = Field(ge=1)
    max_record_bytes: StrictInt = Field(ge=1)
    max_plan_bundle_bytes: StrictInt = Field(ge=1)
    max_baseline_import_bytes: StrictInt = Field(ge=1)
    max_supplement_cases: StrictInt = Field(ge=1)
    max_owned_services_per_route: StrictInt = Field(ge=1)
    max_dilation_probe_widths: StrictInt = Field(ge=1)
    max_column_label_characters: StrictInt = Field(ge=1)
    max_rubric_anchor_characters: StrictInt = Field(ge=1)


class DeliverySettings(_Strict):
    allowed_asset_formats: Annotated[
        tuple[Literal["png", "jpeg", "webp"], ...], Field(min_length=1, max_length=3)
    ]
    # Decision 49: local HTML plus a private claude.ai artifact; never public hosting.
    private_delivery_mode: Literal["local_html_and_private_claude_artifact"]
    # The gallery's column heading of every configured editor family (display only; a
    # deferred family keeps its column and shows its not_run reason).
    column_labels: Mapping[
        EditorFamily,
        Annotated[str, StringConstraints(min_length=1, pattern=r"^[ -~]+$")],
    ]

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len(self.allowed_asset_formats) != len(set(self.allowed_asset_formats)):
            raise ValueError("asset formats must be unique")
        labels = [item.strip() for item in self.column_labels.values()]
        if any(not item for item in labels) or len(set(labels)) != len(labels):
            raise ValueError("gallery column labels must be distinct and not blank")
        return self


class WP8Settings(_Strict):
    """The complete strict WP8 evaluation profile; every field is required."""

    schema_version: Literal["r2-wp8-settings-v1"]
    authority: AuthoritySettings
    qwen_mode: QwenMode
    c2: C2Settings
    suite: SuiteSettings
    routes: Annotated[tuple[RouteSettings, ...], Field(min_length=1, max_length=3)]
    paths: PathSettings
    resources: ResourceSettings
    generation: GenerationSettings
    budget: BudgetSettings
    dilation: DilationSettings
    thinking: ThinkingSettings
    cancel_probe: CancelProbeSettings
    scoring: ScoringSettings
    limits: LimitSettings
    delivery: DeliverySettings

    @model_validator(mode="after")
    def cross_checks(self) -> Self:
        if len(self.suite.supplement_case_ids) > self.limits.max_supplement_cases:
            raise ValueError("supplement case selection exceeds max_supplement_cases")
        if any(
            len(route.owned_services) > self.limits.max_owned_services_per_route
            for route in self.routes
        ):
            raise ValueError("route exceeds max_owned_services_per_route")
        if len(self.dilation.probe_widths) > self.limits.max_dilation_probe_widths:
            raise ValueError("dilation settings exceed max_dilation_probe_widths")
        if any(
            len(label) > self.limits.max_column_label_characters
            for label in self.delivery.column_labels.values()
        ):
            raise ValueError("delivery column label exceeds max_column_label_characters")
        families = [item.family for item in self.routes]
        if len(families) != len(set(families)):
            raise ValueError("each editor family appears once")
        if any(
            item.runtime_profile is None and item.family is not EditorFamily.QWEN_IMAGE_2_1
            for item in self.routes
        ):
            raise ValueError("only the excluded Qwen editor route may be inactive")
        qwen = self.route_for_family(EditorFamily.QWEN_IMAGE_2_1)
        if (
            self.qwen_mode is QwenMode.DEFER_STALE
            and qwen is not None
            and (qwen.runtime_profile is not None)
        ):
            raise ValueError("defer_stale keeps the Qwen editor route without a profile")
        if self.qwen_mode is QwenMode.INCLUDE_AFTER_REQUALIFICATION and (
            qwen is None or qwen.runtime_profile is None
        ):
            raise ValueError("include mode requires a Qwen runtime profile")
        if self.qwen_mode is QwenMode.INCLUDE_AFTER_REQUALIFICATION and (
            self.authority.qwen_selection_decision != QWEN_INCLUDE_DECISION
        ):
            raise ValueError("include mode is authorized only by decision 131")
        active = {item.family for item in self.active_routes}
        if not self.base_routes:
            # Decision 131 orders SDXL/FLUX first; Qwen never runs without them.
            raise ValueError("WP8 requires at least one active SDXL or FLUX route")
        if set(self.budget.phase_caps) != active:
            raise ValueError("phase caps must name exactly the active editor families")
        if set(self.generation.case_seeds) != set(self.suite.case_ids):
            raise ValueError("case_seeds must name exactly the included cases")
        if set(self.generation.supplement_seeds) != set(self.suite.supplement_case_ids):
            raise ValueError("supplement_seeds must name exactly the diagnostic cases")
        if set(self.delivery.column_labels) != set(families):
            raise ValueError("column_labels must name exactly the configured editor families")
        if self.cancel_probe.native_case_id not in self.suite.case_ids:
            raise ValueError("the native cancel probe must use an included case")
        reference_probe = self.cancel_probe.reference_case_id
        if reference_probe is not None and (
            reference_probe not in self.suite.reference_variant_case_ids
        ):
            raise ValueError("the reference cancel probe must use a reference-variant case")
        return self

    @property
    def active_routes(self) -> tuple[RouteSettings, ...]:
        return tuple(item for item in self.routes if item.runtime_profile is not None)

    @property
    def base_routes(self) -> tuple[RouteSettings, ...]:
        """Active routes frozen at preparation: every active route except Qwen."""

        return tuple(
            item for item in self.active_routes if item.family is not EditorFamily.QWEN_IMAGE_2_1
        )

    @property
    def qwen_included(self) -> bool:
        return self.qwen_mode is QwenMode.INCLUDE_AFTER_REQUALIFICATION

    def route_for_family(self, family: EditorFamily) -> RouteSettings | None:
        return next((item for item in self.routes if item.family is family), None)

    def route(self, route_id: str) -> RouteSettings:
        for item in self.routes:
            if item.route_id == route_id:
                return item
        raise WP8ContractError("unknown WP8 route")


class RubricScale(_Strict):
    anchors: Annotated[
        tuple[Annotated[str, Field(min_length=1)], ...],
        Field(min_length=5, max_length=5),
    ]


class WP8Rubric(_Strict):
    """Frozen ordinal rubric (0-4) and the acceptance thresholds of section 8."""

    schema_version: Literal["r2-wp8-rubric-v1"]
    rubric_id: RegistryId
    semantic: RubricScale
    preservation: RubricScale
    naturalness: RubricScale
    defect_severity: RubricScale
    semantic_threshold: StrictInt = Field(ge=0, le=4)
    preservation_threshold: StrictInt = Field(ge=0, le=4)
    naturalness_threshold: StrictInt = Field(ge=0, le=4)
    requirement_verdicts: tuple[Literal["met", "failed", "unverifiable"], ...]
    preservation_verdicts: tuple[Literal["preserved", "violated", "unverifiable"], ...]

    @model_validator(mode="after")
    def complete(self) -> Self:
        if (
            set(self.requirement_verdicts) != {"met", "failed", "unverifiable"}
            or len(self.requirement_verdicts) != 3
        ):
            raise ValueError("requirement verdicts are exactly met, failed and unverifiable")
        if (
            set(self.preservation_verdicts) != {"preserved", "violated", "unverifiable"}
            or len(self.preservation_verdicts) != 3
        ):
            raise ValueError("preservation verdicts are exactly preserved, violated, unverifiable")
        return self


class _StrictYamlLoader(yaml.SafeLoader):  # type: ignore[misc]  # PyYAML ships untyped
    """SafeLoader that refuses duplicate keys, anchors and aliases."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("YAML aliases are not permitted in WP8 files")
        event = self.peek_event()
        if getattr(event, "anchor", None) is not None:
            raise yaml.YAMLError("YAML anchors are not permitted in WP8 files")
        return super().compose_node(parent, index)

    def construct_mapping(self, node: Any, deep: bool = False) -> Any:
        seen: set[object] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.YAMLError("duplicate YAML key")
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def load_strict_yaml(data: bytes, *, max_bytes: int) -> Any:
    """Parse one bounded UTF-8 YAML document without duplicates, anchors or aliases."""

    if not isinstance(data, bytes) or not 0 < len(data) <= max_bytes:
        raise WP8ContractError("WP8 YAML is empty or exceeds its byte bound")
    try:
        return yaml.load(data.decode("utf-8"), Loader=_StrictYamlLoader)
    except (UnicodeError, yaml.YAMLError) as error:
        raise WP8ContractError("WP8 YAML is malformed") from error


def load_strict_json(data: bytes, *, max_bytes: int) -> Any:
    """Parse bounded JSON refusing duplicate keys, non-finite numbers and deep nesting."""

    if not isinstance(data, bytes) or not 0 < len(data) <= max_bytes:
        raise WP8ContractError("WP8 JSON is empty or exceeds its byte bound")

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise WP8ContractError("duplicate JSON key")
            value[key] = item
        return value

    def refuse(_: str) -> None:
        raise WP8ContractError("non-finite JSON number")

    try:
        value = loads_bounded(
            data.decode("utf-8"),
            object_pairs_hook=unique,
            parse_constant=refuse,
            max_depth=MAX_JSON_DEPTH,
        )
    except (UnicodeError, ValueError, RecursionError) as error:
        raise WP8ContractError("WP8 JSON is malformed") from error
    _require_depth(value, MAX_JSON_DEPTH)
    return value


def _require_depth(value: object, remaining: int) -> None:
    if remaining < 0:
        raise WP8ContractError("WP8 JSON nesting exceeds its bound")
    if isinstance(value, dict):
        for item in value.values():
            _require_depth(item, remaining - 1)
    elif isinstance(value, list):
        for item in value:
            _require_depth(item, remaining - 1)
    elif isinstance(value, float) and not math.isfinite(value):
        raise WP8ContractError("non-finite JSON number")


def canonical_json(value: object) -> bytes:
    """Canonical WP8 JSON: sorted keys, ordered lists, finite numbers, compact UTF-8."""

    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def canonical_sha256(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def parse_wp8_settings(data: bytes) -> WP8Settings:
    raw = load_strict_yaml(data, max_bytes=MAX_SETTINGS_BYTES)
    if isinstance(raw, Mapping):
        for section, key in (("generation", "quality_generations_per_row"),):
            block = raw.get(section)
            if isinstance(block, Mapping) and key in block:
                raise WP8ContractError(
                    f"obsolete WP8 setting {section}.{key}: unsupported until implemented"
                )
    try:
        return WP8Settings.model_validate(raw)
    except ValueError as error:
        raise WP8ContractError("WP8 settings are invalid") from error


def parse_wp8_rubric(data: bytes, *, limits: LimitSettings) -> WP8Rubric:
    raw = load_strict_yaml(data, max_bytes=limits.max_rubric_bytes)
    try:
        rubric = WP8Rubric.model_validate(raw)
    except ValueError as error:
        raise WP8ContractError("WP8 rubric is invalid") from error
    for scale in (rubric.semantic, rubric.preservation, rubric.naturalness, rubric.defect_severity):
        if any(len(anchor) > limits.max_rubric_anchor_characters for anchor in scale.anchors):
            raise WP8ContractError("WP8 rubric exceeds max_rubric_anchor_characters")
    return rubric


@dataclass(frozen=True, slots=True, order=True)
class RowKey:
    """The frozen WP8 row identity of plan section 3."""

    suite_id: str
    case_id: str
    reference_variant: ReferenceVariant
    editor_route_id: str
    thinking_arm: ThinkingArm
    placement_phase: PlacementPhase
    experiment_stratum: Stratum
    mask_dilation_px: int

    @property
    def slug(self) -> str:
        return (
            f"{self.experiment_stratum.value}--{self.case_id}--{self.reference_variant.value}"
            f"--{self.editor_route_id}--{self.thinking_arm.value}--{self.placement_phase.value}"
            f"--{self.mask_dilation_px}px"
        )

    def as_json(self) -> dict[str, object]:
        return {
            "suite_id": self.suite_id,
            "case_id": self.case_id,
            "reference_variant": self.reference_variant.value,
            "editor_route_id": self.editor_route_id,
            "thinking_arm": self.thinking_arm.value,
            "placement_phase": self.placement_phase.value,
            "experiment_stratum": self.experiment_stratum.value,
            "mask_dilation_px": self.mask_dilation_px,
        }

    @classmethod
    def from_json(cls, value: object) -> RowKey:
        if not isinstance(value, dict) or set(value) != {
            "suite_id",
            "case_id",
            "reference_variant",
            "editor_route_id",
            "thinking_arm",
            "placement_phase",
            "experiment_stratum",
            "mask_dilation_px",
        }:
            raise WP8ContractError("row key fields are invalid")
        px = value["mask_dilation_px"]
        if type(px) is not int or px < 0:
            raise WP8ContractError("row key dilation is invalid")
        for name in ("suite_id", "case_id", "editor_route_id"):
            item = value[name]
            if not isinstance(item, str) or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", item
            ):
                raise WP8ContractError("row key identity is invalid")
        try:
            return cls(
                suite_id=value["suite_id"],
                case_id=value["case_id"],
                reference_variant=ReferenceVariant(value["reference_variant"]),
                editor_route_id=value["editor_route_id"],
                thinking_arm=ThinkingArm(value["thinking_arm"]),
                placement_phase=PlacementPhase(value["placement_phase"]),
                experiment_stratum=Stratum(value["experiment_stratum"]),
                mask_dilation_px=px,
            )
        except ValueError as error:
            raise WP8ContractError("row key enumeration is invalid") from error


@dataclass(frozen=True, slots=True)
class MatrixSlot:
    """One expanded row with what the frozen fixture and capability expect pre-call."""

    key: RowKey
    family: EditorFamily | None
    lane: Lane
    disposition: Disposition
    reason_code: str | None
    capability_annotation: str | None
    applicability_annotation: str | None
    generation_phase: GenerationPhase | None
    seed: int | None


def case_lane(case: EvaluationCase) -> Lane:
    """Derive the plan's A/P/R lane from fixture intent, never from a keyword."""

    if case.references:
        return Lane.REVIEWED_PLAN
    if case.expected_route is ExpectedRoute.REVIEW or _placement_case(case):
        return Lane.REVIEW
    return Lane.AUTONOMOUS


def _placement_case(case: EvaluationCase) -> bool:
    # The fixture marks the missing-object cases (C02/C05) as placement-approved; WP8
    # forces review_required in its own request projection (decisions 124b/127).
    return case.policy.placement_approval == "approved_scope"


def reference_variant_case_ids(suite: EvaluationSuite, case_ids: Sequence[str]) -> tuple[str, ...]:
    """Cases whose trusted references carry the decision-71 editor intent."""

    return tuple(
        case_id
        for case_id in case_ids
        if any(item.send_to_editor for item in suite.case(case_id).references)
    )


def case_disposition(
    case: EvaluationCase, variant: ReferenceVariant
) -> tuple[Disposition, str | None]:
    """The frozen pre-call expectation of one case/variant, before route capability."""

    if variant is ReferenceVariant.WITH:
        rejected = next(
            (
                item
                for item in case.references
                if item.send_to_editor
                and item.expected_applicability is ExpectedApplicability.REJECTED
            ),
            None,
        )
        if rejected is not None:
            return Disposition.REVIEW, f"reference_applicability_{rejected.rejection_reason}"
    if case.expected_route is ExpectedRoute.REVIEW:
        return Disposition.REVIEW, None
    if case.expected_route is ExpectedRoute.NO_OP:
        return Disposition.NO_OP, None
    if _placement_case(case):
        return Disposition.PLACEMENT, None
    return Disposition.EDIT, None


def validate_suite_selection(settings: WP8Settings, suite: EvaluationSuite) -> None:
    """Refuse a case list or W selection that disagrees with the frozen fixture."""

    known = [item.case_id for item in suite.cases]
    if suite.suite_id != SUITE_ID:
        raise WP8ContractError("WP8 requires the Sprint 4 C01-C14 suite")
    selected = list(settings.suite.case_ids)
    if any(item not in known for item in selected):
        raise WP8ContractError("WP8 case list names an unknown case")
    if selected != [item for item in known if item in selected]:
        raise WP8ContractError("WP8 case list must keep fixture order")
    expected_w = reference_variant_case_ids(suite, selected)
    if tuple(settings.suite.reference_variant_case_ids) != expected_w:
        raise WP8ContractError("W variants must be exactly the cases with editor references")
    probe = suite.case(settings.cancel_probe.native_case_id)
    if case_disposition(probe, ReferenceVariant.WITHOUT)[0] is not Disposition.EDIT:
        raise WP8ContractError("the native cancel probe must use an editable case")
    if settings.cancel_probe.reference_case_id is not None:
        reference = suite.case(settings.cancel_probe.reference_case_id)
        if case_disposition(reference, ReferenceVariant.WITH)[0] is not Disposition.EDIT:
            raise WP8ContractError("the reference cancel probe must use an editable W case")


def _key(
    case_id: str,
    variant: ReferenceVariant,
    route_id: str,
    *,
    suite_id: str = SUITE_ID,
    arm: ThinkingArm = ThinkingArm.OFF,
    phase: PlacementPhase = PlacementPhase.INITIAL,
    stratum: Stratum = Stratum.MAIN,
    px: int = 0,
) -> RowKey:
    return RowKey(suite_id, case_id, variant, route_id, arm, phase, stratum, px)


def _route_slot(
    settings: WP8Settings,
    route: RouteSettings,
    key: RowKey,
    lane: Lane,
    disposition: Disposition,
    reason: str | None,
    *,
    reference_runnable: Mapping[EditorFamily, bool],
    phase: GenerationPhase | None,
    seed: int | None,
) -> MatrixSlot:
    capability: str | None = None
    applicability: str | None = None
    if (
        disposition is Disposition.REVIEW
        and reason is not None
        and reason.startswith("reference_applicability_")
    ):
        applicability = reason.removeprefix("reference_applicability_")
    if key.reference_variant is ReferenceVariant.WITH:
        if route.reference_capability is ReferenceCapability.UNSUPPORTED:
            capability = REFERENCES_UNSUPPORTED
        elif route.reference_capability is ReferenceCapability.NOT_QUALIFIED:
            capability = REFERENCES_NOT_QUALIFIED
    inactive = route.runtime_profile is None
    if inactive or (
        route.family is EditorFamily.QWEN_IMAGE_2_1 and settings.qwen_mode is QwenMode.DEFER_STALE
    ):
        return MatrixSlot(
            key,
            route.family,
            lane,
            Disposition.NOT_RUN,
            STALE_QWEN_REASON,
            capability,
            applicability,
            None,
            None,
        )
    if route.family is EditorFamily.QWEN_IMAGE_2_1 and key.experiment_stratum is not Stratum.MAIN:
        return MatrixSlot(
            key,
            route.family,
            lane,
            Disposition.NOT_RUN,
            QWEN_MAIN_ONLY_REASON,
            capability,
            applicability,
            None,
            None,
        )
    if disposition is Disposition.EDIT and key.reference_variant is ReferenceVariant.WITH:
        if route.reference_capability is not ReferenceCapability.REQUIRES_REFERENCE_PROFILE:
            return MatrixSlot(
                key,
                route.family,
                lane,
                Disposition.UNSUPPORTED,
                capability,
                capability,
                applicability,
                None,
                None,
            )
        if not reference_runnable.get(route.family, False):
            return MatrixSlot(
                key,
                route.family,
                lane,
                Disposition.NOT_RUN,
                REFERENCE_EVIDENCE_STALE,
                capability,
                applicability,
                None,
                None,
            )
    return MatrixSlot(
        key,
        route.family,
        lane,
        disposition,
        reason,
        capability,
        applicability,
        phase if disposition is Disposition.EDIT else None,
        seed,
    )


def expand_main_matrix(
    settings: WP8Settings,
    suite: EvaluationSuite,
    *,
    reference_runnable: Mapping[EditorFamily, bool],
) -> tuple[MatrixSlot, ...]:
    """Expand the 48-slot main matrix (14 x 3 baseline plus C01/C13 W x 3)."""

    validate_suite_selection(settings, suite)
    slots: list[MatrixSlot] = []
    for case_id in settings.suite.case_ids:
        case = suite.case(case_id)
        variants = [ReferenceVariant.WITHOUT]
        if case_id in settings.suite.reference_variant_case_ids:
            variants.append(ReferenceVariant.WITH)
        lane = case_lane(case)
        for variant in variants:
            disposition, reason = case_disposition(case, variant)
            if disposition is Disposition.PLACEMENT:
                # The initial phase stops review-required before any editor call.
                disposition, reason = Disposition.REVIEW, None
            for route in settings.routes:
                slots.append(
                    _route_slot(
                        settings,
                        route,
                        _key(case_id, variant, route.route_id),
                        lane,
                        disposition,
                        reason,
                        reference_runnable=reference_runnable,
                        phase=GenerationPhase.INITIAL,
                        seed=settings.generation.case_seeds[case_id],
                    )
                )
    return tuple(slots)


def expand_linked_strata(
    settings: WP8Settings,
    suite: EvaluationSuite,
    supplement_case_ids: Sequence[str],
    *,
    reference_runnable: Mapping[EditorFamily, bool],
) -> tuple[MatrixSlot, ...]:
    """Diagnostic, thinking, placement-continuation and cancel-probe strata."""

    if tuple(supplement_case_ids) != tuple(settings.suite.supplement_case_ids):
        raise WP8ContractError("diagnostic cases differ from the frozen supplement list")
    slots: list[MatrixSlot] = []
    for case_id in supplement_case_ids:
        for route in settings.routes:
            slots.append(
                _route_slot(
                    settings,
                    route,
                    _key(
                        case_id,
                        ReferenceVariant.WITHOUT,
                        route.route_id,
                        suite_id=SUPPLEMENT_SUITE_ID,
                        stratum=Stratum.DIAGNOSTIC,
                    ),
                    Lane.REVIEWED_PLAN,
                    Disposition.EDIT,
                    None,
                    reference_runnable=reference_runnable,
                    phase=GenerationPhase.DIAGNOSTIC,
                    seed=settings.generation.supplement_seeds[case_id],
                )
            )
    measured = set(settings.thinking.measured_stages)
    for suite_id, case_ids in (
        (SUITE_ID, settings.suite.case_ids),
        (SUPPLEMENT_SUITE_ID, tuple(supplement_case_ids)),
    ):
        for case_id in case_ids:
            lane = case_lane(suite.case(case_id)) if suite_id == SUITE_ID else Lane.REVIEWED_PLAN
            for arm, stage in (
                (ThinkingArm.PLANNER_ON, "planner"),
                (ThinkingArm.AUDIT_ON, "audit"),
                (ThinkingArm.VERIFICATION_ON, "verification"),
            ):
                if stage == "verification":
                    disposition, reason = Disposition.NOT_RUN, NO_VERIFICATION_REPLAY_SEAM
                elif stage not in measured:
                    disposition, reason = Disposition.NOT_RUN, THINKING_STAGE_NOT_MEASURED
                else:
                    disposition, reason = Disposition.PLANNING, None
                slots.append(
                    MatrixSlot(
                        _key(
                            case_id,
                            ReferenceVariant.WITHOUT,
                            PLANNER_ONLY_ROUTE,
                            suite_id=suite_id,
                            arm=arm,
                            stratum=Stratum.THINKING,
                        ),
                        None,
                        lane,
                        disposition,
                        reason,
                        None,
                        None,
                        None,
                        None,
                    )
                )
    for case_id in settings.suite.case_ids:
        case = suite.case(case_id)
        if case_disposition(case, ReferenceVariant.WITHOUT)[0] is not Disposition.PLACEMENT:
            continue
        for route in settings.routes:
            slot = _route_slot(
                settings,
                route,
                _key(
                    case_id,
                    ReferenceVariant.WITHOUT,
                    route.route_id,
                    phase=PlacementPhase.CONTINUATION,
                    stratum=Stratum.PLACEMENT,
                ),
                Lane.REVIEW,
                Disposition.EDIT,
                None,
                reference_runnable=reference_runnable,
                phase=GenerationPhase.PLACEMENT,
                seed=settings.generation.case_seeds[case_id],
            )
            if (
                slot.disposition is Disposition.EDIT
                and settings.c2.disposition is C2Disposition.BLOCKED
            ):
                slot = MatrixSlot(
                    slot.key,
                    slot.family,
                    slot.lane,
                    Disposition.NOT_RUN,
                    C2_BLOCKED_REASON,
                    None,
                    None,
                    None,
                    None,
                )
            slots.append(slot)
    probes = [(settings.cancel_probe.native_case_id, ReferenceVariant.WITHOUT)]
    if settings.cancel_probe.reference_case_id is not None:
        probes.append((settings.cancel_probe.reference_case_id, ReferenceVariant.WITH))
    for case_id, variant in probes:
        for route in settings.routes:
            if variant is ReferenceVariant.WITH and (
                route.reference_capability is not ReferenceCapability.REQUIRES_REFERENCE_PROFILE
            ):
                continue
            slots.append(
                _route_slot(
                    settings,
                    route,
                    _key(case_id, variant, route.route_id, stratum=Stratum.CANCEL_PROBE),
                    Lane.REVIEWED_PLAN,
                    Disposition.EDIT,
                    None,
                    reference_runnable=reference_runnable,
                    phase=GenerationPhase.CANCEL_PROBE,
                    seed=settings.generation.case_seeds[case_id],
                )
            )
    return tuple(slots)


@dataclass(frozen=True, slots=True)
class CallSheet:
    """Exact generation reservations; the ledger never grants more than these."""

    reservations: Mapping[EditorFamily, Mapping[GenerationPhase, int]]
    total: int
    max_generation_invocations: int

    def as_json(self) -> dict[str, object]:
        return {
            "reservations": {
                family.value: {phase.value: count for phase, count in sorted(phases.items())}
                for family, phases in sorted(self.reservations.items())
            },
            "total": self.total,
            "max_generation_invocations": self.max_generation_invocations,
        }


def build_call_sheet(settings: WP8Settings, slots: Sequence[MatrixSlot]) -> CallSheet:
    """Derive per-family/phase reservations and refuse any cap that cannot admit them.

    Dilation reserves ``max_case_variants_per_editor`` x widths per active family; its
    keys are selected later by the frozen selection receipt, never beyond this sheet.
    """

    reservations: dict[EditorFamily, dict[GenerationPhase, int]] = {
        route.family: dict.fromkeys(GenerationPhase, 0) for route in settings.active_routes
    }
    for slot in slots:
        if slot.generation_phase is None or slot.family is None:
            continue
        if slot.family not in reservations:
            raise WP8ContractError("a generation slot names an inactive family")
        reservations[slot.family][slot.generation_phase] += 1
    widths = len(settings.dilation.probe_widths)
    for family, phases in reservations.items():
        # Decision 131: the Qwen route runs only the main cases, so no dilation reserve.
        phases[GenerationPhase.DILATION] = (
            0
            if family is EditorFamily.QWEN_IMAGE_2_1
            else settings.dilation.max_case_variants_per_editor * widths
        )
    for family, phases in reservations.items():
        caps = settings.budget.phase_caps[family]
        for phase, count in phases.items():
            if count > caps[phase]:
                raise WP8ContractError(
                    f"{family.value} {phase.value} cap cannot admit the frozen call sheet"
                )
    total = sum(sum(item.values()) for item in reservations.values())
    if total > settings.budget.max_generation_invocations:
        raise WP8ContractError("the call sheet exceeds max_generation_invocations")
    return CallSheet(
        reservations={family: dict(phases) for family, phases in reservations.items()},
        total=total,
        max_generation_invocations=settings.budget.max_generation_invocations,
    )


def matrix_sha256(slots: Sequence[MatrixSlot]) -> str:
    """Hash the ordered expanded row keys with the versioned canonical JSON."""

    return canonical_sha256(
        {
            "canonical_json_revision": CANONICAL_JSON_REVISION,
            "row_keys": [slot.key.as_json() for slot in slots],
        }
    )


def require_unique_slots(slots: Sequence[MatrixSlot], *, max_rows: int) -> None:
    keys = Counter(slot.key for slot in slots)
    if any(count > 1 for count in keys.values()):
        raise WP8ContractError("the expanded matrix repeats a row key")
    slugs = Counter(slot.key.slug.casefold() for slot in slots)
    if any(count > 1 for count in slugs.values()):
        raise WP8ContractError("the expanded matrix repeats a row slug")
    if len(slots) > max_rows:
        raise WP8ContractError("the expanded matrix exceeds max_rows")


@dataclass(frozen=True, slots=True)
class Debit:
    sequence: int
    row_slug: str
    family: EditorFamily
    phase: GenerationPhase


class GenerationLedger:
    """Pure create-only arithmetic over the frozen call sheet.

    One debit per row: a row is never regenerated, and a cancelled or ambiguous
    generation stays debited. The caller persists each debit create-only before it
    dispatches and rebuilds this ledger from those receipts in every phase.
    """

    def __init__(self, sheet: CallSheet, debits: Sequence[Debit] = ()) -> None:
        self._sheet = sheet
        self._debits: list[Debit] = []
        for item in sorted(debits, key=lambda debit: debit.sequence):
            self._apply(item)

    @property
    def debits(self) -> tuple[Debit, ...]:
        return tuple(self._debits)

    def used(self, family: EditorFamily, phase: GenerationPhase) -> int:
        return sum(1 for item in self._debits if item.family is family and item.phase is phase)

    def remaining(self, family: EditorFamily, phase: GenerationPhase) -> int:
        reserved = self._sheet.reservations.get(family, {}).get(phase, 0)
        return reserved - self.used(family, phase)

    def next_debit(self, row_slug: str, family: EditorFamily, phase: GenerationPhase) -> Debit:
        debit = Debit(len(self._debits) + 1, row_slug, family, phase)
        self._check(debit)
        return debit

    def record(self, debit: Debit) -> None:
        self._apply(debit)

    def _check(self, debit: Debit) -> None:
        if debit.sequence != len(self._debits) + 1:
            raise WP8ContractError("generation debits must be contiguous")
        if any(item.row_slug == debit.row_slug for item in self._debits):
            raise WP8ContractError("a WP8 row is never regenerated")
        if self.remaining(debit.family, debit.phase) < 1:
            raise WP8ContractError("the frozen call sheet has no reservation left")
        if len(self._debits) + 1 > self._sheet.total:
            raise WP8ContractError("the frozen call sheet total is exhausted")

    def _apply(self, debit: Debit) -> None:
        self._check(debit)
        self._debits.append(debit)


# Protocol-bound outcome map from the durable job state and its fixed reason code.
_STATE_OUTCOMES: Mapping[str, Outcome] = {
    "awaiting_plan_review": Outcome.PLAN_READY,
    "awaiting_candidate_review": Outcome.CANDIDATE_PENDING_REVIEW,
    "needs_review": Outcome.REVIEW,
    "completed_unverified": Outcome.REVIEW,
    "cancelled": Outcome.CANCELLED,
    "timed_out": Outcome.TIMED_OUT,
}
_REASON_OUTCOMES: Mapping[tuple[str, str], Outcome] = {
    ("completed", "planning_no_op"): Outcome.NO_OP,
    ("completed", "candidate_accepted_by_review"): Outcome.COMPLETED,
    ("completed", "candidate_accepted_automatically"): Outcome.COMPLETED,
    ("failed", "candidate_route_unsupported"): Outcome.UNSUPPORTED,
    ("failed", "candidate_rejected_by_gate"): Outcome.REJECTED,
    ("failed", "candidate_rejected_by_review"): Outcome.REJECTED,
    ("failed", "evaluation_candidate_not_production_eligible"): Outcome.REJECTED,
    ("failed", "job_deadline_exceeded"): Outcome.TIMED_OUT,
    ("failed", "candidate_deadline_exceeded"): Outcome.TIMED_OUT,
}
TERMINAL_STATES = frozenset(
    {"completed", "completed_unverified", "needs_review", "failed", "cancelled", "timed_out"}
)
PLANNING_STABLE_STATES = TERMINAL_STATES | {"awaiting_plan_review"}
CANDIDATE_STABLE_STATES = TERMINAL_STATES | {"awaiting_candidate_review"}


def outcome_for_state(state: str, reason_code: str | None) -> Outcome:
    """Map one durable job receipt to a WP8 outcome without inferring from free text."""

    if state in _STATE_OUTCOMES:
        return _STATE_OUTCOMES[state]
    if reason_code is not None and (state, reason_code) in _REASON_OUTCOMES:
        return _REASON_OUTCOMES[(state, reason_code)]
    if state == "failed":
        return Outcome.FAILED
    # An unmapped completion is never presented as a pass.
    raise WP8ContractError("job state is not a mapped WP8 outcome")


ReasonCode = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9_.:-]*$")
]
RelativeArtifactPath = Annotated[str, StringConstraints(min_length=1, max_length=512)]


class ArtifactRef(_Strict):
    kind: Literal[
        "plan_review_bundle",
        "raw_candidate",
        "composite_candidate",
        "support_mask",
        "technical_report",
        "visual_report",
        "final_report",
        "source_image",
        "reference_image",
        "operator_output",
    ]
    relative_path: RelativeArtifactPath
    sha256: Sha256Digest
    byte_count: StrictInt = Field(ge=1)
    media_type: Literal["application/json", "image/png", "image/jpeg", "image/webp"]

    @field_validator("relative_path")
    @classmethod
    def contained(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (
            "\\" in value
            or path.is_absolute()
            or ".." in path.parts
            or path.as_posix() != value
            or ":" in value
        ):
            raise ValueError("artifact path must be relative to the run root")
        return value


class RowTimings(_Strict):
    planning_seconds: StrictFloat | None
    candidate_seconds: StrictFloat | None
    total_seconds: StrictFloat | None

    @model_validator(mode="after")
    def finite(self) -> Self:
        for value in (self.planning_seconds, self.candidate_seconds, self.total_seconds):
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError("row timings must be finite and non-negative")
        return self


class StageMeasurement(_Strict):
    """Receipt-bound stage observations; whole-job durations are never substitutes."""

    stage: Literal["planner", "audit", "verification"]
    input_sha256: Sha256Digest
    attempts: StrictInt = Field(ge=1)
    seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    failed: StrictBool


class PlanningEvidence(_Strict):
    job_state: str = Field(min_length=1, max_length=64)
    reason_code: ReasonCode | None
    bundle_sha256: Sha256Digest | None
    recommendation: Literal["unchanged", "edit", "review"] | None
    expectation_status: Literal["scored", "not_frozen", "no_plan"]
    missing_expectations: tuple[RegistryId, ...]
    mismatched_expectations: tuple[RegistryId, ...]
    route_safe: StrictBool | None
    stage_measurements: tuple[StageMeasurement, ...] = ()

    @model_validator(mode="after")
    def unique_stages(self) -> Self:
        stages = [item.stage for item in self.stage_measurements]
        if len(stages) != len(set(stages)):
            raise ValueError("stage measurements must be unique")
        return self


WatchdogTrigger = Literal[
    "generation_deadline",
    "dispatch_deadline",
    "first_step_stall",
    "step_stall",
    "tail_stall",
    "telemetry_unavailable",
    "cancel_probe",
]


def _finite_or_none(*values: float | None) -> None:
    for value in values:
        if value is not None and (not math.isfinite(value) or value < 0):
            raise ValueError("watchdog and release times must be finite and non-negative")


class WatchdogEvidence(_Strict):
    """Decision 53: what the per-generation step watchdog observed for one row."""

    generation_deadline_seconds: StrictFloat
    elapsed_seconds: StrictFloat
    generation_seconds: StrictFloat | None = None
    triggered: StrictBool
    trigger_reason: WatchdogTrigger | None
    # frozen: compared against a frozen baseline; calibrating: this generation is the
    # one calibration call of its identity (deadline-bounded only).
    baseline_status: Literal["frozen", "calibrating"]
    baseline_sha256: Sha256Digest | None
    step_slowdown_factor: StrictFloat
    telemetry_generation: StrictInt | None = Field(ge=1)
    steps_completed: StrictInt = Field(ge=0)
    total_steps: StrictInt | None = Field(ge=1)
    first_step_seconds: StrictFloat | None
    max_step_seconds: StrictFloat | None
    tail_seconds: StrictFloat | None
    cancel_acknowledged: StrictBool | None
    escalated: StrictBool

    @model_validator(mode="after")
    def consistent(self) -> Self:
        _finite_or_none(
            self.generation_deadline_seconds,
            self.elapsed_seconds,
            self.generation_seconds,
            self.first_step_seconds,
            self.max_step_seconds,
            self.tail_seconds,
        )
        if self.triggered != (self.trigger_reason is not None):
            raise ValueError("a triggered watchdog names its trigger")
        if not self.triggered and (self.cancel_acknowledged is not None or self.escalated):
            raise ValueError("an untriggered watchdog neither cancels nor escalates")
        if self.escalated and self.cancel_acknowledged is not False:
            raise ValueError("an owned stop escalates only an unacknowledged cancel")
        if (self.baseline_status == "frozen") != (self.baseline_sha256 is not None):
            raise ValueError("a frozen baseline names its digest; a calibration has none")
        if not math.isfinite(self.step_slowdown_factor) or not self.step_slowdown_factor > 1.0:
            raise ValueError("watchdog slowdown factor must be finite and above 1")
        if self.total_steps is not None and self.steps_completed > self.total_steps:
            raise ValueError("watchdog steps exceed the generation total")
        return self


class ReleaseEvidence(_Strict):
    """Cancel acknowledgement and the RAM/GPU return sample after one heavy job."""

    cancel_requested: StrictBool
    acknowledged_seconds: StrictFloat | None
    terminal_state: str = Field(min_length=1, max_length=64)
    resources_returned: StrictBool
    host_available_delta_bytes: StrictInt | None
    gpu_used_delta_mib: StrictInt | None
    # Indices of the local NVIDIA inventory the harness probed (``InventoryProbe``); the
    # integrity check is ``verify_release``, which refuses a device set that differs from the
    # probed one, so the record carries no index ceiling (a record-shape bound, not a profile one).
    devices: tuple[Annotated[int, Field(strict=True, ge=0)], ...]
    waited_seconds: StrictFloat

    @model_validator(mode="after")
    def consistent(self) -> Self:
        _finite_or_none(self.acknowledged_seconds, self.waited_seconds)
        if self.acknowledged_seconds is not None and not self.cancel_requested:
            raise ValueError("only a requested cancel is acknowledged")
        if self.resources_returned and self.host_available_delta_bytes is None:
            raise ValueError("returned resources name the measured host delta")
        if (self.gpu_used_delta_mib is None) != (not self.devices):
            raise ValueError("a GPU return delta is measured exactly when devices are owned")
        if len(self.devices) != len(set(self.devices)):
            raise ValueError("released devices must be unique")
        return self


class RowRecord(_Strict):
    """One immutable stage receipt of one row (prepare, plan, execute or review)."""

    schema_version: Literal["r2-wp8-row-v1"]
    run_id: RunId
    stage: Literal["prepare", "plan", "execute", "review"]
    previous_receipt_sha256: Sha256Digest | None
    key: Mapping[str, object]
    family: EditorFamily | None
    lane: Lane
    actual_lane: ActualLane
    outcome: Outcome
    reason_code: ReasonCode | None
    capability_annotation: ReasonCode | None
    applicability_annotation: ReasonCode | None
    generation_calls: StrictInt = Field(ge=0, le=1)
    job_id: RegistryId | None
    parent_job_id: RegistryId | None
    authorization_id: RegistryId | None
    profile_sha256: Sha256Digest | None
    config_sha256: Sha256Digest | None
    seed: StrictInt | None
    fully_autonomous_success: StrictBool
    operator_assisted: StrictBool
    timings: RowTimings
    artifacts: Annotated[tuple[ArtifactRef, ...], Field(max_length=32)]
    planning: PlanningEvidence | None
    watchdog: WatchdogEvidence | None
    release: ReleaseEvidence | None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        RowKey.from_json(dict(self.key))
        # A review stop may follow a debited generation (the durable job can end in
        # needs_review after its candidate ran), so only these outcomes are zero-call.
        zero_call = {
            Outcome.NOT_RUN,
            Outcome.NO_OP,
            Outcome.UNSUPPORTED,
            Outcome.PLAN_READY,
        }
        if self.outcome is Outcome.NOT_RUN and (
            self.reason_code is None or self.job_id is not None or self.artifacts
        ):
            raise ValueError("not_run rows carry a reason and no job evidence")
        if self.outcome in zero_call and self.generation_calls != 0:
            raise ValueError("safe stops and not_run rows debit no generation")
        if self.outcome is Outcome.PLAN_READY and (
            self.stage != "plan" or self.job_id is None or self.planning is None
        ):
            raise ValueError("a plan-ready receipt is a plan stage with its job and plan")
        if self.outcome in {
            Outcome.COMPLETED,
            Outcome.CANDIDATE_PENDING_REVIEW,
            Outcome.REJECTED,
        } and (self.generation_calls != 1 or self.job_id is None):
            raise ValueError("a candidate outcome needs its job and one debited generation")
        if self.generation_calls == 1 and self.job_id is None:
            raise ValueError("a debited generation names its durable job")
        if self.fully_autonomous_success and (
            self.lane is not Lane.AUTONOMOUS
            or self.operator_assisted
            or self.outcome is not Outcome.COMPLETED
        ):
            raise ValueError("fully autonomous success excludes operator authority")
        if self.actual_lane is ActualLane.REVIEWED_PLAN and not self.operator_assisted:
            raise ValueError("a reviewed plan is operator-assisted")
        paths = [item.relative_path for item in self.artifacts]
        if len(paths) != len(set(paths)):
            raise ValueError("row artifacts must be unique")
        return self

    @property
    def row_key(self) -> RowKey:
        return RowKey.from_json(dict(self.key))


class RequirementVerdict(_Strict):
    requirement_id: RegistryId
    verdict: Literal["met", "failed", "unverifiable"]
    rationale: str = Field(min_length=1, max_length=2_048)


class PreservationVerdict(_Strict):
    goal_id: RegistryId
    verdict: Literal["preserved", "violated", "unverifiable"]
    rationale: str = Field(min_length=1, max_length=2_048)


class ScoreRecord(_Strict):
    """One scorer's frozen rubric scores for one raw or final image."""

    schema_version: Literal["r2-wp8-score-v1"]
    run_id: RunId
    row_slug: str = Field(min_length=1, max_length=256)
    image_role: Literal["raw", "final"]
    candidate_sha256: Sha256Digest
    rubric_sha256: Sha256Digest
    scorer: ScorerIdentity
    review_label: Literal["agent review under user delegation", "human review"]
    scored_at: str = Field(min_length=20, max_length=40)
    inspection_scale: Literal["canonical", "final_display", "canonical_and_final_display"]
    viewed: Literal[True]
    semantic: StrictInt = Field(ge=0, le=4)
    preservation: StrictInt = Field(ge=0, le=4)
    naturalness: StrictInt = Field(ge=0, le=4)
    defect_severity: StrictInt | None = Field(ge=0, le=4)
    requirement_verdicts: Annotated[tuple[RequirementVerdict, ...], Field(max_length=64)]
    preservation_verdicts: Annotated[tuple[PreservationVerdict, ...], Field(max_length=64)]
    rationale: str = Field(min_length=1, max_length=4_096)

    @field_validator("scored_at")
    @classmethod
    def aware_time(cls, value: str) -> str:
        from datetime import datetime

        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as error:
            raise ValueError("scored_at must be an ISO-8601 time") from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("scored_at must include a timezone")
        return value

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.scorer.host == "human") != (self.review_label == "human review"):
            raise ValueError("agent scores are labelled agent review under user delegation")
        ids = [item.requirement_id for item in self.requirement_verdicts]
        if len(ids) != len(set(ids)):
            raise ValueError("requirement verdicts must be unique")
        goals = [item.goal_id for item in self.preservation_verdicts]
        if len(goals) != len(set(goals)):
            raise ValueError("preservation verdicts must be unique")
        return self

    def visually_acceptable(self, rubric: WP8Rubric) -> bool:
        """Section 8: every mandatory item met, nothing violated or unknown, all >= 3."""

        return (
            bool(self.requirement_verdicts)
            and bool(self.preservation_verdicts)
            and self.inspection_scale == "canonical_and_final_display"
            and all(item.verdict == "met" for item in self.requirement_verdicts)
            and all(item.verdict == "preserved" for item in self.preservation_verdicts)
            and self.semantic >= rubric.semantic_threshold
            and self.preservation >= rubric.preservation_threshold
            and self.naturalness >= rubric.naturalness_threshold
        )

    def require_coverage(
        self, required_goals: frozenset[str], required_scales: frozenset[str]
    ) -> None:
        """Require the independently frozen candidate context at import and reload."""

        covered = frozenset(item.goal_id for item in self.preservation_verdicts)
        if not required_goals or covered != required_goals:
            raise WP8ContractError("score must judge exactly the required preservation goals")
        scales = (
            frozenset({"canonical", "final_display"})
            if self.inspection_scale == "canonical_and_final_display"
            else frozenset({self.inspection_scale})
        )
        if not required_scales or not required_scales <= scales:
            raise WP8ContractError("score lacks required inspection scales")


__all__ = [
    "C2_BLOCKED_REASON",
    "C2_GATE_NOT_PASSED",
    "CANDIDATE_STABLE_STATES",
    "CANONICAL_JSON_REVISION",
    "DEBIT_SCHEMA",
    "DILATION_SELECTION_SCHEMA",
    "FAMILY_SEAL_SCHEMA",
    "FREEZE_SCHEMA",
    "GROUNDING_SCHEMA",
    "KEPT_HOST_DECISION",
    "MANIFEST_SCHEMA",
    "MAX_JSON_DEPTH",
    "MAX_SETTINGS_BYTES",
    "NO_VERIFICATION_REPLAY_SEAM",
    "OWNER_SCHEMA",
    "PHASE_NOT_REACHED",
    "PHASE_SCHEMA",
    "PLANNER_ONLY_ROUTE",
    "PLANNING_STABLE_STATES",
    "QWEN_ADMISSION_SCHEMA",
    "QWEN_INCLUDE_DECISION",
    "QWEN_MAIN_ONLY_REASON",
    "QWEN_REQUALIFICATION_FAILED",
    "QWEN_SELECTION_DECISION",
    "REFERENCES_NOT_QUALIFIED",
    "REFERENCES_UNSUPPORTED",
    "REFERENCE_EVIDENCE_STALE",
    "REPORT_SCHEMA",
    "ROUTE_EVIDENCE_STALE",
    "ROW_SCHEMA",
    "RUBRIC_SCHEMA",
    "SCORE_SCHEMA",
    "SETTINGS_SCHEMA",
    "STALE_QWEN_REASON",
    "STEP_BASELINE_MISSING",
    "STEP_BASELINE_SCHEMA",
    "SUITE_ID",
    "SUPPLEMENT_SUITE_ID",
    "TERMINAL_STATES",
    "THINKING_STAGE_NOT_MEASURED",
    "UNATTENDED_DECISION",
    "ActualLane",
    "ArtifactRef",
    "AuthoritySettings",
    "BudgetSettings",
    "C2Disposition",
    "C2Settings",
    "CallSheet",
    "CancelProbeSettings",
    "Debit",
    "DeliverySettings",
    "DilationSettings",
    "Disposition",
    "EditorFamily",
    "GenerationLedger",
    "GenerationPhase",
    "GenerationSettings",
    "Lane",
    "LimitSettings",
    "MatrixSlot",
    "Outcome",
    "OwnedServiceSettings",
    "PathSettings",
    "PlacementPhase",
    "PlanningEvidence",
    "PreservationVerdict",
    "QwenMode",
    "ReferenceCapability",
    "ReferenceVariant",
    "ReleaseEvidence",
    "RequirementVerdict",
    "ResourceSettings",
    "RouteSettings",
    "RowKey",
    "RowRecord",
    "RowTimings",
    "RunId",
    "ScoreRecord",
    "ScorerIdentity",
    "ScoringSettings",
    "ServeCommand",
    "ServiceId",
    "Stratum",
    "SuiteSettings",
    "ThinkingArm",
    "ThinkingSettings",
    "WP8ContractError",
    "WP8Rubric",
    "WP8Settings",
    "WatchdogEvidence",
    "WatchdogTrigger",
    "build_call_sheet",
    "canonical_json",
    "canonical_sha256",
    "case_disposition",
    "case_lane",
    "expand_linked_strata",
    "expand_main_matrix",
    "load_strict_json",
    "load_strict_yaml",
    "matrix_sha256",
    "outcome_for_state",
    "parse_wp8_rubric",
    "parse_wp8_settings",
    "reference_variant_case_ids",
    "require_unique_slots",
    "validate_suite_selection",
]
