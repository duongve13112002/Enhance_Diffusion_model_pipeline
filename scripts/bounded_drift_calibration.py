"""Calibrate bounded-drift thresholds and evaluate them on stored candidates (R3-P).

Commands:

* ``synthetic`` builds the synthetic known-good and known-bad pairs from the source
  images and support masks of one or more WP8-style runs, derives the thresholds and
  reports how well they separate the two sets. An overlap or a coverage gap exits 1.
* ``held-out`` evaluates frozen thresholds (a separated ``synthetic`` output) once
  on the stored candidates of one or more runs with the real technical verifier, and
  measures the drift of each native raw candidate far from its support.

Inputs are read only. The one JSON output is created (never overwritten) under the
project's ``.tmp`` directory. Each command prints one JSON summary line. Exit 0 is
success, 1 an unseparated calibration or a refused input, 2 a usage, origin or
project-root error. Run it with this checkout's ``src`` on ``PYTHONPATH``; it refuses
another ``image_correction``. The method and results are in
``docs/note/N057-bounded-drift-calibration.md``.

Usage:
  python scripts/bounded_drift_calibration.py synthetic --project-root <root>
      --inputs <inputs.json> --run runs/<run> [--run ...] --output .tmp/<name>.json
  python scripts/bounded_drift_calibration.py held-out --project-root <root>
      --inputs <inputs.json> --run runs/<run> [--run ...]
      --thresholds .tmp/<synthetic>.json --output .tmp/<name>.json [--far-px 64]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn

import image_correction
from image_correction.bounded_drift import BoundedDriftSettings
from image_correction.bounded_drift_calibration import (
    CalibrationError,
    StoredCandidate,
    agreement_summary,
    discover_candidates,
    evaluate_held_out,
    load_calibration_sources,
    load_inputs,
    measure_noise_floor,
    run_synthetic_calibration,
)
from image_correction.paths import (
    ProjectPathError,
    resolve_project_path,
    resolve_project_root,
)

ROOT = Path(__file__).resolve().parents[1]

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_USAGE = 2

# Documented CLI defaults: the decode bounds of the stored images and the distance from
# the support beyond which a native raw candidate is measured as its noise floor.
DEFAULT_MAX_IMAGE_PIXELS = 16_777_216
DEFAULT_MAX_CANDIDATE_BYTES = 64 * 1024 * 1024
DEFAULT_FAR_PX = 64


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
    parser = _Parser(prog="bounded_drift_calibration", add_help=True)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in ("synthetic", "held-out"):
        command = commands.add_parser(name)
        command.add_argument("--project-root", required=True)
        command.add_argument("--inputs", required=True)
        command.add_argument("--run", action="append", required=True)
        command.add_argument("--output", required=True)
        command.add_argument("--max-image-pixels", type=int, default=DEFAULT_MAX_IMAGE_PIXELS)
        command.add_argument("--max-candidate-bytes", type=int, default=DEFAULT_MAX_CANDIDATE_BYTES)
        if name == "held-out":
            command.add_argument("--thresholds", required=True)
            command.add_argument("--far-px", type=int, default=DEFAULT_FAR_PX)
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


def _write(output: Path, payload: dict[str, Any]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, indent=1, sort_keys=True, allow_nan=False) + "\n")


def _frozen_thresholds(path: Path) -> BoundedDriftSettings:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        settings = BoundedDriftSettings.model_validate(payload["thresholds"])
        digest = payload["thresholds_sha256"]
        separated = payload["separation"]["separated"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CalibrationError("the thresholds file is not a synthetic calibration") from error
    if settings.thresholds_sha256() != digest:
        raise CalibrationError("the thresholds file digest does not match its thresholds")
    if separated is not True:
        raise CalibrationError(
            "the synthetic calibration did not separate the sets; nothing to evaluate"
        )
    return settings


def run(argv: Sequence[str] | None, *, checkout: Path) -> dict[str, Any]:
    _require_origin(checkout)
    arguments = _parser().parse_args(argv)
    try:
        root = resolve_project_root(arguments.project_root)
    except (OSError, ProjectPathError) as error:
        raise UsageError(f"project root is invalid: {error}") from error
    output = _path(root, arguments.output, ".tmp", exists=False)
    if output.exists():
        raise UsageError("the output already exists; outputs are create-only")
    inputs = load_inputs(_path(root, arguments.inputs, None, exists=True))
    candidates, skipped = _candidates(root, arguments.run)

    def progress(message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    if arguments.command == "synthetic":
        sources = load_calibration_sources(candidates, max_image_pixels=arguments.max_image_pixels)
        result = run_synthetic_calibration(
            sources, inputs.geometry, inputs.seam_geometry, progress=progress
        )
        payload = result.as_json(sources)
        payload["skipped_rows"] = skipped
        _write(output, payload)
        return {
            "command": "synthetic",
            "output": output.relative_to(root).as_posix(),
            "overlap": result.separation["overlap"],
            "coverage_gaps": len(result.separation["coverage_gaps"]),
            "separated": result.separation["separated"],
            "thresholds_sha256": result.thresholds.thresholds_sha256(),
        }

    settings = _frozen_thresholds(_path(root, arguments.thresholds, ".tmp", exists=True))
    held_out = evaluate_held_out(
        candidates,
        settings,
        inputs.held_out_labels,
        max_image_pixels=arguments.max_image_pixels,
        max_candidate_bytes=arguments.max_candidate_bytes,
        progress=progress,
    )
    floor = measure_noise_floor(
        candidates, settings, arguments.far_px, max_image_pixels=arguments.max_image_pixels
    )
    agreement = agreement_summary(held_out)
    unknown = sorted(set(inputs.held_out_labels) - {item.key for item in held_out})
    _write(
        output,
        {
            "schema_version": "bounded-drift-held-out-v1",
            "thresholds_sha256": settings.thresholds_sha256(),
            "results": [item.as_json() for item in held_out],
            "agreement": agreement,
            "unmatched_labels": unknown,
            "noise_floor": floor,
            "skipped_rows": skipped,
        },
    )
    return {
        "command": "held-out",
        "output": output.relative_to(root).as_posix(),
        "agreement": agreement,
        "unmatched_labels": unknown,
        "thresholds_sha256": settings.thresholds_sha256(),
    }


def main(argv: Sequence[str] | None = None, *, checkout: Path = ROOT) -> int:
    try:
        summary = run(argv, checkout=checkout)
    except UsageError as error:
        print(json.dumps({"error": "usage", "detail": str(error)}, sort_keys=True))
        return EXIT_USAGE
    except CalibrationError as error:
        print(json.dumps({"error": "refused", "detail": str(error)}, sort_keys=True))
        return EXIT_REFUSED
    print(json.dumps(summary, sort_keys=True))
    unseparated = summary.get("separated") is False
    return EXIT_REFUSED if unseparated else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
