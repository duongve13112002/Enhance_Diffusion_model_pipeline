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
from typing import Any, Final, Literal, Self, get_args

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

PROFILE_SCHEMA: Final = "lmf1-experiment-profile/1"
# Run 2 (decisions 579, 580): adds the effort-low arm and the verdict rule; run 1 keeps /1.
PROFILE_SCHEMA_V2: Final = "lmf1-experiment-profile/2"
# Run 3: the verdict rule is stated; the effort-low arm is a block or an explicit ``null``.
PROFILE_SCHEMA_V3: Final = "lmf1-experiment-profile/3"
REPORT_SCHEMA: Final = "lmf1-report/1"
# Protocol-bound: the kind label the authority validator reads (language_fields.LMF_REPORT_KIND).
REPORT_KIND: Final = "lmf1-report"
_SHA256 = r"[0-9a-f]{64}"
ARMS: Final = ("h_real", "h_batch", "h_merged", "h_stab", "h_effort")
# Arms that run the production planner path (a strict repair is one more call).
PLANNER_ARMS: Final = frozenset({"h_real", "h_stab", "h_effort"})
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


class EffortArm(BaseModel):
    """The effort-low arm (decision 580): the planner role's inference row for that arm only."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    rows: StrictInt = Field(ge=1)
    seed: StrictInt
    overlay: StrictStr
    thinking_mode: Literal["default", "adaptive", "disabled", "enabled"]
    effort: Literal["low", "medium", "high", "xhigh", "max"]


class VerdictRule(BaseModel):
    """Decision 579: a narrow miss has zero false authority and every missed gated threshold
    within ``narrow_miss_points`` percentage points of its registered rate."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    narrow_miss_points: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    narrow_miss_max_false_authority: StrictInt = Field(ge=0)


class Lmf1Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal[
        "lmf1-experiment-profile/1", "lmf1-experiment-profile/2", "lmf1-experiment-profile/3"
    ]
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
    effort_arm: EffortArm | None = None
    verdict: VerdictRule | None = None

    @model_validator(mode="before")
    @classmethod
    def run_three_states_the_effort_arm(cls, data: Any) -> Any:
        # A /3 profile writes ``effort_arm`` out (a block or null): no arm is dropped by omission.
        if (
            isinstance(data, dict)
            and data.get("schema_version") == PROFILE_SCHEMA_V3
            and "effort_arm" not in data
        ):
            raise ValueError("a /3 profile states effort_arm (a block, or null for no arm)")
        return data

    @model_validator(mode="after")
    def run_two_fields_follow_the_schema_version(self) -> Self:
        # /2 states both blocks (no hidden default); /3 states the verdict and may state no
        # effort arm; /1 has neither.
        version = self.schema_version
        if version == "lmf1-experiment-profile/1":
            valid = self.effort_arm is None and self.verdict is None
        elif version == PROFILE_SCHEMA_V2:
            valid = self.effort_arm is not None and self.verdict is not None
        else:
            valid = self.verdict is not None
        if not valid:
            raise ValueError("effort_arm and verdict do not match the profile schema version")
        return self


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
    from image_correction.config import load_profile_yaml

    try:
        return Lmf1Profile.model_validate(load_profile_yaml(path.read_text(encoding="utf-8")))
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
    """Stability units: tagged rows that are also H-real units, so each has the pair T8 compares.

    A tagged row outside H-real has no first reading to compare with and the report could only
    skip it; it is never selected. The result may hold fewer than ``h_stab_rows`` ids: the plan
    shows the shortfall and a live run refuses it (``require_full_stability``).
    """

    paired = set(select_h_real(inputs, profile))
    tagged = [
        row["id"]
        for row in inputs.rows
        if row["id"] in paired and set(row["tags"]) & set(profile.stability_tags)
    ]
    return sorted(tagged)[: profile.h_stab_rows]


def require_full_stability(units: Sequence[str], profile: Lmf1Profile) -> None:
    """Refuse a default H-stab plan that holds fewer paired units than the profile asks for."""

    if len(units) < profile.h_stab_rows:
        raise Lmf1Error(
            f"h_stab holds {len(units)} paired units, the profile asks for {profile.h_stab_rows}: "
            "lower h_stab_rows or widen H-real; T8 never shrinks silently"
        )


def select_h_effort(inputs: Inputs, profile: Lmf1Profile) -> list[str]:
    """Effort-low units: round-robin by language group over the H-real rows, so each one is also
    an H-real unit (paired prompts). Empty for a run-1 profile."""

    arm = profile.effort_arm
    if arm is None:
        return []
    by_id = {row["id"]: row for row in inputs.rows}
    groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for unit in sorted(select_h_real(inputs, profile)):
        groups[tuple(by_id[unit]["langs"])].append(unit)
    rng = random.Random(arm.seed)
    for key in sorted(groups):
        rng.shuffle(groups[key])
    chosen: list[str] = []
    while len(chosen) < arm.rows and any(groups.values()):
        for key in sorted(groups):
            if groups[key] and len(chosen) < arm.rows:
                chosen.append(groups[key].pop())
    return chosen


def batch_plan(inputs: Inputs, profile: Lmf1Profile) -> list[list[str]]:
    ids = [row["id"] for row in inputs.rows]
    random.Random(profile.h_batch_seed).shuffle(ids)
    size = profile.h_batch_rows_per_call
    return [ids[start : start + size] for start in range(0, len(ids), size)]


def registered_units(profile: Lmf1Profile, inputs: Inputs) -> dict[str, list[str]]:
    """The units every arm is registered to run (``h_effort`` only when the profile has the arm)."""

    plan = {
        "h_real": select_h_real(inputs, profile) + [row["id"] for row in inputs.enhancer],
        "h_batch": [f"b{number:02d}" for number in range(1, len(batch_plan(inputs, profile)) + 1)],
        "h_merged": [row["id"] for row in inputs.merged],
        "h_stab": select_h_stab(inputs, profile),
    }
    if profile.effort_arm is not None:
        plan["h_effort"] = select_h_effort(inputs, profile)
    return plan


def registered_count(profile: Lmf1Profile, arm: str, units: Sequence[str]) -> int:
    """The row count the profile asks for: a selection that came out shorter stays short."""

    if arm == "h_stab":
        return profile.h_stab_rows
    if arm == "h_effort" and profile.effort_arm is not None:
        return profile.effort_arm.rows
    return len(units)


def row_counts(
    profile: Lmf1Profile,
    inputs: Inputs,
    evidence: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Per arm: registered count, recorded count, the missing and the unregistered units.

    ``complete`` is true only for exactly the registered units: a short arm cannot read as done and
    an arm scored on units outside its registration is a different experiment.
    """

    counts: dict[str, dict[str, Any]] = {}
    plan = registered_units(profile, inputs)
    for arm in ARMS:
        recorded = set(evidence.get(arm, {}))
        if arm not in plan and not recorded:
            continue
        units = plan.get(arm, [])
        registered = registered_count(profile, arm, units)
        missing = sorted(set(units) - recorded)
        unregistered = sorted(recorded - set(units))
        # A lost unit has a record file but no reply: the ledger paid for it, nothing was kept.
        lost = sorted(unit for unit in recorded if evidence[arm][unit].get("lost") is True)
        counts[arm] = {
            "registered": registered,
            "recorded": len(recorded),
            "missing": missing,
            "lost": lost,
            "unregistered": unregistered,
            "complete": len(units) == registered and not missing and not lost and not unregistered,
        }
    return counts


def gated_arms(profile: Lmf1Profile) -> tuple[str, ...]:
    """The arms whose rows feed a gated threshold: H-real always, H-stab when T8 is gated."""

    return ("h_real", "h_stab") if "T8" in profile.gated else ("h_real",)


def rows_complete(counts: Mapping[str, Mapping[str, Any]], arms: Sequence[str]) -> bool:
    return all(counts.get(arm, {}).get("complete") is True for arm in arms)


# ---------------------------------------------------------------------------------------------
# Runtime profile (base + overlays) and the call counter.
# ---------------------------------------------------------------------------------------------


def merged_runtime(root: Path, profile: Lmf1Profile, *, arm: str) -> dict[str, Any]:
    """Base + overlays; the effort-low overlay is merged for the ``h_effort`` arm only."""

    from image_correction.config import load_profile_yaml
    from scripts.planner_effort_ab import deep_merge

    merged: dict[str, Any] = load_profile_yaml(
        inside(root, profile.base_profile).read_text(encoding="utf-8")
    )
    overlays = list(profile.overlays)
    if arm == "h_effort":
        if profile.effort_arm is None:
            raise Lmf1Error("this profile has no effort-low arm")
        overlays.append(profile.effort_arm.overlay)
    for overlay in overlays:
        merged = deep_merge(
            merged, load_profile_yaml(inside(root, overlay).read_text(encoding="utf-8"))
        )
    return merged


def check_runtime(settings: Any, profile: Lmf1Profile, *, arm: str) -> None:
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
    check_planner_row(claude.role_inference.planner, profile, arm)


def check_planner_row(row: Any, profile: Lmf1Profile, arm: str) -> None:
    """The effort-low arm runs on its named planner row and no other arm may run on it, so a
    mislabelled arm cannot reach a paid call (decisions 540, 580)."""

    low = profile.effort_arm
    if low is None:
        return
    is_low = (row.thinking_mode, row.effort) == (low.thinking_mode, low.effort)
    if is_low != (arm == "h_effort"):
        raise Lmf1Error("the planner inference row does not match the arm being run")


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


UNIT_RECORDED: Final = "recorded"
UNIT_LOST: Final = "lost"


@dataclass(slots=True)
class RunSummary:
    done: list[str] = field(default_factory=list)
    # Units that already had a record file (not run again) and units the ledger holds a call for
    # that have no record (reported lost, no call made).
    skipped: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=list)
    failures: int = 0
    consecutive: int = 0
    stopped: str | None = None


def lost_outcome(unit: str, arm: str, call_id_held: str) -> UnitOutcome:
    """The record of a unit whose call the ledger already holds but whose reply was never kept.

    It is not a provider failure and no call is made for it: a repeat of the id is refused before
    any request, so a retry could only overwrite a good paid reply with a failure."""

    return UnitOutcome(
        unit,
        False,
        {
            "arm": arm,
            "unit": unit,
            "lost": True,
            "lost_reason": "the ledger holds this unit's call id and no record file exists",
            "ledger_call_id": call_id_held,
        },
    )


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
    classify: Callable[[str], UnitOutcome | str | None],
) -> RunSummary:
    """Run ``units`` one at a time. The counter is read before every unit; a unit that could
    cross ``cap`` or the stage limit is never started; three failures in a row stop the run.

    ``classify`` is the resume rule: ``UNIT_RECORDED`` skips a unit that already has a record
    file, a ``UnitOutcome`` (see ``lost_outcome``) is kept as is without a call, ``None`` runs it.
    Neither of the first two touches the counter or the failure streak."""

    summary = RunSummary()
    start = spent()
    for unit in units:
        decision = classify(unit)
        if decision == UNIT_RECORDED:
            summary.skipped.append(unit)
            continue
        if isinstance(decision, UnitOutcome):
            keep(decision)
            summary.lost.append(unit)
            continue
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
        for index, item in enumerate(row["items"]):
            # A row without an answer keeps every item in the denominators and earns no agreement.
            answer = {} if given is None else given[index]
            totals["items"] += 1
            totals["polarity_agree"] += answer.get("polarity") == item["polarity"]
            if item["polarity"] == "negative":
                totals["negative_items"] += 1
                totals["false_affirmative"] += answer.get("polarity") == "affirmative"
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


def planner_arm_metrics(
    profile: Lmf1Profile, inputs: Inputs, real: Mapping[str, Mapping[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Polarity, counts, language, image and enhancer metrics of one planner arm's units (H-real
    or effort-low) and the predictions they come from; empty for an arm that did not run."""

    from scripts import lmf1_scoring as scoring

    rows = {row["id"]: row for row in inputs.rows}
    quote = profile.max_quote_characters
    metrics: dict[str, Any] = {}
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
    return metrics, predictions


def offline_metrics(profile: Lmf1Profile, inputs: Inputs) -> dict[str, Any]:
    """Arms that need no call (T6 and the injected digit mismatches): always scored."""

    from scripts import lmf1_scoring as scoring

    quote = profile.max_quote_characters
    digit_rows = [
        row
        for row in inputs.rows
        if any((i.get("count") or {}).get("numeral") == "digit" for i in row["items"])
    ]
    return {
        "corruptions": scoring.score_corruptions(
            list(inputs.rows), profile.thresholds.t6_cases, max_quote_characters=quote
        ),
        "injected_digit_mismatch": scoring.score_digit_mismatches(
            digit_rows, profile.thresholds.t4_injected_cases, max_quote_characters=quote
        ),
    }


def _percent(value: float | None) -> float | None:
    return None if value is None else value * 100.0


def _shortfall(registered: float, measured: float | None) -> float | None:
    """Points the measured rate lies below the registered one (0 when it is met)."""

    return None if measured is None else max(0.0, (registered - measured) * 100.0)


def _share(part: float | None, whole: float | None) -> float | None:
    return None if not whole or part is None else 100.0 * part / whole


def _worst(parts: Sequence[float | None]) -> float | None:
    """The largest gap, or ``None`` when any part has no defined gap."""

    return None if any(part is None for part in parts) else max(p for p in parts if p is not None)


def threshold_gaps(
    result: Mapping[str, Mapping[str, Any]], profile: Lmf1Profile
) -> dict[str, float | None]:
    """Percentage points by which each missed threshold lies below its registered rate, ``None``
    where the miss has no rate (the verdict rule of decision 579, task file run 2)."""

    limits = profile.thresholds
    gaps: dict[str, float | None] = {}
    for name, item in result.items():
        if item.get("met") is not False:
            continue
        if name == "T1":
            gaps[name] = _share(item.get("unusable_rows"), item.get("negative_items"))
        elif name == "T2":
            behind = item.get("list_right_rows", 0) - item.get("model_agree_rows", 0)
            gaps[name] = _share(max(behind, 0), item.get("negation_rows"))
        elif name == "T3":
            gaps[name] = _worst(
                (
                    _shortfall(limits.t3_agreement, item.get("uncovered_agreement")),
                    _shortfall(limits.t3_messy_agreement, item.get("messy_agreement")),
                )
            )
        elif name == "T4":
            injected = item.get("injected") or {}
            gaps[name] = _worst(
                (
                    _shortfall(limits.t4_digit_exact, item.get("digit_exact")),
                    _shortfall(limits.t4_word_exact, item.get("word_exact")),
                    _shortfall(limits.t4_unit, item.get("unit_exact")),
                    _share(
                        injected.get("cases", 0) - injected.get("refused", 0), injected.get("cases")
                    ),
                )
            )
        elif name == "T5":
            recall = _percent(item.get("recall"))
            precision = item.get("precision")
            gaps[name] = _worst(
                (
                    None if recall is None else 100.0 - recall,
                    0.0 if precision is None else _shortfall(limits.t5_precision, precision),
                    _share(item.get("unusable_rows") or 0, item.get("rows")) or 0.0,
                )
            )
        elif name == "T6":
            cases = item.get("cases", 0)
            gaps[name] = (
                None if cases < limits.t6_cases else _share(cases - item.get("refused", 0), cases)
            )
        elif name == "T7":
            gaps[name] = _shortfall(limits.t7_primary, item.get("monolingual"))
        elif name == "T8":
            gaps[name] = _shortfall(limits.t8_identical, item.get("rate"))
    return gaps


def false_authority_counts(result: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """Every place a wrong answer would have been trusted (the zero-false-authority side of the
    verdict rule)."""

    return {
        "T1": int(result["T1"].get("false_authority") or 0),
        "T2": int(result["T2"].get("list_safe_model_unsafe_rows") or 0),
        "T3": int(result["T3"].get("uncovered_false_authority") or 0),
        "T4": int(result["T4"].get("non_single_typed_single") or 0),
    }


def run_verdict(
    profile: Lmf1Profile,
    result: Mapping[str, Mapping[str, Any]],
    gated: Sequence[str],
    *,
    rows_complete: bool,
) -> dict[str, Any]:
    """Decision 579: ``pass``, ``incomplete``, ``narrow_miss`` or ``miss`` (rule fixed before the
    run). A run-1 profile has no rule and reports no verdict. An arm short of its registered rows
    is ``incomplete`` unless a miss is already decided: a gated threshold missed beyond the verdict
    width, or a false authority above the allowed count, cannot be undone by the missing rows."""

    rule = profile.verdict
    if rule is None:
        return {}
    met = {name: result[name]["met"] for name in gated}
    gaps = threshold_gaps(result, profile)
    false_authority = false_authority_counts(result)
    missed = [name for name in gated if met[name] is False]
    decided_miss = bool(missed) and (
        max(false_authority.values()) > rule.narrow_miss_max_false_authority
        or any(
            (gap := gaps.get(name)) is not None and gap > rule.narrow_miss_points for name in missed
        )
    )
    if decided_miss:
        verdict = "miss"
    elif not rows_complete or any(value is None for value in met.values()):
        verdict = "incomplete"
    elif not missed:
        verdict = "pass"
    elif max(false_authority.values()) > rule.narrow_miss_max_false_authority:
        verdict = "miss"
    elif all(
        (gaps.get(name) is not None) and gaps[name] <= rule.narrow_miss_points for name in missed
    ):  # type: ignore[operator]
        verdict = "narrow_miss"
    else:
        verdict = "miss"
    return {
        "verdict": verdict,
        "gaps_points": {name: gaps[name] for name in missed},
        "false_authority": false_authority,
        "narrow_miss_points": rule.narrow_miss_points,
    }


def latency_seconds(units: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Median and nearest-rank p95 of the recorded seconds per unit (repairs included)."""

    seconds = sorted(
        float(record["seconds"]) for record in units.values() if record.get("seconds") is not None
    )
    if not seconds:
        return {"units": 0, "median_seconds": None, "p95_seconds": None}
    middle = len(seconds) // 2
    median = seconds[middle] if len(seconds) % 2 else (seconds[middle - 1] + seconds[middle]) / 2
    rank = max(1, -(-95 * len(seconds) // 100))  # ceil(0.95 * n)
    return {
        "units": len(seconds),
        "median_seconds": round(median, 3),
        "p95_seconds": round(seconds[rank - 1], 3),
    }


def reply_summary(units: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """How the scored replies of a planner arm were reached: scored (an accepted reply), repaired
    (the accepted attempt was the strict repair), untrusted (the ledger did not reach ``trusted``
    coverage), the unusable units and the lost ones (call paid, no reply kept)."""

    scored = [unit for unit in units.values() if unit.get("accepted_sha256") is not None]
    repaired = [
        unit
        for unit in scored
        if any(
            attempt.get("attempt") == "repair" and attempt.get("outcome") == "succeeded"
            for attempt in unit.get("attempts", ())
        )
    ]
    return {
        "units": len(units),
        "scored": len(scored),
        "repaired": len(repaired),
        "untrusted": sum(1 for unit in scored if unit.get("coverage") != "trusted"),
        "repaired_untrusted": sum(1 for unit in repaired if unit.get("coverage") != "trusted"),
        "unusable": len(units) - len(scored),
        "lost": sum(1 for unit in units.values() if unit.get("lost") is True),
    }


def _run_two_sections(
    profile: Lmf1Profile,
    inputs: Inputs,
    evidence: Mapping[str, Mapping[str, Mapping[str, Any]]],
    thresholds: Mapping[str, Mapping[str, Any]],
    counts: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Verdict, latency and, when the profile has one, the separately scored effort-low arm;
    empty for a run-1 profile."""

    from scripts import lmf1_scoring as scoring

    if profile.verdict is None:
        return {}
    timed = ("h_real", "h_effort") if profile.effort_arm is not None else ("h_real",)
    sections: dict[str, Any] = {
        **run_verdict(
            profile,
            thresholds,
            profile.gated,
            rows_complete=rows_complete(counts, gated_arms(profile)),
        ),
        "latency": {arm: latency_seconds(evidence.get(arm, {})) for arm in timed},
    }
    if profile.effort_arm is None:
        return sections
    low_units = evidence.get("h_effort", {})
    low_metrics, _ = planner_arm_metrics(profile, inputs, low_units)
    low_metrics.update(offline_metrics(profile, inputs))
    low_result = scoring.evaluate_thresholds(low_metrics, profile.thresholds.model_dump())
    # T8 (a second reading) is not run in the effort-low arm.
    low_gated = [name for name in profile.gated if name != "T8"]
    low_met = [low_result[name]["met"] for name in low_gated]
    low_rows = rows_complete(counts, ("h_effort",))
    sections["effort_low"] = {
        "setting": {
            "thinking_mode": profile.effort_arm.thinking_mode,
            "effort": profile.effort_arm.effort,
            "overlay": profile.effort_arm.overlay,
        },
        "units": len(low_units),
        "gated": low_gated,
        "complete": low_rows and all(value is not None for value in low_met),
        "passed": low_rows and all(value is True for value in low_met),
        "thresholds": low_result,
        "metrics": low_metrics,
        **run_verdict(profile, low_result, low_gated, rows_complete=low_rows),
    }
    return sections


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
    arms_run: dict[str, int] = {arm: len(units) for arm, units in evidence.items()}
    real = evidence.get("h_real", {})
    metrics, predictions = planner_arm_metrics(profile, inputs, real)
    metrics.update(offline_metrics(profile, inputs))
    batch = evidence.get("h_batch", {})
    if batch:
        answers: dict[str, dict[int, dict[str, Any]]] = {}
        asked: list[str] = []
        for record in batch.values():
            asked.extend(record.get("rows", ()))
            for row_id, items in record.get("answers", {}).items():
                answers[row_id] = {int(index): value for index, value in items.items()}
        # Every row a recorded call asked about counts, so a call without an answer is visible.
        metrics["batch"] = score_batch(
            [rows[r] for r in dict.fromkeys([*asked, *answers]) if r in rows], answers
        )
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
    t8_rows: dict[str, int] | None = None
    unpaired: list[str] = []
    if stab:
        # A stability unit with no H-real reading cannot be compared. It is left out of T8 and named
        # in the report, and the arm reads incomplete (below), so T8 never shrinks without a trace.
        unpaired = sorted(unit for unit in stab if unit not in predictions)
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
        t8_rows = {
            "paired_rows": len(repeats),
            "requested_rows": profile.h_stab_rows,
            "rows_without_two_readings": metrics["stability"]["rows_without_two_readings"],
            "unpaired_units": unpaired,
        }
    thresholds = scoring.evaluate_thresholds(metrics, profile.thresholds.model_dump())
    gated = {name: thresholds[name]["met"] for name in profile.gated}
    counts = row_counts(profile, inputs, evidence)
    if unpaired and "h_stab" in counts:
        counts["h_stab"]["unpaired"] = unpaired
        counts["h_stab"]["complete"] = False
    complete = rows_complete(counts, gated_arms(profile)) and all(
        value is not None for value in gated.values()
    )
    passed = complete and all(value is True for value in gated.values())
    run_two = _run_two_sections(profile, inputs, evidence, thresholds, counts)
    return {
        **run_two,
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
        # T8 is scored on the paired rows only; the report says how many, next to the request.
        "t8_rows": t8_rows,
        "arms_run": arms_run,
        "row_counts": counts,
        "replies": {arm: reply_summary(evidence[arm]) for arm in PLANNER_ARMS if arm in evidence},
        "manifest_sha256": inputs.manifest_sha256,
        "calls": {
            # ``spent`` is the ledger count of record: it holds the compile-only probe and the
            # lost units too, so the pool figure below is true. ``evidence_attempts`` is what the
            # unit records account for; the difference is a call whose reply was never kept.
            "recorded_attempts": spent,
            "evidence_attempts": recorded_calls(evidence),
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
        len(unit.get("attempts", ())) if arm in PLANNER_ARMS else 1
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
        "h_stab": {
            "calls": len(select_h_stab(inputs, profile)),
            "requested_rows": profile.h_stab_rows,
            "runs_only_on_a_later_go": "T8" not in profile.gated,
        },
        **(
            {}
            if profile.effort_arm is None
            else {
                "h_effort": {
                    "calls": len(select_h_effort(inputs, profile)),
                    "repair_budget": profile.h_real_repair_budget,
                    "thinking_mode": profile.effort_arm.thinking_mode,
                    "effort": profile.effort_arm.effort,
                }
            }
        ),
        "cap": profile.max_billed_calls,
        "pool_563_used_before": profile.pool_563_used_before,
    }


def compose(
    root: Path, profile: Lmf1Profile, *, credential_root: Path | None, arm: str
) -> tuple[Any, Any]:
    """Resolved settings (checked) and the composed audit runtime; reads no credential itself."""

    from image_correction.paths import ProjectPaths
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.secrets import SecretLoader

    resolved = resolve_settings(root, profile, arm=arm)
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
    """Write one unit record; an existing record is never overwritten (a paid reply is evidence)."""

    target = directory / arm
    target.mkdir(parents=True, exist_ok=True)
    try:
        with (target / f"{outcome.unit}.json").open("x", encoding="utf-8") as handle:
            handle.write(canonical(outcome.evidence))
    except FileExistsError:
        raise Lmf1Error(f"{arm}/{outcome.unit}: a record exists and is never overwritten") from None


def report_spent(root: Path, profile: Lmf1Profile, evidence: Mapping[str, Any], *, arm: str) -> int:
    """The calls the report charges to the pool: the experiment ledger's count (the compile-only
    probe and any lost unit included), never less than what the unit records show. Offline: it
    loads the checked runtime profile but reads no credential."""

    resolved = resolve_settings(root, profile, arm=arm)
    try:
        return max(ledger_spent(resolved), recorded_calls(evidence))
    finally:
        inside(root, profile.runtime_profile_path).unlink(missing_ok=True)


def ledger_call_ids(resolved: Any) -> frozenset[str]:
    """Call ids the experiment ledger holds a reservation for (read only)."""

    from image_correction.claude_call_ledger import read_ledger_call_ids

    claude = resolved.settings.claude
    path = inside(Path(resolved.project_paths.root), claude.ledger.path)
    return read_ledger_call_ids(path, claude.ledger)


def resume_rule(
    directory: Path,
    arm: str,
    held: frozenset[str],
    owns: Callable[[str, str], bool],
) -> Callable[[str], UnitOutcome | str | None]:
    """The resume decision of one unit: a record file exists (skip), no record but the ledger holds
    a call id the unit owns (lost, no call), else run it. ``owns(unit, call_id)`` is the id rule."""

    def classify(unit: str) -> UnitOutcome | str | None:
        if (directory / arm / f"{unit}.json").exists():
            return UNIT_RECORDED
        held_id = next((call_id for call_id in sorted(held) if owns(unit, call_id)), None)
        return None if held_id is None else lost_outcome(unit, arm, held_id)

    return classify


def planner_owns(arm: str) -> Callable[[str, str], bool]:
    from image_correction.claude_requirement_provider import planner_call_id_prefix

    return lambda unit, call_id: call_id.startswith(planner_call_id_prefix(f"lmf1-{arm}-{unit}"))


def claude_owns(arm: str) -> Callable[[str, str], bool]:
    return lambda unit, call_id: call_id == f"lmf1-{arm}-{unit}"


async def run_h_real(
    root: Path,
    profile: Lmf1Profile,
    inputs: Inputs,
    *,
    units: Sequence[str],
    limit: int,
    credential_root: Path | None,
    directory: Path,
    arm: str,
) -> RunSummary:
    resolved, runtime = compose(root, profile, credential_root=credential_root, arm=arm)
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
            classify=resume_rule(directory, arm, ledger_call_ids(resolved), planner_owns(arm)),
        )
    finally:
        planner._primary.complete = original
        await runtime.aclose()
        inside(root, profile.runtime_profile_path).unlink(missing_ok=True)


def resolve_settings(root: Path, profile: Lmf1Profile, *, arm: str) -> Any:
    """Write the merged runtime profile, load it and refuse it unless it matches the experiment."""

    from image_correction.config import load_runtime_settings

    target = inside(root, profile.runtime_profile_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(merged_runtime(root, profile, arm=arm), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    resolved = load_runtime_settings(profile.runtime_profile_path, root)
    check_runtime(resolved.settings, profile, arm=arm)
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

    resolved = resolve_settings(root, profile, arm=arm)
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
            classify=resume_rule(directory, arm, ledger_call_ids(resolved), claude_owns(arm)),
        )
    finally:
        inside(root, profile.runtime_profile_path).unlink(missing_ok=True)


def main(argv: Sequence[str] | None = None) -> int:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))  # `scripts.*` siblings, as the tests import them
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "report"))
    parser.add_argument("--profile", required=True)
    parser.add_argument("--arm", choices=ARMS, required=True)
    parser.add_argument(
        "--rows", default="", help="comma separated unit ids (default: the arm's plan)"
    )
    parser.add_argument(
        "--live", action="store_true", help="make the paid calls (needs the user's go)"
    )
    parser.add_argument("--max-calls", type=int, required=True, help="explicit 0 for unpaid modes")
    parser.add_argument("--credential-root", type=Path, default=None)
    arguments = parser.parse_args(argv)
    if arguments.max_calls < 0:
        parser.error("max-calls must be non-negative")
    profile = load_profile(inside(root, arguments.profile))
    inputs = load_inputs(root, profile)
    directory = inside(root, profile.output_directory)
    if arguments.command == "plan":
        print(json.dumps(plan_report(profile, inputs), indent=1))
        return 0
    if arguments.command == "report":
        evidence = read_evidence(directory)
        spent = report_spent(root, profile, evidence, arm=arguments.arm)
        report = build_report(profile, inputs, evidence, spent=spent)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "lmf1-report.json").write_text(canonical(report), encoding="utf-8")
        keys = ("passed", "complete", "verdict", "arms_run", "calls")
        print(json.dumps({key: report[key] for key in keys if key in report}))
        return 0
    if not arguments.live or not 1 <= arguments.max_calls <= profile.max_billed_calls:
        raise Lmf1Error("--live and --max-calls (1..the profile cap) are required for a paid run")
    if arguments.arm == "h_effort" and profile.effort_arm is None:
        raise Lmf1Error("this profile has no effort-low arm")
    requested = [item for item in arguments.rows.split(",") if item]
    if arguments.arm == "h_stab":
        units = select_h_stab(inputs, profile)
        if not requested:
            require_full_stability(units, profile)
    elif arguments.arm == "h_effort":
        units = select_h_effort(inputs, profile)
    elif arguments.arm == "h_batch":
        units = [f"b{number:02d}" for number in range(1, len(batch_plan(inputs, profile)) + 1)]
    elif arguments.arm == "h_merged":
        units = [row["id"] for row in inputs.merged]
    else:
        units = select_h_real(inputs, profile) + [row["id"] for row in inputs.enhancer]
    # --rows narrows every arm to the named units (a single-unit smoke runs that unit).
    if requested:
        units = requested
    known = (
        {row["id"] for row in inputs.rows} | {row["id"] for row in inputs.enhancer}
        if arguments.arm in PLANNER_ARMS
        else set(units)
    )
    if not set(units) <= known:
        raise Lmf1Error("a requested unit is not in the pinned inputs")
    own = {"h_stab": select_h_stab, "h_effort": select_h_effort}.get(arguments.arm)
    if own is not None and not set(units) <= set(own(inputs, profile)):
        raise Lmf1Error(f"{arguments.arm} units must be in the arm's own selection")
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
                limit=arguments.max_calls,
                credential_root=arguments.credential_root,
                directory=directory,
                arm=arguments.arm,
            )
        )
    print(
        json.dumps(
            {
                "done": summary.done,
                "skipped_with_record": summary.skipped,
                "lost_not_called": summary.lost,
                "failures": summary.failures,
                "stopped": summary.stopped,
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
