"""Decision 305: named speed-versus-certainty methods and the per-method comparison report.

``method_labels`` names, for one validated runtime profile, the value of every setting in the
speed-versus-certainty inventory (``METHOD_SETTINGS``). Each label is read from an existing
validated configuration key; this module adds no setting of its own. The R3-E2E driver writes
the labels into each run's ``environment.json`` beside the runtime configuration digest, so a
run's method comes from its own evidence and is never typed by hand.

``comparison_report`` reads finished R3-E2E runs (``environment.json``, ``plan.json``,
``run-summary.json``) and groups their jobs by method labels, runtime configuration digest,
GPU inventory and the declared warm or cold state. It is a sibling of ``wp8_report`` (which
reads sealed R2 WP8 runs, a different evidence format), not an extension of it.

Fail-closed invariants (decision 130 allowlists):

- a job counts as an automatic pass only when its driver status is ``completed`` and the
  pipeline recorded ``passed: true``; a ``completed`` row without it refuses the report, and
  every other status is never a pass;
- an unknown driver status, a missing or extra method label, an unequal prompt set, an
  unfinished run or two runs whose identical runtime digest names different methods refuse the
  report (never a partial table);
- latency percentiles include every job that ran, failed and timed-out jobs included; a
  timed-out wall time is a lower bound, so the target verdict is ``met`` only when the
  percentile still meets the target with every timed-out job taken as infinitely slow, and a
  group with a job that never ran (skipped, refused) has no verdict;
- the false-pass rate is measured only when every automatic pass carries the user's label; it
  is never inferred.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from image_correction.claude_settings import CLAUDE_ESCALATION_CALL_ROLES, ClaudeSettings
from image_correction.config import RuntimeSettings
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.verifier_switch import (
    DECISION_198,
    HumanLabel,
    VerifierMeasurementRecord,
    switch_report,
)

# Protocol-bound: the document schemas this module reads and writes.
SPEC_SCHEMA: Final = "method-comparison-spec/1"
LABELS_SCHEMA: Final = "method-comparison-labels/1"
REPORT_SCHEMA: Final = "method-comparison-report/1"
# Protocol-bound: the R3-E2E driver's plan schema (``run_generation_e2e.PLAN_SCHEMA``).
E2E_PLAN_SCHEMA: Final = "r3-e2e-generation-plan/1"
# Protocol-bound parser limits: a document above these is not one this module reads.
MAX_SPEC_BYTES: Final = 1_048_576
MAX_LABELS_BYTES: Final = 1_048_576
MAX_RUN_DOCUMENT_BYTES: Final = 67_108_864
MAX_RUNS: Final = 64
# Protocol-bound label values: a block that is missing, a field that is null.
ABSENT: Final = "absent"
UNSET: Final = "unset"


@dataclass(frozen=True, slots=True)
class MethodSetting:
    """One inventoried speed-versus-certainty setting and the key it is read from."""

    label: str
    source: str
    tradeoff: str


# Decision 305.4: the inventory. Every entry is an existing validated key; the label names the
# method a run used. The certain value of each is the profile's own (production profiles keep
# it); a variant profile is an evaluation example only.
METHOD_SETTINGS: Final[tuple[MethodSetting, ...]] = (
    MethodSetting(
        "relative_count_method",
        "correction.review.relative_count_method",
        "sam_cross_check adds one SAM source count per relative COUNT edit; unverified skips "
        "it and the form always ends unverified (decision 304)",
    ),
    MethodSetting(
        "automatic_count_pass",
        "correction.review.automatic_count_pass",
        "count_verified lets a verified COUNT edit pass; completed_unverified_only ends it "
        "unverified",
    ),
    MethodSetting(
        "automatic_global_pass",
        "correction.review.automatic_global_pass",
        "structure_verified lets a verified global edit pass; completed_unverified_only ends it "
        "unverified",
    ),
    MethodSetting(
        "edit_batching",
        "correction.edit_batching.mode",
        "batched/one_pass/sequential: editor passes per plan, each verified, then one whole "
        "verification",
    ),
    MethodSetting(
        "execution_max_edit_rounds",
        "execution.max_edit_rounds",
        "same-editor re-edit rounds the deployment allows (decision 282c)",
    ),
    MethodSetting(
        "generation_correction",
        "generation_pipeline.correction.mode/correct_when",
        "whether a generated candidate is corrected, and when",
    ),
    MethodSetting(
        "generation_correction_max_edit_rounds",
        "generation_pipeline.correction.max_edit_rounds",
        "re-edit rounds a generation correction asks for",
    ),
    MethodSetting(
        "count_reseed",
        "generation_pipeline.count_reseed.enabled/max_rounds",
        "extra generation rounds for a count the candidates missed (decision 295 F3)",
    ),
    MethodSetting(
        "identity_metric",
        "generation_pipeline.acceptance.identity_metric",
        "off/report/gate: identity metric calls and whether they gate",
    ),
    MethodSetting(
        "reference_verification",
        "generation_pipeline.retrieval.reference_verification.mode",
        "one VLM check of retrieved references before generation",
    ),
    MethodSetting(
        "verifier_thinking",
        "vision.thinking",
        "VLM thinking tokens on every verification call",
    ),
    MethodSetting(
        "claude_escalation",
        "claude.escalation (enabled and allowed roles)",
        "the labelled decision-236 Claude escalation calls (decision 236)",
    ),
)
METHOD_LABEL_KEYS: Final[tuple[str, ...]] = tuple(item.label for item in METHOD_SETTINGS)
# Decision 305.4: variants that would relax a gate are listed for a user decision, never
# implemented as a selectable method.
GATE_RELAXING_CANDIDATES: Final[tuple[str, ...]] = (
    "edit_batching whole-only verification (skip the per-pass verification and keep only the "
    "whole check): relaxes the per-pass gate (R-031, R-033)",
)


def _text(value: object) -> str:
    if value is None:
        return UNSET
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def method_labels(settings: RuntimeSettings) -> dict[str, str]:
    """The method label of every inventoried setting of ``settings`` (``METHOD_LABEL_KEYS``)."""

    if not isinstance(settings, RuntimeSettings):
        raise TypeError("method labels need validated RuntimeSettings")
    correction = settings.correction
    pipeline = settings.generation_pipeline
    generation_correction = None if pipeline is None else pipeline.correction
    reseed = None if pipeline is None else pipeline.count_reseed
    claude = settings.claude
    labels = {
        "relative_count_method": (
            ABSENT if correction is None else correction.review.relative_count_method
        ),
        "automatic_count_pass": (
            ABSENT if correction is None else _text(correction.review.automatic_count_pass)
        ),
        "automatic_global_pass": (
            ABSENT if correction is None else _text(correction.review.automatic_global_pass)
        ),
        "edit_batching": (
            ABSENT
            if correction is None or correction.edit_batching is None
            else correction.edit_batching.mode
        ),
        "execution_max_edit_rounds": _text(settings.execution.max_edit_rounds),
        "generation_correction": (
            ABSENT
            if generation_correction is None
            else (
                "off"
                if generation_correction.mode == "off"
                else f"{generation_correction.mode}:{generation_correction.correct_when}"
            )
        ),
        "generation_correction_max_edit_rounds": (
            ABSENT
            if generation_correction is None
            else _text(generation_correction.max_edit_rounds)
        ),
        "count_reseed": (
            ABSENT
            if reseed is None
            else (f"rounds:{reseed.max_rounds}" if reseed.enabled else "off")
        ),
        "identity_metric": ABSENT if pipeline is None else pipeline.acceptance.identity_metric,
        "reference_verification": (
            ABSENT if pipeline is None else pipeline.retrieval.reference_verification.mode
        ),
        "verifier_thinking": ABSENT if settings.vision is None else _text(settings.vision.thinking),
        "claude_escalation": _escalation_label(claude),
    }
    return labels


def _escalation_label(claude: ClaudeSettings | None) -> str:
    if claude is None:
        return ABSENT
    allowed = [
        role
        for role in CLAUDE_ESCALATION_CALL_ROLES
        if claude.enabled and claude.escalation.allows(role)
    ]
    return "+".join(allowed) if allowed else "off"


# --- the comparison report --------------------------------------------------------------

JobClass = Literal["passed", "unverified", "failed", "timed_out", "unmeasured"]
# Decision 130 allowlist: every status the R3-E2E driver writes (the generation terminal
# states, its deadline outcomes, its evidence and service refusals, its skips). An unknown
# status refuses the report.
STATUS_CLASSES: Final[Mapping[str, JobClass]] = MappingProxyType(
    {
        "completed": "passed",
        "completed_unverified": "unverified",
        "needs_review": "unverified",
        "not_completed": "failed",
        "failed": "failed",
        "cancelled": "failed",
        "evidence_incomplete": "failed",
        "timed_out": "timed_out",
        "deadline_cancelled_job": "timed_out",
        "deadline_cancelled_run": "timed_out",
        "deadline_not_terminal_job": "timed_out",
        "deadline_not_terminal_run": "timed_out",
        "submit_refused": "unmeasured",
        "service_error": "unmeasured",
        "skipped_after_abort": "unmeasured",
        "skipped_gemini_budget": "unmeasured",
        "skipped_run_deadline": "unmeasured",
    }
)
JOB_CLASSES: Final[tuple[JobClass, ...]] = (
    "passed",
    "unverified",
    "failed",
    "timed_out",
    "unmeasured",
)
_SHA256_PATTERN: Final = r"^[0-9a-f]{64}$"
_CASE_KEYS: Final = frozenset({"case_id", "prompt", "n", "generator_id", "seed", "allow_cloud"})


class ComparisonError(ValueError):
    """A refused comparison, with a fixed ``code`` (never a path or document content)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ComparisonRunSpec(_Strict):
    """One finished R3-E2E run folder (under ``runs/``) and its declared warm or cold state."""

    run_directory: str = Field(min_length=1, max_length=512)
    state: Literal["warm", "cold"]
    labels: str | None = Field(min_length=1, max_length=512)


class ComparisonSpec(_Strict):
    """The comparison request; the latency target comes from here, never from source."""

    schema_id: Literal["method-comparison-spec/1"] = Field(alias="schema")
    latency_target_seconds: float = Field(gt=0, le=86_400, allow_inf_nan=False)
    target_percentile: Literal[50, 95]
    small_n_threshold: int = Field(ge=1, le=10_000)
    # A JSON array becomes the tuple (strict mode refuses a list); each run stays strict.
    runs: tuple[ComparisonRunSpec, ...] = Field(min_length=1, max_length=MAX_RUNS, strict=False)


class _LabelsDocument(_Strict):
    schema_id: Literal["method-comparison-labels/1"] = Field(alias="schema")
    run_id: str = Field(min_length=1, max_length=64)
    plan_sha256: str = Field(pattern=_SHA256_PATTERN)
    labels: dict[str, HumanLabel] = Field(max_length=10_000)


@dataclass(frozen=True, slots=True)
class CaseIdentity:
    """A plan case as the prompt-set check compares it (the prompt by its digest)."""

    case_id: str
    prompt_sha256: str
    n: int | None
    generator_id: str | None
    seed: int | None
    allow_cloud: bool


@dataclass(frozen=True, slots=True)
class JobRow:
    case_id: str
    status: str
    job_class: JobClass
    wall_seconds: float | None
    label: HumanLabel | None


@dataclass(frozen=True, slots=True)
class LoadedRun:
    """One validated run folder."""

    run_id: str
    run_directory: str
    plan_sha256: str
    runtime_config_sha256: str
    gpu: tuple[str, ...] | None
    methods: tuple[tuple[str, str], ...]
    state: Literal["warm", "cold"]
    job_deadline_seconds: float
    cases: tuple[CaseIdentity, ...]
    jobs: tuple[JobRow, ...]
    labelled: bool


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document: dict[str, Any] = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("duplicate key")
        document[key] = value
    return document


def _no_constant(_name: str) -> Any:
    raise ValueError("non-finite number")


def _read_document(path: Path, *, limit: int, code: str) -> Any:
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        raise ComparisonError(f"{code}_unreadable") from None
    if len(data) > limit:
        raise ComparisonError(f"{code}_too_large")
    try:
        return loads_bounded(
            data,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_no_duplicates,
            parse_constant=_no_constant,
        )
    except ValueError:
        raise ComparisonError(f"{code}_invalid") from None


def _resolve(
    paths: ProjectPaths, candidate: str | Path, approved: set[str], code: str, *, exists: bool
) -> Path:
    try:
        return paths.resolve(candidate, approved_directories=approved, require_exists=exists)
    except ProjectPathError:
        raise ComparisonError(code) from None


def read_spec(paths: ProjectPaths, spec_path: str | Path) -> tuple[ComparisonSpec, str]:
    """Read and validate a comparison spec under ``configs/`` or ``runs/``; return its digest."""

    target = _resolve(paths, spec_path, {"configs", "runs"}, "spec_path_refused", exists=True)
    document = _read_document(target, limit=MAX_SPEC_BYTES, code="spec")
    try:
        spec = ComparisonSpec.model_validate(document)
    except ValidationError:
        raise ComparisonError("spec_invalid") from None
    directories = [item.run_directory for item in spec.runs]
    if len(set(directories)) != len(directories):
        raise ComparisonError("spec_duplicate_run")
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return spec, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _mapping(value: object, code: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ComparisonError(code)
    return value


def _digest(value: object, code: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or set(value) - set("0123456789abcdef"):
        raise ComparisonError(code)
    return value


type MethodKey = tuple[tuple[str, str], ...]


def _environment(document: object) -> tuple[str, tuple[str, ...] | None, MethodKey]:
    environment = _mapping(document, "environment_invalid")
    runtime_sha = _digest(environment.get("runtime_config_sha256"), "environment_invalid")
    gpu = environment.get("gpu")
    if gpu is not None and (
        not isinstance(gpu, list) or not all(isinstance(item, str) for item in gpu)
    ):
        raise ComparisonError("environment_invalid")
    service = _mapping(environment.get("generation_service"), "environment_invalid")
    mode = service.get("mode")
    if mode == "http":
        # The driver refuses a mismatch; a document that says otherwise is not its evidence.
        if service.get("profile_digest_match") is not True:
            raise ComparisonError("environment_profile_mismatch")
    elif mode != "in_process":
        raise ComparisonError("environment_invalid")
    methods = environment.get("methods")
    if methods is None:
        # A run written before decision 305 names no method; it is never labelled by hand.
        raise ComparisonError("environment_methods_missing")
    methods = _mapping(methods, "environment_methods_invalid")
    if tuple(sorted(methods)) != tuple(sorted(METHOD_LABEL_KEYS)) or not all(
        isinstance(value, str) and value for value in methods.values()
    ):
        raise ComparisonError("environment_methods_invalid")
    labels = tuple((key, str(methods[key])) for key in METHOD_LABEL_KEYS)
    return runtime_sha, None if gpu is None else tuple(gpu), labels


def _case(value: object) -> CaseIdentity:
    case = _mapping(value, "plan_invalid")
    if set(case) != _CASE_KEYS:
        raise ComparisonError("plan_invalid")
    case_id, prompt = case["case_id"], case["prompt"]
    n, generator_id, seed, allow_cloud = (
        case["n"],
        case["generator_id"],
        case["seed"],
        case["allow_cloud"],
    )
    if (
        not isinstance(case_id, str)
        or not isinstance(prompt, str)
        or not (n is None or (type(n) is int))
        or not (generator_id is None or isinstance(generator_id, str))
        or not (seed is None or type(seed) is int)
        or type(allow_cloud) is not bool
    ):
        raise ComparisonError("plan_invalid")
    return CaseIdentity(
        case_id=case_id,
        prompt_sha256=hashlib.sha256(prompt.encode("utf-8", "surrogatepass")).hexdigest(),
        n=n,
        generator_id=generator_id,
        seed=seed,
        allow_cloud=allow_cloud,
    )


def _plan(document: object) -> tuple[str, str, float, tuple[CaseIdentity, ...]]:
    outer = _mapping(document, "plan_invalid")
    plan_sha = _digest(outer.get("plan_sha256"), "plan_invalid")
    plan = _mapping(outer.get("plan"), "plan_invalid")
    if plan.get("schema") != E2E_PLAN_SCHEMA:
        raise ComparisonError("plan_invalid")
    output_root = plan.get("output_root")
    deadline = plan.get("job_deadline_seconds")
    cases = plan.get("cases")
    if (
        not isinstance(output_root, str)
        or not isinstance(deadline, int | float)
        or isinstance(deadline, bool)
        or not math.isfinite(deadline)
        or deadline <= 0
        or not isinstance(cases, list)
        or not cases
    ):
        raise ComparisonError("plan_invalid")
    identities = tuple(_case(item) for item in cases)
    if len({item.case_id for item in identities}) != len(identities):
        raise ComparisonError("plan_invalid")
    return plan_sha, output_root, float(deadline), identities


def _wall(value: object) -> float:
    if (
        not isinstance(value, int | float)
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value < 0
    ):
        raise ComparisonError("row_wall_time_invalid")
    return float(value)


def _job(row: object, labels: Mapping[str, HumanLabel]) -> JobRow:
    record = _mapping(row, "summary_invalid")
    case_id, status = record.get("case_id"), record.get("status")
    if not isinstance(case_id, str) or not isinstance(status, str):
        raise ComparisonError("summary_invalid")
    job_class = STATUS_CLASSES.get(status)
    if job_class is None:
        raise ComparisonError("row_status_unknown")
    if job_class == "passed" and record.get("pipeline_passed") is not True:
        # ``completed`` is the pipeline's pass state; without its pass flag the row is corrupt.
        raise ComparisonError("row_inconsistent")
    wall = None if job_class == "unmeasured" else _wall(record.get("driver_wall_seconds"))
    return JobRow(case_id, status, job_class, wall, labels.get(case_id))


def _labels(
    paths: ProjectPaths, spec: ComparisonRunSpec, run_id: str, plan_sha: str, case_ids: set[str]
) -> dict[str, HumanLabel]:
    if spec.labels is None:
        return {}
    target = _resolve(paths, spec.labels, {"runs", "data"}, "labels_path_refused", exists=True)
    document = _read_document(target, limit=MAX_LABELS_BYTES, code="labels")
    try:
        labels = _LabelsDocument.model_validate(document)
    except ValidationError:
        raise ComparisonError("labels_invalid") from None
    if labels.run_id != run_id or labels.plan_sha256 != plan_sha:
        # Labels judge one run's images: another run's labels are never borrowed.
        raise ComparisonError("labels_run_mismatch")
    if set(labels.labels) - case_ids:
        raise ComparisonError("labels_unknown_case")
    return dict(labels.labels)


def load_run(paths: ProjectPaths, spec: ComparisonRunSpec) -> LoadedRun:
    """Read and validate one finished R3-E2E run folder named by ``spec``."""

    directory = _resolve(paths, spec.run_directory, {"runs"}, "run_path_refused", exists=True)
    if not directory.is_dir():
        raise ComparisonError("run_path_refused")
    runtime_sha, gpu, methods = _environment(
        _read_document(
            directory / "environment.json", limit=MAX_RUN_DOCUMENT_BYTES, code="environment"
        )
    )
    plan_sha, output_root, deadline, cases = _plan(
        _read_document(directory / "plan.json", limit=MAX_RUN_DOCUMENT_BYTES, code="plan")
    )
    summary = _mapping(
        _read_document(
            directory / "run-summary.json", limit=MAX_RUN_DOCUMENT_BYTES, code="summary"
        ),
        "summary_invalid",
    )
    if "incomplete" in summary:
        # The run stopped on an unexpected error; its rows are not a measured run.
        raise ComparisonError("run_incomplete")
    run_id, rows = summary.get("run_id"), summary.get("cases")
    if not isinstance(run_id, str) or not isinstance(rows, list):
        raise ComparisonError("summary_invalid")
    expected = _resolve(
        paths, Path(output_root) / run_id, {"runs"}, "run_directory_mismatch", exists=True
    )
    if expected != directory:
        raise ComparisonError("run_directory_mismatch")
    case_ids = {item.case_id for item in cases}
    labels = _labels(paths, spec, run_id, plan_sha, case_ids)
    jobs = tuple(_job(row, labels) for row in rows)
    if [job.case_id for job in jobs] != [item.case_id for item in cases]:
        # Every planned case has exactly one row, in plan order.
        raise ComparisonError("summary_cases_mismatch")
    return LoadedRun(
        run_id=run_id,
        run_directory=directory.relative_to(paths.root).as_posix(),
        plan_sha256=plan_sha,
        runtime_config_sha256=runtime_sha,
        gpu=gpu,
        methods=methods,
        state=spec.state,
        job_deadline_seconds=deadline,
        cases=cases,
        jobs=jobs,
        labelled=spec.labels is not None,
    )


def nearest_rank(values: Sequence[float], percentile: int) -> float:
    """The nearest-rank percentile: the smallest value with at least ``percentile`` % of the
    values at or below it (``sorted[ceil(p / 100 * n) - 1]``)."""

    if not values:
        raise ValueError("a percentile needs at least one value")
    if type(percentile) is not int or not 0 < percentile <= 100:
        raise ValueError("percentile must be an integer in (0, 100]")
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile * len(ordered) / 100))
    return ordered[rank - 1]


TargetVerdict = Literal["met", "not_met", "undetermined", "not_comparable"]


def target_verdict(
    jobs: Sequence[JobRow], *, target_seconds: float, percentile: int
) -> tuple[TargetVerdict, float | None, float | None]:
    """``(verdict, percentile lower bound, worst-case percentile)`` against the target.

    A timed-out wall time is a lower bound of the job's latency, so the worst case takes every
    timed-out job as infinitely slow. A job that never ran has no latency at all."""

    if any(job.job_class == "unmeasured" for job in jobs) or not jobs:
        return "not_comparable", None, None
    walls = [job.wall_seconds for job in jobs if job.wall_seconds is not None]
    worst = [
        math.inf if job.job_class == "timed_out" else job.wall_seconds
        for job in jobs
        if job.wall_seconds is not None
    ]
    lower = nearest_rank(walls, percentile)
    upper = nearest_rank(worst, percentile)
    if upper <= target_seconds:
        verdict: TargetVerdict = "met"
    elif lower > target_seconds:
        verdict = "not_met"
    else:
        verdict = "undetermined"
    return verdict, lower, None if math.isinf(upper) else upper


def _false_pass(jobs: Sequence[JobRow], labelled: bool) -> dict[str, Any]:
    ran = [job for job in jobs if job.job_class != "unmeasured"]
    unlabelled = sum(1 for job in ran if job.job_class == "passed" and job.label is None)
    if not labelled or unlabelled:
        return {"status": "not_measured", "unlabelled_passes": unlabelled}
    report = switch_report(
        [
            VerifierMeasurementRecord(
                passed=job.job_class == "passed",
                human_label=job.label,
                unverifiable=job.job_class == "unverified",
            )
            for job in ran
        ],
        criterion=DECISION_198,
    )
    return {
        "status": "measured",
        "unlabelled_passes": 0,
        "auto_passed_scored": report.auto_passed,
        "false_passes": report.false_passes,
        "rate_per_auto_pass": report.point_estimate,
        "upper_bound_per_auto_pass": report.upper_bound,
        "prompts_scored": report.prompts_scored,
        "rate_per_prompt": report.per_prompt_point_estimate,
        "upper_bound_per_prompt": report.per_prompt_upper_bound,
        "cannot_judge": report.cannot_judge_count,
        "confidence": report.confidence,
    }


def _prompt_set_sha256(cases: Iterable[CaseIdentity]) -> str:
    canonical = json.dumps(
        [
            [
                item.case_id,
                item.prompt_sha256,
                item.n,
                item.generator_id,
                item.seed,
                item.allow_cloud,
            ]
            for item in cases
        ],
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _group_document(
    runs: Sequence[LoadedRun], spec: ComparisonSpec, warnings: list[dict[str, Any]], index: int
) -> dict[str, Any]:
    first = runs[0]
    jobs = [job for run in runs for job in run.jobs]
    counts = {name: sum(1 for job in jobs if job.job_class == name) for name in JOB_CLASSES}
    walls = [job.wall_seconds for job in jobs if job.wall_seconds is not None]
    verdict, lower, upper = target_verdict(
        jobs, target_seconds=spec.latency_target_seconds, percentile=spec.target_percentile
    )
    if len(walls) < spec.small_n_threshold:
        warnings.append({"code": "small_n", "group": index, "measured": len(walls)})
    if counts["timed_out"]:
        warnings.append({"code": "censored_latency", "group": index, "jobs": counts["timed_out"]})
    if first.gpu is None:
        warnings.append({"code": "gpu_unknown", "group": index})
    return {
        "group": index,
        "methods": dict(first.methods),
        "runtime_config_sha256": first.runtime_config_sha256,
        "gpu": None if first.gpu is None else list(first.gpu),
        "state": first.state,
        "runs": [
            {
                "run_id": run.run_id,
                "run_directory": run.run_directory,
                "plan_sha256": run.plan_sha256,
                "job_deadline_seconds": run.job_deadline_seconds,
            }
            for run in runs
        ],
        "jobs": len(jobs),
        "counts": counts,
        "rates": {name: counts[name] / len(jobs) for name in JOB_CLASSES},
        "latency": {
            "measured": len(walls),
            "p50_seconds": nearest_rank(walls, 50) if walls else None,
            "p95_seconds": nearest_rank(walls, 95) if walls else None,
            "small_n": len(walls) < spec.small_n_threshold,
        },
        "target": {
            "seconds": spec.latency_target_seconds,
            "percentile": spec.target_percentile,
            "verdict": verdict,
            "percentile_lower_bound_seconds": lower,
            "percentile_worst_case_seconds": upper,
        },
        "false_pass": _false_pass(jobs, all(run.labelled for run in runs)),
    }


def comparison_report(
    spec: ComparisonSpec, runs: Sequence[LoadedRun], *, spec_sha256: str
) -> dict[str, Any]:
    """The comparison document over validated runs of one prompt set."""

    if not runs:
        raise ComparisonError("no_runs")
    reference = runs[0].cases
    for run in runs[1:]:
        if run.cases != reference:
            raise ComparisonError("unequal_prompt_sets")
    by_config: dict[str, tuple[tuple[str, str], ...]] = {}
    for run in runs:
        if by_config.setdefault(run.runtime_config_sha256, run.methods) != run.methods:
            raise ComparisonError("method_label_conflict")
    if len({run.run_directory for run in runs}) != len(runs):
        raise ComparisonError("spec_duplicate_run")
    groups: dict[tuple[Any, ...], list[LoadedRun]] = {}
    for run in runs:
        key = (run.methods, run.runtime_config_sha256, run.gpu, run.state)
        groups.setdefault(key, []).append(run)
    warnings: list[dict[str, Any]] = []
    documents = [
        _group_document(members, spec, warnings, index)
        for index, members in enumerate(groups.values(), start=1)
    ]
    varying = [
        key
        for key in METHOD_LABEL_KEYS
        if len({document["methods"][key] for document in documents}) > 1
    ]
    if len({run.gpu for run in runs}) > 1:
        warnings.append({"code": "mixed_gpu"})
    if len({run.state for run in runs}) > 1:
        warnings.append({"code": "mixed_state"})
    if len({run.job_deadline_seconds for run in runs}) > 1:
        warnings.append({"code": "job_deadline_differs"})
    seen: dict[tuple[tuple[str, str], ...], set[str]] = {}
    for run in runs:
        seen.setdefault(run.methods, set()).add(run.runtime_config_sha256)
    if any(len(digests) > 1 for digests in seen.values()):
        # Same named methods, different profiles: another setting differs as well.
        warnings.append({"code": "same_methods_different_config"})
    return {
        "schema": REPORT_SCHEMA,
        "spec_sha256": spec_sha256,
        "latency_target_seconds": spec.latency_target_seconds,
        "target_percentile": spec.target_percentile,
        "small_n_threshold": spec.small_n_threshold,
        "prompt_set": {"cases": len(reference), "sha256": _prompt_set_sha256(reference)},
        "method_settings": [
            {"label": item.label, "source": item.source, "tradeoff": item.tradeoff}
            for item in METHOD_SETTINGS
        ],
        "gate_relaxing_candidates": list(GATE_RELAXING_CANDIDATES),
        "varying_labels": varying,
        "groups": documents,
        "warnings": warnings,
        # The user judges quality; this report measures latency and the pipeline's verdicts.
        "quality": {"judged": False, "judge": "user"},
    }


def build_report(paths: ProjectPaths, spec_path: str | Path) -> dict[str, Any]:
    """Read the spec and every run it names, and return the comparison document."""

    spec, spec_sha = read_spec(paths, spec_path)
    return comparison_report(
        spec, [load_run(paths, item) for item in spec.runs], spec_sha256=spec_sha
    )


def _cell(value: object) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def render_markdown(report: Mapping[str, Any]) -> str:
    """A short human table of ``report`` (the JSON document stays the record)."""

    lines = [
        "# Method comparison",
        "",
        f"Prompt set: {report['prompt_set']['cases']} cases "
        f"(`{report['prompt_set']['sha256'][:12]}`); target p{report['target_percentile']} "
        f"<= {_cell(report['latency_target_seconds'])} s; small n < {report['small_n_threshold']}.",
        "",
        "| group | state | varying methods | jobs | pass | unverified | failed | timed out | "
        "not run | p50 s | p95 s | target | false pass / auto pass |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    varying: Sequence[str] = report["varying_labels"]
    for group in report["groups"]:
        methods = ", ".join(f"{key}={group['methods'][key]}" for key in varying) or "-"
        counts, latency, false_pass = group["counts"], group["latency"], group["false_pass"]
        rate = (
            _cell(false_pass["rate_per_auto_pass"])
            if false_pass["status"] == "measured"
            else "not measured"
        )
        lines.append(
            f"| {group['group']} | {group['state']} | {methods} | {group['jobs']} | "
            f"{counts['passed']} | {counts['unverified']} | {counts['failed']} | "
            f"{counts['timed_out']} | {counts['unmeasured']} | {_cell(latency['p50_seconds'])} | "
            f"{_cell(latency['p95_seconds'])} | {group['target']['verdict']} | {rate} |"
        )
    if report["warnings"]:
        lines += ["", "Warnings:", ""]
        lines += [
            "- " + ", ".join(f"{key}={value}" for key, value in item.items())
            for item in report["warnings"]
        ]
    return "\n".join(lines) + "\n"


__all__ = [
    "ABSENT",
    "GATE_RELAXING_CANDIDATES",
    "JOB_CLASSES",
    "LABELS_SCHEMA",
    "METHOD_LABEL_KEYS",
    "METHOD_SETTINGS",
    "REPORT_SCHEMA",
    "SPEC_SCHEMA",
    "STATUS_CLASSES",
    "UNSET",
    "CaseIdentity",
    "ComparisonError",
    "ComparisonRunSpec",
    "ComparisonSpec",
    "JobRow",
    "LoadedRun",
    "MethodSetting",
    "build_report",
    "comparison_report",
    "load_run",
    "method_labels",
    "nearest_rank",
    "read_spec",
    "render_markdown",
    "target_verdict",
]
