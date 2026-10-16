"""``rerank-pool``: rerank the candidate pool of one ``evaluate-windows`` run (step 22).

The pool of a query is the first ``pool_size`` concepts one stage of that run ranked; the
reranker scores (prompt, concept text) for each, and the pool is reordered by score (pool
rank breaks ties). Recall is reported for the reranked and the pool order of the same rows,
so the lift is measured on identical candidates; a gold outside the pool stays a miss. A
query whose pool is empty is never scored but keeps its row, counted as a miss.

Added candidates only add: each group is appended after the pool built so far, in this
order, and takes only the concepts the pool lacks:

- ``flagged_pool_size`` (step 23): the run's ``flagged_top`` (rule-6 ambiguous windows of
  ``concept_mentions``), marked ``flagged_only``;
- ``whole_prompt_pool_size`` (lever (b)): the first concepts of the whole-prompt dense
  ranking ``whole_top``, marked ``whole_only``; it reads no negation scope;
- ``restored_pool_size`` (lever (c)): the run's ``restored_top`` (plain windows of the
  restored prompt of a ``restore-prompts`` run), marked ``restored_only``.

An added candidate needs a negation check before it may be accepted
(``negation_checks``, decision 386). The profile's ``added_candidate_checks`` names the check
of each origin (decision 315): (a1) ``structural_check_v1`` on the original prompt
(``whole_only`` only), (a2) ``restored_check_v1`` on the pool run's restoration, or ``none``.
Both are planned under the pool run's window settings. Only a ``passed`` check makes an
added candidate accept-eligible; on ``failed`` or ``not_run`` it keeps its rank slot in the
``accept_eligible`` metrics and is never credited as gold.

``restored_prompt_scoring`` (decision 387) chooses how the reranker reads a restored
prompt: ``max_of_original_and_restored`` scores the pool against the original and the
restored prompt and keeps the higher score per candidate; ``original_only`` scores the
original prompt only. Either way the original-prompt order is reported too.

(d) entailment abstention (``image_correction.entailment_check``): after the pass above,
the same loaded reranker scores, with the profile's ``entailment_instruction``, the
admitted candidates among the first ``entailment_top_k`` slots of the reranked order. It
never reorders and never admits; the scores are only recorded here, and
``fit-entailment-floor`` fits the floor and measures acceptance on them. A prompt holding a
template field or a special token of the loaded tokenizer is ``not_run`` for (d).
``entailment_prompt_scoring`` reads the restored prompt like ``restored_prompt_scoring``
(the higher score counts), except for ``restored_only`` candidates, which only the
original prompt may vouch for. The (d) scores are bound to their own identity digest (the
reranker identity with the entailment instruction), never mixed with the first pass.

The run holds the in-process reranker through the profile's concept model pool
(``model_pool_profile``; on demand, the pool's host GPU lease covers the load), scores the
queries of one side in chunks with a cool-down between them, stops when the cumulative
per-prompt p95 exceeds the profile's limit (the partial report is still written), and
unloads in every case. A failed or timed-out (d) call ends the run like a failed first
pass: no row ever falls back to the first pass alone. Committed profiles and the artifact
manifest come from ``--code-root``; data, runs and model weights from ``--project-root``.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import math
import platform
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, get_args

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from image_correction.entailment_check import (
    ENTAILMENT_PROMPT_SCORING,
    NOT_RUN,
    ORIGINAL_ONLY_ORIGINS,
    REASON_MARKER,
    SCORED,
    CandidateEntailment,
    FloorFitSettings,
    PairScore,
    combine,
    entailment_slots,
    not_run,
    template_marker,
)

from .evaluate_concept_retrieval import (
    PER_QUERY_NAME,
    REPORT_NAME,
    UNCOVERED_SCRIPT,
    EvaluationError,
    _file_sha256,
    _grouped,
    _load_base,
    _write_report,
)
from .metrics import latency_summary, nearest_rank, rank_metrics
from .store import load_queries, parse_jsonl, resolve_root, sha256_bytes, store_root
from .vectors import concept_text
from .window_stage import STAGES, WindowSettings, plan_windows

# Protocol-bound: the profile's single top-level key and the pool member this run uses.
PROFILE_KEY = "rerank_eval"
RERANKER_MEMBER = "reranker"
SIDE_CHOICES = ("fit", "confirm", "all")
PASSED = "passed"
# Protocol-bound: the names of the negation checks a profile may assign to an added origin
# (module docstring); "none" runs no check, so the origin's candidates are never credited.
CHECK_NAMES = ("structural_check_v1", "restored_check_v1", "none")
# Safety-bound: ``structural_check_v1`` reads the original prompt only, so it cannot attest
# an origin whose candidates sit inside a negation scope of that prompt.
STRUCTURAL_ORIGINS = frozenset({"whole_only"})
# Protocol-bound: the origin of a pool candidate; added groups in append order, each with
# the pool-run row field it is read from.
PLAIN = "plain"
ADDED_ORIGINS = ("flagged_only", "whole_only", "restored_only")
_ADDED_SOURCES = {
    "flagged_only": ("flagged_top", "flagged_pool_size"),
    "whole_only": ("whole_top", "whole_prompt_pool_size"),
    "restored_only": ("restored_top", "restored_pool_size"),
}
# Protocol-bound placeholder for an ineligible candidate in the accept-eligible order: it
# keeps its slot and matches no gold (concept ids never contain a NUL).
_INELIGIBLE = "\x00ineligible"
RestoredPromptScoring = Literal["max_of_original_and_restored", "original_only"]
RESTORED_PROMPT_SCORING: tuple[str, ...] = get_args(RestoredPromptScoring)
# Protocol-bound: the orders and metric families every gold row reports.
ORDERS = ("reranked", "pool", "original", "accept_eligible", "accept_eligible_original")
# Wire-bound: the evaluation profile is a small YAML file.
_MAX_PROFILE_BYTES = 65_536


class PoolEmbedder(BaseModel):
    """The embedder the pool run must have used (its report's query identity)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    family: StrictStr = Field(min_length=1)
    model: StrictStr = Field(min_length=1)
    revision: StrictStr = Field(min_length=1)


class AddedCandidateChecks(BaseModel):
    """Which negation check may attest the candidates of each added origin (decision 315)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    flagged_only: StrictStr
    whole_only: StrictStr
    restored_only: StrictStr

    @field_validator("flagged_only", "whole_only", "restored_only")
    @classmethod
    def known_check(cls, value: str, info: ValidationInfo) -> str:
        if value not in CHECK_NAMES:
            raise ValueError(f"{info.field_name} must be one of {', '.join(CHECK_NAMES)}")
        if value == "structural_check_v1" and info.field_name not in STRUCTURAL_ORIGINS:
            raise ValueError(
                f"{info.field_name} may not take structural_check_v1: its candidates sit "
                "inside a negation scope of the original prompt"
            )
        return value


class RerankEvalProfile(BaseModel):
    """Validated ``rerank_eval`` block; every key is required (decision 315)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reranker_profile: StrictStr = Field(min_length=1)
    pool_stage: StrictStr
    pool_size: StrictInt = Field(ge=1)
    # Added candidates, appended in this order after the plain pool; 0 adds none.
    flagged_pool_size: StrictInt = Field(ge=0)
    whole_prompt_pool_size: StrictInt = Field(ge=0)
    restored_pool_size: StrictInt = Field(ge=0)
    restored_prompt_scoring: StrictStr
    added_candidate_checks: AddedCandidateChecks
    # (d) entailment abstention (module docstring): the second instruction, the slots it
    # scores, how it reads a restored prompt and how its floor is fitted.
    entailment_instruction: StrictStr = Field(min_length=1)
    entailment_top_k: StrictInt = Field(ge=1)
    entailment_prompt_scoring: StrictStr
    entailment_floor_fit: FloorFitSettings
    # The concept model pool profile the reranker is held through (decision 388(1)).
    model_pool_profile: StrictStr = Field(min_length=1)
    pool_embedder: PoolEmbedder
    query_chunk_size: StrictInt = Field(ge=1)
    cool_down_seconds: StrictFloat = Field(ge=0)
    stop_p95_seconds: StrictFloat = Field(gt=0)

    @field_validator("entailment_instruction")
    @classmethod
    def plain_instruction(cls, value: str) -> str:
        # The instruction is spliced into the pair template: one stripped line, no field tag.
        if value != value.strip() or "\n" in value or "\r" in value or template_marker(value, ()):
            raise ValueError(
                "entailment_instruction must be one stripped line without a template field"
            )
        return value

    @field_validator("entailment_prompt_scoring")
    @classmethod
    def known_entailment_scoring(cls, value: str) -> str:
        if value not in ENTAILMENT_PROMPT_SCORING:
            raise ValueError(
                f"entailment_prompt_scoring must be one of {', '.join(ENTAILMENT_PROMPT_SCORING)}"
            )
        return value

    @model_validator(mode="after")
    def top_k_within_the_pool(self) -> RerankEvalProfile:
        if self.entailment_top_k > self.documents_per_query:
            raise ValueError("entailment_top_k exceeds the largest pool of one query")
        return self

    @field_validator("pool_stage")
    @classmethod
    def known_stage(cls, value: str) -> str:
        if value not in STAGES:
            raise ValueError(f"pool_stage must be one of {', '.join(STAGES)}")
        return value

    @field_validator("restored_prompt_scoring")
    @classmethod
    def known_scoring(cls, value: str) -> str:
        if value not in RESTORED_PROMPT_SCORING:
            raise ValueError(
                f"restored_prompt_scoring must be one of {', '.join(RESTORED_PROMPT_SCORING)}"
            )
        return value

    @field_validator("cool_down_seconds", "stop_p95_seconds")
    @classmethod
    def finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("must be finite")
        return value

    @property
    def documents_per_query(self) -> int:
        """The largest pool one query can reach: the plain pool plus every added group."""

        return (
            self.pool_size
            + self.flagged_pool_size
            + self.whole_prompt_pool_size
            + self.restored_pool_size
        )


def _under_configs(code_root: Path, path: Path) -> Path:
    base = (code_root / "configs").resolve()
    resolved = (path if path.is_absolute() else code_root / path).resolve()
    if not resolved.is_relative_to(base):
        raise EvaluationError(f"{path} must lie under the code root's configs/")
    return resolved


def load_rerank_eval_profile(code_root: Path, path: Path) -> tuple[RerankEvalProfile, Path]:
    from image_correction.config import UniqueKeySafeLoader

    resolved = _under_configs(code_root, path)
    data = resolved.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise EvaluationError("the rerank evaluation profile is empty or too large")
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
        if not isinstance(raw, dict) or set(raw) != {PROFILE_KEY}:
            raise EvaluationError(f"the profile holds exactly one {PROFILE_KEY!r} block")
        return RerankEvalProfile.model_validate(raw[PROFILE_KEY]), resolved
    except (UnicodeError, yaml.YAMLError, ValidationError) as error:
        raise EvaluationError(f"{path} is not a valid rerank evaluation profile: {error}") from None


def _pool_rows(
    root: Path, run_id: str, stage: str, side: str
) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    run_dir = store_root(root) / "reports" / run_id
    report_bytes = (run_dir / REPORT_NAME).read_bytes()
    report = json.loads(report_bytes)
    if not isinstance(report, dict) or "stages" not in report:
        raise EvaluationError(f"run {run_id} is not an evaluate-windows run")
    if side != "all" and report["inputs"]["split_sha256"] is None:
        raise EvaluationError(f"run {run_id} has no split, so it has no {side} side")
    rows = [
        row
        for row in parse_jsonl(
            (run_dir / PER_QUERY_NAME).read_bytes(), str(run_dir / PER_QUERY_NAME)
        )
        if row["stage"] == stage and (side == "all" or row["side"] == side)
    ]
    identifiers = [row["query_id"] for row in rows]
    if len(set(identifiers)) != len(identifiers):
        raise EvaluationError(f"run {run_id} has a query twice in stage {stage}")
    return report, sha256_bytes(report_bytes), rows


def _check_pool_run(
    report: Mapping[str, Any],
    profile: RerankEvalProfile,
    base_sha: str,
    query_sha: str,
) -> None:
    inputs = report["inputs"]
    if inputs["base_sha256"] != base_sha or inputs["queries_sha256"] != query_sha:
        raise EvaluationError("the pool run was made for another base or query set")
    identity = inputs["query_identity"]
    expected = profile.pool_embedder
    if (identity["family"], identity["model"], identity["revision"]) != (
        expected.family,
        expected.model,
        expected.revision,
    ):
        raise EvaluationError("the pool run used another embedder than the profile names")
    kept = max(report["settings"]["ks"])
    if profile.pool_size > kept:
        raise EvaluationError("the pool run keeps fewer candidates than pool_size")
    if profile.flagged_pool_size:
        if report["settings"].get("unaccented_cue_spans") != "keep_flagged":
            raise EvaluationError("flagged_pool_size needs a pool run with keep_flagged cue spans")
        if profile.flagged_pool_size > kept:
            raise EvaluationError("the pool run keeps fewer flagged candidates than requested")
    if profile.whole_prompt_pool_size:
        if "whole_prompt_ranking" not in report["settings"]:
            raise EvaluationError("whole_prompt_pool_size needs a pool run with whole_top rows")
        if profile.whole_prompt_pool_size > kept:
            raise EvaluationError("the pool run keeps fewer whole-prompt candidates than requested")
    restorations = inputs.get("restorations_run_id")
    if profile.restored_pool_size:
        if restorations is None:
            raise EvaluationError("restored_pool_size needs a pool run with restorations")
        if profile.restored_pool_size > kept:
            raise EvaluationError("the pool run keeps fewer restored candidates than requested")
    if profile.restored_prompt_scoring != "original_only" and restorations is None:
        # The setting would be silently ignored without restored prompts.
        raise EvaluationError(
            f"restored_prompt_scoring {profile.restored_prompt_scoring} needs a pool run "
            "with restorations"
        )
    if profile.entailment_prompt_scoring != "original_only" and restorations is None:
        raise EvaluationError(
            f"entailment_prompt_scoring {profile.entailment_prompt_scoring} needs a pool run "
            "with restorations"
        )


def _added_summary(
    rows: Sequence[Mapping[str, Any]], gold: Sequence[Mapping[str, Any]], origin: str
) -> dict[str, Any]:
    first = [row for row in rows if row["top1_origin"] == origin]
    # A top-1 from an added group is accept-eligible only when its check passed.
    eligible = [row for row in first if row["negation_checks"].get(origin) == PASSED]
    checked = [row["negation_checks"][origin] for row in rows if row[origin]]
    return {
        "queries_with_candidates": sum(1 for row in rows if row[origin]),
        "checks": {value: checked.count(value) for value in sorted(set(checked))},
        # Gold queries whose every pooled gold came from this group alone.
        "gold_only_via": sum(
            1
            for row in gold
            if any(value == origin for value in row["gold_origin"].values())
            and all(value in (origin, None) for value in row["gold_origin"].values())
        ),
        "top1": len(first),
        "top1_gold": sum(1 for row in first if row["reranked_order"][0] in row["gold"]),
        "top1_forbidden": sum(1 for row in first if row["reranked_order"][0] in row["forbid"]),
        "top1_without_gold": sum(1 for row in first if not row["gold"]),
        "top1_accept_eligible": len(eligible),
        "top1_accept_eligible_forbidden": sum(
            1 for row in eligible if row["reranked_order"][0] in row["forbid"]
        ),
    }


def _summary(rows: Sequence[Mapping[str, Any]], ks: Sequence[int]) -> dict[str, Any]:
    """Mean recall per order over gold rows; top scores of the rest."""

    gold = [row for row in rows if row["gold"]]
    others = [row for row in rows if not row["gold"]]
    summary: dict[str, Any] = {"queries": len(rows), "gold_queries": len(gold)}
    if gold:
        for name in ORDERS:
            metrics = [row[f"{name}_metrics"] for row in gold]
            summary[name] = {
                "recall_at": {
                    str(k): sum(item["recall_at"][str(k)] for item in metrics) / len(gold)
                    for k in ks
                },
                "mrr": sum(item["reciprocal_rank"] for item in metrics) / len(gold),
            }
        summary["gold_in_pool"] = sum(1 for row in gold if row["gold_in_pool"]) / len(gold)
    top = [row["max_score"] for row in others if row["max_score"] is not None]
    summary["no_gold_top_score"] = {
        "queries": len(others),
        "p50": nearest_rank(top, 0.5),
        "p95": nearest_rank(top, 0.95),
        "max": max(top, default=None),
    }
    forbidding = [row for row in rows if row["forbid"]]

    def forbidden_first(order: str) -> int:
        # An empty pool has no top-1.
        return sum(1 for row in forbidding if row[order][:1] and row[order][0] in row["forbid"])

    summary["forbidden_top1"] = {
        "queries": len(forbidding),
        "reranked": forbidden_first("reranked_order"),
        "pool": forbidden_first("pool_order"),
        "original": forbidden_first("reranked_original_order"),
        # A forbidden top-1 acceptance could take: plain, or added with a passed check.
        "accept_eligible": sum(
            1
            for row in forbidding
            if row["reranked_order"][:1]
            and row["reranked_order"][0] in row["forbid"]
            and _admitted(row["reranked_order"][0], row["origins"], row["negation_checks"])
        ),
    }
    flagged_top1 = [row for row in rows if row["top1_flagged_only"]]
    summary["flagged_only"] = {
        "queries_with_candidates": sum(1 for row in rows if row["flagged_only"]),
        "gold_only_via_flagged": sum(1 for row in gold if row["gold_only_via_flagged"]),
        # Every flagged-only top-1; ``added`` splits out the accept-eligible ones.
        "top1": len(flagged_top1),
        "top1_gold": sum(1 for row in flagged_top1 if row["reranked_order"][0] in row["gold"]),
        "top1_forbidden": sum(
            1 for row in flagged_top1 if row["reranked_order"][0] in row["forbid"]
        ),
        "top1_without_gold": sum(1 for row in flagged_top1 if not row["gold"]),
    }
    summary["added"] = {origin: _added_summary(rows, gold, origin) for origin in ADDED_ORIGINS}
    summary["restored_scored_queries"] = sum(1 for row in rows if row["restored_scored"])
    results = [row["entailment"][c] for row in rows for c in row["entailment_slots"]]
    reasons = [item["reason"] for item in results if item["status"] == NOT_RUN]
    prompts = [str(row["entailment_prompt"]) for row in rows]
    summary["entailment"] = {
        "prompts": {value: prompts.count(value) for value in sorted(set(prompts))},
        "slot_candidates": len(results),
        "scored": sum(1 for item in results if item["status"] == SCORED),
        "not_run": {reason: reasons.count(reason) for reason in sorted(set(reasons))},
    }
    return summary


def _sections(rows: Sequence[Mapping[str, Any]], ks: Sequence[int]) -> dict[str, Any]:
    """Decision 370: uncovered-script rows are reported apart from every gated aggregate."""

    def summarize(group: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return _summary(group, ks)

    gated = [row for row in rows if not row["uncovered_script"]]
    return {
        "all": summarize(gated),
        "by_side": _grouped(gated, lambda row: row["side"], summarize),
        "by_slice": _grouped(gated, lambda row: row["slice"], summarize),
        "by_language": _grouped(gated, lambda row: row["language"], summarize),
        UNCOVERED_SCRIPT: summarize([row for row in rows if row["uncovered_script"]]),
    }


@dataclass(frozen=True)
class _Work:
    """One query's pool: candidates in append order with their origin, and the prompts."""

    pool_row: Mapping[str, Any]
    text: str
    # The restored prompt the reranker also reads, or None.
    restored_text: str | None
    pool: list[str]
    origins: dict[str, str]
    documents: list[str]
    # The negation check result per added origin for this prompt (``negation_checks``).
    checks: Mapping[str, str]
    # The restored prompt (d) also reads (``entailment_prompt_scoring``), or None.
    entailment_restored_text: str | None = None


@dataclass(frozen=True)
class _EntailmentPass:
    """What the (d) pass needs: its instruction, slots, text policy and the loaded
    tokenizer's special tokens (refused inside a prompt)."""

    instruction: str
    top_k: int
    scoring: str
    special_tokens: tuple[str, ...]


@dataclass(frozen=True)
class _Entailment:
    """The (d) outcome of one prompt."""

    prompt: str  # "scored", "not_run" (a marker) or "no_slots"
    slots: list[str]
    results: dict[str, CandidateEntailment]
    latency: float | None


def _pool_window_settings(report: Mapping[str, Any]) -> tuple[WindowSettings, Any]:
    """The pool run's mention-plan settings, so the checks read the plans it scored."""

    settings = report["settings"]
    try:
        windows = WindowSettings(
            max_words=settings["window_max_words"],
            max_unspaced_characters=settings["window_max_unspaced_characters"],
            max_windows=settings["max_windows_per_prompt"],
            include_whole_prompt=settings["include_whole_prompt"],
            negation_scope=settings["negation_scope"],
            unaccented_cue_spans=settings["unaccented_cue_spans"],
        )
        return windows, settings["uncovered_script_negation"]
    except KeyError as missing:
        raise EvaluationError(f"the pool run reports no window setting {missing}") from None


def negation_checks(
    text: str,
    restoration: Mapping[str, Any] | None,
    windows: WindowSettings,
    policy: Any,
    assignment: Mapping[str, str],
) -> dict[str, str]:
    """The check of each added origin for one prompt, as the profile's ``assignment`` names
    it; ``restoration`` is its row of the pool run's restorations run (None: no run, or the
    run did not select the prompt)."""

    from image_correction.negation_checks import restored_check, structural_check

    original = plan_windows(text, windows, policy)
    status = None if restoration is None else restoration["status"]
    restored = (
        plan_windows(restoration["restored_text"], windows, policy)
        if restoration is not None and status == "restored"
        else None
    )
    runners: dict[str, Callable[[], str]] = {
        "structural_check_v1": lambda: structural_check(original),
        "restored_check_v1": lambda: restored_check(original, status, restored),
        "none": lambda: "not_run",
    }
    return {origin: runners[assignment[origin]]() for origin in ADDED_ORIGINS}


def _admitted(concept: str, origins: Mapping[str, str], checks: Mapping[str, str]) -> bool:
    """Plain, or an added candidate whose own origin's check passed (never another's)."""

    origin = origins[concept]
    return origin == PLAIN or checks.get(origin) == PASSED


def _assemble(
    pool_row: Mapping[str, Any], profile: RerankEvalProfile
) -> tuple[list[str], dict[str, str]]:
    """The plain pool, then each added group's first concepts the pool lacks (only adds)."""

    pool = [item["concept_id"] for item in pool_row["top"][: profile.pool_size]]
    origins = dict.fromkeys(pool, PLAIN)
    for origin in ADDED_ORIGINS:
        field, size_key = _ADDED_SOURCES[origin]
        size = getattr(profile, size_key)
        if not size:
            continue
        for item in pool_row[field][:size]:
            concept = item["concept_id"]
            if concept not in origins:
                origins[concept] = origin
                pool.append(concept)
    return pool, origins


def _order(pool: Sequence[str], scores: Mapping[str, float]) -> list[str]:
    position = {concept: index for index, concept in enumerate(pool)}
    return sorted(pool, key=lambda concept: (-scores[concept], position[concept]))


def _eligible(
    order: Sequence[str],
    origins: Mapping[str, str],
    optional: Sequence[str],
    checks: Mapping[str, str],
) -> list[str]:
    """The order acceptance may use: an added candidate without a passed check keeps its
    slot but is never gold.

    Optional concepts stay (the metrics drop them anyway)."""

    return [
        concept if _admitted(concept, origins, checks) or concept in optional else _INELIGIBLE
        for concept in order
    ]


def _scores(
    pool: Sequence[str], result: Any | None, restored_result: Any | None
) -> tuple[dict[str, float], dict[str, float] | None, dict[str, float]]:
    """The original, restored and final (higher of the two) score of each candidate."""

    original = dict(zip(pool, result.scores if result is not None else (), strict=True))
    restored = (
        None if restored_result is None else dict(zip(pool, restored_result.scores, strict=True))
    )
    final = (
        original
        if restored is None
        else {concept: max(original[concept], restored[concept]) for concept in pool}
    )
    return original, restored, final


def _row(
    item: _Work,
    result: Any | None,
    restored_result: Any | None,
    latencies: tuple[float, float | None] | None,
    ks: Sequence[int],
    entailment: _Entailment | None = None,
) -> dict[str, Any]:
    """One report row; an empty pool has no ``result`` and no latency. ``entailment`` is
    the (d) outcome (None: the pass did not run for this row)."""

    pool_row, pool, origins = item.pool_row, item.pool, item.origins
    original, restored, final = _scores(pool, result, restored_result)
    reranked = _order(pool, final)
    original_order = _order(pool, original)
    results = [r for r in (result, restored_result) if r is not None]
    tokens = [count for r in results for count in r.token_counts]
    gold, optional = pool_row["gold"], pool_row["optional"]
    added = {origin: [c for c in pool if origins[c] == origin] for origin in ADDED_ORIGINS}
    entailment_seconds = (
        entailment.latency if entailment is not None and entailment.latency is not None else 0.0
    )
    row: dict[str, Any] = {
        key: pool_row[key]
        for key in (
            "query_id",
            "side",
            "slice",
            "source_slice",
            "uncovered_script",
            "language",
            "style",
            "mode",
            "gold",
            "optional",
            "forbid",
        )
    }
    row.update(
        {
            "pool_order": list(pool),
            "reranked_order": reranked,
            "reranked_original_order": original_order,
            "scores": {concept: final[concept] for concept in reranked},
            "scores_original": original,
            "scores_restored": restored,
            "restored_scored": restored is not None,
            "max_score": max(final.values(), default=None),
            "gold_in_pool": any(concept in origins for concept in gold),
            "origins": dict(origins),
            **added,
            # The check of each origin that added a candidate to this pool.
            "negation_checks": {
                origin: item.checks[origin] for origin in ADDED_ORIGINS if added[origin]
            },
            "top1_origin": origins[reranked[0]] if reranked else None,
            "top1_flagged_only": bool(reranked) and origins[reranked[0]] == "flagged_only",
            "gold_origin": {g: origins.get(g) for g in gold},
            "gold_only_via_flagged": bool(gold)
            and any(origins.get(g) == "flagged_only" for g in gold)
            and not any(origins.get(g) not in ("flagged_only", None) for g in gold),
            "gold_scores": {g: final.get(g) for g in gold},
            "forbid_scores": {f: final[f] for f in pool_row["forbid"] if f in final},
            "max_pair_tokens": max(tokens, default=None),
            "truncated_pairs": sum(sum(r.truncated) for r in results),
            "latency_seconds": None
            if latencies is None
            else sum(value for value in latencies if value is not None) + entailment_seconds,
            "latency_original_seconds": None if latencies is None else latencies[0],
            "latency_restored_seconds": None if latencies is None else latencies[1],
            # (d): the slots in reranked order and each slot's result; never an order.
            "entailment_prompt": None if entailment is None else entailment.prompt,
            "entailment_slots": [] if entailment is None else list(entailment.slots),
            "entailment": {}
            if entailment is None
            else {c: entailment.results[c].as_json() for c in entailment.slots},
            "latency_entailment_seconds": None if entailment is None else entailment.latency,
        }
    )
    if gold:
        row["reranked_metrics"] = rank_metrics(reranked, gold, optional, ks)
        row["pool_metrics"] = rank_metrics(pool, gold, optional, ks)
        row["original_metrics"] = rank_metrics(original_order, gold, optional, ks)
        row["accept_eligible_metrics"] = rank_metrics(
            _eligible(reranked, origins, optional, item.checks), gold, optional, ks
        )
        row["accept_eligible_original_metrics"] = rank_metrics(
            _eligible(original_order, origins, optional, item.checks), gold, optional, ks
        )
    return row


async def _rerank(
    backend: Any,
    work: Sequence[_Work],
    profile: RerankEvalProfile,
    request_timeout: float,
    ks: Sequence[int],
    sleep: Callable[[float], Awaitable[None]],
    *,
    entailment: _EntailmentPass,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    stopped: dict[str, Any] = {"stopped": False, "chunks": 0}

    async def score(
        item: _Work, text: str, documents: Sequence[str], instruction: str | None = None
    ) -> tuple[Any, float]:
        started = time.perf_counter()
        call = (
            backend.score(text, documents)
            if instruction is None
            else backend.score(text, documents, instruction=instruction)
        )
        try:
            result = await asyncio.wait_for(call, timeout=request_timeout)
        except TimeoutError:
            raise EvaluationError(
                f"query {item.pool_row['query_id']} exceeded the reranker request timeout"
            ) from None
        if len(result.scores) != len(documents):
            raise EvaluationError("the reranker returned another number of scores")
        return result, time.perf_counter() - started

    async def entail(item: _Work, order: Sequence[str]) -> _Entailment:
        """(d) for one prompt: the slots of ``order``, each scored or ``not_run``."""

        slots = entailment_slots(
            order, lambda concept: _admitted(concept, item.origins, item.checks), entailment.top_k
        )
        if not slots:
            return _Entailment("no_slots", [], {}, None)
        restored = (
            item.entailment_restored_text
            if entailment.scoring == "max_of_original_and_restored"
            else None
        )
        texts = [item.text] if restored is None else [item.text, restored]
        if any(template_marker(text, entailment.special_tokens) for text in texts):
            return _Entailment(NOT_RUN, slots, {c: not_run(REASON_MARKER) for c in slots}, None)
        document = dict(zip(item.pool, item.documents, strict=True))
        results = {
            c: not_run(REASON_MARKER)
            for c in slots
            if template_marker(document[c], entailment.special_tokens)
        }
        asked = [c for c in slots if c not in results]
        if not asked:
            return _Entailment(SCORED, slots, results, None)
        first, seconds = await score(
            item, item.text, [document[c] for c in asked], entailment.instruction
        )
        original = {
            c: PairScore(value, cut)
            for c, value, cut in zip(asked, first.scores, first.truncated, strict=True)
        }
        on_restored: dict[str, PairScore] = {}
        vouched = [c for c in asked if item.origins[c] not in ORIGINAL_ONLY_ORIGINS]
        if restored is not None and vouched:
            second, more = await score(
                item, restored, [document[c] for c in vouched], entailment.instruction
            )
            seconds += more
            on_restored = {
                c: PairScore(value, cut)
                for c, value, cut in zip(vouched, second.scores, second.truncated, strict=True)
            }
        for c in asked:
            results[c] = combine(
                item.origins[c], original[c], on_restored.get(c), entailment.scoring
            )
        return _Entailment(SCORED, slots, results, seconds)

    for offset in range(0, len(work), profile.query_chunk_size):
        if offset:
            await sleep(profile.cool_down_seconds)
        for item in work[offset : offset + profile.query_chunk_size]:
            if not item.pool:
                # Nothing to score: the row stays in the report as a miss.
                rows.append(_row(item, None, None, None, ks, _Entailment("no_slots", [], {}, None)))
                continue
            result, first = await score(item, item.text, item.documents)
            restored_result, second = None, None
            if item.restored_text is not None:
                restored_result, second = await score(item, item.restored_text, item.documents)
            # (d) reads the order this pass produced; a failure here ends the run.
            _, _, final = _scores(item.pool, result, restored_result)
            outcome = await entail(item, _order(item.pool, final))
            latencies.append(first + (second or 0.0) + (outcome.latency or 0.0))
            rows.append(_row(item, result, restored_result, (first, second), ks, outcome))
        stopped["chunks"] += 1
        p95 = nearest_rank(latencies, 0.95)
        if p95 is not None and p95 > profile.stop_p95_seconds:
            stopped.update({"stopped": True, "reason": "p95_latency_exceeded", "p95": p95})
            break
    return rows, stopped


def _restorations(
    root: Path,
    pool_report: Mapping[str, Any],
    base_sha: str,
    query_sha: str,
    texts: Mapping[str, str],
) -> dict[str, dict[str, Any]]:
    """The rows of the pool run's restorations run, read under the restorer identity the
    pool run recorded (a pool run that read restorations must have recorded one) and bound
    to its report digest; empty when the pool run read none."""

    from image_correction.diacritics_restoration import RestorerIdentity

    from .restore_prompts import load_restorations

    inputs = pool_report["inputs"]
    run_id = inputs.get("restorations_run_id")
    if run_id is None:
        return {}
    recorded = inputs.get("restorer_identity")
    if not isinstance(recorded, dict):
        raise EvaluationError("the pool run records no restorer identity for its restorations")
    try:
        identity = RestorerIdentity.model_validate(recorded)
    except ValidationError:
        raise EvaluationError("the pool run records an invalid restorer identity") from None
    _, digest, rows = load_restorations(root, run_id, base_sha, query_sha, texts, restorer=identity)
    if digest != inputs["restorations_report_sha256"]:
        raise EvaluationError("the restorations run changed after the pool run read it")
    return rows


def run(
    arguments: argparse.Namespace,
    *,
    inner_factory: Any | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Rerank one side of a pool run; ``inner_factory`` replaces the Transformers loader."""

    from image_correction.concept_model_pool import (
        ConceptModelPool,
        ConceptModelPoolError,
        load_concept_model_pool,
    )
    from image_correction.paths import ProjectPaths
    from image_correction.reranker import load_reranker_profile

    root = resolve_root(arguments.project_root)
    code_root = resolve_root(arguments.code_root) if arguments.code_root else root
    profile, profile_path = load_rerank_eval_profile(code_root, arguments.profile)
    reranker_path = _under_configs(code_root, Path(profile.reranker_profile))
    reranker = load_reranker_profile(code_root, reranker_path)
    service = reranker.service
    if len(service.device_ids) != 1:
        raise EvaluationError("the evaluation runs one reranker worker on exactly one device")
    if profile.documents_per_query > service.max_documents_per_request:
        raise EvaluationError(
            "pool_size plus the added pool sizes exceeds the reranker max_documents_per_request"
        )
    pool_path = _under_configs(code_root, Path(profile.model_pool_profile))
    try:
        model_pool, _ = load_concept_model_pool(code_root, pool_path)
    except ConceptModelPoolError as error:
        raise EvaluationError(str(error)) from None
    member_path = _under_configs(code_root, Path(model_pool.members.reranker.profile))
    if member_path != reranker_path:
        raise EvaluationError("the model pool names another reranker profile")
    if model_pool.device_id != service.device_ids[0]:
        raise EvaluationError("the model pool runs on another device than the reranker")

    def lease_terms(sharing: Any) -> Any:
        return None if sharing is None else (sharing.mode, sharing.lease_directory)

    # The pool holds the reranker's GPU lease, so both must name the same lease protocol.
    if lease_terms(model_pool.gpu_sharing) != lease_terms(service.gpu_sharing):
        raise EvaluationError("the model pool and the reranker use different GPU leases")
    # D7: (d) scores carry their own identity digest, so they can never pass for the first's.
    entailment_identity = service.identity.model_copy(
        update={"instruction": profile.entailment_instruction}
    )
    if profile.entailment_instruction == service.identity.instruction:
        raise EvaluationError("entailment_instruction must differ from the reranker instruction")
    if len(profile.entailment_instruction) > service.max_query_characters:
        raise EvaluationError("entailment_instruction exceeds the reranker max_query_characters")
    ks = sorted(set(arguments.k))
    if max(ks) > profile.pool_size:
        raise EvaluationError("a reported k exceeds pool_size")
    report_dir = store_root(root) / "reports" / arguments.run_id
    if report_dir.exists():
        raise EvaluationError(f"run {arguments.run_id} already exists")
    concepts, base_manifest = _load_base(arguments, root)
    queries, query_manifest = load_queries(root, arguments.queries, concepts)
    pool_report, pool_report_sha, pool_rows = _pool_rows(
        root, arguments.pool_run_id, profile.pool_stage, arguments.side
    )
    _check_pool_run(pool_report, profile, base_manifest["sha256"], query_manifest["sha256"])
    projection = pool_report["settings"]["text_projection"]
    texts = {query.query_id: query.text for query in queries}
    windows, policy = _pool_window_settings(pool_report)
    assignment = profile.added_candidate_checks.model_dump()
    restorations = _restorations(
        root, pool_report, base_manifest["sha256"], query_manifest["sha256"], texts
    )
    restored_texts = {
        query_id: row["restored_text"]
        for query_id, row in restorations.items()
        if row["status"] == "restored"
    }
    restored_prompts = {} if profile.restored_prompt_scoring == "original_only" else restored_texts
    entailment_restored = (
        {} if profile.entailment_prompt_scoring == "original_only" else restored_texts
    )
    documents = {concept.concept_id: concept_text(concept, projection) for concept in concepts}
    work: list[_Work] = []
    for pool_row in pool_rows:
        text = texts.get(pool_row["query_id"])
        pool, origins = _assemble(pool_row, profile)
        if text is None or any(concept not in documents for concept in pool):
            raise EvaluationError(f"pool row {pool_row['query_id']} is not in the base or set")
        restored = restored_prompts.get(pool_row["query_id"])
        entailment_text = entailment_restored.get(pool_row["query_id"])
        pool_documents = [documents[concept] for concept in pool]
        # Refuse before the model loads; the backend applies the same bounds per request.
        if any(
            len(prompt) > service.max_query_characters
            for prompt in (text, restored or "", entailment_text or "")
        ) or any(len(document) > service.max_document_characters for document in pool_documents):
            raise EvaluationError(f"query {pool_row['query_id']} exceeds the reranker bounds")
        checks = negation_checks(
            text, restorations.get(pool_row["query_id"]), windows, policy, assignment
        )
        work.append(
            _Work(pool_row, text, restored, pool, origins, pool_documents, checks, entailment_text)
        )
    empty = sum(1 for item in work if not item.pool)

    # The precision baseline must be set before anything imports Torch.
    from image_correction import resources

    resources.initialize_owned_torch_precision((service.identity.allow_tf32,), "cli")
    if inner_factory is None:
        from image_correction.qwen_reranker_backend import TransformersQwenRerankerBackendFactory

        inner_factory = TransformersQwenRerankerBackendFactory(root, manifest_root=code_root)
    device_id = service.device_ids[0]
    factory = inner_factory

    class _Bounded:
        """The loaded backend, closed within the reranker profile's close timeout."""

        def __init__(self, backend: Any) -> None:
            self.backend = backend

        async def aclose(self) -> None:
            await asyncio.wait_for(self.backend.aclose(), timeout=service.close_timeout_seconds)

    async def load() -> _Bounded:
        loaded = await asyncio.wait_for(
            factory(service, device_id=device_id), timeout=service.load_timeout_seconds
        )
        return _Bounded(loaded)

    async def execute() -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
        started = time.perf_counter()
        timing: dict[str, Any] = {}
        pool = ConceptModelPool(
            model_pool, ProjectPaths(root), {RERANKER_MEMBER: load}, code_root=code_root
        )
        # Returning the member unloads it on demand; closing the pool unloads a warm one.
        async with pool, pool.use(RERANKER_MEMBER) as bounded:
            backend = bounded.backend
            timing["load_seconds"] = time.perf_counter() - started
            special = getattr(backend, "special_tokens", None)
            tokens = special() if callable(special) else None
            if not tokens or not all(isinstance(t, str) and t for t in tokens):
                raise EvaluationError("the reranker reports no special tokens for (d)")
            rows, stopped = await _rerank(
                backend,
                work,
                profile,
                service.request_timeout_seconds,
                ks,
                sleep,
                entailment=_EntailmentPass(
                    profile.entailment_instruction,
                    profile.entailment_top_k,
                    profile.entailment_prompt_scoring,
                    tuple(tokens),
                ),
            )
            timing["peak_vram_reserved_bytes"] = backend.peak_vram_bytes()
            closing = time.perf_counter()
        timing["unload_seconds"] = time.perf_counter() - closing
        timing["total_seconds"] = time.perf_counter() - started
        return rows, stopped, timing

    rows, stopped, timing = asyncio.run(execute())
    latencies = [row["latency_seconds"] for row in rows if row["latency_seconds"] is not None]
    original_latencies = [
        row["latency_original_seconds"]
        for row in rows
        if row["latency_original_seconds"] is not None
    ]
    restored_latencies = [
        row["latency_restored_seconds"]
        for row in rows
        if row["latency_restored_seconds"] is not None
    ]
    entailment_latencies = [
        row["latency_entailment_seconds"]
        for row in rows
        if row["latency_entailment_seconds"] is not None
    ]
    tokens = [float(row["max_pair_tokens"]) for row in rows if row["max_pair_tokens"] is not None]
    sizes = [float(len(row["pool_order"])) for row in rows]
    report = {
        "run_id": arguments.run_id,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "inputs": {
            "profile": profile_path.relative_to(code_root).as_posix(),
            "profile_sha256": _file_sha256(profile_path),
            "reranker_profile": reranker_path.relative_to(code_root).as_posix(),
            "reranker_profile_sha256": _file_sha256(reranker_path),
            "reranker_identity": service.identity.model_dump(mode="json"),
            "reranker_identity_sha256": service.identity.digest(),
            # D7: the (d) scores' own identity; never equal to the first pass's.
            "entailment_identity": entailment_identity.model_dump(mode="json"),
            "entailment_identity_sha256": entailment_identity.digest(),
            "model_pool_profile": pool_path.relative_to(code_root).as_posix(),
            "model_pool_profile_sha256": _file_sha256(pool_path),
            "manifest_sha256": service.manifest_sha256,
            "pool_run_id": arguments.pool_run_id,
            "pool_report_sha256": pool_report_sha,
            "pool_query_identity": pool_report["inputs"]["query_identity"],
            "restorations_run_id": pool_report["inputs"].get("restorations_run_id"),
            "restorations_report_sha256": pool_report["inputs"].get("restorations_report_sha256"),
            "base_sha256": base_manifest["sha256"],
            "queries_sha256": query_manifest["sha256"],
            "split_sha256": pool_report["inputs"]["split_sha256"],
        },
        "settings": {
            **profile.model_dump(mode="json"),
            "side": arguments.side,
            "ks": ks,
            "text_projection": projection,
            "device_id": device_id,
            "order": "score_desc_then_pool_rank",
            # In-process backend calls, one prompt at a time: not a service latency.
            "latency_scope": "in_process_per_prompt",
        },
        "run": {
            **stopped,
            **timing,
            "queries_selected": len(pool_rows),
            "queries_scored": len(latencies),
            "queries_with_empty_pool": empty,
            "queries_scored_on_restored_prompt": len(restored_latencies),
            "latency_seconds": latency_summary(latencies),
            "latency_original_seconds": latency_summary(original_latencies),
            "latency_restored_seconds": latency_summary(restored_latencies),
            "latency_entailment_seconds": {
                **latency_summary(entailment_latencies),
                "count": len(entailment_latencies),
            },
            "pool_residency": model_pool.resource_residency,
            "pool_size": {
                "p50": nearest_rank(sizes, 0.5),
                "p95": nearest_rank(sizes, 0.95),
                "max": max(sizes, default=None),
            },
            "max_pair_tokens": {
                "p95": nearest_rank(tokens, 0.95),
                "max": max(tokens, default=None),
            },
            "truncated_pairs": sum(row["truncated_pairs"] for row in rows),
        },
        "sections": _sections(rows, ks),
    }
    _write_report(report_dir, report, rows)
    return {
        "report": str(report_dir / REPORT_NAME),
        "run": {
            key: report["run"][key] for key in ("stopped", "queries_scored", "latency_seconds")
        },
        "all": report["sections"]["all"],
    }


def command_rerank_pool(arguments: argparse.Namespace) -> dict[str, Any]:
    return run(arguments)
