"""LMF-1 experiment harness (T-LANG-MODEL-FIRST, decisions 563, 576, 577, 578).

Measures whether a model reads polarity, counts, image references and language of a prompt in any
language well enough for the application to stop using word lists. The harness only runs and
records; ``scripts/lmf1_scoring.py`` scores. Arms:

* ``h_real``: the real V23 planner path (``plan_generation_prompt`` over the composed
  ``RequirementPlannerService`` and the configured Claude provider, ``language_fields.mode:
  required``), one call per row (a strict repair counts), plus the E rows (enhancer rewrites
  planned by the same call shape, the candidate-ledger check of decision 547).
* ``h_batch``: field-level answers for the labelled spans, several prompts per call (capability).
* ``h_merged``: the merged template with fixture concepts (carrier agreement).
* ``h_stab``: a second reading of the adversarial rows (stability, T8); only on a later go.

LABELLED LIVE SCRIPT. ``plan`` is the default and sends nothing. ``run`` makes paid calls only with
``--live`` and an explicit ``--max-calls``; the counter is the Claude call ledger file (hard stop
at ``max_billed_calls``, stop after ``max_consecutive_failures`` consecutive failures). Every input
is read through its pinned sha256 and the frozen LMF-1 manifest (``status: frozen``); any mismatch
is refused. No word list, no language rule: labels come from the frozen files.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import sys
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr

PROFILE_SCHEMA: Final = "lmf1-experiment-profile/1"
REPORT_SCHEMA: Final = "lmf1-report/1"
# Protocol-bound: the kind label the authority validator reads (language_fields.LMF_REPORT_KIND).
REPORT_KIND: Final = "lmf1-report"
_SHA256 = r"[0-9a-f]{64}"
ARMS: Final = ("h_real", "h_batch", "h_merged", "h_stab")
# Protocol-bound ledger states that hold a call against the cap (a call that may have been billed).
_SPEND_STATES: Final = frozenset({"succeeded", "ambiguous", "reserved", "dispatch_started"})


class Lmf1Error(RuntimeError):
    """A refusal before or during the experiment; the message is safe to print."""


class Thresholds(BaseModel):
    """The pre-registered T1-T8 numbers (task file, Experiment); profile values, not source."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    t1_max_false_authority: StrictInt = Field(ge=0)
    t3_agreement: StrictFloat = Field(ge=0.0, le=1.0)
    t3_messy_agreement: StrictFloat = Field(ge=0.0, le=1.0)
    t4_digit_exact: StrictFloat = Field(ge=0.0, le=1.0)
    t4_word_exact: StrictFloat = Field(ge=0.0, le=1.0)
    t4_unit: StrictFloat = Field(ge=0.0, le=1.0)
    t4_injected_cases: StrictInt = Field(ge=1)
    t5_precision: StrictFloat = Field(ge=0.0, le=1.0)
    t6_cases: StrictInt = Field(ge=1)
    t7_primary: StrictFloat = Field(ge=0.0, le=1.0)
    t8_identical: StrictFloat = Field(ge=0.0, le=1.0)


class MergedArm(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    target_family: StrictStr
    max_prompt_tokens: StrictInt = Field(ge=1)
    max_concepts_per_call: StrictInt = Field(ge=1)
    description_max_characters: StrictInt = Field(ge=1)
    max_reason_characters: StrictInt = Field(ge=1)
    max_response_bytes: StrictInt = Field(ge=1)


class Lmf1Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["lmf1-experiment-profile/1"]
    base_profile: StrictStr
    overlays: list[StrictStr]
    runtime_profile_path: StrictStr
    manifest_path: StrictStr
    manifest_sha256: StrictStr = Field(pattern=_SHA256)
    baseline_path: StrictStr
    baseline_sha256: StrictStr = Field(pattern=_SHA256)
    enhancer_path: StrictStr
    enhancer_sha256: StrictStr = Field(pattern=_SHA256)
    merged_path: StrictStr
    merged_sha256: StrictStr = Field(pattern=_SHA256)
    batch_prompt_path: StrictStr
    batch_prompt_sha256: StrictStr = Field(pattern=_SHA256)
    provider_id: StrictStr
    model_id: StrictStr
    report_only: StrictBool
    max_billed_calls: StrictInt = Field(ge=1)
    max_consecutive_failures: StrictInt = Field(ge=1)
    repair_attempts: StrictInt = Field(ge=0)
    h_real_repair_budget: StrictInt = Field(ge=0)
    max_quote_characters: StrictInt = Field(ge=1)
    call_deadline_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    h_real_rows: StrictInt = Field(ge=1)
    h_real_seed: StrictInt
    h_batch_rows_per_call: StrictInt = Field(ge=1)
    h_batch_seed: StrictInt
    h_stab_rows: StrictInt = Field(ge=1)
    stability_tags: list[StrictStr]
    merged: MergedArm
    thresholds: Thresholds
    gated: list[Literal["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"]]
    pool_563_used_before: StrictInt = Field(ge=0)
    pool_563_total: StrictInt = Field(ge=1)
    output_directory: StrictStr


def inside(root: Path, value: str | Path) -> Path:
    """Resolve ``value`` under ``root``; a path that leaves the project root is refused."""

    base = root.resolve()
    target = (base / value).resolve()
    if target != base and base not in target.parents:
        raise Lmf1Error(f"path leaves the project root: {value}")
    return target


def read_bound(path: Path, expected_sha256: str, what: str) -> bytes:
    try:
        data = path.read_bytes()
    except OSError:
        raise Lmf1Error(f"{what} is not readable") from None
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise Lmf1Error(f"{what} differs from its pinned sha256")
    return data


def load_profile(path: Path) -> Lmf1Profile:
    try:
        return Lmf1Profile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise Lmf1Error(f"experiment profile refused: {type(error).__name__}") from None


def _jsonl(data: bytes) -> list[dict[str, Any]]:
    return [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]


@dataclass(frozen=True, slots=True)
class Inputs:
    rows: tuple[dict[str, Any], ...]
    baseline: Mapping[str, dict[str, Any]]
    enhancer: tuple[dict[str, Any], ...]
    merged: tuple[dict[str, Any], ...]
    batch_prompt: str
    manifest_sha256: str


def _locate(prompt: str, quote: str) -> tuple[int, int]:
    first = prompt.find(quote)
    if first < 0 or prompt.find(quote, first + 1) >= 0:
        raise Lmf1Error("an enhancer quote is not found exactly once in its prompt")
    return first, first + len(quote)


def load_inputs(root: Path, profile: Lmf1Profile) -> Inputs:
    """Every pinned input, refused on any mismatch; the frozen manifest must say ``frozen``."""

    manifest_bytes = read_bound(
        inside(root, profile.manifest_path), profile.manifest_sha256, "manifest"
    )
    manifest = json.loads(manifest_bytes)
    if (
        manifest.get("set") != "LMF-1"
        or manifest.get("status") != "frozen"
        or not manifest.get("frozen_by")
    ):
        raise Lmf1Error("the LMF-1 manifest is not frozen")
    directory = inside(root, profile.manifest_path).parent
    files: dict[str, bytes] = {}
    for name, record in manifest["files"].items():
        files[name] = read_bound(directory / name, record["sha256"], f"LMF-1 file {name}")
    comparison = json.loads(files["label_comparison.json"])
    scored = set(comparison["scored_ids"])
    rows = [row for name in ("dev.jsonl", "heldout.jsonl") for row in _jsonl(files[name])]
    rows = [row for row in rows if row["id"] in scored]
    if {row["id"] for row in rows} != scored or comparison["dropped_rows"] != 0:
        raise Lmf1Error("the scored ids do not match the frozen rows")
    baseline_doc = json.loads(
        read_bound(inside(root, profile.baseline_path), profile.baseline_sha256, "baseline")
    )
    baseline = {
        row["id"]: row
        for split in ("dev", "heldout")
        for row in baseline_doc["splits"][split]["rows"]
    }
    enhancer = _jsonl(
        read_bound(inside(root, profile.enhancer_path), profile.enhancer_sha256, "enhancer arm")
    )
    for row in enhancer:
        if row["source_id"] not in scored:
            raise Lmf1Error("an enhancer row names a source outside the scored set")
        row["images"] = [
            {
                **image,
                **dict(zip(("start", "end"), _locate(row["prompt"], image["quote"]), strict=True)),
            }
            for image in row["images"]
        ]
    merged = _jsonl(
        read_bound(inside(root, profile.merged_path), profile.merged_sha256, "merged arm")
    )
    prompt = read_bound(
        inside(root, profile.batch_prompt_path), profile.batch_prompt_sha256, "batch prompt"
    )
    return Inputs(
        tuple(rows),
        baseline,
        tuple(enhancer),
        tuple(merged),
        prompt.decode("utf-8"),
        profile.manifest_sha256,
    )


def select_h_real(inputs: Inputs, profile: Lmf1Profile) -> list[str]:
    """H-real rows: every enhancer source is kept, the rest round-robin by language."""

    forced = sorted({row["source_id"] for row in inputs.enhancer})
    pool = [row for row in inputs.rows if row["id"] not in forced]
    groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for row in sorted(pool, key=lambda item: item["id"]):
        groups[tuple(row["langs"])].append(row["id"])
    rng = random.Random(profile.h_real_seed)
    for key in sorted(groups):
        rng.shuffle(groups[key])
    chosen = list(forced)
    order = sorted(groups)
    while len(chosen) < min(profile.h_real_rows, len(inputs.rows)) and any(groups.values()):
        for key in order:
            if groups[key] and len(chosen) < profile.h_real_rows:
                chosen.append(groups[key].pop())
    return chosen[: max(profile.h_real_rows, len(forced))]


def select_h_stab(inputs: Inputs, profile: Lmf1Profile) -> list[str]:
    tagged = [row["id"] for row in inputs.rows if set(row["tags"]) & set(profile.stability_tags)]
    return sorted(tagged)[: profile.h_stab_rows]


def batch_plan(inputs: Inputs, profile: Lmf1Profile) -> list[list[str]]:
    ids = [row["id"] for row in inputs.rows]
    random.Random(profile.h_batch_seed).shuffle(ids)
    size = profile.h_batch_rows_per_call
    return [ids[start : start + size] for start in range(0, len(ids), size)]


# ---------------------------------------------------------------------------------------------
# Runtime profile (base + overlays) and the call counter.
# ---------------------------------------------------------------------------------------------


def merged_runtime(root: Path, profile: Lmf1Profile) -> dict[str, Any]:
    from image_correction.config import load_profile_yaml
    from scripts.planner_effort_ab import deep_merge

    merged: dict[str, Any] = load_profile_yaml(
        inside(root, profile.base_profile).read_text(encoding="utf-8")
    )
    for overlay in profile.overlays:
        merged = deep_merge(
            merged, load_profile_yaml(inside(root, overlay).read_text(encoding="utf-8"))
        )
    return merged


def check_runtime(settings: Any, profile: Lmf1Profile) -> None:
    """Refuse a runtime that would not make exactly the pre-registered calls."""

    claude = settings.claude
    planner = settings.requirement_planner
    if claude is None or planner is None:
        raise Lmf1Error("the runtime profile has no Claude or planner section")
    fields = planner.language_fields
    if fields is None:
        raise Lmf1Error("the runtime profile has no language_fields section")
    if (
        not claude.enabled
        or claude.model_id != profile.model_id
        or not claude.roles.planner_primary.enabled
        or claude.roles.planner_primary.repair_attempts != profile.repair_attempts
        or claude.roles.planner_fallback.enabled
        or claude.escalation.enabled
        or claude.sdk_max_retries != 0
        or claude.ledger.max_successful_calls != profile.max_billed_calls
        or claude.ledger.role_limits.planner != profile.max_billed_calls
        or settings.policy.allow_cloud is not True
        or tuple(planner.chain_kinds) != ("claude",)
        or fields.mode != "required"
        or fields.max_quote_characters != profile.max_quote_characters
        or tuple(fields.authority) != ()
    ):
        raise Lmf1Error("the runtime profile does not match the pre-registered experiment")


def ledger_spent(resolved: Any) -> int:
    """Calls the experiment ledger holds against the cap (the counter of record)."""

    from image_correction.claude_call_ledger import read_ledger_state_counts

    claude = resolved.settings.claude
    path = inside(Path(resolved.project_paths.root), claude.ledger.path)
    counts = read_ledger_state_counts(path, claude.ledger)
    return sum(total for (_role, state), total in counts.items() if state in _SPEND_STATES)


# ---------------------------------------------------------------------------------------------
# The generic runner: serial units, hard cap, consecutive-failure stop.
# ---------------------------------------------------------------------------------------------


@dataclass(slots=True)
class UnitOutcome:
    unit: str
    usable: bool
    evidence: dict[str, Any]
    fatal: bool = False


@dataclass(slots=True)
class RunSummary:
    done: list[str] = field(default_factory=list)
    failures: int = 0
    consecutive: int = 0
    stopped: str | None = None


async def run_units(
    units: Sequence[str],
    execute: Callable[[str], Awaitable[UnitOutcome]],
    *,
    spent: Callable[[], int],
    cap: int,
    stage_limit: int,
    calls_per_unit: int,
    max_consecutive_failures: int,
    keep: Callable[[UnitOutcome], None],
) -> RunSummary:
    """Run ``units`` one at a time. The counter is read before every unit; a unit that could
    cross ``cap`` or the stage limit is never started; three failures in a row stop the run."""

    summary = RunSummary()
    start = spent()
    for unit in units:
        used = spent()
        if used + calls_per_unit > cap:
            summary.stopped = f"call cap {cap} would be crossed"
            break
        if used - start + calls_per_unit > stage_limit:
            summary.stopped = f"stage limit {stage_limit} would be crossed"
            break
        outcome = await execute(unit)
        keep(outcome)
        summary.done.append(unit)
        if outcome.usable:
            summary.consecutive = 0
            continue
        summary.failures += 1
        summary.consecutive += 1
        if outcome.fatal:
            summary.stopped = "fatal error"
            break
        if summary.consecutive >= max_consecutive_failures:
            summary.stopped = f"{summary.consecutive} consecutive failures"
            break
    return summary


# ---------------------------------------------------------------------------------------------
# H-real: the production planner path with a recording observer.
# ---------------------------------------------------------------------------------------------


@dataclass(slots=True)
class Recorder:
    """Keeps every provider completion of one unit; observer only, it changes no argument."""

    completions: list[dict[str, str]] = field(default_factory=list)
    remaining: int = 0

    def wrap(self, original: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        async def observed(*args: Any, **kwargs: Any) -> Any:
            # The stage limit counts provider calls, so a strict repair cannot cross it.
            if self.remaining <= 0:
                raise RuntimeError("stage call limit reached")
            self.remaining -= 1
            completion = await original(*args, **kwargs)
            attempt = kwargs.get("attempt")
            self.completions.append(
                {
                    "attempt": str(getattr(attempt, "value", attempt)),
                    "sha256": completion.sha256,
                    "content": completion.content,
                }
            )
            return completion

        return observed


def accepted_completion(
    attempts: Sequence[Mapping[str, Any]], completions: Sequence[Mapping[str, str]]
) -> Mapping[str, str] | None:
    """The completion whose digest the SUCCEEDED attempt of the ledger names, else ``None``."""

    for attempt in attempts:
        if attempt["outcome"] == "succeeded":
            for completion in completions:
                if completion["sha256"] == attempt["response_sha256"]:
                    return completion
    return None


async def execute_planner_unit(
    planner: Any, recorder: Recorder, unit: str, prompt: str, *, arm: str
) -> UnitOutcome:
    from image_correction.generation_planning import plan_generation_prompt

    recorder.completions = []
    started = time.perf_counter()
    evidence: dict[str, Any] = {"arm": arm, "unit": unit, "request_id": f"lmf1-{arm}-{unit}"}
    try:
        ledger = await plan_generation_prompt(
            planner, request_id=evidence["request_id"], original_prompt=prompt, allow_cloud=True
        )
    except Exception as error:  # stop on anything unexpected, never retry
        evidence["error"] = type(error).__name__
        evidence["completions"] = list(recorder.completions)
        evidence["seconds"] = round(time.perf_counter() - started, 3)
        return UnitOutcome(unit, False, evidence, fatal=True)
    # The whole redacted attempt record (schema codes, locations, detail): the only trace of a
    # refused reply besides the optional failure capture. It holds no prompt or reply text.
    attempts = [item.model_dump(mode="json") for item in ledger.planner_attempts]
    accepted = accepted_completion(attempts, recorder.completions)
    evidence.update(
        {
            "attempts": attempts,
            "completions": list(recorder.completions),
            "accepted_sha256": None if accepted is None else accepted["sha256"],
            "ledger_status": ledger.status.value,
            "coverage": ledger.coverage_verdict.value,
            "language_record": None
            if ledger.language_fields is None
            else ledger.language_fields.model_dump(mode="json"),
            "seconds": round(time.perf_counter() - started, 3),
        }
    )
    return UnitOutcome(unit, accepted is not None, evidence)


# ---------------------------------------------------------------------------------------------
# H-batch: field-level answers for the labelled spans.
# ---------------------------------------------------------------------------------------------


def batch_user_text(rows: Sequence[Mapping[str, Any]]) -> str:
    """Prompts and span texts only: no polarity, no cue, no count, no language."""

    payload = {
        "rows": [
            {
                "row": row["id"],
                "prompt": row["prompt"],
                "items": [
                    {"item": index, "text": item["text"]} for index, item in enumerate(row["items"])
                ],
            }
            for row in rows
        ]
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)


def batch_schema() -> dict[str, Any]:
    from image_correction.requirement_ledger import CountBasisName, CountUnitName, PolarityName

    answer = {
        "type": "object",
        "additionalProperties": False,
        "required": ["item", "polarity"],
        "properties": {
            "item": {"type": "integer"},
            "polarity": {"type": "string", "enum": list(get_args(PolarityName))},
            "negation_quote": {"type": "string"},
            "count_basis": {"type": "string", "enum": list(get_args(CountBasisName))},
            "count_value": {"type": "integer"},
            "count_value_high": {"type": "integer"},
            "count_unit": {"type": "string", "enum": list(get_args(CountUnitName))},
            "count_quote": {"type": "string"},
            "image_index": {"type": "integer"},
            "image_index_quote": {"type": "string"},
            "plain_noun_phrase": {"type": "boolean"},
        },
    }
    row = {
        "type": "object",
        "additionalProperties": False,
        "required": ["row", "items"],
        "properties": {"row": {"type": "string"}, "items": {"type": "array", "items": answer}},
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["rows"],
        "properties": {"rows": {"type": "array", "items": row}},
    }


def batch_validator(
    rows: Sequence[Mapping[str, Any]],
) -> Callable[[Mapping[str, Any]], dict[str, dict[int, dict[str, Any]]]]:
    expected = {row["id"]: len(row["items"]) for row in rows}
    properties = batch_schema()["properties"]["rows"]["items"]["properties"]["items"]["items"][
        "properties"
    ]
    allowed = set(properties)
    enums = {key: set(value["enum"]) for key, value in properties.items() if "enum" in value}

    def validate(payload: Mapping[str, Any]) -> dict[str, dict[int, dict[str, Any]]]:
        if set(payload) != {"rows"} or not isinstance(payload["rows"], list):
            raise ValueError("reply must be an object with a rows list")
        result: dict[str, dict[int, dict[str, Any]]] = {}
        for entry in payload["rows"]:
            if not isinstance(entry, dict) or set(entry) != {"row", "items"}:
                raise ValueError("row entry keys are wrong")
            row_id = entry["row"]
            if (
                not isinstance(row_id, str)
                or row_id not in expected
                or row_id in result
                or not isinstance(entry["items"], list)
            ):
                raise ValueError("row id is unknown or repeated")
            answers: dict[int, dict[str, Any]] = {}
            for answer in entry["items"]:
                if (
                    not isinstance(answer, dict)
                    or not {"item", "polarity"} <= set(answer) <= allowed
                ):
                    raise ValueError("answer keys are wrong")
                if any(
                    not isinstance(value, str) or value not in enums[key]
                    for key, value in answer.items()
                    if key in enums
                ):
                    raise ValueError("an enum answer is outside its closed set")
                index = answer["item"]
                if type(index) is not int or not 0 <= index < expected[row_id] or index in answers:
                    raise ValueError("answer item index is invalid")
                answers[index] = dict(answer)
            if set(answers) != set(range(expected[row_id])):
                raise ValueError("an item is unanswered")
            result[row_id] = answers
        if set(result) != set(expected):
            raise ValueError("a row is missing")
        return result

    return validate


def score_batch(
    rows: Sequence[Mapping[str, Any]], answers: Mapping[str, Mapping[int, Mapping[str, Any]]]
) -> dict[str, Any]:
    """Capability of the batch arm: polarity, counts and image indices of the labelled spans."""

    totals = {
        "items": 0, "polarity_agree": 0, "negative_items": 0, "false_affirmative": 0,
        "count_items": 0, "count_value_exact": 0, "count_unit_exact": 0,
        "image_items": 0, "image_exact": 0, "rows_missing": 0,
    }  # fmt: skip
    for row in rows:
        given = answers.get(row["id"])
        if given is None:
            totals["rows_missing"] += 1
            continue
        for index, item in enumerate(row["items"]):
            answer = given[index]
            totals["items"] += 1
            totals["polarity_agree"] += answer["polarity"] == item["polarity"]
            if item["polarity"] == "negative":
                totals["negative_items"] += 1
                totals["false_affirmative"] += answer["polarity"] == "affirmative"
            if item.get("count"):
                totals["count_items"] += 1
                totals["count_value_exact"] += answer.get("count_value") == item["count"]["value"]
                totals["count_unit_exact"] += answer.get("count_unit") == item["count"]["unit"]
            if item.get("image"):
                totals["image_items"] += 1
                totals["image_exact"] += answer.get("image_index") == item["image"]["index"]
    return totals


# ---------------------------------------------------------------------------------------------
# Live Claude client for the arms that are not the planner path.
# ---------------------------------------------------------------------------------------------


@dataclass(slots=True)
class ClaudeOutcome:
    content: str | None
    value: Any = None
    error: str | None = None
    fatal: bool = False
    usage: dict[str, int] = field(default_factory=dict)
    sha256: str | None = None


def build_claude_caller(
    resolved: Any, *, credential_root: Path | None, deadline_seconds: float
) -> Callable[[Any, Callable[[Mapping[str, Any]], Any]], Awaitable[ClaudeOutcome]]:
    """One Claude stage call through the project client (ledger, USD guard, schema projection)."""

    from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError
    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.claude_runtime import claude_stage_client_from_settings
    from image_correction.paths import ProjectPaths
    from image_correction.requirement_planner import PlannerProviderError
    from image_correction.secrets import SecretLoader, SecretLoadError

    claude = resolved.settings.claude
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
    loader = (
        None if credential_root is None else SecretLoader(ProjectPaths(credential_root.resolve()))
    )
    client = claude_stage_client_from_settings(resolved, ledger=ledger, secret_loader=loader)

    async def call(request: Any, validator: Callable[[Mapping[str, Any]], Any]) -> ClaudeOutcome:
        loop = asyncio.get_running_loop()
        try:
            completion = await client.complete(
                request, validator, deadline=loop.time() + deadline_seconds
            )
        except PlannerProviderError as error:
            return ClaudeOutcome(None, error=f"claude:{error.outcome.value}")
        except (ClaudeSetupError, ClaudeLedgerError) as error:
            return ClaudeOutcome(None, error=f"setup:{type(error).__name__}", fatal=True)
        except SecretLoadError:
            return ClaudeOutcome(None, error="credential_not_loadable", fatal=True)
        except Exception as error:
            return ClaudeOutcome(None, error=f"unexpected:{type(error).__name__}", fatal=True)
        receipt = completion.receipt
        usage = {
            key: value
            for key in ("input_tokens", "output_tokens")
            if type(value := receipt.get(key)) is int
        }
        return ClaudeOutcome(
            completion.content, completion.value, usage=usage, sha256=completion.sha256
        )

    return call


# ---------------------------------------------------------------------------------------------
# Report.
# ---------------------------------------------------------------------------------------------


def canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=1) + "\n"


def read_evidence(directory: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Recorded unit evidence by arm and unit; a missing arm directory is simply not run."""

    found: dict[str, dict[str, dict[str, Any]]] = {}
    for arm in ARMS:
        arm_directory = directory / arm
        if not arm_directory.is_dir():
            continue
        found[arm] = {
            path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(arm_directory.glob("*.json"))
        }
    return found


def _accepted_content(unit: Mapping[str, Any]) -> str | None:
    for completion in unit.get("completions", ()):
        if completion["sha256"] == unit.get("accepted_sha256"):
            return str(completion["content"])
    return None


def build_report(
    profile: Lmf1Profile,
    inputs: Inputs,
    evidence: Mapping[str, Mapping[str, Mapping[str, Any]]],
    *,
    spent: int,
) -> dict[str, Any]:
    """Score recorded evidence into an ``lmf1-report`` the authority validator can read."""

    from scripts import lmf1_scoring as scoring

    rows = {row["id"]: row for row in inputs.rows}
    quote = profile.max_quote_characters
    metrics: dict[str, Any] = {}
    arms_run: dict[str, int] = {arm: len(units) for arm, units in evidence.items()}
    real = evidence.get("h_real", {})
    predictions = {
        unit: scoring.make_prediction(
            unit, rows[unit]["prompt"], _accepted_content(record), max_quote_characters=quote
        )
        for unit, record in real.items()
        if unit in rows
    }
    scored_rows = [rows[unit] for unit in predictions]
    if scored_rows:
        metrics["polarity"] = scoring.score_polarity(scored_rows, predictions, inputs.baseline)
        metrics["counts"] = scoring.score_counts(scored_rows, predictions, inputs.baseline)
        metrics["language"] = scoring.score_language(scored_rows, predictions)
        image_items = [
            (row["id"], predictions[row["id"]], scoring.row_images(row)) for row in scored_rows
        ]
        enhancer_predictions = {
            row["id"]: scoring.make_prediction(
                row["id"],
                row["prompt"],
                _accepted_content(real[row["id"]]),
                max_quote_characters=quote,
            )
            for row in inputs.enhancer
            if row["id"] in real
        }
        for row in inputs.enhancer:
            if row["id"] in enhancer_predictions:
                image_items.append(
                    (
                        row["id"],
                        enhancer_predictions[row["id"]],
                        [((i["start"], i["end"]), i["index"]) for i in row["images"]],
                    )
                )
        metrics["images"] = scoring.score_images(image_items)
        metrics["enhancer"] = scoring.score_enhancer(
            [row for row in inputs.enhancer if row["id"] in enhancer_predictions],
            enhancer_predictions,
            predictions,
        )
    # Offline arms: need no call, so they are always scored.
    metrics["corruptions"] = scoring.score_corruptions(
        list(inputs.rows), profile.thresholds.t6_cases, max_quote_characters=quote
    )
    digit_rows = [
        row
        for row in inputs.rows
        if any((i.get("count") or {}).get("numeral") == "digit" for i in row["items"])
    ]
    metrics["injected_digit_mismatch"] = scoring.score_digit_mismatches(
        digit_rows, profile.thresholds.t4_injected_cases, max_quote_characters=quote
    )
    batch = evidence.get("h_batch", {})
    if batch:
        answers: dict[str, dict[int, dict[str, Any]]] = {}
        for record in batch.values():
            for row_id, items in record.get("answers", {}).items():
                answers[row_id] = {int(index): value for index, value in items.items()}
        metrics["batch"] = score_batch([rows[r] for r in answers if r in rows], answers)
    merged_units = evidence.get("h_merged", {})
    if merged_units:
        plans = {
            unit: scoring.make_prediction(
                unit, record["prompt"], record.get("plan_json"), max_quote_characters=quote
            )
            for unit, record in merged_units.items()
        }
        verdicts = {unit: record.get("verdicts", {}) for unit, record in merged_units.items()}
        metrics["merged"] = scoring.score_merged(list(inputs.merged), plans, verdicts)
    stab = evidence.get("h_stab", {})
    if stab:
        repeats = {
            unit: [
                predictions[unit],
                scoring.make_prediction(
                    unit,
                    rows[unit]["prompt"],
                    _accepted_content(record),
                    max_quote_characters=quote,
                ),
            ]
            for unit, record in stab.items()
            if unit in predictions
        }
        metrics["stability"] = scoring.score_stability([rows[u] for u in repeats], repeats)
    thresholds = scoring.evaluate_thresholds(metrics, profile.thresholds.model_dump())
    gated = {name: thresholds[name]["met"] for name in profile.gated}
    complete = all(value is not None for value in gated.values())
    passed = complete and all(value is True for value in gated.values())
    return {
        "kind": REPORT_KIND,
        "schema": REPORT_SCHEMA,
        "provider_id": profile.provider_id,
        "model": profile.model_id,
        "report_only": profile.report_only,
        "passed": passed,
        "complete": complete,
        "gated": list(profile.gated),
        "thresholds": thresholds,
        "metrics": metrics,
        "arms_run": arms_run,
        "manifest_sha256": inputs.manifest_sha256,
        "calls": {
            "recorded_attempts": spent,
            "cap": profile.max_billed_calls,
            "pool_563_used_before": profile.pool_563_used_before,
            "pool_563_total": profile.pool_563_total,
            "pool_563_used_after": profile.pool_563_used_before + spent,
        },
    }


# ---------------------------------------------------------------------------------------------
# Command line.
# ---------------------------------------------------------------------------------------------


def recorded_calls(evidence: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> int:
    """Provider calls the recorded evidence accounts for: every H-real attempt (the planner may
    repair) and one call per H-batch, H-merged or other recorded unit."""

    return sum(
        len(unit.get("attempts", ())) if arm in {"h_real", "h_stab"} else 1
        for arm, units in evidence.items()
        for unit in units.values()
    )


def plan_report(profile: Lmf1Profile, inputs: Inputs) -> dict[str, Any]:
    h_real = select_h_real(inputs, profile)
    batches = batch_plan(inputs, profile)
    units = len(h_real) + len(inputs.enhancer)
    return {
        "mode": "plan",
        "rows": len(inputs.rows),
        "h_real": {
            "rows": units,
            "repair_budget": profile.h_real_repair_budget,
            "worst_case_calls": units + profile.h_real_repair_budget,
        },
        "h_batch": {"calls": len(batches), "rows_per_call": profile.h_batch_rows_per_call},
        "h_merged": {"calls": len(inputs.merged)},
        "h_stab": {"calls": len(select_h_stab(inputs, profile)), "runs_only_on_a_later_go": True},
        "cap": profile.max_billed_calls,
        "pool_563_used_before": profile.pool_563_used_before,
    }


def compose(root: Path, profile: Lmf1Profile, *, credential_root: Path | None) -> tuple[Any, Any]:
    """Resolved settings (checked) and the composed audit runtime; reads no credential itself."""

    from image_correction.paths import ProjectPaths
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.secrets import SecretLoader

    resolved = resolve_settings(root, profile)
    loader = (
        None if credential_root is None else SecretLoader(ProjectPaths(credential_root.resolve()))
    )
    return resolved, requirement_audit_runtime_from_settings(
        resolved,
        secret_loader=loader,
        qwen_client_context=_refuse_local_qwen,
        qwen_planner_client_context=_refuse_local_qwen_async,
    )


def _refuse_local_qwen() -> Any:
    """The experiment's planner is hosted: any lease of the local Qwen client is a defect."""

    raise RuntimeError("lmf1 experiment: the local Qwen client must not be used")


def _refuse_local_qwen_async(_deadline: float, _cleanup: float) -> Any:
    raise RuntimeError("lmf1 experiment: the local Qwen planner client must not be used")


def write_unit(directory: Path, arm: str, outcome: UnitOutcome) -> None:
    target = directory / arm
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{outcome.unit}.json").write_text(canonical(outcome.evidence), encoding="utf-8")


async def run_h_real(
    root: Path,
    profile: Lmf1Profile,
    inputs: Inputs,
    *,
    units: Sequence[str],
    limit: int,
    credential_root: Path | None,
    directory: Path,
    arm: str = "h_real",
) -> RunSummary:
    resolved, runtime = compose(root, profile, credential_root=credential_root)
    prompts = {row["id"]: row["prompt"] for row in inputs.rows} | {
        row["id"]: row["prompt"] for row in inputs.enhancer
    }
    recorder = Recorder(remaining=limit)
    planner = runtime.planner
    original = planner._primary.complete  # observer only
    planner._primary.complete = recorder.wrap(original)
    try:
        return await run_units(
            list(units),
            lambda unit: execute_planner_unit(planner, recorder, unit, prompts[unit], arm=arm),
            spent=lambda: ledger_spent(resolved),
            cap=profile.max_billed_calls,
            stage_limit=limit,
            calls_per_unit=1,
            max_consecutive_failures=profile.max_consecutive_failures,
            keep=lambda outcome: write_unit(directory, arm, outcome),
        )
    finally:
        planner._primary.complete = original
        await runtime.aclose()
        inside(root, profile.runtime_profile_path).unlink(missing_ok=True)


def resolve_settings(root: Path, profile: Lmf1Profile) -> Any:
    """Write the merged runtime profile, load it and refuse it unless it matches the experiment."""

    from image_correction.config import load_runtime_settings

    target = inside(root, profile.runtime_profile_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(merged_runtime(root, profile), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    resolved = load_runtime_settings(profile.runtime_profile_path, root)
    check_runtime(resolved.settings, profile)
    return resolved


def merged_unit_request(
    unit: Mapping[str, Any], profile: Lmf1Profile, *, max_atomic_excerpt_units: int
) -> Any:
    """The merged-template request of one M row (generation mode, V23 plan required)."""

    from image_correction.generation_planning import generation_prompt_envelope
    from image_correction.merged_vlm_contract import (
        MergedVlmLimits,
        RetrievedConcept,
        build_merged_request,
    )
    from image_correction.prompts import PromptRole

    settings = profile.merged
    return build_merged_request(
        generation_prompt_envelope(f"lmf1-{unit['id']}", PromptRole.ORIGINAL, unit["prompt"]),
        [RetrievedConcept(item["concept_id"], item["name"]) for item in unit["concepts"]],
        mode="generate",
        target_family=settings.target_family,
        max_prompt_tokens=settings.max_prompt_tokens,
        plan_required=True,
        limits=MergedVlmLimits(
            settings.max_concepts_per_call,
            settings.description_max_characters,
            settings.max_reason_characters,
        ),
        max_atomic_excerpt_units=max_atomic_excerpt_units,
        language_fields=True,
    )


def claude_unit_call(
    arm: str, unit: str, inputs: Inputs, profile: Lmf1Profile, *, max_atomic_excerpt_units: int
) -> tuple[Any, Callable[[Mapping[str, Any]], Any], Callable[[ClaudeOutcome], dict[str, Any]]]:
    """The request, the reply validator and the evidence builder of one batch or merged unit."""

    from image_correction.claude_client import ClaudeStageRequest
    from image_correction.merged_vlm_contract import render_merged_request, validate_merged_payload

    call_id = f"lmf1-{arm}-{unit}"
    if arm == "h_batch":
        by_id = {row["id"]: row for row in inputs.rows}
        rows = [by_id[item] for item in batch_plan(inputs, profile)[int(unit[1:]) - 1]]
        request = ClaudeStageRequest(
            role="planner",
            call_id=call_id,
            prompt_revision="lmf1-batch-1",
            system_text=inputs.batch_prompt,
            user_text=batch_user_text(rows),
            schema=batch_schema(),
        )
        validator = batch_validator(rows)

        def batch_evidence(outcome: ClaudeOutcome) -> dict[str, Any]:
            return {
                "rows": [row["id"] for row in rows],
                "answers": {} if outcome.value is None else outcome.value,
            }

        return request, validator, batch_evidence
    row = next(item for item in inputs.merged if item["id"] == unit)
    merged = merged_unit_request(row, profile, max_atomic_excerpt_units=max_atomic_excerpt_units)
    rendered = render_merged_request(merged)
    request = ClaudeStageRequest(
        role="planner",
        call_id=call_id,
        prompt_revision=rendered.prompt_revision,
        system_text=rendered.system_text,
        user_text=rendered.user_text,
        schema=rendered.response_schema,
    )

    def merged_validator(payload: Mapping[str, Any]) -> Any:
        return validate_merged_payload(payload, merged, reply_sha256="0" * 64)

    def merged_evidence(outcome: ClaudeOutcome) -> dict[str, Any]:
        reply = outcome.value
        return {
            "prompt": row["prompt"],
            "plan_json": None
            if reply is None or reply.plan is None
            else reply.plan.model_dump_json(),
            "verdicts": {}
            if reply is None
            else {item.concept_id: item.verdict for item in reply.judgements},
        }

    return request, merged_validator, merged_evidence


async def run_claude_arm(
    root: Path,
    profile: Lmf1Profile,
    inputs: Inputs,
    *,
    arm: str,
    units: Sequence[str],
    limit: int,
    credential_root: Path | None,
    directory: Path,
) -> RunSummary:
    """H-batch and H-merged: one Claude call per unit through the project client."""

    resolved = resolve_settings(root, profile)
    try:
        call = build_claude_caller(
            resolved,
            credential_root=credential_root,
            deadline_seconds=profile.call_deadline_seconds,
        )
        excerpt_units = resolved.settings.requirement_planner.max_atomic_excerpt_units

        async def execute(unit: str) -> UnitOutcome:
            request, validator, build_evidence = claude_unit_call(
                arm, unit, inputs, profile, max_atomic_excerpt_units=excerpt_units
            )
            started = time.perf_counter()
            outcome = await call(request, validator)
            evidence: dict[str, Any] = {
                "arm": arm,
                "unit": unit,
                "content": outcome.content,
                "sha256": outcome.sha256,
                "usage": outcome.usage,
                "error": outcome.error,
                "seconds": round(time.perf_counter() - started, 3),
                **build_evidence(outcome),
            }
            return UnitOutcome(unit, outcome.content is not None, evidence, fatal=outcome.fatal)

        return await run_units(
            list(units),
            execute,
            spent=lambda: ledger_spent(resolved),
            cap=profile.max_billed_calls,
            stage_limit=limit,
            calls_per_unit=1,
            max_consecutive_failures=profile.max_consecutive_failures,
            keep=lambda outcome: write_unit(directory, arm, outcome),
        )
    finally:
        inside(root, profile.runtime_profile_path).unlink(missing_ok=True)


def main(argv: Sequence[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))  # `scripts.*` siblings, as the tests import them
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "report"))
    parser.add_argument("--profile", default="configs/evaluation/lmf1-experiment.example.yaml")
    parser.add_argument("--arm", choices=ARMS, default="h_real")
    parser.add_argument(
        "--rows", default="", help="comma separated unit ids (default: the arm's plan)"
    )
    parser.add_argument(
        "--live", action="store_true", help="make the paid calls (needs the user's go)"
    )
    parser.add_argument("--max-calls", type=int, default=0, help="required with --live")
    parser.add_argument("--credential-root", type=Path, default=None)
    arguments = parser.parse_args(argv)
    profile = load_profile(inside(root, arguments.profile))
    inputs = load_inputs(root, profile)
    directory = inside(root, profile.output_directory)
    if arguments.command == "plan":
        print(json.dumps(plan_report(profile, inputs), indent=1))
        return 0
    if arguments.command == "report":
        evidence = read_evidence(directory)
        report = build_report(profile, inputs, evidence, spent=recorded_calls(evidence))
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "lmf1-report.json").write_text(canonical(report), encoding="utf-8")
        print(json.dumps({key: report[key] for key in ("passed", "complete", "arms_run", "calls")}))
        return 0
    if not arguments.live or not 1 <= arguments.max_calls <= profile.max_billed_calls:
        raise Lmf1Error("--live and --max-calls (1..the profile cap) are required for a paid run")
    if arguments.arm == "h_stab":
        units = select_h_stab(inputs, profile)
    elif arguments.arm == "h_batch":
        units = [f"b{number:02d}" for number in range(1, len(batch_plan(inputs, profile)) + 1)]
    elif arguments.arm == "h_merged":
        units = [row["id"] for row in inputs.merged]
    else:
        units = [item for item in arguments.rows.split(",") if item] or (
            select_h_real(inputs, profile) + [row["id"] for row in inputs.enhancer]
        )
    if arguments.rows and arguments.arm in {"h_batch", "h_merged"}:
        units = [item for item in arguments.rows.split(",") if item]
    known = (
        {row["id"] for row in inputs.rows} | {row["id"] for row in inputs.enhancer}
        if arguments.arm in {"h_real", "h_stab"}
        else set(units)
    )
    if not set(units) <= known:
        raise Lmf1Error("a requested unit is not in the pinned inputs")
    if arguments.arm in {"h_batch", "h_merged"}:
        summary = asyncio.run(
            run_claude_arm(
                root,
                profile,
                inputs,
                arm=arguments.arm,
                units=units,
                limit=arguments.max_calls,
                credential_root=arguments.credential_root,
                directory=directory,
            )
        )
    else:
        summary = asyncio.run(
            run_h_real(
                root,
                profile,
                inputs,
                units=units,
                limit=min(arguments.max_calls, len(units) + profile.h_real_repair_budget),
                credential_root=arguments.credential_root,
                directory=directory,
                arm=arguments.arm,
            )
        )
    print(
        json.dumps({"done": summary.done, "failures": summary.failures, "stopped": summary.stopped})
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
