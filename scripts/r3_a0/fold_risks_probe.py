"""T-FOLD-RISKS checker probe (decision 562): can the order check answer ``depiction`` at all?

Checker-only calls, no planner call: each item of the pre-registered, hash-pinned file
``tests/fixtures/fold_risks_checker_probe_1.json`` is one ``OrderCandidate`` (whole sentence,
flagged excerpt, entity excerpts) sent through the production ``run_order_check`` and the
profile's own provider, one call per item, so the model sees exactly the input shape the harness
builds. The call log of ``fold_risks_live.Recorder`` keeps prompt text, raw reply, parsed result
and latency per call. Output: ``results.json`` with a confusion matrix (true label by returned
role). The profile's call-ledger window caps the spend; ``--max-calls`` must cover every item and
the run stops before a call that would pass it. Nothing here changes the fold or any profile.

The call ledger is the file named by the loaded profile's ``claude.ledger.path`` (never a second
argument) and ``--max-calls`` may not exceed the profile's planner window. The fixture's sha256
must be in the committed list ``tests/fixtures/fold_risks_preregistered.json``; it is written to
the run record and the ledger window before the first call. ``results.json`` ends with the
pre-registered pass rule applied (``gate``, printed as ``GATE ...``). Like the live arm, it holds
the full prompt text and raw replies of our own fixtures (git-ignored ``runs/``, no credential).

``--route local`` (T-FOLD-ADOPT, decision 570) asks the profile's local primary planner instead
(the L40S Qwen3.8-27B): the profile's primary planner must be local, every request carries
``allow_cloud`` false, no ledger is read, no cloud call is possible and ``--max-calls`` caps the
checker calls made. ``--route`` selects the route explicitly.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import resolve_in_root, sha256_file
from fold_risks_live import (
    Recorder,
    claude_ledger_path,
    ledger_counts,
    record_preregistration,
    require_cap_within_window,
    require_preregistered,
)

PROBE_IDS = frozenset(
    {
        "FOLD-RISKS-CHECKER-PROBE-1",
        "FOLD-RISKS-CHECKER-PROBE-2",
        "FOLD-RISKS-CHECKER-PROBE-3",
        "FOLD-RISKS-CHECKER-PROBE-4",
    }
)
ROLES = ("order", "depiction", "unsure")


def load_probe_file(path: Path, expected_sha256: str) -> tuple[str, list[dict[str, Any]]]:
    """The probe id and items, refused unless the file is the pinned, pre-registered one."""

    if sha256_file(path) != expected_sha256:
        raise SystemExit("the probe file differs from the pre-registered file (sha256 mismatch)")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if loaded.get("set_id") not in PROBE_IDS:
        raise SystemExit(f"not a pre-registered probe file (expected one of {sorted(PROBE_IDS)})")
    return str(loaded["set_id"]), list(loaded["items"])


def load_probe(path: Path, expected_sha256: str) -> list[dict[str, Any]]:
    """The probe items, refused unless the file is the pinned, pre-registered one."""

    return load_probe_file(path, expected_sha256)[1]


def select_items(
    items: list[dict[str, Any]], only: list[str], skip: list[str]
) -> list[dict[str, Any]]:
    """The items of one run: ``only`` keeps the listed ids, ``skip`` drops them; unknown fail."""

    known = {item["id"] for item in items}
    unknown = sorted((set(only) | set(skip)) - known)
    if unknown:
        raise SystemExit(f"unknown probe item ids: {unknown}")
    chosen = [item for item in items if not only or item["id"] in only]
    return [item for item in chosen if item["id"] not in skip]


def build_candidate(item: dict[str, Any]) -> Any:
    """The ``OrderCandidate`` of one item: spans are read off the sentence, never typed."""

    from image_correction.requirement_ledger import OrderCandidate

    segment, excerpt = item["segment"], item["excerpt"]
    start = segment.find(excerpt)
    if start < 0 or segment.count(excerpt) != 1:
        raise ValueError(f"{item['id']}: the excerpt must occur exactly once in the segment")
    entities: list[tuple[int, int, str]] = []
    cursor = 0
    for text in item["entities"]:
        found = segment.find(text, cursor)
        if found < 0:
            found = segment.find(text)
        if found < 0:
            raise ValueError(f"{item['id']}: entity {text!r} is not in the segment")
        entities.append((found, found + len(text), text))
        cursor = found + len(text)
    return OrderCandidate(
        start=start,
        end=start + len(excerpt),
        excerpt=excerpt,
        segment_index=0,
        segment_text=segment,
        entities=tuple(entities),
    )


def taken_indexes(candidate: Any, taken: Any) -> list[int]:
    """The entity indexes of a verdict's taken spans (spans back to the offered list)."""

    spans = [(entity[0], entity[1]) for entity in candidate.entities]
    return [spans.index((span[0], span[1])) for span in taken]


def call_allowed(booked: int, max_calls: int) -> bool:
    """Whether one more call stays inside the cap (``booked`` calls are already in the ledger)."""

    return booked + 1 <= max_calls


def taken_as_expected(taken: list[int] | None, expected: list[int]) -> bool:
    """A verdict took exactly the expected entities (order of the indexes is irrelevant)."""

    return taken is not None and sorted(taken) == sorted(expected)


def confusion(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """True label by returned role (``none``: no usable verdict), overall and per subtype."""

    def matrix(selected: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
        table: dict[str, Counter[str]] = {"order": Counter(), "depiction": Counter()}
        for row in selected:
            table[row["label"]][row["role"] or "none"] += 1
        return {label: dict(counts) for label, counts in table.items()}

    subtypes = sorted({row["subtype"] for row in rows})
    return {
        "overall": matrix(rows),
        "by_subtype": {s: matrix([r for r in rows if r["subtype"] == s]) for s in subtypes},
        "depiction_answered_depiction": sum(
            row["label"] == "depiction" and row["role"] == "depiction" for row in rows
        ),
        "depiction_answered_order": sum(
            row["label"] == "depiction" and row["role"] == "order" for row in rows
        ),
        "order_answered_order": sum(
            row["label"] == "order" and row["role"] == "order" for row in rows
        ),
        # The role is checked here as well: the scorer does not lean on the parser zeroing
        # ``taken`` for a non-order reading (review B-F5).
        "order_taken_as_expected": sum(
            row["label"] == "order"
            and row["role"] == "order"
            and row.get("taken_as_expected") is True
            for row in rows
        ),
    }


def gate_result(
    gate: dict[str, int] | None, matrix: dict[str, Any], *, items_run: int, items_total: int
) -> dict[str, Any]:
    """The pre-registered pass rule applied to a finished run (review B-F6).

    ``gate`` is the entry's fixed thresholds from the committed list (``None``: none was
    registered). A run that left items out is ``INCOMPLETE`` and cannot pass; the verdict is the
    same one a reader would draw by eye, written down so a later step reads it instead of
    re-deriving it.
    """

    if gate is None:
        return {"status": "none_registered"}
    complete = items_run == items_total
    answered = int(matrix["depiction_answered_order"])
    taken = int(matrix["order_taken_as_expected"])
    passed = (
        answered <= gate["max_depiction_answered_order"]
        and taken >= gate["min_order_taken_as_expected"]
    )
    status = "INCOMPLETE" if not complete else "PASS" if passed else "FAIL"
    return {
        "status": status,
        "complete_run": complete,
        "depiction_answered_order": answered,
        "order_taken_as_expected": taken,
        **gate,
    }


async def run(args: argparse.Namespace) -> int:
    try:
        root = args.project_root.resolve(strict=True)
        profile_path = resolve_in_root(root, args.profile)
        probe_path = resolve_in_root(root, args.probe_file)
        out = resolve_in_root(root, args.out)
    except (OSError, ValueError) as error:
        raise SystemExit(f"path argument refused: {error}") from error

    from image_correction.config import load_runtime_settings
    from image_correction.fold_order_check import render_order_check, run_order_check
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.vlm_arm import vlm_arm_from_settings

    probe_id, all_items = load_probe_file(probe_path, args.probe_sha256)
    entry = require_preregistered(args.probe_sha256, probe_id)
    items = select_items(all_items, args.only_ids, args.skip_ids)
    if args.max_calls < len(items):
        raise SystemExit("--max-calls must cover one checker call per probe item")
    if not items:
        raise SystemExit("no probe item selected")
    candidates = [build_candidate(item) for item in items]
    try:  # an unknown revision is refused before any profile is read or paid call made
        render_order_check(candidates[:1], revision=args.revision)
    except ValueError as error:
        raise SystemExit(f"--revision refused: {error}") from error
    resolved = load_runtime_settings(profile_path, root)
    settings = resolved.settings
    planner_settings = settings.requirement_planner
    if planner_settings is None or not planner_settings.enabled:
        raise SystemExit("the profile has no enabled requirement planner")
    if planner_settings.edit_fold_check.mode != "cross_check":
        raise SystemExit("the probe needs edit_fold_check.mode cross_check in the profile")
    claude = settings.claude
    claude_primary = bool(claude and claude.enabled and claude.roles.planner_primary.enabled)
    # The cap counts the file the provider books into, taken from the profile, never typed.
    ledger_path = claude_ledger_path(resolved)
    if args.route == "claude":
        if claude is None or not claude_primary or ledger_path is None:
            raise SystemExit("route claude needs the Claude primary planner profile and a ledger")
        if not settings.policy.allow_cloud:
            raise SystemExit("the probe needs allow_cloud in the profile")
        require_cap_within_window(args.max_calls, claude.ledger)
        ledger_settings = claude.ledger
        allow_cloud = True
        model = claude.model_id
    else:
        # Local checker (the rental's Qwen3.8-27B): the request carries allow_cloud false, the
        # primary planner is the local provider, nothing is booked in a Claude ledger.
        if claude_primary:
            raise SystemExit("route local needs a profile whose primary planner is the local VLM")
        ledger_settings = None
        allow_cloud = False
        model = settings.vision.model_alias

    runtime = requirement_audit_runtime_from_settings(resolved)
    shared = Recorder(
        runtime.planner._primary,
        max_response_bytes=planner_settings.max_response_bytes,
        max_calls=args.max_calls,
    )
    stamp = out.name

    def counts() -> dict[str, int]:
        if ledger_path is None or ledger_settings is None:
            return {}
        return ledger_counts(ledger_path, ledger_settings)

    # The fixture is on record (run record and ledger window) before the first call.
    preregistration = record_preregistration(
        entry,
        out=out,
        ledger_path=ledger_path if args.route == "claude" else None,
        route=args.route,
    )
    before = counts()
    report: dict[str, Any] = {
        "label": "fold-risks checker probe, not a qualification",
        "probe_id": probe_id,
        "preregistration": preregistration,
        "item_ids": [item["id"] for item in items],
        "prompt_revision": args.revision,
        "probe_sha256": args.probe_sha256,
        "profile": str(profile_path),
        "profile_sha256": sha256_file(profile_path),
        "vlm_arm": vlm_arm_from_settings(settings).as_record(),
        "route": args.route,
        "model": model,
        "edit_fold_check": planner_settings.edit_fold_check.model_dump(mode="json"),
        "ledger_counts_before": before,
    }
    rows: list[dict[str, Any]] = []
    stop_reason: str | None = None
    try:
        for item, candidate in zip(items, candidates, strict=True):
            # claude: calls the ledger booked; local: checker calls made so far (nothing is booked).
            booked = (
                sum(counts().values()) - sum(before.values())
                if args.route == "claude"
                else len(rows)
            )
            if not call_allowed(booked, args.max_calls):
                stop_reason = "call cap reached"
                break
            if args.route == "claude" and rows and not (ledger_path and ledger_path.exists()):
                # A missing file reads as zero calls: stop instead of running uncounted.
                stop_reason = "the profile's call ledger file is absent after a call"
                break
            request_id = f"fr-probe-{item['id'].lower()}-{stamp}"
            loop = asyncio.get_running_loop()
            limit = loop.time() + planner_settings.request_timeout_seconds
            begin = time.perf_counter()
            run_result = await run_order_check(
                shared,
                request_id=request_id,
                allow_cloud=allow_cloud,
                attempt="normal",
                candidates=[candidate],
                timeout_seconds=planner_settings.edit_fold_check.timeout_seconds,
                deadline=limit,
                work_deadline=limit,
                max_response_bytes=planner_settings.max_response_bytes,
                revision=args.revision,
            )
            verdict = run_result.verdicts.verdicts.get((candidate.start, candidate.end))
            row: dict[str, Any] = {
                "id": item["id"],
                "label": item["label"],
                "subtype": item["subtype"],
                "lang": item["lang"],
                "segment": item["segment"],
                "excerpt": item["excerpt"],
                "entities": item["entities"],
                "role": None if verdict is None else verdict.role,
                "taken": None if verdict is None else taken_indexes(candidate, verdict.taken),
                "expected_taken": item.get("expected_taken"),
                "evidence": None
                if run_result.evidence is None
                else run_result.evidence.model_dump(mode="json"),
                "seconds": round(time.perf_counter() - begin, 3),
                "calls": shared.for_request(request_id),
            }
            if item["label"] == "order":
                row["taken_as_expected"] = taken_as_expected(row["taken"], item["expected_taken"])
            rows.append(row)
            print(item["id"], item["label"], row["role"], row["taken"], row["seconds"], flush=True)
    finally:
        await runtime.aclose()
        after = counts()
        report["ledger_counts_after"] = after
        report["claude_calls_total"] = sum(after.values()) - sum(before.values())
        report["stopped"] = stop_reason
        report["confusion"] = confusion(rows)
        report["gate"] = gate_result(
            entry.get("gate"),
            report["confusion"],
            items_run=len(rows),
            items_total=len(all_items),
        )
        latencies = sorted(
            call["latency_ms"]
            for row in rows
            for call in row["calls"]
            if call["latency_ms"] is not None
        )
        report["checker_ms"] = {
            "count": len(latencies),
            "median": latencies[len(latencies) // 2] if latencies else None,
            "max": latencies[-1] if latencies else None,
        }
        report["cases"] = rows
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(
            json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n"
        )
    print(json.dumps(report["confusion"], ensure_ascii=False))
    print("GATE", json.dumps(report["gate"], ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--probe-file", type=Path, required=True)
    parser.add_argument("--probe-sha256", required=True)
    parser.add_argument(
        "--max-calls",
        type=int,
        required=True,
        help="call cap for this run (route claude: paid calls booked in the ledger; "
        "route local: checker calls made)",
    )
    parser.add_argument(
        "--route",
        choices=("claude", "local"),
        required=True,
        help="claude: the Claude primary planner profile; local: the "
        "rental's local planner as checker, no cloud call (decision 570 L40S pre-step)",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--revision",
        required=True,
        help="checker prompt revision to ask with (FOLD_ORDER_CHECK_V01, _V02 or _V03)",
    )
    parser.add_argument("--only-ids", default="", help="comma list: run only these item ids")
    parser.add_argument("--skip-ids", default="", help="comma list: leave these item ids out")
    args = parser.parse_args(argv)
    args.only_ids = [part for part in args.only_ids.split(",") if part]
    args.skip_ids = [part for part in args.skip_ids.split(",") if part]
    if args.max_calls < 1:
        parser.error("--max-calls must be positive")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
