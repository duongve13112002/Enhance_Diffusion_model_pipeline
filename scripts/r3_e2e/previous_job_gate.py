"""Pre-run gate for a smoke or round run: the earlier jobs have a PM verdict and sent references.

Two standing rules the PM forgot, made mechanical (T-AUDIT-GATES; R-261, R-028):

* S08, "each GPU test: one job, STOP, PM verdict per image after opening the ORIGINAL input": every
  earlier job below the configured ``scan_roots`` and the plan's own ``output_root`` (the run about
  to start excluded) needs a ``pm-verdict.json`` beside its ``job.json``, written by
  ``pm_verdict.py`` and bound to the job id, the prompt digest and the bytes of the deliverable.
* S25, "references 0 = pipeline bug": with the upcoming profile's retrieval ``auto``, the latest
  attempt of each generation case must have sent a reference, or (never for a skipped retrieval)
  the record must prove a reason listed in ``zero_reference_allowed_reasons``.

Nothing is inside a batch run: only jobs of runs that finished before this one are read, so one
unattended rental (decision 508) is not stopped by its own earlier flows. The gate reads records
and image bytes under ``runs/`` (never through a link), writes nothing and makes no model, network
or paid call. A verdict file records what the PM states; it binds hashes and cannot prove that the
PM looked at the original. For an edit job the verdict's ``original_input_sha256`` must equal the
source digest the run's ``plan.json`` recorded for the case; a plan that is missing, linked or does
not name the case once is a refusal.

Invariant (an allowlist): a job passes only when every checked fact is positively present and
equal; a missing, malformed, oversized, repeated or unknown field is a named refusal.

Decision 728: a final zero-reference attempt may carry a ``pm-resolution.json``
(``pm_resolution.py``) bound to its recorded infrastructure failure, a fix commit and measured
evidence; only the final attempt of a case is read, and ``resolution_check`` states the invariant,
the checks and the accepted residual risks (a comment-only fix touch, a later revert, a forgeable
committer date, evidence that is existence-bound). Every applied resolution is listed in the report
as ``resolutions_applied``. The newest attempt of a case is chosen by parsed UTC instant; equal
instants are all judged.

Exit codes: 0 passed (or ``required: false``, printed as ``not_required``), 1 refused, 2 the gate
could not run (bad config, unsafe path).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from pydantic import (
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

if TYPE_CHECKING or __package__:
    from .list_zero_reference_jobs import (
        CAUSE_NONE_SENT,
        CAUSE_REFERENCES,
        KNOWN_ZERO_REASONS,
        is_link,
        job_files,
        row_of,
    )
    from .resolution_check import (
        CODE_INTERNAL,
        FILE_NAME,
        HASH,
        RESERVED_FILE_NAMES,
        AppliedResolution,
        FixFacts,
        FixSource,
        Git,
        PmResolutionConfig,
        ResolutionRefusal,
        check_resolution,
        instant_seconds,
        is_plain_file_name,
        read_job,
        read_resolution,
    )
    from .tool_config import (
        StrictModel,
        ToolError,
        load_strict_yaml_mapping,
        project_path,
        read_bounded,
        strict_json,
    )
else:
    from list_zero_reference_jobs import (
        CAUSE_NONE_SENT,
        CAUSE_REFERENCES,
        KNOWN_ZERO_REASONS,
        is_link,
        job_files,
        row_of,
    )
    from resolution_check import (
        CODE_INTERNAL,
        FILE_NAME,
        HASH,
        RESERVED_FILE_NAMES,
        AppliedResolution,
        FixFacts,
        FixSource,
        Git,
        PmResolutionConfig,
        ResolutionRefusal,
        check_resolution,
        instant_seconds,
        is_plain_file_name,
        read_job,
        read_resolution,
    )
    from tool_config import (
        StrictModel,
        ToolError,
        load_strict_yaml_mapping,
        project_path,
        read_bounded,
        strict_json,
    )

# Protocol-bound: the verdict record schema id and its exact key set (this module defines it).
VERDICT_SCHEMA: Final = "pm-verdict/1"
VERDICT_KEYS: Final = frozenset(
    {
        "schema",
        "job_id",
        "case_id",
        "original_prompt_sha256",
        "deliverable_sha256",
        "original_input_sha256",
        "verdict",
        "reason",
        "opened_original",
        "decided_at",
        "written_by",
    }
)
# Protocol-bound: the only writer the record admits; the tool is the PM's.
WRITER: Final = "pm"
# Protocol-bound: file and key names the window runner writes (`run_generation_e2e.py`).
JOB_FILE: Final = "job.json"
TERMINAL_FILE: Final = "terminal.json"
# Protocol-bound: the run folder's plan (`{"plan_sha256", "plan": {"cases": [...]}}`), where an edit
# case names its source image and the digest the driver verified before the first model started.
PLAN_FILE: Final = "plan.json"
EVIDENCE_AREA: Final = Path("runs")
# Protocol-bound: a run id is a folder name (the same grammar as the drivers).
RUN_ID: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# Protocol-bound: the keys of a generation job record (`preflight_check.detect_kind`); a job
# without either is an edit job.
GENERATION_MARKERS: Final = ("retrieval", "prompt")
# Protocol-bound: the YAML config is read at most this large.
CONFIG_READ_LIMIT: Final = 1 << 20
EXIT_PASS: Final = 0
EXIT_REFUSED: Final = 1
EXIT_UNUSABLE: Final = 2
NOT_REQUIRED: Final = "not_required"
READ_CHUNK: Final = 1 << 20

CODE_MISSING: Final = "verdict_missing"
CODE_INVALID: Final = "verdict_invalid"
CODE_MISMATCH: Final = "verdict_binding_mismatch"
CODE_ZERO: Final = "references_zero"
CODE_RECORD: Final = "job_record_unreadable"
CODE_TOO_MANY: Final = "too_many_jobs"


class VerdictGateConfig(StrictModel):
    """Deployment choices of the gate; every field is required (a missing one is refused)."""

    # False lets a run start without earlier verdicts; the run prints ``not_required``.
    required: StrictBool
    verdict_file_name: StrictStr = Field(pattern=FILE_NAME.pattern)
    allowed_verdicts: tuple[StrictStr, ...] = Field(min_length=1)
    # Project-relative directories below ``runs/`` whose jobs need a verdict (the plan's own
    # ``output_root`` is always scanned too). A root that does not exist is reported ``absent``.
    scan_roots: tuple[StrictStr, ...]
    max_record_bytes: StrictInt = Field(ge=1)
    max_deliverable_bytes: StrictInt = Field(ge=1)
    max_jobs: StrictInt = Field(ge=1)
    # Same list and meaning as the preflight config's `zero_reference_allowed_reasons`.
    zero_reference_allowed_reasons: tuple[StrictStr, ...]
    # Decision 728: the bound PM resolution of an infrastructure failure (``resolution_check``).
    pm_resolution: PmResolutionConfig

    @model_validator(mode="after")
    def _record_names_are_distinct(self) -> VerdictGateConfig:
        names = {self.verdict_file_name.casefold(), self.pm_resolution.file_name.casefold()}
        if len(names) != 2 or names & RESERVED_FILE_NAMES:
            raise ValueError("verdict and resolution file names must differ and not be job records")
        return self

    @field_validator("verdict_file_name")
    @classmethod
    def _not_a_record_name(cls, value: str) -> str:
        if value in {JOB_FILE, TERMINAL_FILE}:
            raise ValueError("verdict_file_name must not be a job record name")
        if not is_plain_file_name(value):
            raise ValueError("verdict_file_name must be a plain file name")
        return value

    @field_validator("allowed_verdicts", "scan_roots")
    @classmethod
    def _distinct_and_named(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value) or len(set(value)) != len(value):
            raise ValueError("needs distinct, non-empty entries")
        return value

    @field_validator("zero_reference_allowed_reasons")
    @classmethod
    def _known_reasons(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or not set(value) <= set(KNOWN_ZERO_REASONS):
            raise ValueError("zero_reference_allowed_reasons needs distinct, known reason codes")
        return value


@dataclass(frozen=True, slots=True)
class Finding:
    code: str
    job: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {"code": self.code, "job": self.job, "detail": self.detail}


class RefusalError(Exception):
    def __init__(self, code: str, **detail: Any) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class JobFacts:
    """What a verdict binds: read from the job directory, never from the verdict itself."""

    job_id: str
    case_id: str
    original_prompt_sha256: str
    deliverable_sha256: str | None
    is_generation: bool
    # The digest of the source image the run's plan recorded for this edit case (``None`` for a
    # generation job, which has no source).
    source_sha256: str | None = None


def load_config(path: Path) -> VerdictGateConfig:
    data = load_strict_yaml_mapping(path, CONFIG_READ_LIMIT, code="verdict_gate_config_unreadable")
    try:
        return VerdictGateConfig.model_validate(data)
    except ValidationError as error:
        # The closed code stays the refusal; the field names (never values) go to stderr so one
        # edit fixes a config that lacks a newer block (Q2 of decision 728).
        fields = sorted({".".join(str(part) for part in item["loc"]) for item in error.errors()})
        print(f"verdict_gate_config_invalid: fields {fields[:12]}", file=sys.stderr)
        raise ToolError("verdict_gate_config_invalid") from error


def _is_hash(value: object) -> bool:
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def _json_file(path: Path, limit: int, code: str) -> dict[str, Any]:
    try:
        document = strict_json(read_bounded(path, limit))
    except (OSError, ValueError) as error:  # ToolError is a ValueError
        raise RefusalError(code, file=path.name, error=type(error).__name__) from error
    if not isinstance(document, dict):
        raise RefusalError(code, file=path.name, error="not_an_object")
    return document


def file_sha256(path: Path, limit: int) -> str:
    """SHA-256 of a regular, non-linked file read in full; larger than ``limit`` is refused."""

    if is_link(path):
        raise RefusalError(CODE_INVALID, file=path.name, error="linked_file")
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(READ_CHUNK):
                size += len(chunk)
                if size > limit:
                    raise RefusalError(CODE_INVALID, file=path.name, error="file_too_large")
                digest.update(chunk)
    except OSError as error:
        raise RefusalError(CODE_INVALID, file=path.name, error=type(error).__name__) from error
    return digest.hexdigest()


def _planned_source_sha256(run_dir: Path, case_id: str, config: VerdictGateConfig) -> str:
    """The source digest the run's plan recorded for one edit case; absent or odd is refused."""

    path = run_dir / PLAN_FILE
    try:
        linked = is_link(path)
    except OSError as error:  # the plan is absent or unreadable
        raise RefusalError(CODE_RECORD, file=PLAN_FILE, error=type(error).__name__) from error
    if linked:
        raise RefusalError(CODE_RECORD, file=PLAN_FILE, error="linked_file")
    plan = _json_file(path, config.max_record_bytes, CODE_RECORD).get("plan")
    cases = plan.get("cases") if isinstance(plan, Mapping) else None
    if not isinstance(cases, list):
        raise RefusalError(CODE_RECORD, file=PLAN_FILE, error="cases_missing")
    digests = [
        case.get("source_sha256")
        for case in cases
        if isinstance(case, Mapping) and case.get("case_id") == case_id
    ]
    if len(digests) != 1 or not _is_hash(digests[0]):
        raise RefusalError(CODE_RECORD, file=PLAN_FILE, error="source_sha256_not_found_once")
    return str(digests[0])


def job_facts(job_dir: Path, config: VerdictGateConfig) -> JobFacts:
    """The job's id, prompt digest, deliverable digest and (edit) source digest, from its files."""

    job = _json_file(job_dir / JOB_FILE, config.max_record_bytes, CODE_RECORD)
    terminal = _json_file(job_dir / TERMINAL_FILE, config.max_record_bytes, CODE_RECORD)
    record = job.get("record")
    job_id = job.get("job_id")
    if not isinstance(record, Mapping) or not isinstance(job_id, str) or not job_id:
        raise RefusalError(CODE_RECORD, file=JOB_FILE, error="record_or_job_id_missing")
    if terminal.get("job_id") != job_id:
        raise RefusalError(CODE_MISMATCH, field="terminal.job_id")
    prompt = record.get("original_prompt_sha256")
    if not _is_hash(prompt):
        raise RefusalError(CODE_RECORD, file=JOB_FILE, error="original_prompt_sha256_missing")
    name = terminal.get("deliverable_file")
    stated = terminal.get("deliverable_sha256")
    digest: str | None = None
    if name is None:
        if stated is not None or any(job_dir.glob("deliverable.*")):
            raise RefusalError(CODE_MISMATCH, field="terminal.deliverable_file")
    else:
        if not isinstance(name, str) or FILE_NAME.fullmatch(name) is None:
            raise RefusalError(CODE_MISMATCH, field="terminal.deliverable_file")
        digest = file_sha256(job_dir / name, config.max_deliverable_bytes)
        if stated is not None and stated != digest:
            raise RefusalError(CODE_MISMATCH, field="terminal.deliverable_sha256")
    is_generation = any(marker in record for marker in GENERATION_MARKERS)
    return JobFacts(
        job_id=job_id,
        case_id=job_dir.name,
        original_prompt_sha256=str(prompt),
        deliverable_sha256=digest,
        is_generation=is_generation,
        source_sha256=None
        if is_generation
        else _planned_source_sha256(job_dir.parent, job_dir.name, config),
    )


def _decided_at_ok(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.tzinfo is not None


def verdict_problem(
    document: Mapping[str, Any], facts: JobFacts, config: VerdictGateConfig
) -> RefusalError | None:
    """Why a parsed verdict does not bind this job, or ``None``."""

    if set(document) != VERDICT_KEYS:
        return RefusalError(
            CODE_INVALID, error="keys", unexpected=sorted(set(document) ^ VERDICT_KEYS)
        )
    reason = document["reason"]
    shape = {
        "schema": document["schema"] == VERDICT_SCHEMA,
        "verdict": document["verdict"] in config.allowed_verdicts,
        "reason": isinstance(reason, str) and bool(reason.strip()),
        "opened_original": document["opened_original"] is True,
        "written_by": document["written_by"] == WRITER,
        "decided_at": _decided_at_ok(document["decided_at"]),
        "original_prompt_sha256": _is_hash(document["original_prompt_sha256"]),
        "deliverable_sha256": document["deliverable_sha256"] is None
        or _is_hash(document["deliverable_sha256"]),
        "original_input_sha256": document["original_input_sha256"] is None
        or _is_hash(document["original_input_sha256"]),
    }
    bad = sorted(name for name, ok in shape.items() if not ok)
    if bad:
        return RefusalError(CODE_INVALID, error="fields", fields=bad)
    if not facts.is_generation and document["original_input_sha256"] is None:
        # An edit is judged against its source image; the generation prompt is in the record.
        return RefusalError(CODE_INVALID, error="fields", fields=["original_input_sha256"])
    bound = {
        "job_id": document["job_id"] == facts.job_id,
        "case_id": document["case_id"] == facts.case_id,
        "original_prompt_sha256": document["original_prompt_sha256"]
        == facts.original_prompt_sha256,
        "deliverable_sha256": document["deliverable_sha256"] == facts.deliverable_sha256,
    }
    if not facts.is_generation:
        # The image the PM opened must be the one the edit ran on (the plan's verified digest).
        bound["original_input_sha256"] = document["original_input_sha256"] == facts.source_sha256
    mismatch = sorted(name for name, ok in bound.items() if not ok)
    if mismatch:
        return RefusalError(CODE_MISMATCH, fields=mismatch)
    return None


def check_verdict(job_dir: Path, config: VerdictGateConfig) -> RefusalError | None:
    """The refusal for one job directory, or ``None`` when a bound verdict exists."""

    try:
        facts = job_facts(job_dir, config)
        path = job_dir / config.verdict_file_name
        if not path.exists() and not path.is_symlink():
            return RefusalError(CODE_MISSING)
        if is_link(path):
            return RefusalError(CODE_INVALID, error="linked_file")
        document = _json_file(path, config.max_record_bytes, CODE_INVALID)
        return verdict_problem(document, facts, config)
    except RefusalError as refusal:
        return refusal


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root.resolve()).as_posix()


def _scan_dirs(
    root: Path, config: VerdictGateConfig, output_root: str
) -> tuple[list[tuple[str, Path]], list[str]]:
    """The existing scan directories (deduplicated) and the configured ones that are absent."""

    found: list[tuple[str, Path]] = []
    absent: list[str] = []
    seen: set[Path] = set()
    for text in (*config.scan_roots, output_root):
        path = project_path(root, text, area=EVIDENCE_AREA)
        if not path.is_dir():
            absent.append(text)
        elif path not in seen:
            seen.add(path)
            found.append((text, path))
    return found, absent


def _zero_finding(
    row: Mapping[str, Any], record: Mapping[str, Any], config: VerdictGateConfig
) -> Finding | None:
    """The S25 refusal of a latest generation attempt, or ``None``."""

    name = str(row["path"])
    if not isinstance(record.get("retrieval"), Mapping):
        return Finding(CODE_ZERO, name, {"cause": "retrieval_record_missing"})
    cause, reason = row["cause"], row["zero_reason"]
    # Allowlist: only a recorded positive count, or a zero with an allowed reason, passes; a
    # skipped retrieval, an unrecorded count and any cause added later are refused.
    if cause == CAUSE_REFERENCES:
        return None
    if cause == CAUSE_NONE_SENT and reason in config.zero_reference_allowed_reasons:
        return None
    detail = {
        "cause": cause,
        "reason": row["retrieval_reason"],
        "zero_reason": reason,
        # Diagnostic only (decision 538): why entities got no request; never an allowed reason.
        "excluded_reasons": row["excluded_reasons"],
    }
    return Finding(CODE_ZERO, name, detail)


@dataclass(frozen=True, slots=True)
class _Attempt:
    """One generation attempt that is (so far) the newest of its case."""

    name: str
    row: Mapping[str, Any]
    record: Mapping[str, Any]
    job_dir: Path


class _LazyGit:
    """The project's git, created (and its checkout checked) only when a resolution needs it."""

    def __init__(self, root: Path, config: VerdictGateConfig, source: FixSource | None) -> None:
        self._root, self._config, self._source = root, config, source

    def _git(self) -> FixSource:
        if self._source is None:
            self._source = Git(self._config.pm_resolution, self._root)
        return self._source

    def fix_facts(self, commit: str, fix_paths: Sequence[str]) -> FixFacts:
        return self._git().fix_facts(commit, fix_paths)

    def is_tracked(self, path: str) -> bool:
        return self._git().is_tracked(path)


def _list_if_present(
    attempt: _Attempt, config: VerdictGateConfig, why: str, ignored: list[dict[str, str]]
) -> None:
    """Name a resolution file that no finding needs (not read, not applied, never silent)."""

    if os.path.lexists(attempt.job_dir / config.pm_resolution.file_name):
        ignored.append({"job": attempt.name, "reason": why})


def _resolution_findings(
    root: Path,
    attempt: _Attempt,
    config: VerdictGateConfig,
    git: _LazyGit,
    now_seconds: float,
    applied: list[AppliedResolution],
    ignored: list[dict[str, str]],
) -> list[Finding]:
    """The S25 findings of one final attempt, after the optional decision-728 resolution."""

    base = _zero_finding(attempt.row, attempt.record, config)
    if base is None:
        _list_if_present(attempt, config, "no_zero_reference_finding", ignored)
        return []
    try:
        document = read_resolution(attempt.job_dir, config.pm_resolution, config.max_record_bytes)
        if document is None:
            return [base]
        job = read_job(
            attempt.job_dir,
            config.max_record_bytes,
            job_file=JOB_FILE,
            terminal_file=TERMINAL_FILE,
        )
        applied.append(
            check_resolution(
                document,
                job,
                root=root,
                job_dir=attempt.job_dir,
                config=config.pm_resolution,
                git=git,
                now_seconds=now_seconds,
            )
        )
        return []
    except ResolutionRefusal as refusal:
        return [base, Finding(refusal.code, attempt.name, refusal.detail)]
    except Exception as error:  # the one boundary: a defect here is a refusal, not a crash
        return [base, Finding(CODE_INTERNAL, attempt.name, {"error": type(error).__name__})]


def check_previous_jobs(
    root: Path,
    config: VerdictGateConfig,
    *,
    output_root: str,
    run_id: str,
    references_enabled: bool,
    now: datetime | None = None,
    git_source: FixSource | None = None,
) -> dict[str, Any]:
    """The gate report: ``verdict`` ``PASS`` or ``FAIL`` with every finding listed."""

    if RUN_ID.fullmatch(run_id) is None:
        raise ToolError("run_id_invalid")
    report: dict[str, Any] = {"run_id": run_id, "required": config.required}
    if not config.required:
        return {**report, "verdict": "PASS", "verdict_gate": NOT_REQUIRED}
    current = project_path(root, f"{output_root}/{run_id}", area=EVIDENCE_AREA)
    dirs, absent = _scan_dirs(root, config, output_root)
    findings: list[Finding] = []
    latest: dict[str, tuple[float, list[_Attempt]]] = {}
    superseded: list[_Attempt] = []
    checked: set[Path] = set()
    for _, directory in dirs:
        for job_path in job_files(directory):
            resolved = job_path.resolve()
            if resolved.parent.is_relative_to(current) or resolved in checked:
                continue
            checked.add(resolved)
            if len(checked) > config.max_jobs:
                raise ToolError(CODE_TOO_MANY)
            name = _relative(root, resolved.parent)
            refusal = check_verdict(job_path.parent, config)
            if refusal is not None:
                findings.append(Finding(refusal.code, name, refusal.detail))
            if references_enabled:
                _note_latest(latest, job_path, directory, name, config, findings, superseded)
    applied: list[AppliedResolution] = []
    ignored: list[dict[str, str]] = []
    # A resolution beside a superseded attempt is never read or applied; it is only listed, so a
    # stale file is visible (existence check, no parse, no git).
    for old in superseded:
        _list_if_present(old, config, "superseded_attempt", ignored)
    # Only the final attempt of each case is judged, after the whole scan: a superseded attempt
    # costs no resolution check and no git call.
    seconds = (now if now is not None else datetime.now(UTC)).timestamp()
    git = _LazyGit(root, config, git_source)
    for _, attempts in latest.values():
        for attempt in attempts:
            findings.extend(
                _resolution_findings(root, attempt, config, git, seconds, applied, ignored)
            )
    return {
        **report,
        "verdict": "FAIL" if findings else "PASS",
        "references_enabled": references_enabled,
        "jobs_checked": len(checked),
        "roots_scanned": [text for text, _ in dirs],
        "roots_absent": absent,
        "resolutions_applied": [item.as_json() for item in applied],
        "resolutions_ignored": ignored,
        "failures": [item.as_json() for item in findings],
    }


def _note_latest(
    latest: dict[str, tuple[float, list[_Attempt]]],
    job_path: Path,
    directory: Path,
    name: str,
    config: VerdictGateConfig,
    findings: list[Finding],
    superseded: list[_Attempt],
) -> None:
    """Keep, per case, the newest generation attempt(s) by parsed UTC instant, never by text."""

    try:
        document = strict_json(read_bounded(job_path, config.max_record_bytes))
        if not isinstance(document, Mapping):
            raise ToolError("job_record_not_an_object")
        record = document.get("record")
        if not isinstance(record, Mapping) or not any(m in record for m in GENERATION_MARKERS):
            return
        row = {**row_of(document, job_path, directory), "path": name}
    except (OSError, ValueError) as error:
        findings.append(Finding(CODE_RECORD, name, {"error": type(error).__name__}))
        return
    stamp = row["created_at"]
    # A stamp that is missing or not a timezone-aware instant cannot be ordered: fail closed with a
    # finding for this job instead of guessing where it sorts (residual R10).
    moment = None if stamp is None else instant_seconds(stamp)
    if moment is None:
        problem = "created_at_missing" if stamp is None else "created_at_invalid"
        findings.append(Finding(CODE_RECORD, name, {"error": problem}))
        return
    attempt = _Attempt(name=name, row=row, record=record, job_dir=job_path.parent)
    held = latest.get(str(row["case_id"]))
    if held is None or moment > held[0]:
        if held is not None:
            superseded.extend(held[1])
        latest[str(row["case_id"])] = (moment, [attempt])
    elif moment == held[0]:
        # Equal instants cannot be told apart: every tied attempt must pass.
        held[1].append(attempt)
    else:
        superseded.append(attempt)


def references_enabled_by(root: Path, runtime_profile: Path) -> bool:
    """Whether the upcoming run's profile turns reference retrieval on (``retrieval.mode``)."""

    from image_correction.config import load_runtime_settings

    pipeline = load_runtime_settings(runtime_profile, root).settings.generation_pipeline
    return pipeline is not None and pipeline.retrieval.mode == "auto"


def enforce(
    root: Path,
    config_path: Path,
    *,
    output_root: str,
    run_id: str,
    runtime_profile: Path,
    stream: Any = None,
) -> dict[str, Any]:
    """Driver entry: the report (also printed to ``stream``); the caller refuses on ``FAIL``."""

    config = load_config(config_path)
    enabled = config.required and references_enabled_by(root, runtime_profile)
    report = check_previous_jobs(
        root, config, output_root=output_root, run_id=run_id, references_enabled=enabled
    )
    print(
        "previous_job_gate: " + json.dumps(report, ensure_ascii=False, sort_keys=True),
        file=stream or sys.stderr,
    )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True, help="verdict-gate YAML")
    parser.add_argument("--output-root", required=True, help="the plan's output_root (runs/...)")
    parser.add_argument("--run-id", required=True, help="the run about to start (excluded)")
    parser.add_argument(
        "--references",
        choices=("on", "off"),
        required=True,
        help="on when the upcoming profile has generation_pipeline.retrieval.mode auto",
    )
    args = parser.parse_args(argv)
    try:
        root = args.project_root.absolute()
        config = load_config(args.config)
        report = check_previous_jobs(
            root,
            config,
            output_root=args.output_root,
            run_id=args.run_id,
            references_enabled=args.references == "on",
        )
    except (ToolError, OSError, ValueError) as error:
        print(json.dumps({"verdict": "FAIL", "failures": [{"code": str(error)}]}))
        return EXIT_UNUSABLE
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return EXIT_PASS if report["verdict"] == "PASS" else EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())
