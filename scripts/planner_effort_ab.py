"""Live Claude Haiku planner effort A/B (T-PLANNER-EFFORT, decision 540): a screening only.

Ten pre-registered planner prompts x {medium, low} = 20 calls of the production planner path
(`plan_generation_prompt` over `RequirementPlannerService`, Claude as the only planner member,
`repair_attempts 0`, so each cell is exactly one NORMAL call) with summarized thinking stored
beside the call evidence. The cases, their order, the arms and the decision rule are the pinned
manifest `configs/evaluation/planner-effort-ab-20261030.json`; the profile is
`configs/evaluation/r3-gen-8gb.example.yaml` plus `configs/overlays/planner-effort-ab.example.yaml`
with the planner row's effort set per arm. The window is its own ledger file capped at the
manifest's call count.

LABELLED LIVE SCRIPT. The default is a dry run: it checks the manifest, the prompts and both arm
profiles and prints the plan; no credential is read and nothing is sent. ``--live`` makes paid
calls and needs the user's per-run go (decision 365) plus an explicit ``--max-calls``; fewer than
the manifest's calls is reported as incomplete and never adopts ``low``. The script prints the
rule's verdict and changes no profile.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import statistics
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = "configs/evaluation/planner-effort-ab-20261030.json"
# Artifact-bound: the pre-registered manifest (decisions 540, 541). Any edit is a new A/B.
MANIFEST_SHA256 = "3f906c03b86adb15e80357d047af600f46a9af03553d45b20288cacb75a19b9c"
BASE_PROFILE = "configs/evaluation/r3-gen-8gb.example.yaml"
OVERLAY_PATH = "configs/overlays/planner-effort-ab.example.yaml"
ARM_PROFILE = "configs/evaluation/zz-planner-effort-ab-{arm}.local.yaml"
MANIFEST_SCHEMA = "planner-effort-ab-v1"
THINKING_SUFFIX = ".thinking.json"
# Decision 547: the e2e-027 retest of the V20 planner prompt is the same design on one case, in its
# own ledger window (the window overlay sets only the ledger and evidence paths). Artifact-bound:
# the pre-registered manifest and its window overlay; any edit is a new retest.
RETEST_V20_MANIFEST_PATH = "configs/evaluation/planner-v20-e2e027-retest-20261031.json"
RETEST_V20_MANIFEST_SHA256 = "c93b182516e6dce90401f461f9e2260bb9b7cc4d6bf89f6bb059f4fb29f78fa6"
RETEST_V20_WINDOW_OVERLAY = "configs/overlays/planner-v20-retest-window.example.yaml"
# design name -> (manifest path, manifest sha256, window overlay or None, default output directory)
DESIGNS: dict[str, tuple[str, str, str | None, str]] = {
    "effort-ab": (MANIFEST_PATH, MANIFEST_SHA256, None, "runs/planner-effort-ab"),
    "v20-e2e027": (
        RETEST_V20_MANIFEST_PATH,
        RETEST_V20_MANIFEST_SHA256,
        RETEST_V20_WINDOW_OVERLAY,
        "runs/planner-v20-e2e027-retest",
    ),
}


class AbError(Exception):
    """The manifest, a prompt or a profile does not match what was pre-registered."""


def load_manifest(
    root: Path, *, pinned_sha256: str = MANIFEST_SHA256, path: str = MANIFEST_PATH
) -> dict[str, Any]:
    """The manifest, refused unless its bytes match the pin and its order is a full design."""

    data = (root / path).read_bytes()
    if hashlib.sha256(data).hexdigest() != pinned_sha256:
        raise AbError("the manifest does not match its pinned digest")
    manifest = json.loads(data)
    if manifest.get("schema_version") != MANIFEST_SCHEMA:
        raise AbError("the manifest has the wrong schema")
    arms = [item["arm"] for item in manifest["arms"]]
    cases = [item["case_id"] for item in manifest["cases"]]
    pairs = [tuple(pair) for pair in manifest["order"]]
    expected = {(case, arm) for case in cases for arm in arms}
    if (
        len(set(arms)) != len(arms)
        or len(set(cases)) != len(cases)
        or len(set(pairs)) != len(pairs)
        or set(pairs) != expected
        or manifest["max_calls"] != len(pairs)
    ):
        raise AbError("the manifest order is not every case once per arm, within max_calls")
    return manifest  # type: ignore[no-any-return]


def resolve_prompts(root: Path, manifest: Mapping[str, Any]) -> dict[str, str]:
    """The prompt text of every case, read from its pre-registered plan and checked by digest."""

    prompts: dict[str, str] = {}
    plans: dict[str, dict[str, str]] = {}
    for case in manifest["cases"]:
        plan = case["plan"]
        if plan not in plans:
            document = json.loads((root / plan).read_text(encoding="utf-8"))
            plans[plan] = {item["case_id"]: item["prompt"] for item in document["cases"]}
        prompt = plans[plan].get(case["case_id"])
        if (
            prompt is None
            or hashlib.sha256(prompt.encode("utf-8")).hexdigest() != case["prompt_sha256"]
        ):
            raise AbError(f"prompt of {case['case_id']} differs from the pre-registered one")
        prompts[case["case_id"]] = prompt
    return prompts


def deep_merge(base: Mapping[str, Any], overlay: Mapping[str, Any]) -> dict[str, Any]:
    """``overlay`` over ``base``: mappings merge key by key, everything else is replaced."""

    result = copy.deepcopy(dict(base))
    for key, value in overlay.items():
        if isinstance(value, Mapping) and isinstance(result.get(key), Mapping):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _read_profile(root: Path, configured: str) -> dict[str, Any]:
    """Read each arm input under the same parser bound as the runtime profile loader."""

    from image_correction.config import MAX_CONFIG_BYTES, load_profile_yaml
    from image_correction.paths import ProjectPaths

    path = ProjectPaths(root).resolve(
        configured, approved_directories={"configs"}, require_exists=True
    )
    with path.open("rb") as handle:
        encoded = handle.read(MAX_CONFIG_BYTES + 1)
    if len(encoded) > MAX_CONFIG_BYTES:
        raise AbError("arm profile exceeds the configuration byte limit")
    raw = load_profile_yaml(encoded.decode("utf-8"))
    if not isinstance(raw, dict):
        raise AbError("arm profile root must be a mapping")
    return raw


def arm_profile(
    root: Path, manifest: Mapping[str, Any], arm: str, *, window_overlay: str | None = None
) -> dict[str, Any]:
    """The runtime profile of one arm: base plus overlay, planner effort from the manifest.

    A design with its own ledger window names a ``window_overlay`` merged last (paths only).
    """

    efforts = {item["arm"]: item["effort"] for item in manifest["arms"]}
    if arm not in efforts:
        raise AbError("unknown arm")
    base = _read_profile(root, BASE_PROFILE)
    overlay = _read_profile(root, OVERLAY_PATH)
    merged = deep_merge(base, overlay)
    if window_overlay is not None:
        merged = deep_merge(merged, _read_profile(root, window_overlay))
    merged["claude"]["role_inference"]["planner"]["effort"] = efforts[arm]
    merged["claude"]["ledger"]["max_successful_calls"] = manifest["max_calls"]
    limits = merged["claude"]["ledger"]["role_limits"]
    limits["planner"] = manifest["max_calls"]
    # A smaller window keeps every role limit inside its global ceiling (20 leaves them as is).
    for role, limit in limits.items():
        limits[role] = min(limit, manifest["max_calls"])
    return merged


def check_arm_settings(settings: Any, manifest: Mapping[str, Any], arm: str) -> None:
    """Refuse a profile that would not make exactly the pre-registered calls."""

    claude = settings.claude
    if claude is None:
        raise AbError(f"the {arm} profile has no Claude section")
    effort = {item["arm"]: item["effort"] for item in manifest["arms"]}[arm]
    planner_row = claude.role_inference.planner
    if (
        not claude.enabled
        or claude.model_id != manifest["model_id"]
        or not claude.roles.planner_primary.enabled
        or claude.roles.planner_primary.repair_attempts != 0
        or claude.roles.planner_primary.max_fresh_attempts_after_unusable_reply
        or claude.roles.planner_fallback.enabled
        or claude.escalation.enabled
        or claude.sdk_max_retries != 0
        or claude.ledger.max_successful_calls != manifest["max_calls"]
        or claude.ledger.role_limits.planner != manifest["max_calls"]
        or not claude.thinking_evidence.enabled
        or planner_row.thinking_display != "summarized"
        or planner_row.effort != effort
        or settings.policy.allow_cloud is not True
    ):
        raise AbError(f"the {arm} profile does not match the pre-registered design")


def _median(values: Sequence[int]) -> float:
    return float(statistics.median(values))


def decide(rows: Sequence[Mapping[str, Any]], manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The manifest's rule over the recorded cells; any other result keeps ``medium``."""

    by_cell = {(row["case_id"], row["arm"]): row for row in rows if "error" not in row}
    complete = len(by_cell) == manifest["max_calls"] == len(rows)
    result: dict[str, Any] = {"complete": complete, "recorded_cells": len(by_cell)}
    if not complete:
        return {**result, "verdict": "keep_medium", "reason": "incomplete: not every cell recorded"}
    cases = [item["case_id"] for item in manifest["cases"]]
    medium = [by_cell[(case, "medium")] for case in cases]
    low = [by_cell[(case, "low")] for case in cases]
    trusted_medium = sum(1 for row in medium if row["trusted"])
    trusted_low = sum(1 for row in low if row["trusted"])
    lost = [
        m["case_id"] for m, n in zip(medium, low, strict=True) if m["trusted"] and not n["trusted"]
    ]
    coverage_medium = sum(1 for row in medium if row["coverage"] == "trusted")
    coverage_low = sum(1 for row in low if row["coverage"] == "trusted")
    truncated_low = sum(1 for row in low if row["stop_reason"] == "max_tokens")
    tokens_medium = [row["output_tokens"] for row in medium]
    tokens_low = [row["output_tokens"] for row in low]
    measurable = all(type(value) is int for value in (*tokens_medium, *tokens_low))
    checks = {
        "a_trusted_not_lower_and_none_lost": trusted_low >= trusted_medium and not lost,
        "b_coverage_not_lower": coverage_low >= coverage_medium,
        "c_no_max_tokens_stop_at_low": truncated_low == 0,
        "d_median_output_tokens_lower": measurable and _median(tokens_low) < _median(tokens_medium),
    }
    return {
        **result,
        "trusted": {"medium": trusted_medium, "low": trusted_low},
        "trusted_lost_at_low": lost,
        "coverage_trusted": {"medium": coverage_medium, "low": coverage_low},
        "max_tokens_stops": {
            "medium": sum(1 for row in medium if row["stop_reason"] == "max_tokens"),
            "low": truncated_low,
        },
        "median_output_tokens": (
            {"medium": _median(tokens_medium), "low": _median(tokens_low)} if measurable else None
        ),
        "checks": checks,
        "verdict": "adopt_low_for_planner" if all(checks.values()) else "keep_medium",
        "note": "n = 10, one sample per cell: a screening, not a qualification",
    }


def _plan_report(
    manifest: Mapping[str, Any], prompts: Mapping[str, str], manifest_sha256: str = MANIFEST_SHA256
) -> dict[str, Any]:
    return {
        "label": manifest["label"],
        "authorizing_decision": manifest["authorizing_decision"],
        "manifest_sha256": manifest_sha256,
        "planned_calls": [
            {
                "n": index + 1,
                "case_id": case,
                "arm": arm,
                "prompt_sha256": hashlib.sha256(prompts[case].encode("utf-8")).hexdigest(),
            }
            for index, (case, arm) in enumerate(manifest["order"])
        ],
    }


def _ledger_counts(path: Path, policy: Any) -> dict[str, int]:
    """Reservation counts by role and state, read through the profile's SQLite driver policy."""

    from image_correction.sqlite_driver import SqliteDriver

    if not path.exists():
        return {}
    connection = SqliteDriver(policy).connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        rows = connection.execute(
            "SELECT role, state, COUNT(*) FROM claude_call_reservations GROUP BY role, state"
        ).fetchall()
    finally:
        connection.close()
    return {f"{role}/{state}": int(total) for role, state, total in rows}


def _call_files(directory: Path) -> set[str]:
    return {path.name for path in directory.glob("claude-*.json")}


def _since(directory: Path, before: set[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The call receipts and the thinking-summary facts of the files new since ``before``."""

    receipts: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    for path in sorted(directory.glob("claude-*.json")):
        if path.name in before:
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        if path.name.endswith(THINKING_SUFFIX):
            # The text stays in the file under runs/; the report carries hashes and sizes only.
            summaries.append(
                {
                    key: record.get(key)
                    for key in (
                        "summary_sha256",
                        "summary_bytes",
                        "truncated",
                        "block_count",
                        "redacted_block_count",
                        "withheld_credential",
                        "response_sha256",
                    )
                }
                | {"file": path.name}
            )
            continue
        receipt = record.get("receipt", {})
        receipts.append(
            {
                "state": record.get("state"),
                "stop_reason": receipt.get("stop_reason"),
                "input_tokens": receipt.get("input_tokens"),
                "output_tokens": receipt.get("output_tokens"),
                "response_identity_verified": receipt.get("response_identity_verified"),
            }
        )
    return receipts, summaries


async def run(live: bool, max_calls: int, out_dir: Path, design: str) -> int:
    import image_correction

    if not Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src"):
        raise AbError("image_correction is not imported from this project's src")
    from image_correction.config import RuntimeSettings, load_runtime_settings
    from image_correction.generation_planning import (
        is_trusted_generation_ledger,
        plan_generation_prompt,
        planner_evidence,
    )
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.vlm_arm import vlm_arm_from_settings

    manifest_path, manifest_sha256, window_overlay, _ = DESIGNS[design]
    manifest = load_manifest(ROOT, pinned_sha256=manifest_sha256, path=manifest_path)
    prompts = resolve_prompts(ROOT, manifest)
    profiles = {
        item["arm"]: arm_profile(ROOT, manifest, item["arm"], window_overlay=window_overlay)
        for item in manifest["arms"]
    }
    for arm, raw in profiles.items():
        check_arm_settings(RuntimeSettings.model_validate(raw), manifest, arm)
    report: dict[str, Any] = _plan_report(manifest, prompts, manifest_sha256)
    report["design"] = design
    report["mode"] = "live" if live else "dry_run"
    if not live:
        print(json.dumps(report, indent=1, ensure_ascii=False))
        return 0
    if not 1 <= max_calls <= manifest["max_calls"]:
        raise AbError("--max-calls must be between 1 and the manifest's call count")
    report["started_utc"] = datetime.now(UTC).isoformat()
    runtimes: dict[str, Any] = {}
    ledger_policy: Any = None
    cells: list[dict[str, Any]] = []
    report["cells"] = cells
    ledger_path = ROOT / profiles["medium"]["claude"]["ledger"]["path"]
    evidence = ROOT / profiles["medium"]["claude"]["evidence_directory"]
    try:
        for arm, raw in profiles.items():
            local = ARM_PROFILE.format(arm=arm)
            (ROOT / local).write_text(
                yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8"
            )
            resolved = load_runtime_settings(local, ROOT)
            check_arm_settings(resolved.settings, manifest, arm)
            if resolved.settings.claude is None:
                raise AbError(f"the {arm} profile has no Claude section")
            ledger_policy = resolved.settings.claude.ledger.sqlite_policy()
            report.setdefault("vlm_arm", {})[arm] = vlm_arm_from_settings(
                resolved.settings
            ).as_record()
            runtimes[arm] = requirement_audit_runtime_from_settings(resolved)
        for case_id, arm in manifest["order"][:max_calls]:
            planner = runtimes[arm].planner
            entered = [0]
            original = planner._primary.complete  # observer only: caps the cell at one call

            async def counted(
                *args: Any, _original: Any = original, _entered: list[int] = entered, **kwargs: Any
            ) -> Any:
                _entered[0] += 1
                if _entered[0] > 1:
                    raise RuntimeError("diagnostic cap: one call per cell")
                return await _original(*args, **kwargs)

            planner._primary.complete = counted
            before = _call_files(evidence)
            cell: dict[str, Any] = {"case_id": case_id, "arm": arm, "n": len(cells) + 1}
            started = time.perf_counter()
            try:
                ledger = await plan_generation_prompt(
                    planner,
                    request_id=f"planner-effort-ab-{case_id}-{arm}",
                    original_prompt=prompts[case_id],
                    allow_cloud=True,
                )
            except Exception as error:  # stop on any unexpected error, never retry
                cell["error"] = type(error).__name__
                cells.append(cell)
                report["stopped"] = f"unexpected {type(error).__name__} on {case_id}/{arm}"
                break
            finally:
                planner._primary.complete = original
                cell["latency_s"] = round(time.perf_counter() - started, 2)
                cell["receipts"], cell["thinking_summaries"] = _since(evidence, before)
            receipt = cell["receipts"][0] if cell["receipts"] else {}
            cell.update(
                {
                    "trusted": is_trusted_generation_ledger(ledger),
                    "coverage": ledger.coverage_verdict.value,
                    "ledger_status": ledger.status.value,
                    "requirement_count": len(ledger.requirements),
                    "diagnostics": [item.code for item in ledger.diagnostics],
                    "stop_reason": receipt.get("stop_reason"),
                    "output_tokens": receipt.get("output_tokens"),
                    "planner_evidence": planner_evidence(ledger),
                }
            )
            cells.append(cell)
        report["verdict"] = decide(cells, manifest)
        if design != "effort-ab":
            report["verdict_note"] = "a retest of one case: read the cells, not the effort verdict"
        report["ledger_counts"] = _ledger_counts(ledger_path, ledger_policy)
    finally:
        for runtime in runtimes.values():
            await runtime.aclose()
        for arm in profiles:
            (ROOT / ARM_PROFILE.format(arm=arm)).unlink(missing_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "results.json").write_text(
            json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8"
        )
    print(
        json.dumps(
            {key: value for key, value in report.items() if key != "cells"}, ensure_ascii=False
        )
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="make the paid calls (needs the user's go)"
    )
    parser.add_argument("--max-calls", type=int, default=0, help="required with --live")
    parser.add_argument(
        "--design",
        choices=sorted(DESIGNS),
        required=True,
        help="effort-ab: the 20-call screening (decision 540); v20-e2e027: the 2-call retest (547)",
    )
    parser.add_argument("--out", type=Path, default=None, help="default: runs/<design directory>")
    arguments = parser.parse_args(argv)
    out_dir = arguments.out or ROOT / DESIGNS[arguments.design][3]
    return asyncio.run(run(arguments.live, arguments.max_calls, out_dir, arguments.design))


if __name__ == "__main__":
    sys.exit(main())
