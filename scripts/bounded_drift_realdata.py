"""Prepare the real-data bounded-drift calibration (R3-P attempt 3, user decision 159b).

Commands:

* ``displacement`` measures how each stored raw candidate is displaced against its
  source (tiled phase correlation, robust affine fit, far-field residual before and
  after removing the fitted translation). ``--route-condition-resolution ROUTE=N`` adds
  the pinned Qwen-Image-2.1 condition-canvas prediction for that route's rows;
  ``--pair KEY SOURCE RAW N|none`` diagnoses an unmasked pair (for example a
  qualification run's source and candidate).
* ``label-package`` writes a labelling sheet for the user (``labels.csv``, a local
  ``index.html`` contact sheet and ``manifest.json``) from the stored candidates of one
  or more runs. Evidence images are linked by path and bound by SHA-256; outline and
  absolute-difference PNG previews are embedded in the page. Items
  the ``--held-out-report`` measured are flagged and kept out of any future test split.
* ``ingest-labels`` validates the v3 package, returned CSV and all bound assets before
  pre-registered per-route scoring. It creates a report under ``.tmp/calibration``;
  proposed thresholds never change a profile. Resource bounds are required explicitly.

Inputs are read only; outputs are created (never overwritten) under the project's
``.tmp`` directory. Each command prints one JSON summary line. Exit 0 is success, 1 a
refused input, 2 a usage, origin or project-root error. Run it with this checkout's
``src`` on ``PYTHONPATH``; it refuses another ``image_correction``. The method and the
results are in ``docs/note/N057-bounded-drift-calibration.md`` (attempt 3).

Usage:
  python scripts/bounded_drift_realdata.py displacement --project-root <root>
      --run runs/<run> [--run ...] [--route-condition-resolution ROUTE=N ...]
      [--pair KEY runs/<source.png> runs/<raw.png> N|none ...] --output .tmp/<name>.json
  python scripts/bounded_drift_realdata.py label-package --project-root <root>
      --run runs/<run> [--run ...] --held-out-report .tmp/<held-out>.json
      --group NAME=ROUTE:ROLE [--group ...] --output-dir .tmp/<dir>
      [--max-image-pixels N]
  python scripts/bounded_drift_realdata.py ingest-labels --project-root <root>
      --package-dir .tmp/<package> --returned-csv .tmp/<package>/returned/<file>.csv
      --expected-package-id <labels.csv sha256> --returned-sha256 <returned CSV sha256>
      --synthetic-report <run-3 report> --output .tmp/calibration/<new report>.json
      --max-image-pixels N --max-candidate-bytes N
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn

import image_correction
from image_correction.bounded_drift_calibration import (
    CalibrationError,
    StoredCandidate,
    discover_candidates,
)
from image_correction.bounded_drift_realdata import (
    DISPLACEMENT_SCHEMA_VERSION,
    DisplacementSettings,
    GroupSpec,
    build_label_items,
    contact_sheet_html,
    diagnose_candidate,
    diagnose_files,
    label_manifest,
    labels_csv,
    seen_identities,
)
from image_correction.bounded_drift_scoring import score_labels
from image_correction.paths import (
    ProjectPathError,
    resolve_project_path,
    resolve_project_root,
)

ROOT = Path(__file__).resolve().parents[1]

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_USAGE = 2

# Documented CLI defaults (configurable per run; N057 attempt 3 records the values used).
DEFAULT_MAX_IMAGE_PIXELS = 16_777_216
DEFAULT_TILE_PX = 256
DEFAULT_STRIDE_PX = 128
DEFAULT_MIN_PEAK = 0.1
DEFAULT_EXCLUDE_MARGIN_PX = 32
DEFAULT_FAR_PX = 64
DEFAULT_PIXEL_TOLERANCE = 16
DEFAULT_MAX_PER_GROUP = 20
LABEL_FILES = ("labels.csv", "index.html", "manifest.json")


class UsageError(ValueError):
    """A command-line, origin or project-root error (exit 2)."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise UsageError(message)


def _require_origin(checkout: Path) -> None:
    origin = Path(image_correction.__file__).resolve()
    if not origin.is_relative_to((checkout / "src" / "image_correction").resolve()):
        raise UsageError(f"image_correction is imported from {origin}, not {checkout / 'src'}")


def _parser() -> _Parser:
    parser = _Parser(prog="bounded_drift_realdata", add_help=True)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    displacement = commands.add_parser("displacement")
    displacement.add_argument("--project-root", required=True)
    displacement.add_argument("--run", action="append", default=[])
    displacement.add_argument("--route-condition-resolution", action="append", default=[])
    displacement.add_argument("--pair", action="append", nargs=4, default=[])
    displacement.add_argument("--output", required=True)
    displacement.add_argument("--max-image-pixels", type=int, default=DEFAULT_MAX_IMAGE_PIXELS)
    displacement.add_argument("--tile-px", type=int, default=DEFAULT_TILE_PX)
    displacement.add_argument("--stride-px", type=int, default=DEFAULT_STRIDE_PX)
    displacement.add_argument("--min-peak", type=float, default=DEFAULT_MIN_PEAK)
    displacement.add_argument("--exclude-margin-px", type=int, default=DEFAULT_EXCLUDE_MARGIN_PX)
    displacement.add_argument("--far-px", type=int, default=DEFAULT_FAR_PX)
    displacement.add_argument("--pixel-tolerance", type=int, default=DEFAULT_PIXEL_TOLERANCE)
    labels = commands.add_parser("label-package")
    labels.add_argument("--project-root", required=True)
    labels.add_argument("--run", action="append", required=True)
    labels.add_argument("--held-out-report", required=True)
    labels.add_argument("--group", action="append", required=True)
    labels.add_argument("--output-dir", required=True)
    labels.add_argument("--max-per-group", type=int, default=DEFAULT_MAX_PER_GROUP)
    labels.add_argument("--max-image-pixels", type=int, default=DEFAULT_MAX_IMAGE_PIXELS)
    scoring = commands.add_parser("ingest-labels")
    for option in (
        "project-root",
        "package-dir",
        "returned-csv",
        "expected-package-id",
        "returned-sha256",
        "synthetic-report",
        "output",
    ):
        scoring.add_argument("--" + option, required=True)
    scoring.add_argument("--max-image-pixels", type=int, required=True)
    scoring.add_argument("--max-candidate-bytes", type=int, required=True)
    return parser


def _path(root: Path, value: str, directory: str | None, *, exists: bool) -> Path:
    try:
        return resolve_project_path(
            root,
            value,
            approved_directories=None if directory is None else (directory,),
            require_exists=exists,
        )
    except ProjectPathError as error:
        raise UsageError(f"{value}: {error}") from error


def _candidates(root: Path, runs: Sequence[str]) -> tuple[list[StoredCandidate], list[Any]]:
    found: list[StoredCandidate] = []
    skipped: list[Any] = []
    for value in runs:
        items, skips = discover_candidates(_path(root, value, "runs", exists=True))
        found.extend(items)
        skipped.extend(skips)
    return found, skipped


def _resolution(value: str) -> int | None:
    if value == "none":
        return None
    try:
        resolution = int(value)
    except ValueError as error:
        raise UsageError(f"condition resolution {value!r} is not an integer or 'none'") from error
    if resolution <= 0:
        raise UsageError("a condition resolution must be positive")
    return resolution


def _route_resolutions(values: Sequence[str]) -> dict[str, int]:
    result: dict[str, int] = {}
    for value in values:
        route, separator, number = value.partition("=")
        resolution = _resolution(number) if separator and route else None
        if resolution is None or route in result:
            raise UsageError(f"--route-condition-resolution {value!r} is not a new ROUTE=N")
        result[route] = resolution
    return result


def _write_text(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _settings(arguments: argparse.Namespace) -> DisplacementSettings:
    try:
        return DisplacementSettings(
            tile_px=arguments.tile_px,
            stride_px=arguments.stride_px,
            min_peak=arguments.min_peak,
            exclude_margin_px=arguments.exclude_margin_px,
            far_px=arguments.far_px,
            pixel_tolerance=arguments.pixel_tolerance,
        )
    except ValueError as error:
        raise UsageError(str(error)) from error


def _displacement(root: Path, arguments: argparse.Namespace) -> dict[str, Any]:
    output = _path(root, arguments.output, ".tmp", exists=False)
    if output.exists():
        raise UsageError("the output already exists; outputs are create-only")
    if not arguments.run and not arguments.pair:
        raise UsageError("give at least one --run or --pair")
    settings = _settings(arguments)
    resolutions = _route_resolutions(arguments.route_condition_resolution)
    candidates, skipped = _candidates(root, arguments.run)
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in candidates:
        if (item.source_sha256, item.raw_sha256) in seen:
            continue
        seen.add((item.source_sha256, item.raw_sha256))
        rows.append(
            diagnose_candidate(
                item,
                settings=settings,
                max_image_pixels=arguments.max_image_pixels,
                condition_resolution=resolutions.get(item.route),
            )
        )
        print(rows[-1]["key"], file=sys.stderr, flush=True)
    for key, source, raw, resolution in arguments.pair:
        rows.append(
            diagnose_files(
                key,
                _path(root, source, "runs", exists=True),
                _path(root, raw, "runs", exists=True),
                settings=settings,
                max_image_pixels=arguments.max_image_pixels,
                condition_resolution=_resolution(resolution),
            )
        )
        print(key, file=sys.stderr, flush=True)
    payload = {
        "schema_version": DISPLACEMENT_SCHEMA_VERSION,
        "settings": {
            "tile_px": settings.tile_px,
            "stride_px": settings.stride_px,
            "min_peak": settings.min_peak,
            "exclude_margin_px": settings.exclude_margin_px,
            "far_px": settings.far_px,
            "pixel_tolerance": settings.pixel_tolerance,
        },
        "route_condition_resolutions": resolutions,
        "rows": rows,
        "skipped_rows": skipped,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    _write_text(output, json.dumps(payload, indent=1, sort_keys=True, allow_nan=False) + "\n")
    return {
        "command": "displacement",
        "output": output.relative_to(root).as_posix(),
        "rows": len(rows),
        "skipped_rows": len(skipped),
    }


def _held_out_keys(path: Path) -> tuple[list[str], str]:
    data = path.read_bytes()
    try:
        payload = json.loads(data)
        keys = [str(row["key"]) for row in payload["results"]]
    except (ValueError, KeyError, TypeError) as error:
        raise CalibrationError("the held-out report has no results with keys") from error
    return keys, hashlib.sha256(data).hexdigest()


def _label_package(root: Path, arguments: argparse.Namespace) -> dict[str, Any]:
    directory = _path(root, arguments.output_dir, ".tmp", exists=False)
    if any((directory / name).exists() for name in LABEL_FILES):
        raise UsageError("the label package already exists; outputs are create-only")
    if arguments.max_per_group < 1:
        raise UsageError("--max-per-group must be positive")
    if arguments.max_image_pixels < 1:
        raise UsageError("--max-image-pixels must be positive")
    try:
        groups = [GroupSpec.parse(value) for value in arguments.group]
    except ValueError as error:
        raise UsageError(str(error)) from error
    if len({group.name for group in groups}) != len(groups):
        raise UsageError("group names must be unique")
    report = _path(root, arguments.held_out_report, ".tmp", exists=True)
    keys, report_sha256 = _held_out_keys(report)
    candidates, _ = _candidates(root, arguments.run)
    seen = seen_identities(candidates, keys)
    items, omitted = build_label_items(
        candidates, groups, seen, root=root, max_per_group=arguments.max_per_group
    )
    if not items:
        raise CalibrationError("no stored candidate matches any group")
    sheet = labels_csv(items)
    sheet_sha256 = hashlib.sha256(sheet.encode("utf-8")).hexdigest()
    page = contact_sheet_html(
        items,
        root=root,
        sheet_dir=directory,
        package_id=sheet_sha256,
        max_image_pixels=arguments.max_image_pixels,
    )
    manifest = label_manifest(
        items,
        groups,
        omitted,
        runs=arguments.run,
        held_out_report=report.relative_to(root).as_posix(),
        held_out_report_sha256=report_sha256,
        csv_sha256=sheet_sha256,
    )
    directory.mkdir(parents=True, exist_ok=True)
    _write_text(directory / "labels.csv", sheet)
    _write_text(directory / "index.html", page)
    _write_text(
        directory / "manifest.json",
        json.dumps(manifest, indent=1, sort_keys=True, allow_nan=False) + "\n",
    )
    return {
        "command": "label-package",
        "output_dir": directory.relative_to(root).as_posix(),
        "items": len(items),
        "per_group": manifest["per_group"],
        "omitted_by_cap": omitted,
    }


def run(argv: Sequence[str] | None, *, checkout: Path) -> dict[str, Any]:
    _require_origin(checkout)
    arguments = _parser().parse_args(argv)
    if arguments.command == "ingest-labels":
        report = score_labels(
            # N3 must inspect lexical root components before resolving any links.
            project_root=Path(arguments.project_root),
            package_dir=Path(arguments.package_dir),
            returned_csv=Path(arguments.returned_csv),
            expected_package_id=arguments.expected_package_id,
            returned_sha256=arguments.returned_sha256,
            synthetic_report=Path(arguments.synthetic_report),
            output=Path(arguments.output),
            max_image_pixels=arguments.max_image_pixels,
            max_candidate_bytes=arguments.max_candidate_bytes,
        )
        return {
            "schema_version": report["schema_version"],
            "adopted": False,
            "routes": {name: row["status"] for name, row in report["routes"].items()},
        }
    try:
        root = resolve_project_root(arguments.project_root)
    except (OSError, ProjectPathError) as error:
        raise UsageError(f"project root is invalid: {error}") from error
    if arguments.command == "displacement":
        return _displacement(root, arguments)
    return _label_package(root, arguments)


def main(argv: Sequence[str] | None = None, *, checkout: Path = ROOT) -> int:
    try:
        summary = run(argv, checkout=checkout)
    except UsageError as error:
        print(json.dumps({"error": "usage", "detail": str(error)}, sort_keys=True))
        return EXIT_USAGE
    except (CalibrationError, ValueError) as error:
        print(json.dumps({"error": "refused", "detail": str(error)}, sort_keys=True))
        return EXIT_REFUSED
    print(json.dumps(summary, sort_keys=True))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
