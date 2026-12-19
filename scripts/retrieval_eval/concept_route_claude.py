"""Read the historical Haiku selection arm (decision 439; R-261, R-225).

Decision 1011 retired its concept_card escalation grant. Existing reports remain readable
against the frozen Qwen arm; new registrations and paid selection calls are refused.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NoReturn

from image_correction.call_limits import remaining

from . import concept_route as route
from . import concept_route_cli as base
from .store import MANIFEST_NAME, inside, parse_jsonl, sha256_bytes, store_root

SELECTIONS_NAME = base.SELECTIONS_NAME


def command_claude_preregister(arguments: argparse.Namespace) -> NoReturn:
    """Refuse new runs of the retired decision-439 evaluation arm."""
    raise route.RouteError("concept_card escalation is retired (decision 1011)")


def command_claude_select(arguments: argparse.Namespace) -> NoReturn:
    """Refuse all paid calls under the retired decision-439 evaluation arm."""
    raise route.RouteError("concept_card escalation is retired (decision 1011)")


def ledger_summary(
    before: Mapping[str, Any], after: Mapping[str, Any], claude: Any
) -> dict[str, Any]:
    """This arm's dispatched, succeeded and failed calls from the ledger, and what is left of
    the per-key ceiling (the profile's total for the decision-439 calls)."""

    new = {key: after["counts"][key] - before["counts"][key] for key in after["counts"]}
    dispatched = new["job_consumed_or_held"] + new["no_response_24h"] + new["api_errors_24h"]
    ceiling = claude.escalation.budget.max_calls_per_key_per_day
    return {
        "dispatched": dispatched,
        "succeeded": new["successful_24h"],
        "failed": dispatched - new["successful_24h"],
        "api_errors": new["api_errors_24h"],
        "no_response": new["no_response_24h"],
        "per_key_ceiling": ceiling,
        "remaining_of_ceiling": remaining(dispatched, ceiling),
    }


def command_claude_report(arguments: argparse.Namespace) -> dict[str, Any]:
    root, items, concepts = base._load_inputs(arguments)
    prereg = route.load_preregistration(
        inside(root, Path(arguments.preregistration)), arguments.preregistration_sha256
    )
    rows, _ = base.load_restorations(Path(arguments.restorations_dir), items)
    by_id = {c.concept_id: c for c in concepts}

    def load(directory: str) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
        folder = Path(directory)
        data = (folder / SELECTIONS_NAME).read_bytes()
        meta = json.loads((folder / MANIFEST_NAME).read_text(encoding="utf-8"))
        if meta["sha256"] != sha256_bytes(data):
            raise route.RouteError(f"{directory} changed after the run")
        records = {r["item_id"]: r for r in parse_jsonl(data, SELECTIONS_NAME)}
        if set(records) != {i.item_id for i in items}:
            raise route.RouteError(f"{directory} does not cover exactly the run's items")
        return records, meta

    haiku, haiku_meta = load(arguments.selections_dir)
    qwen, qwen_meta = load(arguments.base_selections_dir)
    if haiku_meta.get("preregistration_sha256") != arguments.preregistration_sha256:
        raise route.RouteError("the selections belong to another pre-registration")
    bar, confidence = prereg["pass_bar"], prereg["pass_bar"]["confidence"]
    arm = route.select_report(items, haiku, by_id, bar, confidence)
    reference = route.select_report(items, qwen, by_id, bar, confidence)
    frozen = route.frozen_items(items)

    def labels(ids: Sequence[str]) -> list[str]:
        return [by_id[c].label for c in ids]

    def listing(item: route.Item) -> dict[str, Any]:
        record, other = haiku[item.item_id], qwen[item.item_id]
        return {
            "id": item.item_id,
            "query": item.raw,
            "kind": item.klass,
            "expected": labels(item.expected),
            "restored": base.effective_text(item, rows[item.item_id]),
            "pool": labels(record["pool_ids"]),
            "haiku_picks": labels(record["picks"]),
            "haiku_relations": {by_id[c].label: r for c, r in record.get("relations", {}).items()},
            "haiku_outcome": arm["rows"][item.item_id]["kind"],
            "haiku_reason": record.get("reason"),
            "qwen_picks": labels(other["picks"]),
            "qwen_outcome": reference["rows"][item.item_id]["kind"],
            "status": record["status"],
            "failure_reason": record.get("failure_reason"),
        }

    called = [haiku[i.item_id] for i in frozen if haiku[i.item_id]["status"] != "no_pool"]
    attempts = [a["seconds"] for r in called for a in r["attempts"]]
    report: dict[str, Any] = {
        "tuning_set_notice": prereg["tuning_set_notice"],
        "limits": prereg["selection"]["limits"],
        "preregistration": {k: prereg[k] for k in ("pool", "pass_bar", "selection", "inputs")},
        "verdict": "PASS" if arm["gate"]["passes"] else "FAIL",
        "haiku": {key: arm[key] for key in ("gate", "classes", "wrong_sibling_errors")},
        "qwen": {key: reference[key] for key in ("gate", "classes", "wrong_sibling_errors")},
        "per_class": {
            klass: {"haiku": arm["classes"][klass], "qwen": reference["classes"][klass]}
            for klass in arm["classes"]
        },
        "false_matches": [
            listing(i) for i in frozen if arm["rows"][i.item_id]["kind"] == "false_match"
        ],
        "failed_rows": [listing(i) for i in items if haiku[i.item_id]["status"] == "failed"],
        "latency": {
            "per_call_seconds": route.latency_block(attempts),
            "per_row_seconds": route.latency_block([r["latency_seconds"] for r in called]),
            "wall_seconds_total": haiku_meta["seconds"],
            "qwen_per_row_seconds": route.latency_block(
                [
                    qwen[i.item_id]["latency_seconds"]
                    for i in frozen
                    if qwen[i.item_id]["status"] != "no_pool"
                ]
            ),
            "budget_note": "H200 full-job budget 40 s (decision 386); this is a cloud call time",
        },
        "cost": {
            "settled_usd_total": haiku_meta["settled_usd_total"],
            "ledger": haiku_meta["ledger"],
            "usd_before": haiku_meta["ledger_before"]["usd"],
            "usd_after": haiku_meta["ledger_after"]["usd"],
        },
        "qwen_reference": {"preregistration_sha256": qwen_meta.get("preregistration_sha256")},
        "context": [listing(i) for i in items if i.set_name == "context"],
        "window": [listing(i) for i in items if i.set_name == "window"],
    }
    output = inside(root, Path(arguments.output_dir), base=store_root(root) / "reports")
    output.mkdir(parents=True, exist_ok=False)
    base._write_json(output / "report.json", report)
    return {
        "verdict": report["verdict"],
        "gate": arm["gate"],
        "ledger": haiku_meta["ledger"],
        "settled_usd_total": haiku_meta["settled_usd_total"],
    }
