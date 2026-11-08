"""Pre-registered live probe of the planner's ``requested_edit`` flag (F-REMOVAL, prompt V17).

The prompt list and the expected flag of every case are fixed in
``tests/fixtures/removal_flag_probe_v1.json`` before any run. Three subcommands:

- ``check``: CPU only. Validates the fixture (schema, unique ids, languages, categories, every
  flag span occurs exactly once in its prompt).
- ``run``: live. Hands the fixture to the managed local Qwen planner runner
  (``scripts/wp13_qwen_live.py``), whose GPU preflight, profile and teardown rules apply
  unchanged; without a usable GPU or model it exits non-zero and plans nothing. The profile comes
  from ``wp13_qwen_live.py profile``.
- ``score``: CPU only. Compares the runner's ``planner-run-wp13-v1.json`` with the expectations:
  a negative item is flagged exactly when it overlaps a flag span; the pass rule is zero false
  flags and a per-language recall of at least the fixture's ``min_recall_per_language``.

The probe is evidence about the planner model only; it never grants an edit by itself.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = "tests/fixtures/removal_flag_probe_v1.json"
FIXTURE_SCHEMA = "planner-gold-wp13-v2"
MAX_INPUT_BYTES = 8_000_000  # Safety-bound evaluation input limit.


class ProbeError(RuntimeError):
    """The probe cannot run or score without breaking its pre-registration."""


def _inside(value: str, areas: tuple[str, ...]) -> Path:
    path = (ROOT / value).resolve()
    if not path.is_relative_to(ROOT) or ".secrets" in {part.casefold() for part in path.parts}:
        raise ProbeError("path is outside the project or in .secrets")
    if not any(path.is_relative_to((ROOT / area).resolve()) for area in areas):
        raise ProbeError(f"path must be under {', '.join(areas)}")
    return path


def load_json(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise ProbeError(f"JSON input exceeds {MAX_INPUT_BYTES} bytes")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ProbeError("JSON root must be an object")
    return value


def check_fixture(document: dict[str, Any], *, minimum_cases: int) -> dict[str, Any]:
    """Validate the pre-registered fixture and return its per-language, per-category counts."""

    probe = document.get("probe")
    cases = document.get("cases")
    if document.get("schema") != FIXTURE_SCHEMA or not isinstance(probe, dict):
        raise ProbeError(f"fixture schema must be {FIXTURE_SCHEMA} with a probe block")
    if type(minimum_cases) is not int or minimum_cases < 1:
        raise ProbeError("minimum_cases_invalid")
    if not isinstance(cases, list) or len(cases) < minimum_cases:
        raise ProbeError(f"fixture needs at least {minimum_cases} cases")
    languages, categories = set(probe.get("languages", ())), set(probe.get("categories", ()))
    rule = probe.get("pass_rule", {})
    if (
        type(rule.get("max_false_flags")) is not int
        or not 0 < rule.get("min_recall_per_language", 0) <= 1
    ):
        raise ProbeError("pass_rule needs max_false_flags and min_recall_per_language")
    if len({case.get("id") for case in cases}) != len(cases):
        raise ProbeError("case ids must be unique")
    counts: dict[str, dict[str, int]] = {"language": {}, "category": {}}
    for case in cases:
        prompt, spans = case.get("prompt"), case.get("flag_spans")
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or case.get("format") != "natural_language"
            or case.get("language") not in languages
            or case.get("category") not in categories
            or not isinstance(spans, list)
            or any(not isinstance(span, str) or prompt.count(span) != 1 for span in spans)
        ):
            raise ProbeError(f"case {case.get('id')!r} is malformed")
        for key in ("language", "category"):
            counts[key][case[key]] = counts[key].get(case[key], 0) + 1
    if set(counts["language"]) != languages or set(counts["category"]) != categories:
        raise ProbeError("every declared language and category needs at least one case")
    return counts


def score_run(
    document: dict[str, Any], run: dict[str, Any], *, minimum_cases: int
) -> dict[str, Any]:
    """Score the runner output: false flags and per-language recall of the flag spans."""

    check_fixture(document, minimum_cases=minimum_cases)
    cases = {case["id"]: case for case in document["cases"]}
    rows = {row.get("id"): row for row in run.get("cases", ())}
    if set(rows) != set(cases):
        raise ProbeError("run output does not cover exactly the fixture cases")
    false_flags: list[dict[str, Any]] = []
    wanted: dict[str, int] = {}
    found: dict[str, int] = {}
    for case_id, case in cases.items():
        prompt = case["prompt"]
        spans = [
            (prompt.index(text), prompt.index(text) + len(text)) for text in case["flag_spans"]
        ]
        flagged = [
            (item["start"], item["end"])
            for item in rows[case_id].get("requirements", ())
            if item.get("kind") == "negative" and item.get("requested_edit") is True
        ]
        language = case["language"]
        wanted[language] = wanted.get(language, 0) + len(spans)
        for start, end in spans:
            if any(low < end and start < high for low, high in flagged):
                found[language] = found.get(language, 0) + 1
        false_flags.extend(
            {"id": case_id, "start": low, "end": high}
            for low, high in flagged
            if not any(low < end and start < high for start, end in spans)
        )
    recall = {
        language: found.get(language, 0) / total for language, total in wanted.items() if total
    }
    if set(recall) != set(document["probe"]["languages"]):
        raise ProbeError("recall_evidence_missing")
    rule = document["probe"]["pass_rule"]
    passed = len(false_flags) <= rule["max_false_flags"] and all(
        value >= rule["min_recall_per_language"] for value in recall.values()
    )
    return {
        "false_flags": false_flags,
        "recall_by_language": recall,
        "wanted_by_language": wanted,
        "passed": passed,
    }


def _runner() -> ModuleType:
    path = Path(__file__).with_name("wp13_qwen_live.py")
    spec = importlib.util.spec_from_file_location("wp13_qwen_live_for_probe", path)
    if spec is None or spec.loader is None:
        raise ProbeError("the WP13 Qwen runner cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def command_check(args: argparse.Namespace) -> int:
    counts = check_fixture(
        load_json(_inside(FIXTURE, ("tests/fixtures",))), minimum_cases=args.minimum_cases
    )
    print(json.dumps(counts, ensure_ascii=False, sort_keys=True))
    return 0


def command_run(args: argparse.Namespace) -> int:
    check_fixture(
        load_json(_inside(FIXTURE, ("tests/fixtures",))), minimum_cases=args.minimum_cases
    )
    runner = _runner()
    namespace = argparse.Namespace(
        config=args.config,
        cases=FIXTURE,
        label=args.label,
        output_root=args.output_root,
        confirm_live=args.confirm_live,
        preflight_profile=args.preflight_profile,
        gpu_memory_tolerance_mib=args.gpu_memory_tolerance_mib,
    )
    try:
        code = int(runner.command_run(namespace))
    except runner.RunnerError as error:
        raise ProbeError(f"live probe not run: {error}") from error
    if code != 0:
        raise ProbeError(f"live probe not run: GPU preflight refused with exit code {code}")
    return 0


def command_score(args: argparse.Namespace) -> int:
    document = load_json(_inside(FIXTURE, ("tests/fixtures",)))
    run = load_json(_inside(args.run, ("runs", ".tmp")))
    result = score_run(document, run, minimum_cases=args.minimum_cases)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minimum-cases", type=int, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").set_defaults(handler=command_check)
    run = commands.add_parser("run")
    run.add_argument("--config", required=True)
    run.add_argument("--label", required=True)
    run.add_argument("--output-root", required=True)
    run.add_argument("--confirm-live", action="store_true")
    run.add_argument("--preflight-profile", required=True)
    run.add_argument("--gpu-memory-tolerance-mib", required=True, type=int)
    run.set_defaults(handler=command_run)
    score = commands.add_parser("score")
    score.add_argument("--run", required=True, help="planner-run-wp13-v1.json under runs/")
    score.set_defaults(handler=command_score)
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except ProbeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
