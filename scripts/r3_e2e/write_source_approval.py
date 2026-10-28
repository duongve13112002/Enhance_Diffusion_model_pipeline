"""Record the user's approval of the edit-source images (decision 485).

Run this only after the user has looked at every source image and approved it. For each case of an
edit template (``configs/evaluation/r3-vast-edit-plan.json``) it
1. takes the source file at the case's ``source_image`` path, or, when that file is absent and
   ``--from-run`` names the finished source-scene generation run
   (``runs/r3-vast-edit-sources/<run_id>``), copies that case's verified deliverable there
   (never overwriting a file), and
2. hashes the file and writes ``r3-e2e-edit-source-approval/1`` with ``approved: true``.

Every template case must be named by ``--approved-case`` (or ``--approve-all`` after the user
approved all of them); a partial approval writes nothing, because an edit plan cannot bind to a
partial set. ``--user-photo`` marks the cases whose source is a photo the user supplied instead of
a generated scene. The approval is created exclusively and parsed back with the strict parser
before it is reported. Output is one JSON line; a refusal carries a closed code and, for a missing
approval, the case ids only.

Exit codes: 0 written; 2 a refusal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from image_correction.edit_source_approval import (
    APPROVAL_SCHEMA,
    MAX_APPROVAL_BYTES,
    ORIGINS,
    SourceApprovalError,
    parse_source_approval,
)
from image_correction.followup_edit_plan import read_generation_outcomes
from image_correction.paths import ProjectPathError, ProjectPaths

# Protocol-bound: the same limits as the plan reader.
MAX_TEMPLATE_BYTES = 1_048_576
MAX_SOURCE_BYTES = 67_108_864


class ApprovalWriteError(RuntimeError):
    def __init__(self, code: str, case_ids: Sequence[str] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.case_ids = tuple(case_ids)


def _template_cases(paths: ProjectPaths, template: Path) -> list[tuple[str, str]]:
    try:
        target = paths.resolve(template, approved_directories={"configs"}, require_exists=True)
        with target.open("rb") as handle:
            data = handle.read(MAX_TEMPLATE_BYTES + 1)
        document = json.loads(data.decode("utf-8"))
    except (ProjectPathError, OSError):
        raise ApprovalWriteError("template_unreadable") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ApprovalWriteError("template_not_json") from None
    cases = document.get("cases") if isinstance(document, dict) else None
    if len(data) > MAX_TEMPLATE_BYTES or not isinstance(cases, list) or not cases:
        raise ApprovalWriteError("template_cases_invalid")
    pairs: list[tuple[str, str]] = []
    for case in cases:
        if not (
            isinstance(case, dict)
            and isinstance(case.get("case_id"), str)
            and isinstance(case.get("source_image"), str)
        ):
            raise ApprovalWriteError("template_cases_invalid")
        pairs.append((case["case_id"], case["source_image"]))
    if len({case_id for case_id, _ in pairs}) != len(pairs):
        raise ApprovalWriteError("template_cases_invalid")
    return pairs


def _read_source(paths: ProjectPaths, source_image: str) -> bytes | None:
    try:
        target = paths.resolve(source_image, approved_directories={"data", "runs"})
    except ProjectPathError:
        raise ApprovalWriteError("source_path_refused") from None
    if not target.is_file():
        return None
    with target.open("rb") as handle:
        data = handle.read(MAX_SOURCE_BYTES + 1)
    if not data or len(data) > MAX_SOURCE_BYTES:
        raise ApprovalWriteError("source_unreadable")
    return data


def _copy_from_run(
    paths: ProjectPaths, run_dir: Path, wanted: Sequence[tuple[str, str]]
) -> dict[str, bytes]:
    """The verified deliverable of each case whose source file is absent."""

    try:
        resolved = paths.resolve(run_dir, approved_directories={"runs"}, require_exists=True)
    except ProjectPathError:
        raise ApprovalWriteError("from_run_refused") from None
    outcomes = read_generation_outcomes(resolved, paths.root, [case_id for case_id, _ in wanted])
    copied: dict[str, bytes] = {}
    for case_id, _ in wanted:
        outcome = outcomes[case_id]
        if outcome.problem is not None or outcome.deliverable_path is None:
            raise ApprovalWriteError("source_scene_unusable", [case_id])
        copied[case_id] = (paths.root / outcome.deliverable_path).read_bytes()
    return copied


def write_approval(
    paths: ProjectPaths,
    *,
    template: Path,
    approved_by: str,
    origin: str,
    approved_cases: Sequence[str],
    approve_all: bool,
    user_photos: Sequence[str],
    from_run: Path | None,
    output: Path,
    approved_at: str,
) -> str:
    if origin not in ORIGINS:
        raise ApprovalWriteError("origin_invalid")
    cases = _template_cases(paths, template)
    ids = [case_id for case_id, _ in cases]
    named = set(ids) if approve_all else set(approved_cases)
    if not named <= set(ids) or not set(user_photos) <= set(ids):
        raise ApprovalWriteError(
            "case_not_in_template", sorted((named | set(user_photos)) - set(ids))
        )
    if named != set(ids):
        raise ApprovalWriteError("not_every_case_approved", sorted(set(ids) - named))
    existing = {case_id: _read_source(paths, image) for case_id, image in cases}
    missing = [(case_id, image) for case_id, image in cases if existing[case_id] is None]
    if missing and from_run is None:
        raise ApprovalWriteError("source_missing", [case_id for case_id, _ in missing])
    copies = _copy_from_run(paths, from_run, missing) if missing and from_run is not None else {}
    entries: list[dict[str, object]] = []
    for case_id, image in cases:
        data = existing[case_id]
        if data is None:
            data = copies[case_id]
        entries.append(
            {
                "case_id": case_id,
                "source_image": image,
                "source_sha256": hashlib.sha256(data).hexdigest(),
                "origin": "user-photo" if case_id in user_photos else origin,
                "approved": True,
            }
        )
    document = {
        "schema": APPROVAL_SCHEMA,
        "approved_by": approved_by,
        "approved_at": approved_at,
        "entries": entries,
    }
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    try:
        parse_source_approval(text.encode("utf-8"))
        target = paths.resolve(output, approved_directories={"data", "runs"})
    except SourceApprovalError as error:
        raise ApprovalWriteError(error.code) from None
    except ProjectPathError:
        raise ApprovalWriteError("output_refused") from None
    if len(text.encode("utf-8")) > MAX_APPROVAL_BYTES:
        raise ApprovalWriteError("approval_too_large")
    if target.exists():
        raise ApprovalWriteError("approval_exists")
    # Source files are written only now that the whole approval is valid and its path is free.
    for case_id, image in missing:
        destination = paths.resolve(image, approved_directories={"data", "runs"})
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as handle:
            handle.write(copies[case_id])
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as handle:
            handle.write(text.encode("utf-8"))
    except FileExistsError:
        raise ApprovalWriteError("approval_exists") from None
    return target.relative_to(paths.root).as_posix()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--template", type=Path, required=True, help="an edit plan under configs/")
    parser.add_argument("--approved-by", required=True)
    parser.add_argument("--origin", required=True, choices=sorted(ORIGINS))
    parser.add_argument("--approved-case", action="append", default=[])
    parser.add_argument("--approve-all", action="store_true")
    parser.add_argument("--user-photo", action="append", default=[])
    parser.add_argument("--from-run", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True, help="under data/ or runs/")
    parser.add_argument(
        "--approved-at",
        default=None,
        help="UTC moment YYYY-MM-DDTHH:MM:SSZ (default: now)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    moment = args.approved_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        written = write_approval(
            ProjectPaths(args.project_root),
            template=args.template,
            approved_by=args.approved_by,
            origin=args.origin,
            approved_cases=args.approved_case,
            approve_all=args.approve_all,
            user_photos=args.user_photo,
            from_run=args.from_run,
            output=args.output,
            approved_at=moment,
        )
    except ApprovalWriteError as error:
        print(
            json.dumps(
                {"status": "refused", "reason": error.code, "case_ids": list(error.case_ids)}
            )
        )
        return 2
    print(json.dumps({"status": "written", "approval": written}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
