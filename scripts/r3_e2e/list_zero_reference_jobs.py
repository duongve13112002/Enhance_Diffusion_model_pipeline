"""List the jobs of one finished run that sent no reference (decision 446, the route-A rerun).

Read-only and offline: it walks a run directory for ``job.json`` files (never through a link or
junction), reads each strictly and bounded, and prints one JSON document: every job with its case,
state, retrieval status and reference count, the route-A outcomes it recorded, and the cases whose
LATEST attempt sent no reference (``rerun_cases``). It makes no model, network or paid call, reads
no credential and writes nothing; the later GPU rerun is a separate, user-approved run.

Why a job sent none is the field ``cause``: ``retrieval_skipped`` (the planner ledger was not
trusted or retrieval did not run: route A cannot help), ``no_reference_sent`` (retrieval ran and
the bundle held none: ``route_a.capped_keywords`` says whether the cap left keywords out) and
``has_references`` (a positive integer count). A count that is missing, not an integer or negative
is ``references_unrecorded``: it is listed for a rerun and never counts as sent. Nothing here
decides a rerun; the PM reads the list.

A rerun is a new run with a new run id: the service issues a fresh ``gen-<24 hex>`` job id per
submission, so the old job's route-A ledger rows (which make a same-id job a ``resumed_job`` skip)
stay under the old id, and the arm manifest admits the job by its mode and original-prompt digest,
which a rerun keeps.

Usage:
  list_zero_reference_jobs.py --project-root . runs/<run directory>

Exit codes: 0 listed, 2 refused (unsafe path, unreadable or malformed record).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from pydantic import ValidationError

from image_correction.concept_selection_schema import (
    PICKED_NONE,
    POOL_EMPTY,
    RECORD_VERSION_2,
    RECORD_VERSION_3,
    ConceptSelectionRecord,
    parse_record,
)
from image_correction.e2e_job_evidence import KIND_EDIT, PLAN_FILE, kind_markers
from image_correction.generation_keyword_evidence import (
    NO_REQUESTABLE_KEYWORDS,
    valid_no_request_resolution,
)
from image_correction.generation_references import reference_trim_problem

if TYPE_CHECKING or __package__:
    from .tool_config import ToolError, project_path, read_bounded, strict_json
else:
    from tool_config import ToolError, project_path, read_bounded, strict_json

# Protocol-bound: the file name of a job record and the evidence root.
JOB_FILE: Final = "job.json"
EVIDENCE_ROOT: Final = "runs"
# Safety-bound: one record is read at most this many bytes (a larger one is refused, never cut).
MAX_RECORD_BYTES: Final = 16 * 1024 * 1024
# Safety-bound: a run directory holds at most this many job records (a larger tree is refused).
MAX_JOBS: Final = 10_000

CAUSE_SKIPPED: Final = "retrieval_skipped"
CAUSE_NONE_SENT: Final = "no_reference_sent"
CAUSE_REFERENCES: Final = "has_references"
# The count is missing, not an integer (a bool, string or float) or negative: nothing proves a
# reference was sent, so it is never `has_references`.
CAUSE_UNRECORDED: Final = "references_unrecorded"

# Protocol-bound: the reasons this tool can prove from a record why a retrieval that ran sent no
# reference (S25, T-AUDIT-GATES). A skipped retrieval has no reason and is never allowed.
REASON_NO_CONCEPT: Final = "no_concept_matched"
REASON_ALL_DROPPED: Final = "all_references_dropped"
REASON_UNRECORDED: Final = "reason_unrecorded"
KNOWN_ZERO_REASONS: Final = (REASON_NO_CONCEPT, REASON_ALL_DROPPED)
# Decision 740: a recorded retrieval failure (``retrieval.failure``) is a named pipeline defect,
# never an allowed zero: the reason is ``retrieval_failed:<code>`` and it is NOT in
# ``KNOWN_ZERO_REASONS``, so no allow list can admit it. Protocol-bound closed vocabulary of the
# codes the generation retrieval and the knowledge client/service record; the
# ``knowledge_http_<status>`` form is a fixed grammar; any other string is reported as
# ``retrieval_failed:unknown`` and never echoed.
RETRIEVAL_FAILED_PREFIX: Final = "retrieval_failed:"
RETRIEVAL_FAILED_CONTRADICTED_PREFIX: Final = "retrieval_failed_contradicted:"
RETRIEVAL_FAILURE_CODES: Final = (
    "bundle_exceeds_client_bound",
    "bundle_bound_mismatch",
    "response_too_large",
    "per_keyword_limit_exceeded",
    "bundle_invalid",
    "bundle_contract_version_unsupported",
    "bundle_expired",
    "blob_outside_client_bounds",
    "blob_total_exceeds_bound",
    "request_invalid",
    "client_setup_failed",
    "client_principal_invalid",
    "retrieval_failed",
    "retrieval_timeout",
    "index_not_active",
    "embedding_identity_mismatch",
    "idempotency_conflict",
    "auto_bundle_too_large",
    "auto_bundle_freeze_failed",
    "knowledge_error",
    "knowledge_timeout",
    "knowledge_transport_failed",
    "tls_configuration_invalid",
    "redirect_refused",
    "response_media_type_mismatch",
    "response_encoding_refused",
    "response_length_invalid",
    "response_empty",
    "deadline_exceeded",
    "cancelled",
)
_HTTP_FAILURE: Final = re.compile(r"^knowledge_http_[1-5][0-9]{2}$")
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
_KEYWORD_RESOLUTION_KEYS: Final = frozenset(
    {
        "record_version",
        "bundle_sha256",
        "request_sha256",
        "service_bundle_sha256",
        "above_threshold_counts",
    }
)
# Protocol-bound: closed Route-A zero-concept outcomes, versions, and stages schema version.
_ROUTE_A_NO_CONCEPT_OUTCOMES: Final = frozenset({PICKED_NONE, POOL_EMPTY})
_ROUTE_A_NO_CONCEPT_VERSIONS: Final = frozenset({RECORD_VERSION_2, RECORD_VERSION_3})
_STAGES_RECORD_VERSION: Final = "1"
# Protocol-bound: the closed set of reasons a job record gives for a keyword that was not
# requested (the ``ExclusionReason`` values plus the two keyword statuses); any other string in
# a record is reported as ``unknown`` and never echoed.
EXCLUDED_REASONS: Final = (
    "negated",
    "removed",
    "count_zero",
    "count_unproven",
    "negation_scope_unproven",
    "query_unsupported",
    "keyword_limit_exceeded",
)
REASON_UNKNOWN: Final = "unknown"
# Protocol-bound: the closed ``retrieval.admission`` causes (C11 e4): the generation extraction's
# own codes and the ``language_fields.segment_authority`` reasons a withheld keyword can carry.
ADMISSION_REASONS: Final = (
    "ledger_unbound",
    "requirement_unproven",
    "no_decision",
    "mode_off",
    "segment_refused",
    "segment_unproven",
    "identity_missing_or_mixed",
    "identity_unlisted",
    "second_reader_affirmed_a_negation",
    "second_reader_negated",
    "second_reader_absent",
    "negation_group_checked",
    # C11 e3: a disputed requirement the split repair left excluded (diagnostic only).
    "mixed_span_unrepaired",
)


def _is_link(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


# The same check for sibling tools (``previous_job_gate``); the walk below keeps the private name.
is_link = _is_link


def job_files(run_dir: Path, *, include_unreadable: bool = False) -> list[Path]:
    """Every ``job.json`` below ``run_dir``, in a stable order, never through a link."""

    found: list[Path] = []
    for directory, names, files in os.walk(run_dir, followlinks=False):
        here = Path(directory)
        saw_job = JOB_FILE in files or (include_unreadable and JOB_FILE in names)
        names[:] = sorted(name for name in names if not _is_link(here / name))
        if include_unreadable and JOB_FILE in names:
            names.remove(JOB_FILE)
        if saw_job and (include_unreadable or not _is_link(here / JOB_FILE)):
            found.append(here / JOB_FILE)
            if len(found) > MAX_JOBS:
                raise ToolError("too_many_jobs")
    return sorted(found)


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _route_a(block: object) -> dict[str, Any] | None:
    """The route-A facts of a job: outcome counts and which keywords the cap left out."""

    if not isinstance(block, Mapping):
        return None
    rows = [row for row in block.get("keywords", []) if isinstance(row, Mapping)]
    return {
        "record_version": block.get("record_version", "1"),
        "outcomes": dict(sorted(Counter(str(row.get("outcome")) for row in rows).items())),
        "capped_keywords": sorted(
            str(row.get("keyword_id")) for row in rows if row.get("outcome") == "job_cap"
        ),
        "calls_dispatched": block.get("calls_dispatched"),
        "max_calls_per_job": block.get("max_calls_per_job"),
        "refusal": block.get("refusal"),
        "stage_outcome": block.get("stage_outcome"),
    }


def _knowledge_no_concept(
    retrieval: Mapping[str, Any], requested: int, trim: Mapping[str, Any]
) -> bool:
    """A complete, bound knowledge reply with an empty pool for every judged request."""
    evidence = _mapping(retrieval.get("keyword_resolution"))
    if set(evidence) != _KEYWORD_RESOLUTION_KEYS or evidence["record_version"] != "1":
        return False
    bundle_sha256 = evidence["bundle_sha256"]
    if not all(
        isinstance(digest, str) and _SHA256.fullmatch(digest) is not None
        for digest in (bundle_sha256, evidence["request_sha256"], evidence["service_bundle_sha256"])
    ):
        return False
    counts = evidence["above_threshold_counts"]
    return (
        bundle_sha256 == retrieval.get("bundle_sha256") == trim.get("bundle_sha256")
        and isinstance(counts, list)
        and len(counts) == requested
        and all(type(count) is int and count == 0 for count in counts)
    )


def _route_a_no_concept(
    record: Mapping[str, Any],
    retrieval: Mapping[str, Any],
    requested: int,
    trim: Mapping[str, Any],
    *,
    job_id: object = None,
) -> bool:
    """A complete, bound Route-A concept selection proving zero matches across all requests."""
    if retrieval["failure"] is not None:
        return False
    bundle_sha256 = retrieval.get("bundle_sha256")
    if (
        not isinstance(bundle_sha256, str)
        or _SHA256.fullmatch(bundle_sha256) is None
        or trim.get("bundle_sha256") != bundle_sha256
        or reference_trim_problem(retrieval) is not None
    ):
        return False
    stages = retrieval.get("stages")
    if not isinstance(stages, Mapping):
        return False
    stage_job_id = stages.get("job_id")
    stage_sha256 = stages.get("sha256")
    source_sha256 = stages.get("source_sha256")
    if (
        stages.get("record_version") != _STAGES_RECORD_VERSION
        or stages.get("bundle_sha256") != bundle_sha256
        or "service_bundle_sha256" not in stages
        or stages["service_bundle_sha256"] is not None
        or stages.get("candidates") != []
        or stages.get("kept") != []
        or "verification" not in stages
        or stages["verification"] != []
        or not isinstance(stage_job_id, str)
        or not stage_job_id
        or (job_id is not None and stage_job_id != job_id)
        or not isinstance(stage_sha256, str)
        or _SHA256.fullmatch(stage_sha256) is None
        or not isinstance(source_sha256, str)
        or _SHA256.fullmatch(source_sha256) is None
    ):
        return False
    stage_body = {key: value for key, value in stages.items() if key != "sha256"}
    try:
        stage_bytes = json.dumps(
            stage_body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError):
        return False
    if hashlib.sha256(stage_bytes).hexdigest() != stage_sha256:
        return False
    stages_requested = stages.get("requested")
    unselected = stages.get("catalogue_unselected")
    if (
        not isinstance(stages_requested, list)
        or not isinstance(unselected, list)
        or len(stages_requested) != requested
        or not all(isinstance(item, str) and bool(item) for item in stages_requested)
        or len(set(stages_requested)) != len(stages_requested)
        or unselected != stages_requested
    ):
        return False
    catalogue_selection = retrieval.get("catalogue_selection")
    if not isinstance(catalogue_selection, Mapping):
        return False
    requested_set = set(stages_requested)
    if set(catalogue_selection) != requested_set or not all(
        isinstance(outcome, str) and outcome in _ROUTE_A_NO_CONCEPT_OUTCOMES
        for outcome in catalogue_selection.values()
    ):
        return False
    raw_selection = record.get("concept_selection")
    if not isinstance(raw_selection, Mapping):
        return False
    try:
        selection = parse_record(raw_selection)
    except ValidationError:
        return False
    if (
        not isinstance(selection, ConceptSelectionRecord)
        or selection.record_version not in _ROUTE_A_NO_CONCEPT_VERSIONS
        or selection.refusal is not None
        or selection.stage_outcome is not None
        or type(raw_selection.get("calls_dispatched")) is not int
        or type(raw_selection.get("calls_ok")) is not int
        or type(raw_selection.get("ledger_calls")) is not int
        or selection.calls_ok != selection.calls_dispatched
        or selection.ledger_calls != selection.calls_ok
        or len(selection.keywords) != len(stages_requested)
    ):
        return False
    seen_req_ids: set[str] = set()
    seen_kw_ids: set[str] = set()
    row_calls_total = 0
    picked_none_count = 0
    for row in selection.keywords:
        if (
            row.requirement_id in seen_req_ids
            or row.keyword_id in seen_kw_ids
            or row.requirement_id not in requested_set
            or row.outcome not in _ROUTE_A_NO_CONCEPT_OUTCOMES
            or row.outcome != catalogue_selection[row.requirement_id]
            or row.pick is not None
            or row.bound_assets != []
            or row.bound_records != []
            or row.reference_outcomes != {}
            or (row.outcome == POOL_EMPTY and row.calls != 0)
            or (
                row.outcome == PICKED_NONE
                and (
                    row.calls < 1
                    or not isinstance(row.reply_sha256, str)
                    or _SHA256.fullmatch(row.reply_sha256) is None
                )
            )
        ):
            return False
        if row.outcome == PICKED_NONE:
            picked_none_count += 1
        row_calls_total += row.calls
        seen_req_ids.add(row.requirement_id)
        seen_kw_ids.add(row.keyword_id)
    return (
        seen_req_ids == requested_set
        and selection.calls_dispatched == row_calls_total
        and selection.calls_ok >= picked_none_count
    )


def _planner_no_concept(
    record: Mapping[str, Any], retrieval: Mapping[str, Any], *, job_id: object = None
) -> bool:
    """A complete, bound empty-pool proof: knowledge counts or Route-A all-unselected."""
    if (
        "merged_vlm" in record
        or "untrusted" in retrieval
        or retrieval.get("status") != "text_only"
        or "failure" not in retrieval
        or type(retrieval.get("references")) is not int
        or retrieval["references"] != 0
    ):
        return False
    keyword_judge = _mapping(retrieval.get("keyword_judge"))
    requested = keyword_judge.get("requested")
    judge = _mapping(keyword_judge.get("judge"))
    if (
        keyword_judge.get("ledger_mode") != "trusted_keyword_judge"
        or judge.get("status") != "judged"
        or "failure" not in judge
        or judge["failure"] is not None
        or type(requested) is not int
        or requested < 1
    ):
        return False
    trim = _mapping(retrieval.get("reference_trim"))
    if trim.get("sent") != [] or trim.get("dropped") != []:
        return False
    if "keyword_resolution" in retrieval:
        return _knowledge_no_concept(retrieval, requested, trim)
    return _route_a_no_concept(record, retrieval, requested, trim, job_id=job_id)


def zero_reference_reason(record: Mapping[str, Any], *, job_id: object = None) -> str | None:
    """Why a retrieval that ran sent no reference, from the record alone.

    ``None`` for a skipped retrieval (the planner ledger was untrusted or retrieval did not run:
    a pipeline defect under S25, never an allowed reason). ``no_concept_matched`` when the merged
    retrieval answered with zero concepts, the planner's knowledge reply proves empty pools, or
    a complete bound Route-A concept selection proves every requested requirement ended in
    ``picked_none`` or ``pool_empty``.
    ``all_references_dropped`` means the bundle listed drops and sent nothing. Otherwise the
    reason is ``reason_unrecorded``. A recorded ``retrieval.failure`` is
    ``retrieval_failed:<code>`` and wins over both (decision 740; beside no-concept or drop
    evidence it is ``retrieval_failed_contradicted:<code>``, still never allowed). The preflight
    proves a drop is deliberate; this reader only names what the record shows.
    """

    retrieval = _mapping(record.get("retrieval"))
    if retrieval.get("status") == "skipped":
        return None
    failure = retrieval.get("failure")
    merged = _mapping(_mapping(record.get("merged_vlm")).get("retrieval"))
    concepts = merged.get("sent")
    dropped = _mapping(retrieval.get("reference_trim")).get("dropped")
    no_concept = (merged.get("status") == "ok" and type(concepts) is int and concepts == 0) or (
        _planner_no_concept(record, retrieval, job_id=job_id)
    )
    all_dropped = isinstance(dropped, list) and bool(dropped)
    if failure is not None:
        # A retrieval that failed outranks every other zero reason: the failure is the cause,
        # so no-concept or drop evidence beside it can never turn it into an allowed zero.
        # With such evidence the reason is the distinct, still non-allowed contradicted form.
        known = isinstance(failure, str) and (
            failure in RETRIEVAL_FAILURE_CODES or _HTTP_FAILURE.fullmatch(failure) is not None
        )
        prefix = (
            RETRIEVAL_FAILED_CONTRADICTED_PREFIX
            if no_concept or all_dropped
            else RETRIEVAL_FAILED_PREFIX
        )
        return f"{prefix}{failure if known else REASON_UNKNOWN}"
    resolution = _mapping(retrieval.get("keyword_resolution"))
    if "keyword_resolution" in retrieval and (
        resolution.get("record_version") != "1" or set(resolution) != _KEYWORD_RESOLUTION_KEYS
    ):
        trim = _mapping(retrieval.get("reference_trim"))
        judge = _mapping(retrieval.get("keyword_judge"))
        if (
            "untrusted" not in retrieval
            and "failure" in retrieval
            and retrieval.get("status") == "text_only"
            and type(retrieval.get("references")) is int
            and retrieval["references"] == 0
            and (
                "keyword_judge" not in retrieval
                or (type(judge.get("requested")) is int and judge["requested"] == 0)
            )
            and trim.get("sent") == []
            and trim.get("dropped") == []
            and reference_trim_problem(retrieval) is None
            and valid_no_request_resolution(
                resolution,
                _mapping(retrieval.get("keyword_decisions")),
                job_id=job_id,
                prompt_sha256=record.get("original_prompt_sha256"),
                bundle_sha256=retrieval.get("bundle_sha256"),
            )
        ):
            return NO_REQUESTABLE_KEYWORDS
        return REASON_UNRECORDED
    if no_concept:
        return REASON_NO_CONCEPT
    if all_dropped:
        return REASON_ALL_DROPPED
    return REASON_UNRECORDED


def excluded_reasons(retrieval: Mapping[str, Any]) -> list[str]:
    """The distinct reasons the record gives for entities that got no retrieval request.

    Diagnostic only (decision 538): it names why a keyword was not requested and is never a
    zero-reference reason, so it cannot make a job without references pass. A value outside the
    closed ``EXCLUDED_REASONS`` set (or not a string) is reported as ``unknown``, never echoed;
    ``retrieval.excluded`` is not bound to the verified bundle, so it stays a hint."""

    rows = retrieval.get("excluded")
    if not isinstance(rows, list):
        return []
    return sorted(
        {
            row["reason"] if row.get("reason") in EXCLUDED_REASONS else REASON_UNKNOWN
            for row in rows
            if isinstance(row, Mapping)
        }
    )


def admission_reasons(retrieval: Mapping[str, Any]) -> dict[str, int]:
    """C11 e4: the closed causes the record gives for ``negation_scope_unproven`` exclusions.

    Diagnostic only, like ``excluded_reasons`` (decision 538): it never changes ``zero_reason``,
    so an ``admission``-only zero stays ``reason_unrecorded`` and the S25 gate still refuses. A
    code outside ``ADMISSION_REASONS`` is counted as ``unknown`` and never echoed; a count that is
    not a positive integer is dropped."""

    block = retrieval.get("admission")
    if not isinstance(block, Mapping):
        return {}
    counts: Counter[str] = Counter()
    for code, count in block.items():
        if type(count) is int and count > 0:
            counts[code if code in ADMISSION_REASONS else REASON_UNKNOWN] += count
    return dict(sorted(counts.items()))


def describe(path: Path, run_dir: Path) -> dict[str, Any]:
    """One job record as the list row; a malformed record is refused, never skipped."""

    document = strict_json(read_bounded(path, MAX_RECORD_BYTES))
    if not isinstance(document, Mapping):
        raise ToolError("job_record_not_an_object")
    return row_of(document, path, run_dir)


def row_of(document: Mapping[str, Any], path: Path, run_dir: Path) -> dict[str, Any]:
    """The list row of one already parsed ``job.json`` document."""

    record = _mapping(document.get("record"))
    retrieval = _mapping(record.get("retrieval"))
    references = retrieval.get("references")
    status = retrieval.get("status")
    if status == "skipped":
        cause = CAUSE_SKIPPED
    elif type(references) is not int or references < 0:
        cause = CAUSE_UNRECORDED
    elif references == 0:
        cause = CAUSE_NONE_SENT
    else:
        cause = CAUSE_REFERENCES
    return {
        "path": path.parent.relative_to(run_dir).as_posix(),
        "case_id": path.parent.name,
        "job_id": document.get("job_id"),
        "state": document.get("state"),
        "created_at": document.get("created_at"),
        "original_prompt_sha256": record.get("original_prompt_sha256"),
        "retrieval_status": status,
        "retrieval_reason": retrieval.get("reason"),
        "references": references if type(references) is int and references >= 0 else None,
        "cause": cause,
        "zero_reason": (
            zero_reference_reason(record, job_id=document.get("job_id"))
            if cause == CAUSE_NONE_SENT
            else None
        ),
        "excluded_reasons": excluded_reasons(retrieval),
        "admission_reasons": admission_reasons(retrieval),
        "route_a": _route_a(record.get("concept_selection")),
    }


def summarize(run_dir: Path, *, project_root: Path | None = None) -> dict[str, Any]:
    # Import here because resolution uses the same row classifier for generation failures.
    if TYPE_CHECKING or __package__:
        from .resolution_check import ResolutionRefusal, read_bound_receipt
    else:
        from resolution_check import ResolutionRefusal, read_bound_receipt  # type: ignore[no-redef]

    jobs = []
    for path in job_files(run_dir):
        relative = path.relative_to(run_dir).as_posix()
        if os.path.lexists(path.parent.parent / PLAN_FILE):
            try:
                receipt = read_bound_receipt(
                    path.parent, MAX_RECORD_BYTES, project_root=project_root
                )
            except ResolutionRefusal as error:
                detail = json.dumps(error.detail, sort_keys=True)
                raise ToolError(f"{relative!r}: {error.code} {detail}") from error
            if receipt.planned.kind == KIND_EDIT:
                continue
            if receipt.job.get("created_at") is None:
                raise ToolError(f"{relative!r}: job_created_at_missing")
            jobs.append(
                {
                    **row_of(receipt.job, path, run_dir),
                    "original_prompt_sha256": receipt.planned.prompt_sha256,
                }
            )
        else:
            # Pre-driver diagnostic receipts lack the plan. Keep them visible without granting
            # S08 authority or treating an edit without a plan as a generation attempt.
            document = strict_json(read_bounded(path, MAX_RECORD_BYTES))
            if not isinstance(document, Mapping):
                raise ToolError(f"{relative!r}: job_record_not_an_object")
            if kind_markers(document, {})[0] == KIND_EDIT or document.get("created_at") is None:
                raise ToolError(f"{relative!r}: job_plan_or_created_at_missing")
            jobs.append(row_of(document, path, run_dir))
    latest: dict[str, dict[str, Any]] = {}
    for job in jobs:
        held = latest.get(job["case_id"])
        # ISO timestamps sort as text; a missing one sorts first, so a dated attempt wins.
        if held is None or str(job["created_at"] or "") >= str(held["created_at"] or ""):
            latest[job["case_id"]] = job
    for job in jobs:
        job["latest_attempt"] = latest[job["case_id"]] is job
    rerun = [
        {
            "case_id": case_id,
            "job_id": job["job_id"],
            "cause": job["cause"],
            "original_prompt_sha256": job["original_prompt_sha256"],
            "route_a_capped_keywords": (job["route_a"] or {}).get("capped_keywords", []),
        }
        for case_id, job in sorted(latest.items())
        if job["cause"] != CAUSE_REFERENCES
    ]
    return {
        "run_dir": run_dir.name,
        "jobs_total": len(jobs),
        "cases_total": len(latest),
        "rerun_cases": rerun,
        "jobs": jobs,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("run_dir", help="run directory under runs/ (relative to the project root)")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.absolute()
        run_dir = project_path(root, args.run_dir, area=Path(EVIDENCE_ROOT))
        if not run_dir.is_dir():
            raise ToolError("run_dir_missing")
        if run_dir == (root / EVIDENCE_ROOT).resolve():
            raise ToolError("run_dir_is_the_evidence_root")
        report = summarize(run_dir, project_root=root.resolve())
    except (ToolError, OSError, UnicodeDecodeError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
