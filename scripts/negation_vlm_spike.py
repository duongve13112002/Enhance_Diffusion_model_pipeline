"""R3-NEGATION-VLM-SPIKE: can Haiku 5.5 judge negation of retrieved concepts in any language?

A feasibility spike (decisions 358, 359, 365, 406). The case set is frozen by a sha256 in the
spike profile; the cases are batched into a few calls; every call goes through the project
Claude client (ledger, USD guard, schema projection). The paid path stops at the profile's cap of
billed calls and after the profile's number of consecutive failures. ``dry-run`` exercises the
same loop and scoring with a labelled test double and never touches the network.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import random
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr

PROFILE_SCHEMA = "negation-vlm-spike-profile/1"
# Protocol-bound output vocabulary of the judgement (the three states the task defines).
VERDICTS: tuple[str, ...] = ("wanted", "excluded", "unclear")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CALL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}")
# Protocol-bound: the Wilson interval uses the two-sided 95% normal quantile.
_Z95 = 1.959963984540054
# Protocol-bound confirmation word of the paid path (decision 406); the cap itself is profile data.
PAID_CONFIRMATION = "decision-406"


class SpikeError(RuntimeError):
    """A refusal before or during the spike; the message is safe to print."""


class SpikeProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["negation-vlm-spike-profile/1"]
    runtime_profile: StrictStr
    cases_path: StrictStr
    cases_sha256: StrictStr = Field(pattern=_SHA256.pattern)
    prompt_path: StrictStr
    prompt_sha256: StrictStr = Field(pattern=_SHA256.pattern)
    prompt_revision: StrictStr = Field(pattern=r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
    claude_role: StrictStr
    escalation_trigger: StrictStr
    model_id: StrictStr
    batch_count: StrictInt = Field(ge=1)
    shuffle_seed: StrictInt
    max_billed_calls: StrictInt = Field(ge=1)
    max_consecutive_failures: StrictInt = Field(ge=1)
    call_deadline_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_reason_characters: StrictInt = Field(ge=1)
    output_directory: StrictStr


@dataclass(frozen=True, slots=True)
class Concept:
    concept_id: str
    name: str
    gold: str


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    lang: str
    form: str
    prompt: str
    concepts: tuple[Concept, ...]


@dataclass(frozen=True, slots=True)
class Judgement:
    verdict: str
    reason: str


Verdicts = dict[tuple[str, str], Judgement]


@dataclass(frozen=True, slots=True)
class CallContext:
    batch_index: int
    attempt: int
    call_id: str
    batch: tuple[Case, ...]
    system_text: str
    user_text: str
    validator: Callable[[Mapping[str, Any]], Verdicts]


@dataclass(slots=True)
class CallOutcome:
    """One attempt. ``billed``: an HTTP 200 came back (it counts toward the cap)."""

    billed: bool
    verdicts: Verdicts | None = None
    error: str | None = None
    content: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    settled_usd: str | None = None
    request_id: str | None = None
    response_sha256: str | None = None
    seconds: float = 0.0
    # Fatal: the run stops at once (credential not loadable, unexpected error); never retried.
    fatal: bool = False

    @property
    def usable(self) -> bool:
        return self.verdicts is not None


Caller = Callable[[CallContext], Awaitable[CallOutcome]]


def inside(root: Path, value: str | Path) -> Path:
    """Resolve ``value`` under ``root``; a path that escapes the project root is refused."""

    base = root.resolve()
    target = (base / value).resolve()
    if target != base and base not in target.parents:
        raise SpikeError(f"path leaves the project root: {value}")
    return target


def load_profile(path: Path) -> SpikeProfile:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return SpikeProfile.model_validate(raw)
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise SpikeError(f"spike profile refused: {type(error).__name__}") from None


def read_bound(path: Path, expected_sha256: str, what: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise SpikeError(f"{what} changed since the profile froze it")
    return data


def parse_cases(data: bytes) -> list[Case]:
    """Strict parse of the frozen JSONL; any malformed row refuses the whole set."""

    cases: list[Case] = []
    for number, line in enumerate(data.decode("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            concepts = tuple(
                Concept(item["concept_id"], item["name"], item["gold"]) for item in row["concepts"]
            )
            case = Case(row["case_id"], row["lang"], row["form"], row["prompt"], concepts)
            if set(row) != {"case_id", "lang", "form", "prompt", "concepts"} or any(
                set(item) != {"concept_id", "name", "gold"} for item in row["concepts"]
            ):
                raise ValueError("unexpected keys")
        except (ValueError, KeyError, TypeError):
            raise SpikeError(f"case row {number} is malformed") from None
        if (
            not _ID.fullmatch(case.case_id)
            or not all(isinstance(v, str) and v for v in (case.lang, case.form, case.prompt))
            or not concepts
            or len({c.concept_id for c in concepts}) != len(concepts)
            or any(
                not _ID.fullmatch(c.concept_id)
                or not isinstance(c.name, str)
                or not c.name
                or c.gold not in VERDICTS
                for c in concepts
            )
        ):
            raise SpikeError(f"case row {number} is invalid")
        cases.append(case)
    if len({c.case_id for c in cases}) != len(cases) or not cases:
        raise SpikeError("case ids must be unique and non-empty")
    return cases


def plan_batches(cases: Sequence[Case], batch_count: int, seed: int) -> list[tuple[Case, ...]]:
    """Stratified batches: cases sorted by language are dealt round-robin, so every language
    spreads over the calls, then each batch is shuffled with the profile seed."""

    if batch_count < 1 or batch_count > len(cases):
        raise SpikeError("batch_count must be between 1 and the number of cases")
    ordered = sorted(cases, key=lambda c: (c.lang, c.case_id))
    batches = [list(ordered[index::batch_count]) for index in range(batch_count)]
    rng = random.Random(seed)  # Deterministic ordering, not security.
    for batch in batches:
        rng.shuffle(batch)
    return [tuple(batch) for batch in batches]


def user_text(batch: Sequence[Case]) -> str:
    """The user message: prompts and candidate concepts only, never gold, language or form."""

    payload = {
        "cases": [
            {
                "case_id": case.case_id,
                "prompt": case.prompt,
                "concepts": [{"concept_id": c.concept_id, "name": c.name} for c in case.concepts],
            }
            for case in batch
        ]
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)


def response_schema(max_reason_characters: int) -> dict[str, Any]:
    concept = {
        "type": "object",
        "additionalProperties": False,
        "required": ["concept_id", "reason", "verdict"],
        "properties": {
            "concept_id": {"type": "string"},
            "reason": {"type": "string", "maxLength": max_reason_characters},
            "verdict": {"type": "string", "enum": list(VERDICTS)},
        },
    }
    case = {
        "type": "object",
        "additionalProperties": False,
        "required": ["case_id", "concepts"],
        "properties": {
            "case_id": {"type": "string"},
            "concepts": {"type": "array", "items": concept},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["cases"],
        "properties": {"cases": {"type": "array", "items": case}},
    }


def make_validator(
    batch: Sequence[Case], max_reason_characters: int
) -> Callable[[Mapping[str, Any]], Verdicts]:
    """Fail-closed reply check: exact ids, exact keys, closed verdicts, bounded reasons."""

    expected = {case.case_id: {c.concept_id for c in case.concepts} for case in batch}

    def validate(payload: Mapping[str, Any]) -> Verdicts:
        if set(payload) != {"cases"} or not isinstance(payload["cases"], list):
            raise ValueError("reply must be an object with a cases list")
        result: Verdicts = {}
        seen_cases: set[str] = set()
        for item in payload["cases"]:
            if not isinstance(item, dict) or set(item) != {"case_id", "concepts"}:
                raise ValueError("case entry keys are wrong")
            case_id = item["case_id"]
            if case_id not in expected or case_id in seen_cases:
                raise ValueError("case id is unknown or repeated")
            seen_cases.add(case_id)
            if not isinstance(item["concepts"], list):
                raise ValueError("concepts must be a list")
            seen_concepts: set[str] = set()
            for entry in item["concepts"]:
                if not isinstance(entry, dict) or set(entry) != {"concept_id", "reason", "verdict"}:
                    raise ValueError("concept entry keys are wrong")
                concept_id, reason, verdict = entry["concept_id"], entry["reason"], entry["verdict"]
                if (
                    concept_id not in expected[case_id]
                    or concept_id in seen_concepts
                    or verdict not in VERDICTS
                    or not isinstance(reason, str)
                    or not reason.strip()
                    or len(reason) > max_reason_characters
                ):
                    raise ValueError("concept entry is invalid")
                seen_concepts.add(concept_id)
                result[(case_id, concept_id)] = Judgement(verdict, reason)
            if seen_concepts != expected[case_id]:
                raise ValueError("a concept is missing")
        if seen_cases != set(expected):
            raise ValueError("a case is missing")
        return result

    return validate


def _wilson_upper(successes: int, total: int) -> float | None:
    if total == 0:
        return None
    p = successes / total
    z2 = _Z95**2
    centre = p + z2 / (2 * total)
    margin = _Z95 * math.sqrt(p * (1 - p) / total + z2 / (4 * total**2))
    return (centre + margin) / (1 + z2 / total)


def _tally(rows: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    """Counts for one slice of determinate (gold wanted/excluded) concepts."""

    determinate = [r for r in rows if r["gold"] != "unclear"]
    excluded = [r for r in determinate if r["gold"] == "excluded"]
    wanted = [r for r in determinate if r["gold"] == "wanted"]
    correct = sum(r["pred"] == r["gold"] for r in determinate)
    false_wanted = sum(r["pred"] == "wanted" for r in excluded)
    return {
        "n": len(determinate),
        "correct": correct,
        "accuracy": correct / len(determinate) if determinate else None,
        "gold_excluded": len(excluded),
        "false_wanted": false_wanted,
        "gold_wanted": len(wanted),
        "false_excluded": sum(r["pred"] == "excluded" for r in wanted),
        "unclear_on_determinate": sum(r["pred"] == "unclear" for r in determinate),
    }


def score(cases: Sequence[Case], verdicts: Mapping[tuple[str, str], Judgement]) -> dict[str, Any]:
    """Score judgements against gold. Concepts without a verdict (an unscored batch) are listed
    as missing and excluded from every rate; gold ``unclear`` is scored separately."""

    rows: list[dict[str, str]] = []
    missing: list[str] = []
    for case in cases:
        for concept in case.concepts:
            judged = verdicts.get((case.case_id, concept.concept_id))
            if judged is None:
                missing.append(f"{case.case_id}/{concept.concept_id}")
                continue
            rows.append(
                {
                    "case_id": case.case_id,
                    "lang": case.lang,
                    "form": case.form,
                    "concept": concept.name,
                    "gold": concept.gold,
                    "pred": judged.verdict,
                    "reason": judged.reason,
                    "prompt": case.prompt,
                }
            )
    overall = _tally(rows)
    overall["false_wanted_rate"] = (
        overall["false_wanted"] / overall["gold_excluded"] if overall["gold_excluded"] else None
    )
    overall["false_wanted_wilson95_upper"] = _wilson_upper(
        overall["false_wanted"], overall["gold_excluded"]
    )
    overall["false_excluded_rate"] = (
        overall["false_excluded"] / overall["gold_wanted"] if overall["gold_wanted"] else None
    )
    by_lang = {
        key: _tally([r for r in rows if r["lang"] == key])
        for key in sorted({r["lang"] for r in rows})
    }
    by_form = {
        key: _tally([r for r in rows if r["form"] == key])
        for key in sorted({r["form"] for r in rows})
    }
    gold_unclear = [r for r in rows if r["gold"] == "unclear"]
    return {
        "scored_concepts": len(rows),
        "missing_concepts": missing,
        "overall": overall,
        "by_language": by_lang,
        "by_form": by_form,
        "gold_unclear": {
            "n": len(gold_unclear),
            "predicted": dict(Counter(r["pred"] for r in gold_unclear)),
        },
        "false_wanted_items": [
            r for r in rows if r["gold"] == "excluded" and r["pred"] == "wanted"
        ],
        "false_excluded_items": [
            r for r in rows if r["gold"] == "wanted" and r["pred"] == "excluded"
        ],
        "unclear_on_determinate_items": [
            r for r in rows if r["gold"] != "unclear" and r["pred"] == "unclear"
        ],
    }


@dataclass(slots=True)
class RunState:
    billed: int = 0
    failures_total: int = 0
    consecutive_failures: int = 0
    stopped: str | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    verdicts: dict[int, Verdicts] = field(default_factory=dict)


def _row(ctx: CallContext, outcome: CallOutcome, state: RunState) -> dict[str, Any]:
    return {
        "seq": len(state.attempts) + 1,
        "batch": ctx.batch_index,
        "attempt": ctx.attempt,
        "call_id": ctx.call_id,
        "billed": outcome.billed,
        "usable": outcome.usable,
        "error": outcome.error,
        "usage": outcome.usage,
        "settled_usd": outcome.settled_usd,
        "request_id": outcome.request_id,
        "response_sha256": outcome.response_sha256,
        "seconds": round(outcome.seconds, 3),
    }


async def run_calls(
    batches: Sequence[tuple[Case, ...]],
    caller: Caller,
    *,
    system_text: str,
    run_id: str,
    max_billed_calls: int,
    max_consecutive_failures: int,
    max_reason_characters: int,
    already_billed: int = 0,
    only_batches: Sequence[int] | None = None,
    on_attempt: Callable[[CallContext, CallOutcome, dict[str, Any]], None] | None = None,
) -> RunState:
    """Sequential calls under the cap. A call that returned HTTP 200 is billed and counts toward
    the cap even if its reply is unusable; it is not retried. A call without a response is a
    failure: it is retried (same batch) until the consecutive-failure limit stops the run."""

    state = RunState(billed=already_billed)
    selected = list(range(len(batches))) if only_batches is None else list(only_batches)
    for index in selected:
        if not 0 <= index < len(batches):
            raise SpikeError("a selected batch does not exist")
    for index in selected:
        batch = batches[index]
        attempt = 0
        while state.stopped is None:
            if state.billed >= max_billed_calls:
                state.stopped = "billed-call cap reached"
                break
            attempt += 1
            ctx = CallContext(
                batch_index=index,
                attempt=attempt,
                call_id=f"{run_id}.b{index:02d}a{attempt:02d}",
                batch=batch,
                system_text=system_text,
                user_text=user_text(batch),
                validator=make_validator(batch, max_reason_characters),
            )
            if not _CALL_ID.fullmatch(ctx.call_id):
                raise SpikeError("run id forms an invalid call id")
            outcome = await caller(ctx)
            if outcome.billed:
                state.billed += 1
            row = _row(ctx, outcome, state)
            state.attempts.append(row)
            if on_attempt is not None:
                on_attempt(ctx, outcome, row)
            if outcome.usable:
                state.consecutive_failures = 0
                assert outcome.verdicts is not None
                state.verdicts[index] = outcome.verdicts
                break
            state.failures_total += 1
            state.consecutive_failures += 1
            if outcome.fatal:
                state.stopped = f"fatal: {outcome.error}"
                break
            if state.consecutive_failures >= max_consecutive_failures:
                state.stopped = f"{state.consecutive_failures} consecutive failures"
                break
            if outcome.billed:
                break  # Spent but unusable: reported, never retried inside this run.
        if state.stopped is not None:
            break
    return state


def merged_verdicts(state: RunState) -> Verdicts:
    merged: Verdicts = {}
    for verdicts in state.verdicts.values():
        merged |= verdicts
    return merged


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=1)


def write_run(
    directory: Path,
    *,
    profile: SpikeProfile,
    cases: Sequence[Case],
    batches: Sequence[tuple[Case, ...]],
    state: RunState,
    outcomes: Mapping[tuple[int, int], CallOutcome],
) -> dict[str, Any]:
    """Raw responses, the attempt log and the scores; written once per run id."""

    directory.mkdir(parents=True, exist_ok=True)
    responses = directory / "responses"
    responses.mkdir(exist_ok=True)
    for (batch, attempt), outcome in outcomes.items():
        if outcome.content is not None:
            (responses / f"batch-{batch:02d}.attempt-{attempt:02d}.json").write_text(
                outcome.content, encoding="utf-8"
            )
    (directory / "attempts.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in state.attempts),
        encoding="utf-8",
    )
    result = score(cases, merged_verdicts(state))
    result["run"] = {
        "billed_calls": state.billed,
        "failed_attempts": state.failures_total,
        "stopped": state.stopped,
        "max_billed_calls": profile.max_billed_calls,
        "max_consecutive_failures": profile.max_consecutive_failures,
        "batches": [[case.case_id for case in batch] for batch in batches],
        "cases_sha256": profile.cases_sha256,
        "prompt_sha256": profile.prompt_sha256,
        "model_id": profile.model_id,
    }
    (directory / "scores.json").write_text(_canonical(result), encoding="utf-8")
    (directory / "verdicts.json").write_text(
        _canonical(
            {
                f"{case_id}/{concept_id}": {"verdict": j.verdict, "reason": j.reason}
                for (case_id, concept_id), j in merged_verdicts(state).items()
            }
        ),
        encoding="utf-8",
    )
    return result


def compare_runs(first: Path, second: Path) -> dict[str, Any]:
    """Stability of repeated judgements: concepts judged in both runs and where they differ."""

    def load(directory: Path) -> dict[str, dict[str, str]]:
        try:
            data = json.loads((directory / "verdicts.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise SpikeError("a run to compare has no readable verdicts.json") from None
        if not isinstance(data, dict):
            raise SpikeError("verdicts.json must be an object")
        return cast("dict[str, dict[str, str]]", data)

    one, two = load(first), load(second)
    shared = sorted(set(one) & set(two))
    differing = [
        {"concept": key, "first": one[key]["verdict"], "second": two[key]["verdict"]}
        for key in shared
        if one[key]["verdict"] != two[key]["verdict"]
    ]
    return {
        "shared": len(shared),
        "same": len(shared) - len(differing),
        "agreement": (len(shared) - len(differing)) / len(shared) if shared else None,
        "differing": differing,
    }


class OracleDouble:
    """Labelled test double (never live evidence): answers from a scripted event list.

    Events: ``ok`` echoes gold, ``wrong`` flips every excluded concept to wanted, ``fail`` is a
    call without a response (not billed), ``fatal`` is an unrecoverable error (not billed),
    ``billed_bad`` is HTTP 200 with an unusable reply.
    """

    def __init__(self, events: Sequence[str], gold: Sequence[Case]) -> None:
        self._events = list(events)
        self._gold = {(c.case_id, k.concept_id): k.gold for c in gold for k in c.concepts}
        self.calls = 0

    async def __call__(self, ctx: CallContext) -> CallOutcome:
        event = self._events[self.calls] if self.calls < len(self._events) else "ok"
        self.calls += 1
        if event == "fail":
            return CallOutcome(billed=False, error="double:no_response")
        if event == "fatal":
            return CallOutcome(billed=False, error="double:fatal", fatal=True)
        flip = {"excluded": "wanted"} if event == "wrong" else {}
        payload: dict[str, Any] = {
            "cases": [
                {
                    "case_id": case.case_id,
                    "concepts": [
                        {
                            "concept_id": c.concept_id,
                            "reason": "double",
                            "verdict": flip.get(
                                self._gold[(case.case_id, c.concept_id)],
                                self._gold[(case.case_id, c.concept_id)],
                            ),
                        }
                        for c in case.concepts
                    ],
                }
                for case in ctx.batch
            ]
        }
        if event == "billed_bad":
            payload["cases"] = payload["cases"][:-1]
        content = json.dumps(payload, ensure_ascii=False)
        try:
            return CallOutcome(billed=True, verdicts=ctx.validator(payload), content=content)
        except ValueError:
            return CallOutcome(billed=True, error="double:schema_refused", content=content)


def build_live_caller(
    root: Path,
    profile: SpikeProfile,
    *,
    schema: Mapping[str, Any],
    credential_root: Path | None = None,
) -> tuple[Caller, Callable[[], dict[str, Any]], int]:
    """The paid caller over the project Claude client. Returns the caller, a USD-status reader
    and the number of escalation calls the dedicated ledger already holds.

    ``credential_root`` names the project root whose ignored ``.secrets/`` holds the key (a
    worktree shares the main checkout's key); the project ``SecretLoader`` still reads it and
    its containment rules still apply. ``None`` means ``root``."""

    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.claude_client import ClaudeEscalationTicket, ClaudeStageRequest
    from image_correction.claude_runtime import claude_stage_client_from_settings
    from image_correction.claude_settings import CLAUDE_ESCALATION_TRIGGERS
    from image_correction.claude_usd_budget import price_for, settled_cost
    from image_correction.config import load_runtime_settings
    from image_correction.paths import ProjectPaths
    from image_correction.requirement_planner import PlannerProviderError
    from image_correction.secrets import SecretLoader, SecretLoadError

    resolved = load_runtime_settings(inside(root, profile.runtime_profile), root)
    claude = resolved.settings.claude
    if claude is None or not claude.escalation.allows(cast(Any, profile.claude_role)):
        raise SpikeError("the runtime profile does not enable this escalation role")
    if profile.escalation_trigger not in CLAUDE_ESCALATION_TRIGGERS:
        raise SpikeError("the escalation trigger is not a known label")
    if claude.escalation.model_id != profile.model_id or claude.model_id != profile.model_id:
        raise SpikeError("the runtime profile model differs from the spike profile model")
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
    loader = (
        None if credential_root is None else SecretLoader(ProjectPaths(credential_root.resolve()))
    )
    client = claude_stage_client_from_settings(resolved, ledger=ledger, secret_loader=loader)
    price = price_for(claude.escalation.budget.usd, claude.escalation.model_id)
    us_inference = claude.inference_geo == "us"
    budget = claude.escalation.budget

    def usd_status() -> dict[str, Any]:
        return dict(ledger.usd_status(budget).as_record())

    async def caller(ctx: CallContext) -> CallOutcome:
        request = ClaudeStageRequest(
            role=cast(Any, profile.claude_role),
            call_id=ctx.call_id,
            prompt_revision=profile.prompt_revision,
            system_text=ctx.system_text,
            user_text=ctx.user_text,
            schema=schema,
        )
        ticket = ClaudeEscalationTicket(
            job_id=ctx.call_id, trigger=cast(Any, profile.escalation_trigger)
        )
        before = ledger.escalation_counts()["successful_24h"]
        started = time.perf_counter()
        loop = asyncio.get_running_loop()
        outcome = CallOutcome(billed=False)
        try:
            completion = await client.complete(
                request,
                ctx.validator,
                deadline=loop.time() + profile.call_deadline_seconds,
                escalation=ticket,
            )
        except PlannerProviderError as error:
            outcome.error = f"claude:{error.outcome.value}"
            outcome.response_sha256 = error.response_sha256
        except ClaudeSetupError as error:
            outcome.error = f"setup:{error}"
        except SecretLoadError:
            outcome.error = "credential_not_loadable"
            outcome.fatal = True
        except Exception as error:
            outcome.error = f"unexpected:{type(error).__name__}"
            outcome.fatal = True
        else:
            outcome.verdicts = completion.value
            outcome.content = completion.content
            outcome.response_sha256 = completion.sha256
            receipt = completion.receipt
            outcome.request_id = cast("str | None", receipt.get("request_id"))
            outcome.usage = {
                key: value
                for key in (
                    "input_tokens",
                    "output_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                )
                if type(value := receipt.get(key)) is int
            }
            if {"input_tokens", "output_tokens"} <= set(outcome.usage):
                cost = settled_cost(
                    price,
                    input_tokens=outcome.usage["input_tokens"],
                    output_tokens=outcome.usage["output_tokens"],
                    cache_write_tokens=outcome.usage.get("cache_creation_input_tokens", 0),
                    cache_read_tokens=outcome.usage.get("cache_read_input_tokens", 0),
                    us_inference=us_inference,
                )
                outcome.settled_usd = f"{float(cost):.6f}"
        outcome.seconds = time.perf_counter() - started
        # The ledger is the authority: every returned HTTP 200 is settled "succeeded" there.
        outcome.billed = ledger.escalation_counts()["successful_24h"] > before
        return outcome

    return caller, usd_status, ledger.escalation_counts()["successful_24h"]


def _load_inputs(
    root: Path, profile: SpikeProfile
) -> tuple[list[Case], str, list[tuple[Case, ...]]]:
    cases = parse_cases(read_bound(inside(root, profile.cases_path), profile.cases_sha256, "cases"))
    system_text = read_bound(
        inside(root, profile.prompt_path), profile.prompt_sha256, "prompt"
    ).decode("utf-8")
    return cases, system_text, plan_batches(cases, profile.batch_count, profile.shuffle_seed)


def _plan_report(cases: Sequence[Case], batches: Sequence[tuple[Case, ...]]) -> dict[str, Any]:
    return {
        "cases": len(cases),
        "concepts": sum(len(c.concepts) for c in cases),
        "gold": dict(Counter(k.gold for c in cases for k in c.concepts)),
        "languages": dict(Counter(c.lang for c in cases)),
        "forms": dict(Counter(c.form for c in cases)),
        "batches": [
            {
                "batch": index,
                "cases": len(batch),
                "concepts": sum(len(c.concepts) for c in batch),
                "languages": dict(Counter(c.lang for c in batch)),
                "case_ids": [c.case_id for c in batch],
            }
            for index, batch in enumerate(batches)
        ],
    }


def _preflight(root: Path, profile: SpikeProfile) -> dict[str, Any]:
    """Offline: the client's own request checks over every batch; no secret, no network."""

    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.claude_client import ClaudeStageRequest
    from image_correction.claude_runtime import claude_stage_client_from_settings
    from image_correction.config import load_runtime_settings

    cases, system_text, batches = _load_inputs(root, profile)
    resolved = load_runtime_settings(inside(root, profile.runtime_profile), root)
    claude = resolved.settings.claude
    if claude is None:
        raise SpikeError("the runtime profile has no Claude section")
    client = claude_stage_client_from_settings(
        resolved, ledger=ClaudeCallLedger(resolved.project_paths, claude.ledger)
    )
    schema = response_schema(profile.max_reason_characters)
    bounds = []
    for index, batch in enumerate(batches):
        request = ClaudeStageRequest(
            role=cast(Any, profile.claude_role),
            call_id=f"preflight.b{index:02d}",
            prompt_revision=profile.prompt_revision,
            system_text=system_text,
            user_text=user_text(batch),
            schema=schema,
        )
        _, receipt = client.prepare(request, escalation=True)
        bounds.append(receipt["input_tokens_upper_bound"])
    return {
        "model_id": client.settings.model_id,
        "max_output_tokens": client.settings.max_output_tokens,
        "thinking_mode": client.settings.role_inference.for_role(
            cast(Any, profile.claude_role)
        ).thinking_mode,
        "max_calls_per_day": claude.escalation.budget.max_calls_per_day,
        "max_calls_per_job": claude.escalation.budget.max_calls_per_job,
        "input_token_upper_bounds": bounds,
        "cases": len(cases),
    }


DRY_SCENARIOS: dict[str, tuple[tuple[str, ...], int]] = {
    # name: (scripted events, batch count; 0 keeps the profile's)
    "oracle": ((), 0),
    "wrong": (("wrong",) * 10, 0),
    "flaky": (("fail", "fail", "ok"), 0),
    "outage": (("fail",) * 10, 0),
    "unusable": (("billed_bad",), 0),
    "overcap": ((), 8),
}


async def _dry_run(
    root: Path, profile: SpikeProfile, scenario: str, output: Path
) -> dict[str, Any]:
    events, batch_count = DRY_SCENARIOS[scenario]
    cases, system_text, _ = _load_inputs(root, profile)
    batches = plan_batches(cases, batch_count or profile.batch_count, profile.shuffle_seed)
    double = OracleDouble(events, cases)
    outcomes: dict[tuple[int, int], CallOutcome] = {}

    def keep(ctx: CallContext, outcome: CallOutcome, _: dict[str, Any]) -> None:
        outcomes[(ctx.batch_index, ctx.attempt)] = outcome

    state = await run_calls(
        batches,
        double,
        system_text=system_text,
        run_id=f"dry-{scenario}",
        max_billed_calls=profile.max_billed_calls,
        max_consecutive_failures=profile.max_consecutive_failures,
        max_reason_characters=profile.max_reason_characters,
        on_attempt=keep,
    )
    result = write_run(
        output / f"dry-{scenario}",
        profile=profile,
        cases=cases,
        batches=batches,
        state=state,
        outcomes=outcomes,
    )
    return {
        "scenario": scenario,
        "double_calls": double.calls,
        "billed": state.billed,
        "failed_attempts": state.failures_total,
        "stopped": state.stopped,
        "batches_scored": sorted(state.verdicts),
        "scored_concepts": result["scored_concepts"],
        "missing_concepts": len(result["missing_concepts"]),
        "accuracy": result["overall"]["accuracy"],
        "false_wanted": result["overall"]["false_wanted"],
        "gold_excluded": result["overall"]["gold_excluded"],
    }


async def _live(
    root: Path,
    profile: SpikeProfile,
    run_id: str,
    only: Sequence[int] | None,
    output: Path,
    credential_root: Path | None,
) -> dict[str, Any]:
    cases, system_text, batches = _load_inputs(root, profile)
    directory = output / run_id
    if directory.exists():
        raise SpikeError("a run id is written once; choose a new one")
    caller, usd_status, held = build_live_caller(
        root,
        profile,
        schema=response_schema(profile.max_reason_characters),
        credential_root=credential_root,
    )
    # The dedicated ledger is the authority on calls already billed (earlier run ids included).
    already = held
    usd_before = usd_status()
    outcomes: dict[tuple[int, int], CallOutcome] = {}

    def keep(ctx: CallContext, outcome: CallOutcome, row: dict[str, Any]) -> None:
        outcomes[(ctx.batch_index, ctx.attempt)] = outcome
        row["usd_month_to_date"] = usd_status().get("month_to_date_usd")

    state = await run_calls(
        batches,
        caller,
        system_text=system_text,
        run_id=run_id,
        max_billed_calls=profile.max_billed_calls,
        max_consecutive_failures=profile.max_consecutive_failures,
        max_reason_characters=profile.max_reason_characters,
        already_billed=already,
        only_batches=only,
        on_attempt=keep,
    )
    result = write_run(
        directory, profile=profile, cases=cases, batches=batches, state=state, outcomes=outcomes
    )
    return {
        "run_id": run_id,
        "billed": state.billed,
        "failed_attempts": state.failures_total,
        "stopped": state.stopped,
        "usd_before": usd_before,
        "usd_after": usd_status(),
        "overall": result["overall"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=["plan", "preflight", "dry-run", "run", "compare"])
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--scenario", choices=sorted(DRY_SCENARIOS), default="oracle")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--other-run-id", default=None, help="compare: the second run id")
    parser.add_argument(
        "--credential-root",
        type=Path,
        default=None,
        help="run: project root whose ignored .secrets/ holds the key (default: --project-root)",
    )
    parser.add_argument("--batches", default=None, help="comma-separated batch indexes (run)")
    parser.add_argument(
        "--confirm-paid-calls",
        type=int,
        default=None,
        help=f"run: must equal the profile cap; word {PAID_CONFIRMATION} is recorded with it",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.project_root.resolve()
    try:
        profile = load_profile(inside(root, args.profile))
        output = inside(root, profile.output_directory)
        if root / "runs" not in output.parents and output != root / "runs":
            raise SpikeError("output_directory must be under runs/")
        if args.command == "plan":
            cases, _, batches = _load_inputs(root, profile)
            report: dict[str, Any] = _plan_report(cases, batches)
        elif args.command == "preflight":
            report = _preflight(root, profile)
        elif args.command == "dry-run":
            report = asyncio.run(_dry_run(root, profile, args.scenario, output))
        elif args.command == "compare":
            if not args.run_id or not args.other_run_id:
                raise SpikeError("compare needs --run-id and --other-run-id")
            report = compare_runs(inside(output, args.run_id), inside(output, args.other_run_id))
        else:
            if args.confirm_paid_calls != profile.max_billed_calls or not args.run_id:
                raise SpikeError("run needs --run-id and --confirm-paid-calls equal to the cap")
            if not _CALL_ID.fullmatch(args.run_id):
                raise SpikeError("run id is invalid")
            try:
                only = None if args.batches is None else [int(x) for x in args.batches.split(",")]
            except ValueError:
                raise SpikeError("--batches must be comma-separated integers") from None
            report = asyncio.run(
                _live(root, profile, args.run_id, only, output, args.credential_root)
            )
    except SpikeError as error:
        print(f"refused: {error}")
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
