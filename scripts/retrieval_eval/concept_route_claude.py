"""Haiku selection arm of the concept-route spike (user decision 439; R-261, R-225).

The same pool, prompt and bar as the pre-registered Qwen arm (E3); only the selector changes to
Claude Haiku through the project's own client and call ledger. ``claude-preregister`` writes the
arm's pre-registration before any call, ``claude-select`` runs the paid calls (it refuses to
start without that file and stops at the profile's budget), ``claude-report`` compares the arm
with the Qwen run against the same bar. Every number is a required argument or a profile value.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from image_correction.call_limits import admits, remaining

from . import concept_route as route
from . import concept_route_cli as base
from . import concept_route_prompts as prompts
from .store import MANIFEST_NAME, inside, parse_jsonl, sha256_bytes, store_root, write_bound

# Protocol-bound: the existing ledger role of this call (CLAUDE_ESCALATION_CALL_ROLES); the arm
# adds no role. Closed codes of a refusal that no further call can recover from.
CLAUDE_ROLE: Literal["concept_card"] = "concept_card"
STOP_CODES = ("budget_exhausted", "usd_budget_exhausted", "arm_window_exhausted")
SELECTIONS_NAME = base.SELECTIONS_NAME
# The set notice of the base pre-registration is the first limit of the arm.
LIMITS = (
    "single sample per query at the model's default temperature; a rerun can differ",
    "one rolling-day ledger window is shared with every other escalation job of the host",
)


def _inputs_namespace(arguments: argparse.Namespace) -> argparse.Namespace:
    """The arguments ``_input_hashes`` reads, with the arm's stage."""

    return argparse.Namespace(**{**vars(arguments), "vlm_stage": CLAUDE_ROLE})


def _claude_settings(arguments: argparse.Namespace, root: Path) -> tuple[Any, Any]:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings(inside(root, Path(arguments.vlm_profile)), root)
    claude = resolved.settings.claude
    if (
        claude is None
        or not claude.enabled
        or not resolved.settings.policy.allow_cloud
        or not claude.escalation.allows(CLAUDE_ROLE)
        or claude.escalation.model_id != claude.model_id
    ):
        raise route.RouteError(f"the profile does not enable the {CLAUDE_ROLE} escalation")
    return resolved, claude


def _route_facts(claude: Any) -> dict[str, Any]:
    """The profile values the pre-registration freezes; the run refuses any other value."""

    budget = claude.escalation.budget
    return {
        "model_id": claude.model_id,
        "capability_snapshot_sha256": claude.capability_snapshot_sha256,
        # The concept_card row of claude.role_inference (decision 540); the key keeps its
        # pre-registered spelling.
        "thinking_mode": claude.role_inference.for_role(CLAUDE_ROLE).thinking_mode,
        "max_output_tokens": claude.max_output_tokens,
        "sdk_max_retries": claude.sdk_max_retries,
        "sampling_temperature": claude.sampling_temperature,
        "response_format_mode": claude.effective_response_format_mode(CLAUDE_ROLE),
        "repair_attempts": claude.escalation.triggers.per_request.repair_attempts,
        "max_calls_per_job": budget.max_calls_per_job,
        "max_calls_per_day": budget.max_calls_per_day,
        "max_calls_per_key_per_day": budget.max_calls_per_key_per_day,
        "max_api_errors": budget.max_api_errors,
    }


def _require_cloud_rights(root: Path, card_profile: str) -> str:
    from image_correction.rights_classes import RightsClassUse

    from .build_concept_cards import load_card_settings

    settings = load_card_settings(root, Path(card_profile))
    if not settings.allows(RightsClassUse.CLOUD_VLM):
        raise route.RouteError("the source rights class does not permit cloud_vlm")
    return str(settings.source_rights_class)


def _ledger_view(ledger: Any, claude: Any, job_id: str) -> dict[str, Any]:
    return {
        "counts": ledger.escalation_counts(job_id),
        "usd": ledger.usd_status(claude.escalation.budget).as_record(),
    }


def command_claude_preregister(arguments: argparse.Namespace) -> dict[str, Any]:
    root, items, concepts = base._load_inputs(arguments)
    parent = route.load_preregistration(
        inside(root, Path(arguments.base_preregistration)), arguments.base_preregistration_sha256
    )
    if set(parent) != set(route.PREREG_KEYS):
        raise route.RouteError("the base pre-registration keys differ from the frozen schema")
    prompts.resolve_prompt(parent["selection"])
    inputs = base._input_hashes(_inputs_namespace(arguments), root)
    shared = [key for key in inputs if not key.startswith("vlm_")]
    if {key: inputs[key] for key in shared} != {key: parent["inputs"][key] for key in shared}:
        raise route.RouteError("an input changed since the base pre-registration")
    _, claude = _claude_settings(arguments, root)
    facts = _route_facts(claude)
    rights = _require_cloud_rights(root, arguments.card_profile)
    _, calls, _ = base.selection_plan(arguments, items, concepts, parent)
    if not admits(len(calls), facts["max_calls_per_job"]):
        raise route.RouteError("the planned calls exceed the profile's per-job cap")
    output = Path(arguments.output)
    if output.exists():
        raise route.RouteError(f"{output} exists; the pre-registration is written once")
    selection = {k: v for k, v in parent["selection"].items() if k != "local_attempts"}
    prereg = {
        **parent,
        "created_utc": base._utc(),
        "selection": {
            **selection,
            **facts,
            "route": "claude",
            "role": CLAUDE_ROLE,
            "job_id": arguments.job_id,
            "call_id_pattern": f"{arguments.job_id}.<item_id>.<attempt>",
            "planned_calls": len(calls),
            "attempts_per_row": 1 + facts["repair_attempts"],
            "repair_rule": (
                "one repair per failed reply, after every first call, in item order; a row "
                "whose repair is refused fails; a failed row fails the gate"
            ),
            "max_consecutive_failures": arguments.max_consecutive_failures,
            "base_preregistration_sha256": arguments.base_preregistration_sha256,
            "source_rights_class": rights,
            "limits": [parent["tuning_set_notice"], *LIMITS],
        },
        "inputs": inputs,
    }
    base._write_json(output, prereg)
    return {
        "planned_calls": len(calls),
        "repair_headroom": remaining(len(calls), facts["max_calls_per_job"]),
        "sha256": sha256_bytes(output.read_bytes()),
    }


def _validated(
    payload: Mapping[str, Any],
    prompt: prompts.SelectionPrompt,
    pick_relations: Sequence[str],
    ids: Sequence[str],
    max_reason: int,
) -> Any:
    parsed = prompt.parse(json.dumps(payload, ensure_ascii=False), ids, max_reason, pick_relations)
    if parsed is None:
        raise ValueError("the reply is not a valid selection")
    return parsed


async def _attempt(
    client: Any,
    request: Any,
    ticket: Any,
    prompt: prompts.SelectionPrompt,
    pick_relations: Sequence[str],
    ids: Sequence[str],
    max_reason: int,
    timeout: float,
    price: Any,
    us_inference: bool,
) -> tuple[dict[str, Any], prompts.ParsedReply | None, str | None, bool]:
    """One call: (log entry, parsed picks or ``None``, stop code or ``None``, reply received)."""

    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.claude_usd_budget import settled_cost
    from image_correction.requirement_ledger import PlannerAttemptOutcome
    from image_correction.requirement_planner import PlannerProviderError

    entry: dict[str, Any] = {"call_id": request.call_id}
    parsed = None
    stop = None
    replied = False
    started = time.perf_counter()
    try:
        completion = await client.complete(
            request,
            lambda payload: _validated(payload, prompt, pick_relations, ids, max_reason),
            deadline=asyncio.get_running_loop().time() + timeout,
            escalation=ticket,
        )
    except ClaudeSetupError as error:
        entry |= {"error": "client_refused", "detail": str(error)}
    except PlannerProviderError as error:
        entry["error"] = f"claude:{error.outcome.value}"
        replied = error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
        if error.response_sha256 is not None:
            entry["response_sha256"] = error.response_sha256
        if error.escalation_failure_code is not None:
            entry["escalation_failure"] = error.escalation_failure_code.value
            if error.escalation_failure_code.value in STOP_CODES:
                stop = error.escalation_failure_code.value
    else:
        replied = True
        receipt = completion.receipt
        entry["response_sha256"] = completion.sha256
        for key in ("message_id", "request_id", "stop_reason", "response_identity_verified"):
            if key in receipt:
                entry[key] = receipt[key]
        usage = {
            key: receipt[key]
            for key in (
                "input_tokens",
                "output_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
            )
            if isinstance(receipt.get(key), int)
        }
        entry["usage"] = usage
        if "input_tokens" in usage and "output_tokens" in usage:
            cost = settled_cost(
                price,
                input_tokens=usage["input_tokens"],
                output_tokens=usage["output_tokens"],
                cache_write_tokens=usage.get("cache_creation_input_tokens", 0),
                cache_read_tokens=usage.get("cache_read_input_tokens", 0),
                us_inference=us_inference,
            )
            entry["settled_usd"] = f"{float(cost):.6f}"
        parsed = prompt.parse(completion.content, ids, max_reason, pick_relations)
        if parsed is None:
            entry["error"] = "parse:reply_invalid"
    entry["seconds"] = time.perf_counter() - started
    return entry, parsed, stop, replied


async def run_arm(
    client: Any,
    calls: Sequence[tuple[str, str, Sequence[str]]],
    *,
    job_id: str,
    prompt: prompts.SelectionPrompt,
    pick_relations: Sequence[str],
    max_reason: int,
    max_calls: int | None,
    repair_attempts: int,
    max_consecutive_failures: int,
    timeout: float,
    price: Any,
    us_inference: bool,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """First calls in item order, then the repairs in item order; never more than ``max_calls``
    calls from this process (the ledger's job cap is the second, durable bound)."""

    from image_correction.claude_client import ClaudeEscalationTicket, ClaudeStageRequest

    ticket = ClaudeEscalationTicket(job_id=job_id, trigger="per_request")
    rows: dict[str, dict[str, Any]] = {
        key: {
            "key": key,
            "status": "failed",
            "picks": [],
            "reason": None,
            "relations": {},
            "attempts": [],
        }
        for key, _, _ in calls
    }
    state: dict[str, Any] = {"made": 0, "consecutive": 0, "stop": None, "aborted": None}
    replied: dict[str, bool] = {}

    async def call(key: str, user_text: str, ids: Sequence[str]) -> None:
        row = rows[key]
        if state["stop"] is not None:
            row["failure_reason"] = state["stop"]
            return
        if max_calls is not None and state["made"] >= max_calls:
            state["stop"] = "cap_reached"
            row["failure_reason"] = "cap_reached"
            return
        request = ClaudeStageRequest(
            role=CLAUDE_ROLE,
            call_id=f"{job_id}.{key}.{len(row['attempts']) + 1}",
            prompt_revision=prompt.prompt_id,
            system_text=prompt.system,
            user_text=user_text,
            schema=prompt.schema(ids, max_reason),
        )
        state["made"] += 1
        entry, parsed, stop, got_reply = await _attempt(
            client,
            request,
            ticket,
            prompt,
            pick_relations,
            ids,
            max_reason,
            timeout,
            price,
            us_inference,
        )
        row["attempts"].append(entry)
        replied[key] = got_reply
        if parsed is not None:
            row |= {
                "status": "parsed",
                "picks": list(parsed.picks),
                "reason": parsed.reason,
                "relations": dict(parsed.relations),
            }
            row.pop("failure_reason", None)
            state["consecutive"] = 0
            return
        row["failure_reason"] = entry["error"]
        state["consecutive"] = 0 if got_reply else state["consecutive"] + 1
        if stop is not None:
            state["stop"] = stop
        elif state["consecutive"] >= max_consecutive_failures:
            state["stop"] = "systemic_failures"

    try:
        for key, user_text, ids in calls:
            await call(key, user_text, ids)
        for key, user_text, ids in calls:
            row = rows[key]
            if (
                row["status"] == "parsed"
                or not row["attempts"]
                or len(row["attempts"]) > repair_attempts
            ):
                continue
            if not replied.get(key, False):
                row["failure_reason"] = f"no_repair:{row['failure_reason']}"
                continue
            await call(key, user_text, ids)
    except Exception as error:
        # Settled calls are kept and written by the caller, which then fails the run.
        state["aborted"] = type(error).__name__
    for row in rows.values():
        row["latency_seconds"] = math.fsum(a["seconds"] for a in row["attempts"])
        if row["status"] != "parsed" and not row["attempts"]:
            row["failure_reason"] = row.get("failure_reason") or "not_attempted"
    return rows, {"calls_made": state["made"], "stop": state["stop"], "aborted": state["aborted"]}


def command_claude_select(arguments: argparse.Namespace) -> dict[str, Any]:
    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.claude_runtime import claude_stage_client_from_settings
    from image_correction.claude_usd_budget import price_for

    root, items, concepts = base._load_inputs(arguments)
    prereg = route.load_preregistration(
        inside(root, Path(arguments.preregistration)), arguments.preregistration_sha256
    )
    prompt, pick_relations = prompts.resolve_prompt(prereg["selection"])
    route.preregistration_bindings(
        prereg, base._input_hashes(_inputs_namespace(arguments), root), prompt.sha256
    )
    selection = prereg["selection"]
    if selection.get("route") != "claude" or selection.get("role") != CLAUDE_ROLE:
        raise route.RouteError("the pre-registration is not for the Claude arm")
    if _require_cloud_rights(root, arguments.card_profile) != selection["source_rights_class"]:
        raise route.RouteError("the source rights class changed after the pre-registration")
    resolved, claude = _claude_settings(arguments, root)
    facts = _route_facts(claude)
    if facts != {key: selection[key] for key in facts}:
        raise route.RouteError("the profile differs from the pre-registered Claude route")
    records, calls, pools = base.selection_plan(arguments, items, concepts, prereg)
    if len(calls) != selection["planned_calls"]:
        raise route.RouteError("the planned calls differ from the pre-registration")
    output = inside(root, Path(arguments.output_dir), base=store_root(root) / "reports")
    if output.exists():
        raise route.RouteError(f"{output} exists; the selections are written once")
    job_id = selection["job_id"]
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
    before = _ledger_view(ledger, claude, job_id)
    counts = before["counts"]
    if (
        counts["job_consumed_or_held"]
        or counts["in_flight"]
        or not admits(counts["consumed_or_held_24h"] + len(calls), facts["max_calls_per_day"])
    ):
        raise route.RouteError("the ledger has no clean window for this job")
    client = claude_stage_client_from_settings(resolved, ledger=ledger)
    started = time.perf_counter()
    rows, run = asyncio.run(
        run_arm(
            client,
            calls,
            job_id=job_id,
            prompt=prompt,
            pick_relations=pick_relations,
            max_reason=selection["max_reason_characters"],
            max_calls=facts["max_calls_per_job"],
            repair_attempts=facts["repair_attempts"],
            max_consecutive_failures=selection["max_consecutive_failures"],
            timeout=arguments.call_timeout_seconds,
            price=price_for(claude.escalation.budget.usd, claude.model_id),
            us_inference=claude.inference_geo == "us",
        )
    )
    seconds = time.perf_counter() - started
    after = _ledger_view(ledger, claude, job_id)
    for key, row in rows.items():
        pool = pools[key]
        wire_to_concept = dict(zip(route.wire_ids(len(pool)), (c for c, _ in pool), strict=True))
        records[key] = {
            "item_id": key,
            "status": row["status"],
            "pool_ids": [c for c, _ in pool],
            "picks": [wire_to_concept[w] for w in row["picks"]],
            "reason": row["reason"],
            "relations": {wire_to_concept[w]: r for w, r in row["relations"].items()},
            "latency_seconds": row["latency_seconds"],
            "attempts": row["attempts"],
            "failure_reason": row.get("failure_reason"),
        }
    ordered = [records[item.item_id] for item in items]
    settled = [
        float(a["settled_usd"]) for r in rows.values() for a in r["attempts"] if "settled_usd" in a
    ]
    summary = ledger_summary(before, after, claude)
    meta = {
        "kind": "concept-route-claude-selections",
        "created_utc": base._utc(),
        "preregistration_sha256": arguments.preregistration_sha256,
        "job_id": job_id,
        "model_id": claude.model_id,
        "calls_made_by_harness": run["calls_made"],
        "stop": run["stop"],
        "aborted": run["aborted"],
        "seconds": seconds,
        "settled_usd_total": f"{math.fsum(settled):.6f}",
        "ledger_before": before,
        "ledger_after": after,
        "ledger": summary,
    }
    write_bound(output, SELECTIONS_NAME, ordered, meta)
    if run["aborted"] is not None:
        raise route.RouteError(f"the run aborted with {run['aborted']}; {output} keeps the calls")
    return {
        "parsed": sum(r["status"] == "parsed" for r in ordered),
        "failed": sum(r["status"] == "failed" for r in ordered),
        "no_pool": sum(r["status"] == "no_pool" for r in ordered),
        **{key: meta[key] for key in ("calls_made_by_harness", "stop", "settled_usd_total")},
        "ledger": summary,
    }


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
