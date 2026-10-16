"""``fit-entailment-floor``: fit the (d) floor on a fit-side ``rerank-pool`` run (D2, D8).

Units are the scored (d) slot candidates of the gated rows (uncovered-script rows are left
out, decision 370): a gold concept is a positive, an optional one is skipped, any other is
a negative (a false concept if accepted). One global floor is fitted
(``entailment_check.fit_floor`` under the run's ``entailment_floor_fit``): slices are
evaluation labels, unknown at run time, so the per-slice fits are reported only.

At the floor (or, when the fit is refused, at its candidate floor, labelled not
admissible) the report gives: accepted recall per gold row (all, clean, messy and per
slice; messy = the profile's ``messy_slices``), the false concepts with their rows, the
accepted forbidden concepts, the abstain rate and the (d) ``not_run`` reasons, next to the
run's accept-eligible recall. The rerank report and its rows are bound by sha256.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
from collections.abc import Mapping, Sequence
from typing import Any

from image_correction.entailment_check import (
    CandidateEntailment,
    FloorFitSettings,
    accepted,
    fit_floor,
)

from .evaluate_concept_retrieval import PER_QUERY_NAME, REPORT_NAME, EvaluationError, _write_report
from .store import parse_jsonl, resolve_root, sha256_bytes, store_root


def _units(rows: Sequence[Mapping[str, Any]]) -> tuple[list[float], list[float]]:
    positives: list[float] = []
    negatives: list[float] = []
    for row in rows:
        for concept in row["entailment_slots"]:
            result = row["entailment"][concept]
            if result["status"] != "scored":
                continue
            if concept in row["gold"]:
                positives.append(result["score"])
            elif concept not in row["optional"]:
                negatives.append(result["score"])
    return positives, negatives


def _decisions(row: Mapping[str, Any], floor: float) -> list[str]:
    results = {c: CandidateEntailment(**value) for c, value in row["entailment"].items()}
    return accepted(row["entailment_slots"], results, floor)


def _measure(rows: Sequence[Mapping[str, Any]], floor: float, ks: Sequence[int]) -> dict[str, Any]:
    """Acceptance at ``floor`` over ``rows``, with the accept-eligible recall beside it."""

    gold_rows = [row for row in rows if row["gold"]]
    recalls: list[float] = []
    false: list[dict[str, Any]] = []
    forbidden = 0
    abstained = 0
    for row in rows:
        kept = _decisions(row, floor)
        if not kept:
            abstained += 1
        if row["gold"]:
            recalls.append(sum(1 for c in kept if c in row["gold"]) / len(row["gold"]))
        for concept in kept:
            if concept not in row["gold"] and concept not in row["optional"]:
                false.append(
                    {
                        "query_id": row["query_id"],
                        "slice": row["slice"],
                        "concept": concept,
                        "forbidden": concept in row["forbid"],
                        "score": row["entailment"][concept]["score"],
                    }
                )
                forbidden += concept in row["forbid"]
    eligible = {
        str(k): (
            sum(row["accept_eligible_metrics"]["recall_at"][str(k)] for row in gold_rows)
            / len(gold_rows)
            if gold_rows
            else None
        )
        for k in ks
    }
    return {
        "rows": len(rows),
        "gold_rows": len(gold_rows),
        "accepted_recall": sum(recalls) / len(recalls) if recalls else None,
        "accept_eligible_recall_at": eligible,
        "false_concepts": len(false),
        "forbidden_accepted": forbidden,
        "abstain_rate": abstained / len(rows) if rows else None,
        "gold_rows_abstained": sum(1 for row in gold_rows if not _decisions(row, floor)),
        "false_concept_rows": false,
    }


def run(arguments: argparse.Namespace) -> dict[str, Any]:
    root = resolve_root(arguments.project_root)
    reports = store_root(root) / "reports"
    source = reports / arguments.rerank_run_id
    report_bytes = (source / REPORT_NAME).read_bytes()
    rows_bytes = (source / PER_QUERY_NAME).read_bytes()
    report = json.loads(report_bytes)
    settings = report.get("settings", {}) if isinstance(report, dict) else {}
    if "entailment_floor_fit" not in settings:
        raise EvaluationError(f"run {arguments.rerank_run_id} has no entailment pass")
    if settings.get("side") != "fit":
        raise EvaluationError("the floor is fitted on a fit-side rerank run only")
    if report["run"]["stopped"]:
        raise EvaluationError("the rerank run stopped early; its rows are partial")
    out = reports / arguments.run_id
    if out.exists():
        raise EvaluationError(f"run {arguments.run_id} already exists")
    fit_settings = FloorFitSettings.model_validate(settings["entailment_floor_fit"])
    rows = [
        row
        for row in parse_jsonl(rows_bytes, str(source / PER_QUERY_NAME))
        if not row["uncovered_script"]
    ]
    positives, negatives = _units(rows)
    fit = fit_floor(positives, negatives, fit_settings)
    # A refused fit is still measured at its candidate floor, labelled not admissible.
    floor = fit["floor"] if fit["status"] == "fitted" else fit["candidate_floor"]
    ks = settings["ks"]
    messy = set(fit_settings.messy_slices)
    groups = {
        "all": rows,
        "clean": [row for row in rows if row["slice"] not in messy],
        "messy": [row for row in rows if row["slice"] in messy],
    }
    measured = {name: _measure(group, floor, ks) for name, group in groups.items()}
    slices = sorted({row["slice"] for row in rows})
    by_slice: dict[str, Any] = {}
    for name in slices:
        group = [row for row in rows if row["slice"] == name]
        pos, neg = _units(group)
        by_slice[name] = {
            # Report only: the floor this slice alone would need (D8).
            "fit": fit_floor(pos, neg, fit_settings),
            "at_global_floor": {
                key: value
                for key, value in _measure(group, floor, ks).items()
                if key != "false_concept_rows"
            },
        }
    clean, dirty = measured["clean"]["accepted_recall"], measured["messy"]["accepted_recall"]
    reasons: dict[str, int] = {}
    for row in rows:
        for concept in row["entailment_slots"]:
            reason = row["entailment"][concept]["reason"]
            if reason is not None:
                reasons[reason] = reasons.get(reason, 0) + 1
    result = {
        "run_id": arguments.run_id,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "inputs": {
            "rerank_run_id": arguments.rerank_run_id,
            "rerank_report_sha256": sha256_bytes(report_bytes),
            "rerank_per_query_sha256": sha256_bytes(rows_bytes),
            "entailment_identity_sha256": report["inputs"]["entailment_identity_sha256"],
            "reranker_identity_sha256": report["inputs"]["reranker_identity_sha256"],
        },
        "settings": {"entailment_floor_fit": fit_settings.model_dump(mode="json"), "ks": ks},
        "fit": fit,
        "evaluated_floor": floor,
        "floor_admissible": fit["status"] == "fitted",
        "measured": measured,
        "messy_drop_points": None if clean is None or dirty is None else 100 * (clean - dirty),
        "by_slice": by_slice,
        "not_run_reasons": reasons,
    }
    per_row = [
        {
            "query_id": row["query_id"],
            "slice": row["slice"],
            "gold": row["gold"],
            "forbid": row["forbid"],
            "slots": row["entailment_slots"],
            "accepted": _decisions(row, floor),
        }
        for row in rows
    ]
    _write_report(out, result, per_row)
    return {
        "report": str(out / REPORT_NAME),
        "fit": fit,
        "all": {k: v for k, v in measured["all"].items() if k != "false_concept_rows"},
    }


def command_fit_entailment_floor(arguments: argparse.Namespace) -> dict[str, Any]:
    return run(arguments)
