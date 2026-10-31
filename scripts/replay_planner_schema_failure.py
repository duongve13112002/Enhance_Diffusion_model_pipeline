"""Offline replay of one saved failing planner reply (decision 551).

Reads a record that ``requirement_planner.schema_failure_capture`` wrote under ``runs/`` and runs
its text through the live strict parse, ``RequirementPlannerPayload`` validation and the
fixed-code classifier. It prints the fixed codes and the Pydantic error types and locations,
never a value or the reply. No network, no model, no credential, no profile is loaded.

    python scripts/replay_planner_schema_failure.py runs/planner-schema-failures/<sha256>.json \
        --max-response-bytes N

``--max-response-bytes`` is the planner profile's ``max_response_bytes`` (required, no default).
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.planner_failure_replay import (
    ReplayReport,
    SavedReply,
    load_saved_reply,
    replay_saved_reply,
)

# Protocol-bound: a record is ASCII JSON, so a reply byte takes at most six bytes (``\uXXXX``)
# plus the fixed fields; this bounds the file read, not the reply (``--max-response-bytes``).
_LABEL = re.compile(r"[a-z_]{1,64}")
_ESCAPE_EXPANSION = 6
_RECORD_OVERHEAD_BYTES = 4_096


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("record", help="saved record under runs/")
    parser.add_argument("--max-response-bytes", type=_positive, required=True)
    return parser


def _saved_codes(saved: SavedReply) -> str:
    codes = (saved.classification or {}).get("codes")
    if not isinstance(codes, list):
        return "-"
    # Only closed code-shaped labels are echoed, whatever the file holds.
    return ", ".join(c for c in codes if isinstance(c, str) and _LABEL.fullmatch(c)) or "-"


def render(saved: SavedReply, report: ReplayReport) -> list[str]:
    lines = [
        f"response_sha256: {saved.response_sha256}",
        f"path: {saved.path}  attempt: {saved.attempt}",
        f"provider: {saved.provider_id}  model: {saved.model_id}  call_id: {saved.call_id}",
        f"saved_codes: {_saved_codes(saved)}",
        f"replay_category: {report.category}",
    ]
    if report.note is not None:
        lines.append(f"note: {report.note}")
    if report.classification is not None:
        lines.append(f"codes: {', '.join(report.classification.codes) or '-'}")
        lines.append(f"locations: {', '.join(report.classification.locations) or '-'}")
    lines.extend(
        f"error: type={item.error_type} location={item.location} code={item.code}"
        for item in report.details
    )
    return lines


def main(argv: Sequence[str] | None = None, *, root: Path | None = None) -> int:
    args = _parser().parse_args(argv)
    paths = ProjectPaths(root or Path(__file__).resolve().parents[1])
    try:
        target = paths.resolve(args.record, approved_directories={"runs"}, require_exists=True)
        limit = args.max_response_bytes * _ESCAPE_EXPANSION + _RECORD_OVERHEAD_BYTES
        with target.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("saved reply is larger than the response bound allows")
        saved = load_saved_reply(raw)
    except (ProjectPathError, OSError, ValueError) as error:
        print(f"replay refused: {error}", file=sys.stderr)
        return 2
    report = replay_saved_reply(saved, max_response_bytes=args.max_response_bytes)
    print("\n".join(render(saved, report)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
