"""CPU label-round tooling for the exterior-preservation metric (R-060).

``sheet`` writes a blind label sheet and a hidden key for one route from the configured
run-evidence index. ``manifest`` turns the sheet, once the user has filled every ``label``
cell, into a calibration manifest and prints its canonical sha256. No labels are invented,
no model is loaded and nothing leaves the project root.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from image_correction.preservation_label_kit import (
    LabelKitError,
    build_manifest_from_sheet,
    load_round_config,
    write_manifest_file,
    write_sheet,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("sheet", "manifest"):
        command = commands.add_parser(name)
        command.add_argument("--config", type=Path, required=True)
        command.add_argument("--route", required=True)
    commands.choices["manifest"].add_argument("--filled-sheet", type=Path, required=True)
    commands.choices["manifest"].add_argument("--key", type=Path, required=True)
    commands.choices["manifest"].add_argument("--output", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        config = load_round_config(arguments.project_root, arguments.config)
        if arguments.command == "sheet":
            files = write_sheet(arguments.project_root, config, arguments.route)
            print(f"sheet: {files.sheet_path} ({files.rows} rows) sha256={files.sheet_sha256}")
            print(f"key: {files.key_path}")
            for item in files.excluded:
                print(f"excluded: {item.row_id} ({item.state}: {item.reason_code})")
            return 0
        manifest = build_manifest_from_sheet(
            arguments.project_root,
            config,
            arguments.route,
            filled_sheet=arguments.filled_sheet,
            key_path=arguments.key,
        )
        digest = write_manifest_file(arguments.project_root, manifest, arguments.output)
        print(f"manifest: {arguments.output} sha256={digest}")
        print(f"miss_rate_upper_bound={manifest.summary.miss_rate_upper_bound:.4f}")
        return 0
    except LabelKitError as error:
        print(f"label round refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
