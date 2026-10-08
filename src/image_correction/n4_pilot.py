"""Create-only archive diagnostics using a separately hash-sealed row registry.

Historical v3 labels remain historical; this is not a new label-ingestion protocol
and never fits thresholds. N3 safety helpers are reused, its fixed registry is not.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from image_correction.bounded_drift_calibration import CalibrationError, decode_mask
from image_correction.bounded_drift_realdata import (
    CSV_COLUMNS,
    GLOBAL_LABEL_QUESTION,
    LABEL_PACKAGE_SCHEMA_VERSION,
    LABEL_QUESTIONS,
    LOCAL_LABEL_QUESTION,
)
from image_correction.bounded_drift_scoring import _digest, _guard, _object, _read, _strict_quotes
from image_correction.model_artifacts import ArtifactVerificationError
from image_correction.n4_binding import gpu_profile_bytes, verify_execution
from image_correction.n4_preservation import (
    MODEL_REVISION,
    LocalMetrics,
    N4PilotSettings,
    N4ResourceError,
    approved_manifest,
    cleanup_step,
    decode_rgb,
    finish_errors,
    global_scores,
    precision_binding,
    prerequisites,
    primary_scores,
    protected_ms,
    select_precision,
)

# Protocol-bound schema/asset identities, not a dataset-specific cardinality.
FREEZE_SCHEMA = "n4-archive-pilot-freeze-v1"
REPORT_SCHEMA = "n4-archive-pilot-report-v1"
ASSETS = ("source", "output", "raw", "mask", "edit_request_evidence")
CODE_FILES = (
    "src/image_correction/n4_preservation.py",
    "src/image_correction/n4_pilot.py",
    "src/image_correction/bounded_drift_scoring.py",
    "src/image_correction/bounded_drift_calibration.py",
    "src/image_correction/bounded_drift_realdata.py",
    "scripts/n4_preservation_pilot.py",
    "tests/unit/test_n4_preservation.py",
    "configs/evaluation/r3-n4-archive-pilot.json",
    "src/image_correction/model_artifacts.py",
    "src/image_correction/paths.py",
    "requirements-n4-cpu.txt",
    "scripts/n4_artifact_bootstrap.py",
)


def row_digest(row: dict[str, str]) -> str:
    return hashlib.sha256(
        json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


def read_csv(data: bytes, columns: tuple[str, ...]) -> list[dict[str, str]]:
    try:
        text = data.decode("utf-8-sig")
        if "\0" in text:
            raise CalibrationError("NUL in CSV")
        _strict_quotes(text)
        records = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except (UnicodeError, csv.Error) as error:
        raise CalibrationError("invalid CSV") from error
    if (
        not records
        or tuple(records[0]) != columns
        or any(len(record) != len(columns) for record in records[1:])
    ):
        raise CalibrationError("CSV schema/width mismatch")
    rows = [dict(zip(columns, record, strict=True)) for record in records[1:]]
    if not rows or len({row["item_id"] for row in rows}) != len(rows):
        raise CalibrationError("empty or duplicate rows")
    return rows


def bounded_read(root: Path, path: str, digest: str, limit: int) -> bytes:
    guarded = _guard(root, path, asset=True)
    if guarded.stat().st_size > limit:
        raise CalibrationError("asset byte limit")
    data = _read(root, guarded, _digest(digest, "asset digest"))
    if len(data) > limit:
        raise CalibrationError("asset byte limit")
    return data


def ingest_archive(
    root: Path, freeze: dict[str, Any], settings: N4PilotSettings
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Validate frozen CSV, manifest and every asset before any metric invocation."""
    _guard(root, root)
    if freeze.get("schema_version") != FREEZE_SCHEMA or (
        freeze.get("mode") != "archive_calibration_only"
        or freeze.get("thresholds") is not None
        or freeze.get("held_out") != "not_run"
        or freeze.get("qualifying_fit") != "insufficient_sample"
    ):
        raise CalibrationError("archive freeze mode/state mismatch")
    try:
        inputs = freeze["inputs"]
        if set(inputs) != {"canonical_csv", "returned_csv", "manifest", "n3_report"}:
            raise CalibrationError("frozen input closure mismatch")
        payloads = {
            name: bounded_read(root, item["path"], item["sha256"], settings.max_asset_bytes)
            for name, item in inputs.items()
        }
        canonical = read_csv(payloads["canonical_csv"], CSV_COLUMNS)
        returned = read_csv(payloads["returned_csv"], (*CSV_COLUMNS, "package_id"))
        manifest = _object(payloads["manifest"])
        n3 = _object(payloads["n3_report"])
        sealed = freeze["rows"]
        package = inputs["canonical_csv"]["sha256"]
    except (KeyError, TypeError, AttributeError) as error:
        raise CalibrationError("invalid frozen inventory") from error
    if (
        manifest.get("schema_version") != LABEL_PACKAGE_SCHEMA_VERSION
        or manifest.get("package_id") != package
        or manifest.get("labels_csv_sha256") != package
        or manifest.get("label_questions") != LABEL_QUESTIONS
        or n3.get("package_id") != package
        or n3.get("returned_sha256") != inputs["returned_csv"]["sha256"]
        or n3.get("manifest_sha256") != inputs["manifest"]["sha256"]
    ):
        raise CalibrationError("historical package/report binding mismatch")
    items = manifest.get("items")
    if (
        not isinstance(sealed, list)
        or not isinstance(items, list)
        or not (len(canonical) == len(returned) == len(sealed) == len(items))
    ):
        raise CalibrationError("frozen cardinality mismatch")
    for original, row, seal, item in zip(canonical, returned, sealed, items, strict=True):
        if seal != {"item_id": row["item_id"], "row_sha256": row_digest(row)}:
            raise CalibrationError("frozen row/order mismatch")
        if any(row[key] != original[key] for key in CSV_COLUMNS if key not in ("label", "note")):
            raise CalibrationError("non-label metadata mismatch")
        if original["label"] or original["note"] or row["label"] not in ("good", "bad", "unsure"):
            raise CalibrationError("blank/invalid historical label")
        if (
            row["package_id"] != package
            or row["split"] != "calibration"
            or (row["held_out_3_seen"] != "yes" or row["global_edit"] not in ("yes", "no"))
        ):
            raise CalibrationError("package/exposure binding mismatch")
        global_edit = row["global_edit"] == "yes"
        question = GLOBAL_LABEL_QUESTION if global_edit else LOCAL_LABEL_QUESTION
        if row["label_question"] != question or global_edit != (row["role"] == "global_raw"):
            raise CalibrationError("historical scope/question mismatch")
        if row["role"] not in ("global_raw", "native_raw", "composite_final"):
            raise CalibrationError("unsupported historical role")
        if global_edit and (row["mask_path"] or row["mask_sha256"]):
            raise CalibrationError("global mask must be absent")
        if row["role"] != "composite_final" and any(
            row["output_" + suffix] != row["raw_" + suffix] for suffix in ("path", "sha256")
        ):
            raise CalibrationError("native output/raw binding mismatch")
        if not isinstance(item, dict):
            raise CalibrationError("invalid manifest row")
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
                raise CalibrationError("historical manifest row mismatch")
        for key in ("mask_sha256", "edit_request_evidence_sha256"):
            if item.get(key) != (row[key] or None):
                raise CalibrationError("historical manifest asset mismatch")
        if item.get("global_edit") is not global_edit or item.get("held_out_3_seen") is not True:
            raise CalibrationError("historical manifest exposure/scope mismatch")
    assets: dict[str, str] = {}
    for row in returned:
        for name in ASSETS:
            if name == "mask" and row["global_edit"] == "yes":
                continue
            path, digest = row[name + "_path"], row[name + "_sha256"]
            if path in assets and assets[path] != digest:
                raise CalibrationError("asset identity conflict")
            bounded_read(root, path, digest, settings.max_asset_bytes)
            assets[path] = digest
    return returned, [{"path": path, "sha256": digest} for path, digest in sorted(assets.items())]


def rank_summary(goods: list[float], bads: list[float]) -> dict[str, Any]:
    """Descriptive pairwise ranking; no independence or accuracy interpretation."""
    if not goods or not bads:
        return {"pairwise_bad_greater": None, "bad_ranks": []}
    ranks = [
        {
            "good_below": sum(good < bad for good in goods),
            "good_tied": sum(good == bad for good in goods),
            "good_count": len(goods),
        }
        for bad in bads
    ]
    total = sum(rank["good_below"] + rank["good_tied"] / 2 for rank in ranks)
    return {"pairwise_bad_greater": total / (len(goods) * len(bads)), "bad_ranks": ranks}


def summarize(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    strata: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        strata[item["route"], item["role"], item["eligibility"]].append(item)
    summaries = []
    for (route, role, eligibility), records in sorted(strata.items()):
        entry: dict[str, Any] = {
            "route": route,
            "role": role,
            "eligibility": eligibility,
            "labels": dict(Counter(row["label"] for row in records)),
        }
        metrics = {}
        for name in ("D_far", "D_band", "M_out", "D_global_tile", "D_global_scene"):
            groups = {
                label: [
                    row[name]
                    for row in records
                    if row["label"] == label and row.get(name) is not None
                ]
                for label in ("good", "bad", "unsure")
            }
            metrics[name] = {
                "distributions": {
                    label: {
                        "n": len(values),
                        "min": min(values) if values else None,
                        "median": float(np.median(values)) if values else None,
                        "max": max(values) if values else None,
                    }
                    for label, values in groups.items()
                },
                **rank_summary(groups["good"], groups["bad"]),
            }
        entry["metrics"] = metrics
        summaries.append(entry)
    return summaries


def run_pilot(
    *,
    project_root: Path,
    code_root: Path,
    freeze_path: Path,
    freeze_sha256: str,
    profile_path: Path,
    profile_sha256: str,
    output: Path,
    exploratory: bool = False,
    dtype: str | None = None,
    allow_tf32: bool | None = None,
) -> dict[str, Any]:
    root = Path(project_root.absolute())
    owned = Path(code_root.absolute())
    destination = _guard(owned, output)
    if not destination.is_relative_to(owned / ".tmp/calibration"):
        raise CalibrationError("report must be under worktree .tmp/calibration")
    if destination.exists():
        raise CalibrationError("report exists (never overwrite)")
    freeze = _object(_read(owned, freeze_path, _digest(freeze_sha256, "freeze sha256")))
    binding = verify_execution(owned, freeze) if exploratory else None
    settings = N4PilotSettings.model_validate_json(
        gpu_profile_bytes(owned, profile_path, profile_sha256)
        if exploratory
        else _read(owned, profile_path, _digest(profile_sha256, "profile sha256"))
    )
    if exploratory:
        settings = select_precision(settings, dtype, allow_tf32)
    elif dtype is not None or allow_tf32 is not None:
        raise CalibrationError("precision overrides are GPU exploratory only")
    if freeze.get("profile_sha256") != profile_sha256:
        raise CalibrationError("frozen profile mismatch")
    expected_stage = "ready_for_gpu_comparison" if exploratory else "ready_for_cpu_pilot"
    if not exploratory and (
        settings.device != "cpu"
        or settings.dtype != "float32"
        or settings.model_variant != "small"
        or settings.batch_size != 1
    ):
        raise CalibrationError("registered primary requires small/CPU/float32/batch-one")
    if exploratory and (
        settings.device != "cuda"
        or freeze.get("model_variant") != settings.model_variant
        or freeze.get("exploratory") is not True
        or freeze.get("artifact_manifest_sha256") != settings.model_manifest_sha256
        or freeze.get("selected") is not False
        or freeze.get("promoted") is not False
        or freeze.get("precision") != precision_binding(settings)
        or freeze.get("continuation_protocol") != "n4-gpu-continuation-v3"
    ):
        raise CalibrationError("GPU exploration identity mismatch")
    if freeze.get("stage") != expected_stage:
        raise CalibrationError("build-only freeze cannot execute; PM continuation seal required")
    for name, path in (
        ("preregistration_sha256", "tasks/R3_N4_PREREGISTRATION_DRAFT.md"),
        ("review_sha256", "tasks/R3_N4_PREREG_REVIEW_2_GEMINI.md"),
    ):
        _read(owned, owned / path, _digest(freeze.get(name), name))
    rows, assets = ingest_archive(root, freeze, settings)
    reasons = prerequisites(root, settings, owned)
    if exploratory and not reasons:
        manifest = approved_manifest(
            owned, settings.model_manifest, settings.model_manifest_sha256, settings.model_variant
        )
        if (
            freeze.get("model_repository") != manifest.repository
            or freeze.get("model_revision") != manifest.revision
        ):
            raise CalibrationError("exploratory artifact identity differs from seal")
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=owned, capture_output=True, text=True, check=True
    ).stdout.strip()
    if head != (binding["implementation_commit"] if binding else freeze.get("base_commit")):
        raise CalibrationError("code base commit differs from freeze")
    # CPU keeps the historical archival closure; GPU uses the complete committed tree.
    code_files = (
        tuple(binding["files_sha256"]) if binding else (*CODE_FILES, settings.model_manifest)
    )
    closure = (
        binding["files_sha256"]
        if binding
        else {path: hashlib.sha256(_read(owned, owned / path)).hexdigest() for path in code_files}
    )
    code_sha = hashlib.sha256(json.dumps(closure, sort_keys=True).encode()).hexdigest()
    destination.parent.mkdir(parents=True, exist_ok=True)
    # One frozen pilot can be attempted once even if a caller changes output paths.
    attempt = _guard(owned, owned / ".tmp/calibration" / f".n4-attempt-{freeze_sha256}.json")
    with attempt.open("x", encoding="utf-8") as stream:
        json.dump(
            {"state": "started", "freeze_sha256": freeze_sha256, "code_state_sha256": code_sha},
            stream,
        )
    items: list[dict[str, Any]] = []
    backend = LocalMetrics(root, settings, owned) if not reasons else None
    primary: BaseException | None = None
    failures: list[tuple[str, BaseException]] = []
    try:
        for row in rows:
            eligible = row["route"] == "flux2-klein-images-edit" and row["role"] == "native_raw"
            item: dict[str, Any] = {
                "item_id": row["item_id"],
                "route": row["route"],
                "role": row["role"],
                "label": row["label"],
                "row_sha256": row_digest(row),
                "source_sha256": row["source_sha256"],
                "raw_sha256": row["raw_sha256"],
                "eligibility": "pending_geometry" if eligible else "diagnostic_scope",
                "primary_outcome": "not_run",
                "ms_status": "not_run",
                "reasons": list(reasons),
                "D_far": None,
                "D_band": None,
                "M_out": None,
                "D_global_tile": None,
                "D_global_scene": None,
                "assets": {
                    name: {"path": row[name + "_path"], "sha256": row[name + "_sha256"]}
                    for name in ASSETS
                },
            }
            if backend is not None:
                try:
                    source, candidate = [
                        decode_rgb(
                            bounded_read(
                                root,
                                row[name + "_path"],
                                row[name + "_sha256"],
                                settings.max_asset_bytes,
                            ),
                            settings,
                        )
                        for name in ("source", "output")
                    ]
                    if source.shape != candidate.shape:
                        raise CalibrationError("canvas mismatch")
                    if row["global_edit"] == "yes":
                        item.update(global_scores(source, candidate, settings, backend.extract))
                        item["primary_outcome"] = "diagnostic_scored"
                        item["ms_status"] = "not_applicable"
                    else:
                        mask = decode_mask(
                            bounded_read(
                                root, row["mask_path"], row["mask_sha256"], settings.max_asset_bytes
                            ),
                            width=source.shape[1],
                            height=source.shape[0],
                        )
                        if row["role"] == "composite_final" and np.any(
                            source[~mask] != candidate[~mask]
                        ):
                            raise CalibrationError("strict outside preservation failure")
                        item.update(
                            primary_scores(source, candidate, mask, settings, backend.extract)
                        )
                        item["eligibility"] = "eligible_archive" if eligible else "diagnostic_scope"
                        item["primary_outcome"] = "diagnostic_scored"
                        try:
                            item.update(protected_ms(source, candidate, mask, settings, backend.ms))
                        except (CalibrationError, RuntimeError, ValueError):
                            item["ms_status"] = "unavailable"
                            item["reasons"].append("auxiliary_computation_failed")
                except N4ResourceError:
                    raise
                except (CalibrationError, RuntimeError, ValueError, OSError) as error:
                    item["primary_outcome"] = "unverifiable"
                    if isinstance(error, CalibrationError) and str(error).startswith(
                        ("ineligible_geometry:", "ineligible_resource_scope:")
                    ):
                        item["eligibility"] = str(error).split(":", 1)[0]
                    if isinstance(error, CalibrationError) and str(error) == (
                        "strict outside preservation failure"
                    ):
                        item["primary_outcome"] = "technical_fail"
                    item["reasons"].append(
                        str(error)
                        if isinstance(error, CalibrationError)
                        else "primary_computation_failed"
                    )
            items.append(item)
    except BaseException as error:
        primary = error
    finally:
        if backend is not None:
            cleanup_step(failures, "pilot_close", backend.close)
    finish_errors(primary, failures)
    if binding:
        verify_execution(owned, freeze)
    elif closure != {
        path: hashlib.sha256(_read(owned, owned / path)).hexdigest() for path in code_files
    }:
        raise CalibrationError("code changed during pilot; report refused")
    report: dict[str, Any] = {
        "schema_version": REPORT_SCHEMA,
        "mode": "archive_calibration_only",
        "experiment_status": "not_run" if reasons else "diagnostics_only",
        "qualifying_fit": "insufficient_sample",
        "held_out": "not_run",
        "thresholds": None,
        "adopted": False,
        "inputs": freeze["inputs"],
        "freeze_sha256": freeze_sha256,
        "profile_sha256": profile_sha256,
        "base_commit": freeze["base_commit"],
        "gpu_execution": binding,
        "precision": precision_binding(settings),
        "code_files_sha256": closure,
        "code_state_sha256": code_sha,
        "code_state": "committed GPU blobs" if binding else "uncommitted worktree bytes",
        "model_revision": freeze["model_revision"] if exploratory else MODEL_REVISION,
        "model_variant": settings.model_variant,
        "exploratory": exploratory,
        "selected": False,
        "promoted": False,
        "settings": settings.model_dump(mode="json"),
        "artifact_manifest_sha256": settings.model_manifest_sha256,
        "attempt_record": attempt.relative_to(owned).as_posix(),
        "device": settings.device,
        "asset_count": len(assets),
        "assets": assets,
        "row_count": len(rows),
        "raw_identities": len({row["raw_sha256"] for row in rows}),
        "source_identities": len({row["source_sha256"] for row in rows}),
        "labels": dict(Counter(row["label"] for row in rows)),
        "items": items,
        "strata": summarize(items),
        "prerequisite_failures": reasons,
        "limitations": [
            "exposed development/calibration evidence forever",
            "historical v3 questions, no new N4 labels or adjudication",
            "no pooled accuracy, threshold fit, held-out or production claim",
            "two FLUX bads and one global bad cannot establish population detection",
            "source dependence and raw/final siblings reduce independent information",
            "no CPU latency/RSS, visual, E2E or seam qualification",
            "no variant selected or promoted from exposed rows",
        ],
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    _guard(owned, destination)
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(report, indent=1, sort_keys=True, allow_nan=False) + "\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "project-root",
        "code-root",
        "freeze",
        "freeze-sha256",
        "profile",
        "profile-sha256",
        "output",
    ):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    try:
        report = run_pilot(
            project_root=Path(args.project_root),
            code_root=Path(args.code_root),
            freeze_path=Path(args.freeze),
            freeze_sha256=args.freeze_sha256,
            profile_path=Path(args.profile),
            profile_sha256=args.profile_sha256,
            output=Path(args.output),
        )
    except (CalibrationError, OSError, ValueError, ArtifactVerificationError) as error:
        parser.exit(2, f"N4 pilot refused: {error}\n")
    print(
        json.dumps(
            {
                "experiment_status": report["experiment_status"],
                "row_count": report["row_count"],
                "prerequisites": report["prerequisite_failures"],
            }
        )
    )
    return 0 if report["experiment_status"] == "diagnostics_only" else 3
