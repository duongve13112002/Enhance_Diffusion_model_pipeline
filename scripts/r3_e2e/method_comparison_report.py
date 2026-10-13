"""Decision 305: compare finished R3-E2E runs per speed-versus-certainty method.

``--spec`` (under ``configs/`` or ``runs/``, schema ``method-comparison-spec/1``) names the run
folders under ``runs/``, the warm or cold state the operator declares for each, an optional
user-label file per run, the latency target and its percentile, and the small-n threshold.
The script writes ``report.json`` (the record) and ``report.md`` (a short table) into a new
``--output`` folder under ``runs/``; an existing folder is never overwritten. The rules the
report keeps (closed status allowlist, equal prompt sets, failed and timed-out jobs inside the
percentiles, labels bound to their run) are in ``image_correction.method_comparison``.

The report measures latency and the pipeline's own verdicts; it never judges image quality.

Exit codes: 0 the report was written (one JSON line names the folder); 2 the comparison or the
output was refused (one JSON line names the fixed reason).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from image_correction.method_comparison import ComparisonError, build_report, render_markdown
from image_correction.paths import ProjectPathError, ProjectPaths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare R3-E2E runs per method (decision 305).")
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--spec", type=Path, required=True, help="comparison spec JSON")
    parser.add_argument("--output", type=Path, required=True, help="new report folder under runs/")
    return parser


def _refused(reason: str) -> int:
    print(json.dumps({"status": "refused", "reason": reason}))
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        paths = ProjectPaths(args.project_root)
    except (ProjectPathError, OSError):
        return _refused("project_root_invalid")
    try:
        report = build_report(paths, args.spec)
    except ComparisonError as error:
        return _refused(error.code)
    try:
        output = paths.resolve(args.output, approved_directories={"runs"})
    except ProjectPathError:
        return _refused("output_path_refused")
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        return _refused("output_exists")
    except OSError:
        return _refused("output_unwritable")
    document = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    # Exclusive create: a report is never overwritten.
    with (output / "report.json").open("xb") as handle:
        handle.write((document + "\n").encode("utf-8"))
    with (output / "report.md").open("xb") as handle:
        handle.write(render_markdown(report).encode("utf-8"))
    relative = output.relative_to(paths.root).as_posix()
    print(json.dumps({"status": "written", "output": relative, "groups": len(report["groups"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
