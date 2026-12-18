"""Score source-bound WP13 planner ledgers against trusted gold."""

from __future__ import annotations

import argparse
import json
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

from image_correction.audit_plan import RequirementKind
from image_correction.config import load_runtime_settings
from image_correction.prompt_segments import segment_prompt
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import BLOCKING_PLANNER_ISSUES

ROOT = Path(__file__).resolve().parents[1]
MAX_INPUT_BYTES = 8_000_000  # Safety-bound evaluation input limit.
ADVISORY_ISSUES = {"segment_invalid", "excerpt_not_found", "words_uncovered"}
# Protocol-bound: the kinds that may state a property of or relation between entities.
DEPENDENT_KINDS = frozenset({"attribute", "count", "identity", "relation", "event", "negative"})


def project_file(value: str, *, area: str, must_exist: bool) -> Path:
    path = (ROOT / value).resolve()
    allowed = ("tests/fixtures",) if area == "gold" else ("runs", ".tmp")
    if not path.is_relative_to(ROOT) or ".secrets" in {part.casefold() for part in path.parts}:
        raise ValueError(f"path outside allowed area or in .secrets: {value}")
    if not any(path.is_relative_to((ROOT / folder).resolve()) for folder in allowed):
        raise ValueError(f"{area} path must be under {', '.join(allowed)}: {value}")
    if must_exist and not path.is_file():
        raise ValueError(f"input file does not exist: {value}")
    if not must_exist and (not path.parent.is_dir() or path.exists()):
        raise ValueError(f"output parent must exist and output must not exist: {value}")
    return path


def load_json(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError(f"JSON input exceeds {MAX_INPUT_BYTES} bytes")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("JSON root must be an object")
    return value


def _items(value: object, label: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(f"{label} must be a list of objects")
    return value


def _kind(value: object) -> str:
    if not isinstance(value, str) or value not in {kind.value for kind in RequirementKind}:
        raise ValueError(f"invalid requirement kind: {value!r}")
    return value


def _source(case: dict[str, Any]) -> tuple[str, tuple[Any, ...]]:
    prompt = case.get("prompt")
    if not isinstance(prompt, str) or not prompt:
        raise ValueError("gold prompt is missing")
    envelope = build_prompt_envelope(
        prompt_id=case["id"],
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat(case["format"]),
    )
    return prompt, segment_prompt(envelope)


def _valid_span(choice: dict[str, Any], segments: tuple[Any, ...], prompt: str) -> bool:
    index, start, end = (choice.get(key) for key in ("segment_index", "start", "end"))
    return (
        type(index) is int
        and 0 <= index < len(segments)
        and type(start) is int
        and type(end) is int
        and segments[index].start <= start < end <= segments[index].end
        and prompt[start:end] == choice.get("excerpt")
    )


def _validate_gold(case: dict[str, Any]) -> list[dict[str, Any]]:
    prompt, segments = _source(case)
    gold = _items(case.get("gold"), f"gold for {case['id']}")
    ids = [item.get("id") for item in gold]
    if any(not isinstance(item_id, str) or not item_id for item_id in ids) or len(set(ids)) != len(
        ids
    ):
        raise ValueError("gold ids must be unique nonempty strings")
    for item in gold:
        _kind(item.get("kind"))
        choices = [item, *_items(item.get("alternatives", []), "gold alternatives")]
        if any(not _valid_span(choice, segments, prompt) for choice in choices):
            raise ValueError(f"gold excerpt must match exact source segment and span: {case['id']}")
        binding = item.get("binding")
        if binding is not None:
            if not isinstance(binding, dict) or binding.get("role") not in {
                "entity",
                "participants",
                "scope",
            }:
                raise ValueError("invalid gold binding")
            targets = binding.get("targets")
            if not isinstance(targets, list) or any(target not in ids for target in targets):
                raise ValueError("gold binding target is unknown")
    return gold


def _contained_entity_ids(item: dict[str, Any], actual: list[dict[str, Any]]) -> set[str]:
    """Return same-segment entities strictly inside the item span (the ledger rule)."""
    return {
        target["id"]
        for target in actual
        if target["kind"] == "entity"
        and target["segment_index"] == item["segment_index"]
        and item["start"] <= target["start"] < target["end"] <= item["end"]
        and (item["start"], item["end"]) != (target["start"], target["end"])
    }


def _validate_actual(case: dict[str, Any], row: dict[str, Any]) -> list[dict[str, Any]]:
    if "planner_payload_version" in row and row["planner_payload_version"] != "3":
        raise ValueError("unsupported planner payload version")
    prompt, segments = _source(case)
    actual = _items(row.get("requirements"), f"requirements for {case['id']}")
    ids = [item.get("id") for item in actual]
    if any(not isinstance(item_id, str) or not item_id for item_id in ids) or len(set(ids)) != len(
        ids
    ):
        raise ValueError("run requirement ids must be unique nonempty strings")
    for item in actual:
        _kind(item.get("kind"))
        if not _valid_span(item, segments, prompt):
            raise ValueError(
                f"run requirement does not match source segment and span: {case['id']}"
            )
        depends = item.get("depends_on")
        if not isinstance(depends, list) or any(dep not in ids for dep in depends):
            raise ValueError("run requirement dependency is unknown")
        if row.get("planner_payload_version") == "3" and (
            len(depends) != len(set(depends)) or item["id"] in depends
        ):
            raise ValueError(
                "explicit binding dependencies must be unique and not self-referential"
            )
    if row.get("planner_payload_version") == "3":
        try:
            TopologicalSorter({item["id"]: item["depends_on"] for item in actual}).prepare()
        except CycleError as error:
            raise ValueError("explicit binding graph must be acyclic") from error
    for item in actual:
        depends = item["depends_on"]
        evidence = item.get("binding_evidence")
        if "binding_evidence" in item:
            if not isinstance(evidence, str) or evidence not in {
                "explicit_agrees",
                "explicit_no_inference",
            }:
                raise ValueError("invalid explicit binding evidence")
            if row.get("planner_payload_version") != "3":
                raise ValueError("explicit binding evidence requires planner payload v3")
        if row.get("planner_payload_version") == "3" and (depends or "binding_evidence" in item):
            if item["kind"] not in DEPENDENT_KINDS:
                raise ValueError("explicit binding dependent kind is incompatible")
            targets = [candidate for candidate in actual if candidate["id"] in depends]
            if any(
                target["kind"] != "entity" or target["segment_index"] != item["segment_index"]
                for target in targets
            ):
                raise ValueError("explicit binding requires same-segment entities")
        if row.get("planner_payload_version") != "3":
            continue
        inferred = _contained_entity_ids(item, actual) if item["kind"] in DEPENDENT_KINDS else set()
        if "binding_evidence" not in item:
            # Without provenance a v3 item can only carry the structural inference.
            if set(depends) != inferred:
                raise ValueError("explicit binding without evidence must equal span inference")
        elif (inferred and inferred != set(depends)) or (
            (evidence == "explicit_agrees") != bool(inferred)
        ):
            raise ValueError("explicit binding evidence conflicts with span inference")
    return actual


def _choice_match(gold: dict[str, Any], reply: dict[str, Any]) -> bool:
    return gold["kind"] == reply["kind"] and any(
        all(reply[key] == choice[key] for key in ("segment_index", "start", "end", "excerpt"))
        for choice in (gold, *gold.get("alternatives", []))
    )


def _match(
    gold: list[dict[str, Any]], actual: list[dict[str, Any]]
) -> tuple[dict[int, int], list[int]]:
    owner: dict[int, int] = {}

    def assign(gold_index: int, seen: set[int]) -> bool:
        for actual_index, reply in enumerate(actual):
            if actual_index in seen or not _choice_match(gold[gold_index], reply):
                continue
            seen.add(actual_index)
            if actual_index not in owner or assign(owner[actual_index], seen):
                owner[actual_index] = gold_index
                return True
        return False

    for index in range(len(gold)):
        assign(index, set())
    return {gold_index: actual_index for actual_index, gold_index in owner.items()}, [
        index for index in range(len(actual)) if index not in owner
    ]


def _binding_result(
    item: dict[str, Any],
    reply: dict[str, Any],
    gold: list[dict[str, Any]],
    actual: list[dict[str, Any]],
    matched: dict[int, int],
    explicit_wire: bool = False,
) -> str:
    binding = item.get("binding")
    if binding is None:
        return "not_applicable"
    targets = binding["targets"]
    if not targets:
        return "unscorable"
    by_id = {candidate["id"]: index for index, candidate in enumerate(gold)}
    target_indices = [by_id[target] for target in targets]
    target_replies = [
        actual[matched[index]] if index in matched else gold[index] for index in target_indices
    ]
    # A v3 span without entities can name same-segment entity targets outside it. When the
    # span contains an entity the ledger accepts only the contained entities, so gold
    # participants outside the span are inexpressible. Old records keep structural
    # inference; cross-segment/non-entity scopes cannot bind.
    explicit = (explicit_wire or "binding_evidence" in reply) and not _contained_entity_ids(
        reply, actual
    )
    expressible = {
        target["id"]
        for target in target_replies
        if target["kind"] == "entity"
        and target["segment_index"] == reply["segment_index"]
        and (
            explicit
            or (
                reply["start"] <= target["start"] < target["end"] <= reply["end"]
                and (reply["start"], reply["end"]) != (target["start"], target["end"])
            )
        )
        and reply["kind"] in DEPENDENT_KINDS
    }
    if any(index not in matched and gold[index]["id"] in expressible for index in target_indices):
        return "missing_target"
    # Check even a partial structural binding. An unsupported participant does
    # not excuse a missing/wrong dependency on another, expressible participant.
    if set(reply["depends_on"]) != expressible:
        return "failed"
    return "passed" if len(expressible) == len(targets) else "unscorable"


def score(gold_document: dict[str, Any], run_document: dict[str, Any]) -> dict[str, Any]:
    if gold_document.get("schema") != "planner-gold-wp13-v2":
        raise ValueError("unsupported gold schema")
    if run_document.get("schema") != "planner-run-wp13-v1":
        raise ValueError("unsupported run schema")
    gold_cases = _items(gold_document.get("cases"), "gold cases")
    run_cases = _items(run_document.get("cases"), "run cases")
    by_id: dict[str, dict[str, Any]] = {}
    for row in run_cases:
        case_id = row.get("id")
        if not isinstance(case_id, str) or not case_id or case_id in by_id:
            raise ValueError("run case ids must be unique nonempty strings")
        by_id[case_id] = row
    output = []
    seen_ids: set[str] = set()
    for case in gold_cases:
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id or case_id in seen_ids:
            raise ValueError("gold case ids must be unique nonempty strings")
        seen_ids.add(case_id)
        evaluation_path = case.get("evaluation_path")
        if evaluation_path not in {"qwen_path", "deterministic_path"}:
            raise ValueError(f"invalid evaluation path for {case_id}")
        gold = _validate_gold(case)
        row = by_id.get(case_id)
        if row is None:
            status, issues, repair, actual = "not_run", ["missing_case"], False, []
        else:
            status, issues, repair = (
                row.get("ledger_status"),
                row.get("issue_codes"),
                row.get("repair_used"),
            )
            if "max_atomic_excerpt_units" in row:
                raise ValueError(
                    "retired max_atomic_excerpt_units; supply model ledger status and issues"
                )
            if status not in {"complete", "needs_review", "not_run", "failed"}:
                raise ValueError(f"invalid ledger status for {case_id}")
            if not isinstance(issues, list) or any(not isinstance(code, str) for code in issues):
                raise ValueError(f"invalid issue codes for {case_id}")
            if type(repair) is not bool:
                raise ValueError(f"invalid repair flag for {case_id}")
            actual = _validate_actual(case, row)
        matched, extra = _match(gold, actual)
        binding = {
            index: _binding_result(
                item,
                actual[matched[index]],
                gold,
                actual,
                matched,
                explicit_wire=row is not None and row.get("planner_payload_version") == "3",
            )
            for index, item in enumerate(gold)
            if index in matched
        }
        covered = {
            index
            for index in matched
            if binding[index] in {"passed", "not_applicable", "unscorable"}
        }
        missing = [item for index, item in enumerate(gold) if index not in covered]
        duplicates = [
            actual[index]
            for index in extra
            if any(_choice_match(item, actual[index]) for item in gold)
        ]
        invented = [actual[index] for index in extra if actual[index] not in duplicates]
        blocking = [
            code
            for code in issues
            if code in BLOCKING_PLANNER_ISSUES or code not in ADVISORY_ISSUES
        ]
        status_agrees = (
            (status == "complete" and not blocking)
            or (status == "needs_review" and bool(blocking))
            or status in {"not_run", "failed"}
        )
        effective = status == "complete" and not blocking and status_agrees and not missing
        kinds = sorted({item["kind"] for item in gold})
        recall = {
            kind: {
                "matched": sum(
                    index in covered for index, item in enumerate(gold) if item["kind"] == kind
                ),
                "total": sum(item["kind"] == kind for item in gold),
            }
            for kind in kinds
        }
        for value in recall.values():
            value["recall"] = value["matched"] / value["total"]
        output.append(
            {
                "id": case_id,
                "evaluation_path": evaluation_path,
                "comparison_eligible": evaluation_path == "qwen_path",
                "comparison_invalid_reason": (
                    "missing qwen_call_count on Qwen-path row"
                    if evaluation_path == "qwen_path"
                    and (row is None or "qwen_call_count" not in row)
                    else "invalid qwen_call_count on Qwen-path row"
                    if evaluation_path == "qwen_path"
                    and (type(row["qwen_call_count"]) is not int or row["qwen_call_count"] < 0)
                    else None
                ),
                "complete_without_qwen": status == "complete"
                and row is not None
                and row.get("qwen_call_count") == 0,
                "ledger_status": status,
                "issue_codes": issues,
                "blocking_issue_codes": blocking,
                "status_agrees_with_issues": status_agrees,
                "repair_used": repair,
                "gold_mandatory_recall_by_kind": recall,
                "missing_gold": missing,
                "binding_results": {gold[index]["id"]: result for index, result in binding.items()},
                "unscorable_bindings": [
                    gold[index]["id"] for index, result in binding.items() if result == "unscorable"
                ],
                "omitted_negation": sum(item["kind"] == "negative" for item in missing),
                "omitted_count": sum(item["kind"] == "count" for item in missing),
                "omitted_relation": sum(item["kind"] == "relation" for item in missing),
                "duplicate_requirements": duplicates,
                "invented_requirements": invented,
                "duplicate_count": len(duplicates),
                "invented_count": len(invented),
                "complete_but_omits_gold": status == "complete" and bool(missing),
                "effective_complete": effective,
                "strict_complete": effective and not invented and not duplicates,
            }
        )
    unknown = set(by_id) - seen_ids
    if unknown:
        raise ValueError(f"run contains unknown cases: {', '.join(sorted(unknown))}")
    comparison = [case for case in output if case["comparison_eligible"]]
    deterministic = [case for case in output if not case["comparison_eligible"]]

    def summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
        effective_count = sum(case["effective_complete"] for case in cases)
        return {
            "effective_complete_cases": effective_count,
            "strict_complete_cases": sum(case["strict_complete"] for case in cases),
            "total_cases": len(cases),
            "effective_complete_rate": effective_count / len(cases) if cases else None,
            "invented_count": sum(case["invented_count"] for case in cases),
            "duplicate_count": sum(case["duplicate_count"] for case in cases),
        }

    return {
        "schema": "planner-score-wp13-v2",
        "cases": output,
        **summarize(comparison),
        "deterministic_path": summarize(deterministic),
        "all_cases": len(output),
        "comparison_valid": not any(
            case["complete_without_qwen"] or case["comparison_invalid_reason"]
            for case in comparison
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--output")
    # Segmenting a prompt needs the profile's declared kind keys (decision 589); loading the
    # profile binds them. A profile without a correction block binds nothing and is refused.
    parser.add_argument("--profile", required=True)
    arguments = parser.parse_args()
    load_runtime_settings(arguments.profile, ROOT)
    result = score(
        load_json(project_file(arguments.gold, area="gold", must_exist=True)),
        load_json(project_file(arguments.run, area="run", must_exist=True)),
    )
    encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if arguments.output:
        target = project_file(arguments.output, area="output", must_exist=False)
        with target.open("x", encoding="utf-8") as handle:
            handle.write(encoded)
    else:
        print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
