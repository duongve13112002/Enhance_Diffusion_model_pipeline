"""Write the PM verdict of one finished job (S08), the record `previous_job_gate.py` reads.

  pm_verdict.py --project-root . --config configs/evaluation/r3-verdict-gate.example.yaml \\
      --job-dir runs/<run>/<run id>/<case> --verdict <one of allowed_verdicts> \\
      --reason "<what the PM saw>" --opened-original [--original-input data/.../source.png]

The PM opens the ORIGINAL input first (the source image of an edit, the prompt of a generation) and
only then writes this record. The tool binds the job id, the prompt digest and the bytes of the
deliverable, re-read from the job directory, so a verdict cannot be copied to another job or kept
after the image changed. ``--opened-original`` is the PM's statement; the file cannot prove it. An
edit job also needs ``--original-input`` (its source image, hashed here); that digest must equal
the one the run's ``plan.json`` recorded for the case (the driver verified it before the first
model started), so the PM cannot open a different image. An existing verdict is refused unless
``--replace`` is given. Exit codes: 0 written, 2 refused.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from image_correction.e2e_job_evidence import INTENT_MET

if TYPE_CHECKING or __package__:
    from .previous_job_gate import (
        EVIDENCE_AREA,
        JOB_FILE,
        VERDICT_SCHEMA,
        WRITER,
        JobFacts,
        RefusalError,
        VerdictGateConfig,
        file_sha256,
        job_facts,
        load_config,
    )
    from .tool_config import ToolError, project_path
else:
    from previous_job_gate import (
        EVIDENCE_AREA,
        JOB_FILE,
        VERDICT_SCHEMA,
        WRITER,
        JobFacts,
        RefusalError,
        VerdictGateConfig,
        file_sha256,
        job_facts,
        load_config,
    )
    from tool_config import ToolError, project_path

# Protocol-bound: the areas an original input may come from (the edit driver's source areas).
INPUT_AREAS = (Path("data"), EVIDENCE_AREA)
EXIT_WRITTEN = 0
EXIT_REFUSED = 2


def build_verdict(
    facts: JobFacts,
    config: VerdictGateConfig,
    *,
    verdict: str,
    reason: str,
    original_input_sha256: str | None,
    decided_at: datetime,
) -> dict[str, Any]:
    if verdict not in config.allowed_verdicts:
        raise ToolError("verdict_not_allowed")
    if not reason.strip():
        raise ToolError("reason_empty")
    if verdict == INTENT_MET and facts.deliverable_sha256 is None:
        raise ToolError("intent_met_requires_deliverable")
    if not facts.is_generation and original_input_sha256 is None:
        raise ToolError("original_input_required_for_an_edit")
    if not facts.is_generation and original_input_sha256 != facts.source_sha256:
        # Opening another image than the one the edit ran on proves nothing about the edit.
        raise ToolError("original_input_differs_from_the_edit_source")
    return {
        "schema": VERDICT_SCHEMA,
        "job_id": facts.job_id,
        "case_id": facts.case_id,
        "original_prompt_sha256": facts.original_prompt_sha256,
        "deliverable_sha256": facts.deliverable_sha256,
        "original_input_sha256": original_input_sha256,
        "verdict": verdict,
        "reason": reason.strip(),
        "opened_original": True,
        "decided_at": decided_at.isoformat(timespec="seconds"),
        "written_by": WRITER,
    }


def write_verdict(path: Path, document: dict[str, Any], *, replace: bool) -> None:
    """Create the record whole; an existing one needs ``replace`` and is swapped atomically."""

    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if not replace:
        try:
            with path.open("xb") as handle:
                handle.write(text.encode("utf-8"))
        except FileExistsError:
            raise ToolError("verdict_exists") from None
        return
    handle_fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".part")
    try:
        with os.fdopen(handle_fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True, help="verdict-gate YAML")
    parser.add_argument("--job-dir", required=True, help="the job directory below runs/")
    parser.add_argument("--verdict", required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument(
        "--opened-original",
        action="store_true",
        required=True,
        help="the PM opened the ORIGINAL input before judging (S08)",
    )
    parser.add_argument("--original-input", default=None, help="the source image of an edit")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.project_root.absolute()
        config = load_config(args.config)
        job_dir = project_path(root, args.job_dir, area=EVIDENCE_AREA)
        if not (job_dir / JOB_FILE).is_file():
            raise ToolError("job_dir_has_no_job_record")
        digest: str | None = None
        if args.original_input is not None:
            source = project_path(root, args.original_input)
            if not any(source.is_relative_to(root.resolve() / area) for area in INPUT_AREAS):
                raise ToolError("original_input_outside_data_and_runs")
            digest = file_sha256(source, config.max_deliverable_bytes)
        document = build_verdict(
            job_facts(job_dir, config, project_root=root.resolve()),
            config,
            verdict=args.verdict,
            reason=args.reason,
            original_input_sha256=digest,
            decided_at=datetime.now(UTC),
        )
        write_verdict(job_dir / config.verdict_file_name, document, replace=args.replace)
    except RefusalError as refusal:
        print(json.dumps({"status": "refused", "reason": refusal.code, "detail": refusal.detail}))
        return EXIT_REFUSED
    except (ToolError, OSError, ValueError) as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        return EXIT_REFUSED
    print(
        json.dumps(
            {"status": "written", "job_id": document["job_id"], "verdict": document["verdict"]}
        )
    )
    return EXIT_WRITTEN


if __name__ == "__main__":
    sys.exit(main())
