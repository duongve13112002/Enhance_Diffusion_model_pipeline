"""Write the PM resolution of one failed job (decisions 728, 860, 873, 882 and 893).

  pm_resolution.py --project-root . --config configs/evaluation/r3-verdict-gate.example.yaml \\
      --job-dir runs/<run>/<run id>/<case> --fix-commit <40 hex> \\
      --evidence .tmp/pm-state/<run>/<measurement>.json --reason "<what was fixed and measured>"

Decision 882 uses --fix-config and --archived-config for a Claude planner compiler refusal.
For a timeout, --failed-call-evidence is the original receipt and --evidence the diagnostic 400.
Decision 893 uses --knowledge-profile for a recorded catalogue pool outage.

The writer derives the failure code from the job and binds its id, prompt digest, and the bytes of
``job.json`` and ``terminal.json``. The gate's artifact validator checks the evidence and the
selected fix form before the writer creates the sidecar atomically. ``--replace`` keeps the prior
record as ``<name>.superseded-<sha8>``. Exit codes are 0 for written and 2 for refused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from image_correction.concept_selection_schema import POOL_UNAVAILABLE

if TYPE_CHECKING or __package__:
    from .previous_job_gate import EVIDENCE_AREA, JOB_FILE, TERMINAL_FILE, load_config
    from .resolution_check import (
        CODE_INELIGIBLE,
        CONCEPT_POOL_UNAVAILABLE,
        KEYWORD_JUDGE_FAILURE,
        KEYWORD_JUDGE_RESPONSE_FAILURE,
        PLANNER_FAILURE,
        RESOLUTION_SCHEMA,
        RESOLVES,
        WRITER,
        FixSource,
        Git,
        JobBytes,
        PmResolutionConfig,
        ResolutionRefusal,
        bind_knowledge_profile,
        build_config_fix,
        file_binding,
        read_job,
        validate_resolution_artifacts,
    )
    from .tool_config import ToolError, project_path, read_bounded
else:
    from previous_job_gate import EVIDENCE_AREA, JOB_FILE, TERMINAL_FILE, load_config
    from resolution_check import (
        CODE_INELIGIBLE,
        CONCEPT_POOL_UNAVAILABLE,
        KEYWORD_JUDGE_FAILURE,
        KEYWORD_JUDGE_RESPONSE_FAILURE,
        PLANNER_FAILURE,
        RESOLUTION_SCHEMA,
        RESOLVES,
        WRITER,
        FixSource,
        Git,
        JobBytes,
        PmResolutionConfig,
        ResolutionRefusal,
        bind_knowledge_profile,
        build_config_fix,
        file_binding,
        read_job,
        validate_resolution_artifacts,
    )
    from tool_config import ToolError, project_path, read_bounded

EXIT_WRITTEN = 0
EXIT_REFUSED = 2


def build_resolution(
    job: JobBytes,
    *,
    fix_commit: str | None = None,
    fix_config: dict[str, Any] | None = None,
    knowledge_profile: dict[str, str] | None = None,
    evidence_path: str,
    evidence_sha256: str,
    reason: str,
    decided_at: datetime,
) -> dict[str, Any]:
    """The record for one job; the failure code is the job's own recorded one, never an argument."""

    if not reason.strip():
        raise ToolError("reason_empty")
    if sum(form is not None for form in (fix_commit, fix_config, knowledge_profile)) != 1:
        raise ToolError("exactly_one_fix_form_required")
    document: dict[str, Any] = {
        "schema": RESOLUTION_SCHEMA,
        "resolves": RESOLVES,
        "job_id": job.job_id,
        "case_id": job.case_id,
        "original_prompt_sha256": job.prompt_sha256,
        "job_record_sha256": job.job_sha256,
        "terminal_sha256": job.terminal_sha256,
        "failure_code": job.failure,
        "evidence": {"path": evidence_path, "sha256": evidence_sha256},
        "reason": reason.strip(),
        "decided_at": decided_at.isoformat(timespec="seconds"),
        "written_by": WRITER,
    }
    if knowledge_profile is not None:
        if not job.concept_pool_unavailable:
            raise ResolutionRefusal(CODE_INELIGIBLE)
        document.update(
            knowledge_profile=knowledge_profile,
            kind=CONCEPT_POOL_UNAVAILABLE,
            failure_code=POOL_UNAVAILABLE,
        )
        return document
    if fix_config is not None:
        if job.claude_config_failure is None:
            raise ResolutionRefusal(CODE_INELIGIBLE)
        document.update(
            fix_config=fix_config, kind=PLANNER_FAILURE, failure_code=job.claude_config_failure.code
        )
        return document
    document["fix_commit"] = fix_commit
    if job.planner_failure is not None:
        document["kind"] = PLANNER_FAILURE
        document["failure_code"] = job.planner_failure
    elif job.claude_keyword_judge_failed:
        document["kind"] = KEYWORD_JUDGE_FAILURE
        document["failure_code"] = KEYWORD_JUDGE_RESPONSE_FAILURE
    return document


def write_resolution(path: Path, document: dict[str, Any], *, replace: bool) -> None:
    """Create the record whole and atomically; no half file and no stray temporary remains."""

    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    handle_fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".part")
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        if not replace:
            try:
                os.link(temporary, path)  # exclusive: fails when the record exists
            except FileExistsError:
                raise ToolError("resolution_exists") from None
            return
        if os.path.lexists(path):
            old = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
            os.replace(path, path.with_name(f"{path.name}.superseded-{old}"))
        os.replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def prepare(
    root: Path,
    job_dir: Path,
    config: PmResolutionConfig,
    *,
    record_limit: int,
    fix_commit: str | None = None,
    fix_config: str | None = None,
    knowledge_profile: str | None = None,
    archived_config: str | None = None,
    failed_call_evidence: str | None = None,
    evidence: str,
    reason: str,
    decided_at: datetime,
    git: FixSource,
) -> dict[str, Any]:
    """The checked record, or a refusal; the evidence digest is computed from the file here."""

    job = read_job(
        job_dir,
        record_limit,
        job_file=JOB_FILE,
        terminal_file=TERMINAL_FILE,
        project_root=root.resolve(),
    )
    profile_binding = None
    if knowledge_profile is not None:
        if fix_commit is not None or fix_config is not None:
            raise ToolError("exactly_one_fix_form_required")
        if archived_config is not None or failed_call_evidence is not None:
            raise ToolError("configuration_proof_requires_fix_config")
        if not job.concept_pool_unavailable:
            raise ResolutionRefusal(CODE_INELIGIBLE)
        profile_binding = bind_knowledge_profile(root, knowledge_profile, config)
        binding = None
        evidence_binding = file_binding(root, evidence, config.max_evidence_bytes)
    elif fix_config is None:
        if archived_config is not None or failed_call_evidence is not None:
            raise ToolError("configuration_proof_requires_fix_config")
        binding = None
        located = project_path(root, evidence)
        try:
            digest = hashlib.sha256(read_bounded(located, config.max_evidence_bytes)).hexdigest()
        except OSError as error:
            raise ToolError("evidence_unreadable") from error
        evidence_binding = {
            "path": located.relative_to(root.resolve()).as_posix(),
            "sha256": digest,
        }
    else:
        if archived_config is None:
            raise ToolError("fix_config_requires_archived_config")
        if job.claude_config_failure is None:
            raise ResolutionRefusal(CODE_INELIGIBLE)
        binding = build_config_fix(
            root,
            job_dir,
            config,
            profile=fix_config,
            archive=archived_config,
            failed_call=failed_call_evidence,
        )
        evidence_binding = file_binding(root, evidence, config.max_evidence_bytes)
    document = build_resolution(
        job,
        fix_commit=fix_commit,
        fix_config=binding,
        knowledge_profile=profile_binding,
        evidence_path=evidence_binding["path"],
        evidence_sha256=evidence_binding["sha256"],
        reason=reason,
        decided_at=decided_at,
    )
    validate_resolution_artifacts(
        document,
        job,
        root=root,
        job_dir=job_dir,
        config=config,
        git=git,
        now_seconds=decided_at.timestamp(),
    )
    return document


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True, help="verdict-gate YAML")
    parser.add_argument("--job-dir", required=True, help="the job directory below runs/")
    fix = parser.add_mutually_exclusive_group(required=True)
    fix.add_argument("--fix-commit", help="the full 40-hex commit id of the fix")
    fix.add_argument("--fix-config", help="the changed runtime profile under configs/")
    fix.add_argument("--knowledge-profile", help="the fixed project-relative knowledge profile")
    parser.add_argument("--archived-config", help="the previous run's hash-matching profile")
    parser.add_argument("--failed-call-evidence", help="the original receipt for a timed-out call")
    parser.add_argument("--evidence", required=True, help="the measured evidence file")
    parser.add_argument("--reason", required=True)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.absolute()
        config = load_config(args.config)
        job_dir = project_path(root, args.job_dir, area=EVIDENCE_AREA)
        if not (job_dir / JOB_FILE).is_file():
            raise ToolError("job_dir_has_no_job_record")
        document = prepare(
            root,
            job_dir,
            config.pm_resolution,
            record_limit=config.max_record_bytes,
            fix_commit=args.fix_commit,
            fix_config=args.fix_config,
            knowledge_profile=args.knowledge_profile,
            archived_config=args.archived_config,
            failed_call_evidence=args.failed_call_evidence,
            evidence=args.evidence,
            reason=args.reason,
            decided_at=datetime.now(UTC),
            git=Git(config.pm_resolution, root),
        )
        write_resolution(job_dir / config.pm_resolution.file_name, document, replace=args.replace)
    except ResolutionRefusal as refusal:
        print(json.dumps({"status": "refused", "reason": refusal.code, "detail": refusal.detail}))
        return EXIT_REFUSED
    except (ToolError, OSError, ValueError) as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        return EXIT_REFUSED
    print(
        json.dumps(
            {
                "status": "written",
                "job_id": document["job_id"],
                "failure_code": document["failure_code"],
                **({"kind": document["kind"]} if "kind" in document else {}),
            }
        )
    )
    return EXIT_WRITTEN


if __name__ == "__main__":
    sys.exit(main())
