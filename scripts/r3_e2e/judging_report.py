"""R-261: write the three-verdict judging page of one finished R3-E2E run folder.

The page joins the pipeline's automatic verdict (``<case_id>/terminal.json``), an optional
PM/agent verdict file and an optional user verdict file (the page's own export) per case, with
the T1-T9 columns and per-flow tables of R-261. Thresholds come from ``--profile``; nothing is
judged here. A missing verdict is shown as pending, never as a pass.

``--run-dir`` is a run folder under ``runs/``; the page is written beside the cases (images are
relative links), create-only: an existing ``--output`` is never overwritten, so a re-render after
new verdicts takes a new file name. The page needs no network.

Exit codes: 0 the page was written (one JSON line names it and the ``report_digest`` the verdict
files must carry); 2 the report was refused (one JSON line names the fixed reason).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from image_correction.judging_report import ReportError, build_report, load_profile
from image_correction.judging_report_html import render_page
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.safe_artifact_io import read_at_most

# Parser bound: the largest input file this script reads.
MAX_INPUT_BYTES = 16_777_216
_OUTPUT_NAME = re.compile(r"[A-Za-z0-9._-]{1,128}\.html")
_READ_AREAS = frozenset({"configs", "runs"})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="R-261 three-verdict judging report.")
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True, help="run folder under runs/")
    parser.add_argument("--profile", type=Path, required=True, help="judging report profile YAML")
    parser.add_argument("--hardware", required=True, help="hardware key of the profile latency")
    parser.add_argument("--cases", type=Path, help="cases JSON (judging-report-cases/1)")
    parser.add_argument("--agent-verdicts", type=Path, help="PM/agent verdict JSON")
    parser.add_argument("--user-verdicts", type=Path, help="the page's exported user verdict JSON")
    parser.add_argument("--output", required=True, help="new HTML file name inside the run folder")
    return parser


def _refused(reason: str) -> int:
    print(json.dumps({"status": "refused", "reason": reason}))
    return 2


def _read(paths: ProjectPaths, value: Path | None, code: str) -> bytes | None:
    if value is None:
        return None
    try:
        path = paths.resolve(value, approved_directories=_READ_AREAS, require_exists=True)
        with path.open("rb") as stream:
            data = read_at_most(stream, MAX_INPUT_BYTES + 1)
    except (ProjectPathError, OSError):
        raise ReportError(code) from None
    if len(data) > MAX_INPUT_BYTES:
        raise ReportError(code)
    return data


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        paths = ProjectPaths(args.project_root)
    except (ProjectPathError, OSError):
        return _refused("project_root_invalid")
    if _OUTPUT_NAME.fullmatch(args.output) is None:
        return _refused("output_name_invalid")
    try:
        run_dir = paths.resolve(args.run_dir, approved_directories={"runs"}, require_exists=True)
        if not run_dir.is_dir():
            return _refused("run_directory_invalid")
        profile_data = _read(paths, args.profile, "profile_unreadable")
        if profile_data is None:
            raise ReportError("profile_unreadable")
        report = build_report(
            run_dir,
            load_profile(profile_data),
            hardware=args.hardware,
            cases_data=_read(paths, args.cases, "cases_unreadable"),
            agent_data=_read(paths, args.agent_verdicts, "agent_verdicts_unreadable"),
            user_data=_read(paths, args.user_verdicts, "user_verdicts_unreadable"),
        )
    except ProjectPathError:
        return _refused("path_refused")
    except ReportError as error:
        return _refused(error.code)
    page = render_page(report).encode("utf-8")
    target = run_dir / args.output
    try:
        # Exclusive create: a page is never overwritten.
        with target.open("xb") as handle:
            handle.write(page)
    except FileExistsError:
        return _refused("output_exists")
    except OSError:
        return _refused("output_unwritable")
    print(
        json.dumps(
            {
                "status": "written",
                "output": target.relative_to(paths.root).as_posix(),
                "report_digest": report.report_digest,
                "cases": len(report.cases),
                "legacy_user_excluded": report.legacy_user_excluded,
                "flows": {flow.flow: flow.status for flow in report.flows},
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
