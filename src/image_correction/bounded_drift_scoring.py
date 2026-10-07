"""Read-only N3 preservation ingestion and pre-registered, offline route scoring.

Thresholds in this report are proposals, never adopted settings. Run-3 synthetic
metrics are replayed from the immutable artifact; real candidates use the verifier.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import stat
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, Final, cast

from PIL import Image

from image_correction.bounded_drift import (
    BoundedDriftSeamGeometry,
    BoundedDriftSettings,
    route_profile_sha256,
)
from image_correction.bounded_drift_calibration import (
    CALIBRATION_SCHEMA_VERSION,
    THRESHOLD_FIELDS,
    CalibrationError,
    Expectation,
    SampleResult,
    Scope,
    derive_thresholds,
    extract_metrics,
    permissive_settings,
)
from image_correction.bounded_drift_realdata import (
    CSV_COLUMNS,
    GLOBAL_LABEL_QUESTION,
    LABEL_PACKAGE_SCHEMA_VERSION,
    LABEL_QUESTIONS,
    LABEL_VALUES,
    LOCAL_LABEL_QUESTION,
)
from image_correction.technical_verifier import TechnicalVerificationRequest, verify_raw_candidate

SCORING_SCHEMA_VERSION: Final = "bounded-drift-scoring-report-v1"
# Protocol-bound: this pre-registration covers exactly these 36 calibration items.
ITEM_COUNT: Final = 36
MIN_REAL_GOODS: Final = 5
MIN_SCOPE_BADS: Final = 3
GROUPS: Final = {
    "sdxl_composite": ("sdxl-images-edit", "composite_final", 9),
    "flux_native": ("flux2-klein-images-edit", "native_raw", 10),
    "qwen_native": ("qwen-image-images-edit", "native_raw", 5),
    "global_relight": ("*", "global_raw", 3),
    "sdxl_native": ("sdxl-images-edit", "native_raw", 9),
}
# Artifact-bound: task line 609 freezes the run-3 evidence, not its thresholds.
RUN3_SHA256: Final = "f27fc01d53381a079ef05dcff8976c0114d2cde3eb8d549ef5ac240b543c3da8"
_HEX: Final = re.compile(r"[0-9a-f]{64}\Z")
_ASSETS: Final = ("source", "output", "raw", "edit_request_evidence", "mask")
_NON_LABEL: Final = CSV_COLUMNS[: CSV_COLUMNS.index("label")]


def _digest(value: object, name: str) -> str:
    if not isinstance(value, str) or _HEX.fullmatch(value) is None:
        raise CalibrationError(f"{name} must be a lowercase 64-hex sha256")
    return value


def _guard(root: Path, value: Path | str, *, asset: bool = False) -> Path:
    """Check lexical containment and every existing component before any read.

    No resolve() before lstat(): resolving first would follow a forbidden link.
    Reparse points include Windows junctions, even when their targets are inside root.
    """
    if asset:
        text = str(value)
        pure = PurePosixPath(text)
        if (
            not text
            or "\\" in text
            or ":" in text
            or pure.is_absolute()
            or any(part in ("", ".", "..") for part in text.split("/"))
        ):
            raise CalibrationError("asset path must be canonical project-relative POSIX")
    path = Path(value)
    path = Path(os.path.abspath(path if path.is_absolute() else root / path))
    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise CalibrationError("path escapes project root") from error
    if any(part.casefold() == ".secrets" for part in path.parts):
        raise CalibrationError("secret paths are forbidden")
    current = Path(root.anchor)
    for part in (*root.parts[1:], *relative.parts):
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        except OSError as error:
            raise CalibrationError("cannot inspect path component") from error
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise CalibrationError("links and reparse points are forbidden")
    return path


def _read(root: Path, value: Path | str, digest: str | None = None) -> bytes:
    path = _guard(root, value)
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise CalibrationError("input must be a regular file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise CalibrationError("input changed while opening")
            data = stream.read()
        _guard(root, path)
        after = path.lstat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
        ):
            raise CalibrationError("input changed while reading")
    except OSError as error:
        raise CalibrationError(f"unreadable input: {path.name}") from error
    if digest is not None and hashlib.sha256(data).hexdigest() != digest:
        raise CalibrationError(f"digest mismatch: {path.name}")
    return data


def _object(data: bytes) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise CalibrationError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def invalid(value: str) -> Any:
        raise CalibrationError(f"non-finite JSON token: {value}")

    try:
        result = json.loads(data, object_pairs_hook=unique, parse_constant=invalid)
    except (ValueError, UnicodeError) as error:
        raise CalibrationError("invalid JSON evidence") from error
    if not isinstance(result, dict):
        raise CalibrationError("JSON evidence must be an object")
    return result


def _csv(data: bytes, columns: tuple[str, ...]) -> list[dict[str, str]]:
    if not data:
        raise CalibrationError("empty CSV file")
    try:
        text = data.decode("utf-8-sig")
        if "\x00" in text:
            raise CalibrationError("NUL in CSV")
        _strict_quotes(text)
        records = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except (UnicodeError, csv.Error) as error:
        raise CalibrationError("invalid UTF-8 or malformed CSV") from error
    if not records or tuple(records[0]) != columns:
        raise CalibrationError("schema version or column mismatch")
    if any(len(row) != len(columns) for row in records[1:]):
        raise CalibrationError("CSV record width mismatch")
    rows = [dict(zip(columns, row, strict=True)) for row in records[1:]]
    ids = [row["item_id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise CalibrationError("duplicate item_id")
    if len(rows) != ITEM_COUNT:
        raise CalibrationError(f"expected {ITEM_COUNT} rows, found {len(rows)}")
    return rows


def _strict_quotes(text: str) -> None:
    # csv strict=True accepts quotes inside unquoted fields. N3 refuses that
    # ambiguous grammar, while preserving quoted commas, CRLF and doubled quotes.
    state = "start"
    for char in text:
        if state == "quoted":
            if char == '"':
                state = "closed"
        elif state == "closed":
            if char == '"':
                state = "quoted"
            elif char in ",\r\n":
                state = "start"
            else:
                raise CalibrationError("malformed CSV closing quote")
        elif char == '"':
            if state != "start":
                raise CalibrationError("quote in unquoted CSV field")
            state = "quoted"
        elif char in ",\r\n":
            state = "start"
        else:
            state = "unquoted"
    if state == "quoted":
        raise CalibrationError("unterminated CSV quote")


@dataclass(frozen=True)
class IngestedLabels:
    root: Path
    package_id: str
    manifest_sha256: str
    returned_sha256: str
    rows: tuple[dict[str, str], ...]
    asset_count: int


def ingest_labels(
    *,
    project_root: Path,
    package_dir: Path,
    returned_csv: Path,
    expected_package_id: str,
    returned_sha256: str,
) -> IngestedLabels:
    """Validate the entire transaction before any metric can be computed.

    Both external digests are required, so coordinated edits of manifest and CSV
    cannot redefine the reviewed package or the user's returned evidence.
    """
    root = Path(os.path.abspath(project_root))
    _guard(root, root)
    if not root.is_dir():
        raise CalibrationError("project root must be a directory")
    expected_package_id = _digest(expected_package_id, "expected_package_id")
    returned_sha256 = _digest(returned_sha256, "returned_sha256")
    directory = _guard(root, package_dir)
    manifest_bytes = _read(root, directory / "manifest.json")
    manifest = _object(manifest_bytes)
    if (
        manifest.get("schema_version") != LABEL_PACKAGE_SCHEMA_VERSION
        or manifest.get("label_questions") != LABEL_QUESTIONS
        or manifest.get("label_values") != list(LABEL_VALUES)
        or manifest.get("package_id") != expected_package_id
        or manifest.get("labels_csv_sha256") != expected_package_id
    ):
        raise CalibrationError("package manifest binding or question registry mismatch")
    canonical = _csv(_read(root, directory / "labels.csv", expected_package_id), CSV_COLUMNS)
    rows = _csv(_read(root, returned_csv, returned_sha256), (*CSV_COLUMNS, "package_id"))
    items = manifest.get("items")
    if not isinstance(items, list) or len(items) != ITEM_COUNT:
        raise CalibrationError("manifest item cardinality mismatch")
    counts = Counter(row["group"] for row in canonical)
    if counts != {name: spec[2] for name, spec in GROUPS.items()}:
        raise CalibrationError("pre-registered group cardinality mismatch")
    blanks = [row["item_id"] for row in rows if row["label"] == ""]
    if blanks:
        raise CalibrationError(f"blank labels: {', '.join(blanks)}")
    for original, row, item in zip(canonical, rows, items, strict=True):
        if row["package_id"] != expected_package_id:
            raise CalibrationError("package_id does not match canonical manifest")
        if any(row[key] != original[key] for key in _NON_LABEL):
            raise CalibrationError(f"non-label metadata or row order mismatch: {row['item_id']}")
        if original["label"] or original["note"]:
            raise CalibrationError("canonical CSV must be unlabelled")
        if row["label"] not in LABEL_VALUES:
            raise CalibrationError(f"invalid label: {row['item_id']}")
        if row["global_edit"] not in ("yes", "no") or row["held_out_3_seen"] != "yes":
            raise CalibrationError("raw CSV yes/no flags required; preserve spreadsheet strings")
        if row["split"] != "calibration":
            raise CalibrationError("seen items must stay in calibration")
        global_edit = row["global_edit"] == "yes"
        question = GLOBAL_LABEL_QUESTION if global_edit else LOCAL_LABEL_QUESTION
        if row["label_question"] != question:
            raise CalibrationError("question scope mismatch")
        route, role, _ = GROUPS[row["group"]]
        if row["role"] != role or (route != "*" and row["route"] != route):
            raise CalibrationError("route/role mismatch")
        if global_edit != (role == "global_raw"):
            raise CalibrationError("global scope/role mismatch")
        if role != "composite_final" and any(
            row["output_" + suffix] != row["raw_" + suffix] for suffix in ("path", "sha256")
        ):
            raise CalibrationError("native output must bind the raw candidate")
        if not isinstance(item, dict):
            raise CalibrationError("invalid manifest item")
        for key in (
            "item_id",
            "group",
            "output_sha256",
            "source_sha256",
            "raw_sha256",
            "edit_request",
            "edit_request_evidence_path",
            "label_question",
            "split",
        ):
            if item.get(key) != row[key]:
                raise CalibrationError(f"manifest item mismatch: {key}")
        for key in ("mask_sha256", "edit_request_evidence_sha256"):
            if item.get(key) != (row[key] or None):
                raise CalibrationError(f"manifest item mismatch: {key}")
        if item.get("global_edit") is not global_edit or item.get("held_out_3_seen") is not True:
            raise CalibrationError("manifest boolean binding mismatch")
        if not isinstance(item.get("key"), str) or not item["key"].endswith("/" + role):
            raise CalibrationError("manifest candidate role binding mismatch")
        if global_edit and (row["mask_path"] or row["mask_sha256"]):
            raise CalibrationError("global mask fields must be empty")
    # All assets preflight before returning; no output, deduplication or scoring yet.
    assets: set[tuple[str, str]] = set()
    for row in rows:
        for name in _ASSETS:
            if name == "mask" and row["global_edit"] == "yes":
                continue
            path = _guard(root, row[name + "_path"], asset=True)
            digest = _digest(row[name + "_sha256"], name + "_sha256")
            _read(root, path, digest)
            assets.add((str(path), digest))
    return IngestedLabels(
        root,
        expected_package_id,
        hashlib.sha256(manifest_bytes).hexdigest(),
        returned_sha256,
        tuple(rows),
        len(assets),
    )


def _synthetic(root: Path, path: Path) -> tuple[list[SampleResult], BoundedDriftSettings]:
    payload = _object(_read(root, path, RUN3_SHA256))
    if payload.get("schema_version") != CALIBRATION_SCHEMA_VERSION:
        raise CalibrationError("run-3 synthetic schema mismatch")
    try:
        settings = BoundedDriftSettings.model_validate(payload["thresholds"])
        results = [
            SampleResult(
                scope=row["scope"],
                expected=row["expected"],
                generator=row["generator"],
                source_name=row["source"],
                decisive=row["decisive"],
                metrics=row["metrics"],
                violations=tuple(row["violations"]),
                unavailable=tuple(row["unavailable"]),
                verdict=row["verdict"],
                magnitude=row["magnitude"],
            )
            for row in payload["samples"]
            if row["decisive"]
        ]
    except (KeyError, TypeError, ValueError) as error:
        raise CalibrationError("invalid frozen synthetic report") from error
    return results, settings


def _replay(sample: SampleResult, settings: BoundedDriftSettings) -> SampleResult:
    """Reapply scalar decisions to frozen metrics; preserve non-threshold failures."""
    violations = set(sample.violations) & {"alignment_shift_at_tolerance", "non_finite_metric"}
    sections = {"global_edit"} if sample.scope == "global" else {"local", "protected", "seam"}
    for spec in THRESHOLD_FIELDS:
        if spec.section not in sections:
            continue
        value = sample.metrics.get(spec.metric)
        if value is None:
            continue
        if not math.isfinite(value):
            violations.add("non_finite_metric")
            continue
        limit = getattr(getattr(settings, spec.section), spec.field)
        if (spec.direction == "max" and value > limit) or (
            spec.direction == "min" and value < limit
        ):
            violations.add(spec.metric)
    shift = sample.metrics.get("shift_px")
    if shift is not None and shift >= settings.common.shift_tolerance_px:
        violations.add("alignment_shift_at_tolerance")
    return replace(
        sample,
        violations=tuple(sorted(violations)),
        verdict="failed" if violations else "unverifiable" if sample.unavailable else "passed",
    )


def _own_scope(sample: SampleResult) -> bool:
    prefix = "protected_" if sample.scope == "protected" else "seam_"
    return any(
        code.startswith(prefix)
        if sample.scope in ("protected", "seam")
        else not code.startswith(("protected_", "seam_"))
        for code in sample.violations
    )


def _real(
    root: Path,
    rows: Sequence[dict[str, str]],
    settings: BoundedDriftSettings,
    max_image_pixels: int,
    max_candidate_bytes: int,
) -> list[SampleResult]:
    results = []
    for row in rows:
        if row["label"] == "unsure":
            continue
        # The verifier receives guarded, digest-verified bytes, never paths.
        assets = {}
        for name in _ASSETS:
            if row[name + "_path"]:
                assets[name] = _read(
                    root, _guard(root, row[name + "_path"], asset=True), row[name + "_sha256"]
                )
        composite = row["role"] == "composite_final"
        strategy = "deterministic_composite" if composite else "native_only"
        try:
            with Image.open(io.BytesIO(assets["source"])) as header:
                width, height = header.size
            request = TechnicalVerificationRequest(
                source_bytes=assets["source"],
                candidate_bytes=assets["output"],
                expected_source_sha256=row["source_sha256"],
                claimed_candidate_sha256=row["output_sha256"],
                claimed_candidate_media_type="image/png",
                expected_width=width,
                expected_height=height,
                max_candidate_bytes=max_candidate_bytes,
                max_image_pixels=max_image_pixels,
                support_mask_png=assets.get("mask"),
                global_edit=row["global_edit"] == "yes",
                preservation_mode="bounded_drift",
                bounded_drift=settings,
                route_profile_sha256=route_profile_sha256(
                    route_id=row["route"],
                    strategy=strategy,
                    technical={"calibration": SCORING_SCHEMA_VERSION},
                    thresholds_sha256=settings.thresholds_sha256(),
                ),
                seam_raw_candidate_bytes=assets["raw"] if composite else None,
            )
            measured = verify_raw_candidate(request)
        except (ValueError, OSError) as error:
            raise CalibrationError(
                f"invalid scoring image or resources: {row['item_id']}"
            ) from error
        evidence = measured.bounded_drift
        scope: Scope = "global" if row["global_edit"] == "yes" else "local"
        results.append(
            SampleResult(
                scope=scope,
                expected=cast(Expectation, row["label"]),
                generator="real_preservation_v3",
                source_name=row["item_id"],
                decisive=True,
                metrics={} if evidence is None else extract_metrics(evidence.report),
                violations=() if evidence is None else evidence.report.violations,
                unavailable=() if evidence is None else evidence.report.unavailable,
                verdict="passed" if measured.outcome == "passed" else "failed",
            )
        )
    return results


def _agreement(results: Sequence[SampleResult]) -> dict[str, int]:
    matrix = {"good_passed": 0, "good_refused": 0, "bad_passed": 0, "bad_refused": 0}
    for result in results:
        accepted = result.verdict == "passed"
        detected = (
            _own_scope(result)
            if result.generator != "real_preservation_v3"
            else (any(not code.startswith("protected_") for code in result.violations))
        )
        outcome = "passed" if accepted else "refused"
        # A bad refused without an own-scope violation does not demonstrate separation.
        if result.expected == "bad" and not detected:
            outcome = "passed"
        matrix[f"{result.expected}_{outcome}"] += 1
    return matrix


def score_labels(
    *,
    project_root: Path,
    package_dir: Path,
    returned_csv: Path,
    expected_package_id: str,
    returned_sha256: str,
    synthetic_report: Path,
    output: Path,
    max_image_pixels: int,
    max_candidate_bytes: int,
) -> dict[str, Any]:
    """Ingest, score each delivery group independently and create an immutable report."""
    for name, value in (
        ("max_image_pixels", max_image_pixels),
        ("max_candidate_bytes", max_candidate_bytes),
    ):
        if type(value) is not int or value < 1:
            raise CalibrationError(f"{name} must be a positive int")
    root = Path(os.path.abspath(project_root))
    destination = _guard(root, output)
    parts = destination.relative_to(root).parts
    if not any(parts[i : i + 2] == (".tmp", "calibration") for i in range(len(parts) - 2)):
        raise CalibrationError("output must be under .tmp/calibration")
    package = _guard(root, package_dir)
    if destination.is_relative_to(package) or destination.exists():
        raise CalibrationError("output must be create-only and outside the label package")
    labels = ingest_labels(
        project_root=root,
        package_dir=package,
        returned_csv=returned_csv,
        expected_package_id=expected_package_id,
        returned_sha256=returned_sha256,
    )
    synthetic, frozen = _synthetic(root, synthetic_report)
    seam_geometry = BoundedDriftSeamGeometry.model_validate(
        {
            key: getattr(frozen.seam, key)
            for key in ("seam_band_px", "tone_guard_px", "tone_cell_px", "min_tone_cell_pixels")
        }
    )
    loose = permissive_settings(frozen.common, seam_geometry)
    routes: dict[str, Any] = {}
    for group, (route, role, _) in GROUPS.items():
        rows = [row for row in labels.rows if row["group"] == group]
        counts = {label: sum(row["label"] == label for row in rows) for label in LABEL_VALUES}
        scope = (
            "global" if role == "global_raw" else "seam" if role == "composite_final" else "local"
        )
        bads = sum(item.scope == scope and item.expected == "bad" for item in synthetic)
        result: dict[str, Any] = {
            "route": route,
            "role": role,
            "counts": counts,
            "synthetic_scope_bads": bads,
            "status": "insufficient_sample",
            "preservation_mode": "pixel_exact",
            "review_only": True,
            "thresholds": None,
            "derivation": [],
            "agreement": None,
            "synthetic_agreement": None,
            "resubstitution": None,
            "items": [],
            "sample_floor_met": counts["good"] >= MIN_REAL_GOODS
            and counts["bad"] + bads >= MIN_SCOPE_BADS,
        }
        routes[group] = result
        if group == "sdxl_native":
            result["status"] = "not_requested"
            continue
        if group in ("qwen_native", "global_relight"):
            if group == "qwen_native":
                result["status"] = "deferred"
            result["reason"] = (
                "matched_canvas_rerun_pending"
                if group == "qwen_native"
                else ("global_sample_floor")
            )
            continue
        if counts["good"] < MIN_REAL_GOODS or counts["bad"] + bads < MIN_SCOPE_BADS:
            continue
        real = _real(root, rows, loose, max_image_pixels, max_candidate_bytes)
        seam_real = (
            [replace(item, scope="seam") for item in real] if role == "composite_final" else []
        )
        proposed, derivation = derive_thresholds(
            [*synthetic, *real, *seam_real], frozen.common, seam_geometry
        )
        final = _real(root, rows, proposed, max_image_pixels, max_candidate_bytes)
        relevant = (
            {"local", "protected", "seam"} if role == "composite_final" else {"local", "protected"}
        )
        replayed = [_replay(item, proposed) for item in synthetic if item.scope in relevant]
        agreement = _agreement(final)
        synthetic_agreement = _agreement(replayed)
        separated = all(
            matrix["good_refused"] == matrix["bad_passed"] == 0
            for matrix in (agreement, synthetic_agreement)
        )
        result.update(
            status="separated" if separated else "resubstitution_failed",
            thresholds=proposed.model_dump() if separated else None,
            proposed_thresholds=proposed.model_dump(),
            derivation=derivation,
            agreement=agreement,
            synthetic_agreement=synthetic_agreement,
            resubstitution=separated,
            items=[item.as_json() for item in final],
        )
    report = {
        "schema_version": SCORING_SCHEMA_VERSION,
        "package_id": labels.package_id,
        "manifest_sha256": labels.manifest_sha256,
        "returned_sha256": labels.returned_sha256,
        "synthetic_sha256": RUN3_SHA256,
        "geometry": frozen.common.model_dump(),
        "seam_geometry": {
            key: getattr(frozen.seam, key)
            for key in ("seam_band_px", "tone_guard_px", "tone_cell_px", "min_tone_cell_pixels")
        },
        "asset_count": labels.asset_count,
        "item_count": len(labels.rows),
        "adopted": False,
        "routes": routes,
        "notes": {row["item_id"]: row["note"] for row in labels.rows},
        "evidence_classes": ["CPU measurement", "synthetic metric replay"],
        "resources": {
            "max_image_pixels": max_image_pixels,
            "max_candidate_bytes": max_candidate_bytes,
        },
    }
    encoded = json.dumps(report, indent=1, sort_keys=True, allow_nan=False) + "\n"
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        _guard(root, destination)
        with destination.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(encoded)
    except OSError as error:
        raise CalibrationError("cannot create scoring report (never overwrite)") from error
    return report
