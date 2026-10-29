"""Bind the registered edit-plan templates to the user's source approval (decision 485).

The registered edit plans (``configs/evaluation/r3-vast-edit*-plan.json``) carry a zero digest per
source, so they cannot run. After the user has approved every source image, the approval file
(``r3-e2e-edit-source-approval/1``) names each case id, source path and SHA-256. This script reads
the approval and the templates, recomputes the SHA-256 of every source file, and writes one
runnable plan per template with the approved digests, changing nothing else. It refuses (closed
code, no path or digest in the message) when the approval is malformed, names a different case
set or path than a template, carries a zero digest, or a source file's bytes differ from the
approved digest. The output is created exclusively and never overwritten.

Exit codes: 0 every template bound; 2 a refusal (one JSON line with the reason).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from image_correction.edit_source_approval import (
    MAX_APPROVAL_BYTES,
    SourceApprovalError,
    bind_template,
    parse_source_approval,
)
from image_correction.paths import ProjectPathError, ProjectPaths

# Protocol-bound: the same limits as the plan reader (``run_generation_e2e``).
MAX_TEMPLATE_BYTES = 1_048_576
MAX_SOURCE_BYTES = 67_108_864


class BindError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _read(paths: ProjectPaths, path: Path, directories: set[str], limit: int, code: str) -> bytes:
    try:
        target = paths.resolve(path, approved_directories=directories, require_exists=True)
        with target.open("rb") as handle:
            data = handle.read(limit + 1)
    except (ProjectPathError, OSError):
        raise BindError(f"{code}_unreadable") from None
    if len(data) > limit:
        raise BindError(f"{code}_too_large")
    return data


def bind(
    paths: ProjectPaths, approval_path: Path, template_paths: Sequence[Path], output_dir: Path
) -> list[str]:
    """Write the bound plans; return their project-relative paths."""

    try:
        approval = parse_source_approval(
            _read(paths, approval_path, {"data", "runs"}, MAX_APPROVAL_BYTES, "approval")
        )
    except SourceApprovalError as error:
        raise BindError(error.code) from None
    for source in approval.sources:
        data = _read(paths, Path(source.source_image), {"data", "runs"}, MAX_SOURCE_BYTES, "source")
        if hashlib.sha256(data).hexdigest() != source.source_sha256:
            raise BindError("source_file_differs_from_approval")
    try:
        directory = paths.resolve(output_dir, approved_directories={"data", "runs"})
    except ProjectPathError:
        raise BindError("output_dir_refused") from None
    documents: list[tuple[str, dict[str, object]]] = []
    for template_path in template_paths:
        raw = _read(paths, template_path, {"configs"}, MAX_TEMPLATE_BYTES, "template")
        try:
            template = json.loads(raw.decode("utf-8"))
            if not isinstance(template, dict):
                raise BindError("template_not_an_object")
            documents.append((template_path.name, bind_template(template, approval)))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BindError("template_not_json") from None
        except SourceApprovalError as error:
            raise BindError(error.code) from None
    if len({name for name, _ in documents}) != len(documents):
        raise BindError("template_names_duplicate")
    directory.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, document in documents:
        target = directory / name
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        try:
            with target.open("xb") as handle:
                handle.write(text.encode("utf-8"))
        except FileExistsError:
            raise BindError("bound_plan_exists") from None
        written.append(target.relative_to(paths.root).as_posix())
    return written


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--template", type=Path, action="append", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        written = bind(
            ProjectPaths(args.project_root), args.approval, args.template, args.output_dir
        )
    except BindError as error:
        print(json.dumps({"status": "refused", "reason": error.code}))
        return 2
    print(json.dumps({"status": "bound", "plans": written}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
