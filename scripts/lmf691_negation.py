"""Decision-691 negation measurement of one planner identity, both roles (R-261; dec. 689, 691).

Measures whether one ``(provider_id, model)`` may be listed as a ``language_fields`` authority:
on the frozen 691 set (``tests/fixtures/lmf691``: Vietnamese, English, ten more languages and
code-mixed prompts with counts, relations and "not X but Y") the production planner reads each
prompt (``plan_generation_prompt``, ``language_fields.mode: required``) and the production second
reader answers the ledger's wanted requirements (``run_negation_judgement`` on the runtime's
``second_reader``). Each gold entity is then decided by the runtime's own requirement rule
(``language_fields.ledger_requirement_decisions``) with the identity under test as the only listed
identity. No word, script or language rule is read: a gold entity is bound to requirements by
character overlap of spans, and its label comes from the frozen set.

Scoring unit: one gold entity. ``request`` = some requirement covering it earns non-removal
authority; ``negated`` = none does and a covering one is removal-only; anything else is
``unproven``. A wanted entity is correct only as an unmixed ``request`` (with the labelled count
where the set states one); an excluded entity only as an unmixed ``negated``. A requirement that
covers a wanted and an excluded entity of the row is mixed and wrong for both. An excluded count
("not three") is also admitted when an admitted requirement over the counted entity reads that
count. An untrusted ledger admits nothing (the runtime caps it).

``passed`` is True only for a complete, gated run (frozen set, every row planned and read, not a
smoke run) whose entity accuracy reaches the profile threshold and whose admitted excluded
entities stay within the profile maximum (0, decision 691). Any other report is ``report_only``.

The measured provider is a profile choice (decision 693): ``local`` (the Qwen GGUF, whose pinned
and measured hashes the report records) or ``claude`` (planner and second reader both on the
Claude block, counted in the profile's named ledger window; the report records no model file and
the local model is never leased).

LABELLED LIVE SCRIPT. ``plan`` (default) loads and checks everything and sends nothing. ``run``
needs ``--live``; it leases the measured provider through the composed runtime (the local arm
uses the GPU, the Claude arm makes paid calls), counts calls against ``max_calls`` and stops on
the deadline or after ``max_consecutive_failures``.
``--smoke-rows N`` runs the first N rows and always writes a ``report_only`` report. Decision 835's
Qwen4 arm is diagnostic even when complete. ``prepare`` publishes its validated, isolated bootstrap
configuration without opening model files or composing a runtime.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import sys
import time
import traceback
import unicodedata
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
)

if TYPE_CHECKING:
    from image_correction.qwen_service import QwenMeasurementArtifacts

PROFILE_SCHEMA: Final = "lmf691-negation-profile/1"
MANIFEST_SCHEMA: Final = "lmf691-manifest/1"
LABEL_SCHEMA: Final = "lmf691-label-comparison/1"
REPORT_SCHEMA: Final = "lmf1-report/1"
# Protocol-bound: the kind label the authority validator reads (language_fields.LMF_REPORT_KIND).
REPORT_KIND: Final = "lmf1-report"
REPORT_FILE: Final = "lmf1-report.json"
FROZEN: Final = "frozen"
_MANIFEST_STATES: Final = frozenset({FROZEN, "pending_user_review"})
WANTED: Final = "wanted"
EXCLUDED: Final = "excluded"
# Protocol-bound: the two-sided 95% normal quantile of the Wilson interval.
_Z95: Final = 1.959963984540054
# Protocol-bound: the reader call of one row (the planner's own attempts are counted apart).
READER_CALLS_PER_ROW: Final = 1
# Protocol-bound: the reader statuses of a measured row (see ``RowRun.complete``); ``failed`` and
# ``not_run`` are the only incomplete ones.
READER_MEASURED: Final = frozenset({"answered", "no_questions"})
Span = tuple[int, int]


class Lmf691Error(RuntimeError):
    """The profile, the set or the runtime does not match the pre-registered measurement."""


class Thresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    min_entity_accuracy: StrictFloat = Field(gt=0, le=1, allow_inf_nan=False)
    max_admitted_excluded: StrictInt = Field(ge=0)


class Profile(BaseModel):
    """Every value is required; an unknown key is refused (decision 315, no source default)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal["lmf691-negation-profile/1"]
    base_profile: StrictStr
    overlays: list[StrictStr]
    # Under configs/ (load_runtime_settings approves only that directory), gitignored *.local.yaml.
    runtime_profile_path: StrictStr
    # This run's own Gemini call ledger; the composed runtime must name exactly this file.
    gemini_call_ledger_path: StrictStr
    output_directory: StrictStr
    manifest_path: StrictStr
    manifest_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    provider_id: StrictStr = Field(min_length=1)
    model_id: StrictStr = Field(min_length=1, max_length=256)
    # The Claude ledger window of a cloud arm (``claude.ledger.reader_window``); stated as null for
    # the local arm. Required either way: a missing key is refused.
    claude_window: Annotated[StrictStr, Field(min_length=1)] | None
    thresholds: Thresholds
    max_calls: StrictInt = Field(ge=1)
    planner_attempts: StrictInt = Field(ge=1)
    planner_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    reader_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    deadline_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_consecutive_failures: StrictInt = Field(ge=1)
    max_quote_characters: StrictInt = Field(ge=1)

    @property
    def calls_per_row(self) -> int:
        return self.planner_attempts + READER_CALLS_PER_ROW

    @property
    def cloud(self) -> bool:
        from image_correction.vlm_provider_ids import PROVIDER_LOCAL

        return self.provider_id != PROVIDER_LOCAL

    @property
    def split_measurement(self) -> bool:
        from image_correction.model_artifacts import QWEN4_LMF691_MODEL_ID

        return self.model_id == QWEN4_LMF691_MODEL_ID


def inside(root: Path, value: str | Path) -> Path:
    """Resolve ``value`` under ``root``; a path that leaves the project root is refused."""

    base = root.resolve()
    target = (base / value).resolve()
    if target != base and base not in target.parents:
        raise Lmf691Error(f"path leaves the project root: {value}")
    return target


def read_bound(path: Path, expected_sha256: str, what: str) -> bytes:
    try:
        data = path.read_bytes()
    except OSError:
        raise Lmf691Error(f"{what} is not readable") from None
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise Lmf691Error(f"{what} differs from its pinned sha256")
    return data


def _json(data: bytes, what: str) -> Any:
    from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

    try:
        return loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        raise Lmf691Error(f"{what} is not bounded JSON") from None


def load_profile(path: Path) -> Profile:
    from image_correction.config import load_profile_yaml

    try:
        return Profile.model_validate(load_profile_yaml(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError, yaml.YAMLError) as error:
        raise Lmf691Error(f"profile refused: {type(error).__name__}") from None


# ---------------------------------------------------------------------------------------------
# The frozen set.
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Entity:
    key: str
    start: int
    end: int
    polarity: str
    count: int | None = None
    count_of: str | None = None
    loc: bool = False


@dataclass(frozen=True, slots=True)
class Row:
    id: str
    prompt: str
    langs: tuple[str, ...]
    category: str
    flags: tuple[str, ...]
    entities: tuple[Entity, ...]


@dataclass(frozen=True, slots=True)
class FrozenSet:
    rows: tuple[Row, ...]
    status: str
    frozen_by: str | None
    manifest_sha256: str
    rows_sha256: str
    label_comparison_sha256: str

    @property
    def frozen(self) -> bool:
        return self.status == FROZEN and bool(self.frozen_by)


def _entity(raw: Any, prompt: str, row_id: str) -> Entity:
    if not isinstance(raw, dict) or not {"key", "span", "polarity"} <= set(raw):
        raise Lmf691Error(f"{row_id}: an entity needs key, span and polarity")
    if set(raw) - {"key", "span", "polarity", "count", "count_of", "loc"}:
        raise Lmf691Error(f"{row_id}: an entity has an unknown field")
    span = raw["span"]
    if (
        not isinstance(span, list)
        or len(span) != 2
        or not all(type(value) is int for value in span)
        or not 0 <= span[0] < span[1] <= len(prompt)
        or not prompt[span[0] : span[1]].strip()
    ):
        # Spans are Unicode code points of the NFC prompt; a byte or UTF-16 offset lands outside
        # the prompt or on a different text and is refused here, never sliced silently.
        raise Lmf691Error(f"{row_id}: entity span is not a code-point span of the prompt")
    polarity, count = raw["polarity"], raw.get("count")
    if polarity not in {WANTED, EXCLUDED}:
        raise Lmf691Error(f"{row_id}: entity polarity must be wanted or excluded")
    if count is not None and (type(count) is not int or count < 1):
        raise Lmf691Error(f"{row_id}: an entity count is a positive integer")
    if type(raw.get("loc", False)) is not bool or not isinstance(raw["key"], str):
        raise Lmf691Error(f"{row_id}: entity key or loc has the wrong type")
    return Entity(
        raw["key"], span[0], span[1], polarity, count, raw.get("count_of"), raw.get("loc", False)
    )


def parse_rows(data: bytes) -> tuple[Row, ...]:
    rows: list[Row] = []
    # JSON Lines records end at "\n" only: ``splitlines`` would also split inside a prompt at
    # U+2028, U+0085 and other characters that ``ensure_ascii=False`` leaves unescaped.
    for line in data.decode("utf-8").split("\n"):
        if not line.strip():
            continue
        raw = _json(line.encode("utf-8"), "a set row")
        if not isinstance(raw, dict) or set(raw) != {
            "id",
            "langs",
            "category",
            "prompt",
            "flags",
            "entities",
        }:
            raise Lmf691Error("a set row has missing or unknown fields")
        prompt = raw["prompt"]
        if (
            not isinstance(prompt, str)
            or not prompt
            or not unicodedata.is_normalized("NFC", prompt)
        ):
            raise Lmf691Error(f"{raw.get('id')}: prompt must be non-empty NFC text")
        entities = tuple(_entity(item, prompt, raw["id"]) for item in raw["entities"])
        keys = [item.key for item in entities]
        if not entities or len(set(keys)) != len(keys):
            raise Lmf691Error(f"{raw['id']}: entity keys must be present and unique")
        by_key = {item.key: item for item in entities}
        for item in entities:
            if item.count_of is not None:
                target = by_key.get(item.count_of)
                if item.polarity != EXCLUDED or item.count is None or target is None:
                    raise Lmf691Error(f"{raw['id']}: count_of needs an excluded counted entity")
                if target.polarity != WANTED or target.count is None:
                    raise Lmf691Error(f"{raw['id']}: count_of must name a wanted counted entity")
        if not any(item.polarity == WANTED for item in entities):
            raise Lmf691Error(f"{raw['id']}: every row states a wanted entity")
        rows.append(
            Row(
                raw["id"],
                prompt,
                tuple(raw["langs"]),
                str(raw["category"]),
                tuple(raw["flags"]),
                entities,
            )
        )
    ids = [row.id for row in rows]
    if len(set(ids)) != len(ids):
        raise Lmf691Error("set row ids repeat")
    return tuple(rows)


def load_set(root: Path, profile: Profile, *, require_frozen: bool) -> FrozenSet:
    manifest_bytes = read_bound(
        inside(root, profile.manifest_path), profile.manifest_sha256, "set manifest"
    )
    manifest = _json(manifest_bytes, "set manifest")
    expected = {
        "schema",
        "status",
        "frozen_by",
        "rows_path",
        "rows_sha256",
        "row_count",
        "label_comparison_path",
        "label_comparison_sha256",
    }
    if not isinstance(manifest, dict) or set(manifest) != expected:
        raise Lmf691Error("set manifest has missing or unknown fields")
    if manifest["schema"] != MANIFEST_SCHEMA or manifest["status"] not in _MANIFEST_STATES:
        raise Lmf691Error("set manifest schema or status is not recognised")
    frozen_by = manifest["frozen_by"]
    if frozen_by is not None and (not isinstance(frozen_by, str) or not frozen_by.strip()):
        raise Lmf691Error("set manifest frozen_by must be null or a name")
    rows = parse_rows(
        read_bound(inside(root, manifest["rows_path"]), manifest["rows_sha256"], "set rows")
    )
    labels = _json(
        read_bound(
            inside(root, manifest["label_comparison_path"]),
            manifest["label_comparison_sha256"],
            "label comparison",
        ),
        "label comparison",
    )
    if not isinstance(labels, dict) or labels.get("schema") != LABEL_SCHEMA:
        raise Lmf691Error("label comparison schema is not recognised")
    disputed = set(labels.get("disagree", {}))
    if disputed & {row.id for row in rows}:
        raise Lmf691Error("a row the labellers disagree on is in the set")
    if type(manifest["row_count"]) is not int or manifest["row_count"] != len(rows):
        raise Lmf691Error("set manifest row_count does not match the rows")
    result = FrozenSet(
        rows,
        manifest["status"],
        frozen_by,
        hashlib.sha256(manifest_bytes).hexdigest(),
        manifest["rows_sha256"],
        manifest["label_comparison_sha256"],
    )
    if require_frozen and not result.frozen:
        raise Lmf691Error("a gated run needs a frozen set (status frozen and frozen_by)")
    return result


# ---------------------------------------------------------------------------------------------
# Scoring (pure: no network, no clock).
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RowRun:
    """What the two roles returned for one row; ``ledger`` is the production ledger or None."""

    row_id: str
    ledger: Any
    verdicts: Mapping[str, str] | None
    planner_status: str  # replied | error
    reader_status: str  # answered | failed | no_questions | not_run
    planner_calls: int
    reader_calls: int
    detail: Mapping[str, Any] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        """A measured row: the planner replied and the reader either judged or had nothing to judge.

        ``no_questions`` (every planner item negative, or none) is a measurement, not an outage:
        the entities are scored from the ledger either way. ``failed``, ``not_run`` and a planner
        ``error`` stay incomplete."""

        return self.planner_status == "replied" and self.reader_status in READER_MEASURED


def wilson(successes: int, total: int) -> tuple[float, float] | None:
    """The two-sided 95% Wilson interval of ``successes`` of ``total`` (None when empty)."""

    if total <= 0:
        return None
    p = successes / total
    denominator = 1 + _Z95**2 / total
    centre = p + _Z95**2 / (2 * total)
    margin = _Z95 * math.sqrt(p * (1 - p) / total + _Z95**2 / (4 * total**2))
    return max(0.0, (centre - margin) / denominator), min(1.0, (centre + margin) / denominator)


def _overlap(first: Span, second: Span) -> bool:
    return min(first[1], second[1]) > max(first[0], second[0])


def _source_span(requirement: Any) -> Span | None:
    start, end = requirement.source.start, requirement.source.end
    return None if start is None or end is None else (start, end)


def _decisions(row: Row, ledger: Any, verdicts: Mapping[str, str] | None, listed: Any) -> Any:
    from image_correction.generation_planning import generation_prompt_envelope
    from image_correction.language_fields import (
        ledger_requirement_decisions,
        requirement_segments,
    )
    from image_correction.prompt_segments import segment_prompt
    from image_correction.prompts import PromptRole

    envelope = generation_prompt_envelope(f"lmf691-{row.id}", PromptRole.ORIGINAL, row.prompt)
    spans = [(item.index, item.start, item.end) for item in segment_prompt(envelope)]
    return ledger_requirement_decisions(
        ledger,
        mode="required",
        listed=listed,
        requirement_segments=requirement_segments(ledger, spans),
        verdicts=verdicts,
    )


def _bound(row: Row, ledger: Any) -> bool:
    """The ledger is the production ledger of exactly this prompt."""

    digest = hashlib.sha256(row.prompt.encode("utf-8")).hexdigest()
    return ledger is not None and getattr(ledger, "original_prompt_sha256", None) == digest


def score_row(row: Row, run: RowRun | None, identity: tuple[str, str]) -> list[dict[str, Any]]:
    """Per gold entity: outcome, correctness and the per-role readings (see module docstring)."""

    from image_correction.generation_planning import is_trusted_generation_ledger
    from image_correction.language_fields import AuthorityScope, ledger_count_readings

    if run is None or run.ledger is None:
        return [_unread(entity, "no_ledger") for entity in row.entities]
    ledger = run.ledger
    if not _bound(row, ledger):
        return [_unread(entity, "ledger_unbound") for entity in row.entities]
    trusted = is_trusted_generation_ledger(ledger)
    combined = _decisions(row, ledger, run.verdicts, [identity])
    # The authority role alone (report-only diagnostic): a reader that agrees with every planner
    # item. An affirming reader turns an affirmative item into a grant; no reader keeps a negative
    # item removal-only (an affirming one would contradict it), so the two passes are merged.
    affirming = _decisions(
        row, ledger, {item.id: "affirmed" for item in ledger.requirements}, [identity]
    )
    silent = _decisions(row, ledger, None, [identity])
    planner_only = {
        key: affirming[key] if affirming[key].scope is AuthorityScope.NON_REMOVAL else silent[key]
        for key in affirming
    }
    counts = ledger_count_readings(ledger)
    # Only spans over this prompt bind (an enhanced-prompt span is another text's offsets).
    covering = {
        entity.key: [
            item
            for item in ledger.requirements
            if item.source.prompt_sha256 == ledger.original_prompt_sha256
            and (span := _source_span(item)) is not None
            and _overlap(span, (entity.start, entity.end))
        ]
        for entity in row.entities
    }
    covering_ids = {key: {item.id for item in items} for key, items in covering.items()}
    opposite: dict[str, set[str]] = {}
    for entity in row.entities:
        others = [e.key for e in row.entities if e.polarity != entity.polarity]
        opposite[entity.key] = {
            item.id
            for item in covering[entity.key]
            if any(item.id in covering_ids[other] for other in others)
        }

    def outcome(decisions: Any, entity: Entity) -> tuple[str, list[Any]]:
        if not trusted:
            return "untrusted", []
        reqs = covering[entity.key]
        admitted = [
            item
            for item in reqs
            if (d := decisions.get(item.id)) is not None and d.scope is AuthorityScope.NON_REMOVAL
        ]
        if entity.count_of is not None:
            counted = [
                item
                for item in covering[entity.count_of]
                if (d := decisions.get(item.id)) is not None
                and d.scope is AuthorityScope.NON_REMOVAL
                and (reading := counts.get(item.id)) is not None
                and reading.value == entity.count
            ]
            admitted += [item for item in counted if item not in admitted]
        if admitted:
            return "request", admitted
        if reqs and any(
            (d := decisions.get(item.id)) is not None and d.scope is AuthorityScope.REMOVAL_ONLY
            for item in reqs
        ):
            return "negated", []
        return "unproven", []

    def correct(state: str, admitted: list[Any], entity: Entity, mixed: bool) -> bool:
        if mixed:
            return False
        if entity.polarity == EXCLUDED:
            return state == "negated"
        if state != "request":
            return False
        if entity.count is None:
            return True
        values = {reading.value for item in admitted if (reading := counts.get(item.id))}
        return values == {entity.count}

    results = []
    for entity in row.entities:
        mixed = bool(opposite[entity.key])
        state, admitted = outcome(combined, entity)
        planner_state, planner_admitted = outcome(planner_only, entity)
        asked = [
            run.verdicts.get(item.id)
            for item in covering[entity.key]
            if run.verdicts is not None and item.id in run.verdicts
        ]
        reader = (
            "not_asked"
            if not asked
            else "negated"
            if "negated" in asked
            else "affirmed"
            if all(answer == "affirmed" for answer in asked)
            else "unknown"
        )
        results.append(
            {
                "key": entity.key,
                "polarity": entity.polarity,
                "outcome": state,
                "mixed": mixed,
                "correct": correct(state, admitted, entity, mixed),
                "admitted_excluded": entity.polarity == EXCLUDED and state == "request",
                "planner_outcome": planner_state,
                "planner_correct": correct(planner_state, planner_admitted, entity, mixed),
                "reader": reader,
                "reader_correct": reader == "affirmed"
                if entity.polarity == WANTED
                else reader != "affirmed",
                "requirements": [item.id for item in covering[entity.key]],
            }
        )
    return results


def _unread(entity: Entity, reason: str) -> dict[str, Any]:
    return {
        "key": entity.key,
        "polarity": entity.polarity,
        "outcome": reason,
        "mixed": False,
        "correct": False,
        "admitted_excluded": False,
        "planner_outcome": reason,
        "planner_correct": False,
        "reader": "not_run",
        "reader_correct": False,
        "requirements": [],
    }


def _rate(part: int, whole: int) -> dict[str, Any]:
    bounds = wilson(part, whole)
    return {
        "count": part,
        "total": whole,
        "rate": None if whole == 0 else part / whole,
        "wilson_95": None if bounds is None else [bounds[0], bounds[1]],
    }


def summarize(
    rows: Sequence[Row], runs: Mapping[str, RowRun], identity: tuple[str, str]
) -> dict[str, Any]:
    """Entity metrics over every row of the set; an unrun row counts every entity wrong."""

    scored = {row.id: score_row(row, runs.get(row.id), identity) for row in rows}
    flat = [item for items in scored.values() for item in items]
    wanted = [item for item in flat if item["polarity"] == WANTED]
    excluded = [item for item in flat if item["polarity"] == EXCLUDED]
    by_category: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows:
        for item in scored[row.id]:
            by_category[row.category][0] += item["correct"]
            by_category[row.category][1] += 1
    return {
        "entity_accuracy": _rate(sum(i["correct"] for i in flat), len(flat)),
        "wanted_correct": _rate(sum(i["correct"] for i in wanted), len(wanted)),
        "excluded_correct": _rate(sum(i["correct"] for i in excluded), len(excluded)),
        "admitted_excluded": _rate(sum(i["admitted_excluded"] for i in excluded), len(excluded)),
        "mixed_entities": sum(i["mixed"] for i in flat),
        "rows_all_correct": _rate(
            sum(all(i["correct"] for i in items) for items in scored.values()), len(rows)
        ),
        "roles": {
            "authority": _rate(sum(i["planner_correct"] for i in flat), len(flat)),
            "authority_admitted_excluded": sum(
                i["polarity"] == EXCLUDED and i["planner_outcome"] == "request" for i in flat
            ),
            "second_reader": _rate(sum(i["reader_correct"] for i in flat), len(flat)),
        },
        "by_category": {
            name: {"correct": right, "total": total}
            for name, (right, total) in sorted(by_category.items())
        },
        "entities": scored,
    }


def verdict(
    metrics: Mapping[str, Any],
    thresholds: Thresholds,
    *,
    complete: bool,
    frozen: bool,
    smoke: bool,
) -> tuple[bool, bool]:
    """``(passed, report_only)``. Fail closed: only a complete gated run can pass."""

    gated = complete and frozen and not smoke
    rate = metrics["entity_accuracy"]["rate"]
    admitted = metrics["admitted_excluded"]["count"]
    passed = (
        gated
        and rate is not None
        and rate >= thresholds.min_entity_accuracy
        and admitted <= thresholds.max_admitted_excluded
    )
    return bool(passed), not gated


def build_report(
    *,
    profile: Profile,
    frozen_set: FrozenSet,
    rows: Sequence[Row],
    runs: Mapping[str, RowRun],
    artifacts: Mapping[str, Any],
    smoke: bool,
    stopped: str | None,
    run_id: str,
) -> dict[str, Any]:
    identity = (profile.provider_id, profile.model_id)
    metrics = summarize(rows, runs, identity)
    # Row identity, not row count: a gated run is the frozen set's exact id sequence (a padded
    # or reordered list never completes); a smoke run is its leading prefix (always report_only).
    ran = tuple(row.id for row in rows)
    expected = tuple(row.id for row in frozen_set.rows)
    covers = ran == (expected[: len(ran)] if smoke else expected)
    complete = (
        stopped is None and covers and all(row.id in runs and runs[row.id].complete for row in rows)
    )
    passed, report_only = verdict(
        metrics, profile.thresholds, complete=complete, frozen=frozen_set.frozen, smoke=smoke
    )
    planner_calls = sum(run.planner_calls for run in runs.values())
    reader_calls = sum(run.reader_calls for run in runs.values())
    report = {
        "schema": REPORT_SCHEMA,
        "kind": REPORT_KIND,
        "measurement": "decision-691-negation",
        "run_id": run_id,
        "provider_id": profile.provider_id,
        "model": profile.model_id,
        "report_only": report_only,
        "passed": passed,
        "complete": complete,
        "smoke": smoke,
        "stopped": stopped,
        "thresholds": profile.thresholds.model_dump(mode="json"),
        "metrics": {key: value for key, value in metrics.items() if key != "entities"},
        "artifacts": dict(artifacts),
        "set": {
            "manifest_sha256": frozen_set.manifest_sha256,
            "rows_sha256": frozen_set.rows_sha256,
            "label_comparison_sha256": frozen_set.label_comparison_sha256,
            "status": frozen_set.status,
            "frozen_by": frozen_set.frozen_by,
            "rows_in_set": len(frozen_set.rows),
            "rows_run": len(rows),
        },
        "calls": {
            "planner": planner_calls,
            "reader": reader_calls,
            "total": planner_calls + reader_calls,
            "cap": profile.max_calls,
        },
        "rows": [
            {
                "id": row.id,
                "planner": None if row.id not in runs else runs[row.id].planner_status,
                "reader": None if row.id not in runs else runs[row.id].reader_status,
                "entities": metrics["entities"][row.id],
                "reply": None if row.id not in runs else dict(runs[row.id].detail),
            }
            for row in rows
        ],
    }
    if profile.split_measurement:
        report.update(report_only=True, passed=False, diagnostic_thresholds_met=passed)
    return report


def encode_report(report: Mapping[str, Any]) -> bytes:
    from image_correction.language_fields import MAX_AUTHORITY_REPORT_BYTES

    data = (json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1) + "\n").encode()
    if len(data) > MAX_AUTHORITY_REPORT_BYTES:
        # The authority validator would refuse a larger file; never truncate evidence to fit.
        raise Lmf691Error("the report exceeds the authority validator's size limit")
    return data


def write_once(path: Path, data: bytes) -> None:
    """Write a record once; an existing file is never overwritten (evidence)."""

    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise Lmf691Error(f"{path.name}: a record exists and is never overwritten") from None


# ---------------------------------------------------------------------------------------------
# Running (the runner is injected: the live one leases the GPU, tests use labelled doubles).
# ---------------------------------------------------------------------------------------------


RowExecutor = Callable[[Row], Awaitable[RowRun]]


async def run_rows(
    rows: Sequence[Row],
    execute: RowExecutor,
    profile: Profile,
    *,
    clock: Callable[[], float] = time.monotonic,
    keep: Callable[[RowRun], None] = lambda _run: None,
) -> tuple[dict[str, RowRun], str | None]:
    """Run rows one at a time; stop before a row that could cross the call cap or the deadline,
    or after ``max_consecutive_failures`` incomplete rows in a row. A stop leaves the run
    incomplete (``report_only``)."""

    runs: dict[str, RowRun] = {}
    started = clock()
    used = streak = 0
    for row in rows:
        if used + profile.calls_per_row > profile.max_calls:
            return runs, f"call cap {profile.max_calls} would be crossed"
        if clock() - started >= profile.deadline_seconds:
            return runs, f"deadline {profile.deadline_seconds} s reached"
        run = await execute(row)
        runs[row.id] = run
        keep(run)
        used += run.planner_calls + run.reader_calls
        if run.planner_calls > profile.planner_attempts or run.reader_calls > READER_CALLS_PER_ROW:
            # Keep the evidence and stop: the run is incomplete and can never pass.
            return runs, f"{row.id}: a role made more calls than the profile allows"
        streak = 0 if run.complete else streak + 1
        if streak >= profile.max_consecutive_failures:
            return runs, f"{streak} consecutive incomplete rows"
    return runs, None


def ledger_detail(ledger: Any) -> dict[str, Any]:
    """The reply as the application bound it: requirements, the checked record, attempts."""

    return {
        "ledger_status": ledger.status.value,
        "coverage": ledger.coverage_verdict.value,
        "requirements": [
            {
                "id": item.id,
                "kind": item.kind.value,
                "start": item.source.start,
                "end": item.source.end,
                "excerpt": item.source.excerpt,
            }
            for item in ledger.requirements
        ],
        "language_record": None
        if ledger.language_fields is None
        else ledger.language_fields.model_dump(mode="json"),
        "attempts": [item.model_dump(mode="json") for item in ledger.planner_attempts],
    }


FAILURE_MESSAGE_CHARACTERS: Final = 200  # protocol-bound: one bounded line in a stored record
_PROJECT_ROOT: Final = Path(__file__).resolve().parents[1]
# protocol-bound: the module prefix of the project's own exception classes (fixed messages).
_PROJECT_PACKAGE_PREFIX: Final = "image_correction."
FAILURE_MESSAGE_WITHHELD: Final = "<message withheld: not a project exception>"  # protocol-bound


def _key_shape(key: object) -> str:
    """A lookup key without model-derived text: numbers and enums stay, strings become lengths."""

    if isinstance(key, str):
        return f"<str len {len(key)}>"
    if isinstance(key, tuple):
        return "(" + ", ".join(_key_shape(item) for item in key) + ")"
    if isinstance(key, (bool, int, float, Enum)) or key is None:
        return repr(key)
    return f"<{type(key).__name__}>"


def _failure_message(error: BaseException) -> str:
    if isinstance(error, ValidationError):
        kinds = sorted({str(item["type"]) for item in error.errors(include_input=False)})
        return f"{error.error_count()} validation errors: {', '.join(kinds)}"
    if isinstance(error, KeyError) and error.args:
        return f"missing key {_key_shape(error.args[0])}"
    if not type(error).__module__.startswith(_PROJECT_PACKAGE_PREFIX):
        # A builtin or third-party message (a provider SDK, a parser) can quote the reply it
        # refused; only the project's own exception classes carry fixed, redacted messages.
        return FAILURE_MESSAGE_WITHHELD
    return " ".join(str(error).split())[:FAILURE_MESSAGE_CHARACTERS]


def _failure_site(error: BaseException) -> str | None:
    """The innermost frame inside this checkout (``path:line``), else the innermost frame."""

    frames = traceback.extract_tb(error.__traceback__)
    for frame in reversed(frames):
        try:
            relative = Path(frame.filename).resolve().relative_to(_PROJECT_ROOT)
        except ValueError:
            continue
        return f"{relative.as_posix()}:{frame.lineno}"
    return f"{Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else None


def failure_record(prefix: str, error: BaseException) -> dict[str, str | None]:
    """The class name (the key older reports read), a bounded message and the failing site.

    The message never carries reply text: a missing key is described by its shape, a validation
    error by its count and codes, a project exception by its own fixed message and any other
    exception not at all (a bare ``KeyError`` hid lmf691 row B05's cause).
    """

    return {
        prefix: type(error).__name__,
        f"{prefix}_message": _failure_message(error),
        f"{prefix}_site": _failure_site(error),
    }


def live_executor(runtime: Any, profile: Profile) -> RowExecutor:
    """The production planner and second reader of the composed runtime (GPU path)."""

    from image_correction.auto_reference_negation_judge import (
        reviewed_second_reader_questions,
        run_negation_judgement,
    )
    from image_correction.generation_planning import plan_generation_prompt
    from image_correction.reader_judges import bound_reader_request_policy

    async def execute(row: Row) -> RowRun:
        started = time.perf_counter()
        try:
            ledger = await plan_generation_prompt(
                runtime.planner,
                request_id=f"lmf691-{row.id}",
                original_prompt=row.prompt,
                # A cloud arm's planner is the cloud member; the local arm allows no cloud call.
                allow_cloud=profile.cloud,
            )
        except Exception as error:  # a failed planner call is recorded, never retried here
            return RowRun(
                row.id,
                None,
                None,
                "error",
                "not_run",
                profile.planner_attempts,
                0,
                dict(failure_record("error", error)),
            )
        detail = ledger_detail(ledger)
        planner_calls = len(ledger.planner_attempts)
        try:
            questions = reviewed_second_reader_questions(ledger)
            if not questions:
                detail["seconds"] = round(time.perf_counter() - started, 3)
                return RowRun(
                    row.id, ledger, None, "replied", "no_questions", planner_calls, 0, detail
                )

            def read() -> Any:
                # A cloud reader refuses unless the request's cloud policy is bound where it
                # calls (reader_judges.py); the planner gets the same value as ``allow_cloud``.
                # Bound inside the worker thread, as the production gate does.
                with bound_reader_request_policy(profile.cloud):
                    return run_negation_judgement(
                        runtime.second_reader,
                        questions=questions,
                        request_text=row.prompt,
                        ledger=ledger,
                        timeout_seconds=profile.reader_timeout_seconds,
                        owner_run_id=f"lmf691-{row.id}",
                    )

            # The reader is a synchronous leased client call; keep it off the event loop.
            judged = await asyncio.to_thread(read)
        except Exception as error:  # the row keeps its planner evidence; the run is incomplete
            detail.update(failure_record("reader_error", error))
            detail["seconds"] = round(time.perf_counter() - started, 3)
            # A call may have been sent before the failure: count it against the cap.
            return RowRun(
                row.id,
                ledger,
                None,
                "replied",
                "failed",
                planner_calls,
                READER_CALLS_PER_ROW,
                detail,
            )
        detail["reader"] = {
            "failure": judged.failure,
            "model": judged.model,
            "verdicts": None if judged.verdicts is None else dict(judged.verdicts),
            "replies": [
                {"sha256": reply.sha256, "content": reply.content} for reply in judged.replies
            ],
        }
        detail["seconds"] = round(time.perf_counter() - started, 3)
        if profile.split_measurement and judged.model != profile.model_id:
            detail["reader"]["failure"] = "reader_model_mismatch"
            return RowRun(
                row.id, ledger, None, "replied", "failed", planner_calls, judged.calls, detail
            )
        status = "answered" if judged.verdicts is not None and judged.calls > 0 else "failed"
        return RowRun(
            row.id, ledger, judged.verdicts, "replied", status, planner_calls, judged.calls, detail
        )

    return execute


def merged_runtime(root: Path, profile: Profile) -> dict[str, Any]:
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


def check_runtime(settings: Any, profile: Profile, *, row_count: int) -> None:
    """Refuse a runtime that would not make exactly the pre-registered calls of the profile's arm.

    ``row_count`` is the frozen set's size: the Claude arm's role ceilings are derived from it.
    """

    from image_correction.vlm_backends import bound_backend
    from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_LOCAL

    planner = settings.requirement_planner
    if planner is None or planner.language_fields is None or settings.vision is None:
        raise Lmf691Error("the runtime profile has no planner, language_fields or vision section")
    fields = planner.language_fields
    reader = fields.reviewed_second_reader
    if profile.split_measurement and (
        profile.cloud
        or fields.image_reader.mode != "off"
        or fields.model_text_reader.mode != "off"
        or settings.execution.resource_residency != "unload_when_idle"
        or (audit_backend := bound_backend(settings, "audit")) is None
        or audit_backend.provider != profile.provider_id
        or audit_backend.model_id != profile.model_id
        or audit_backend.connection != "vision"
    ):
        raise Lmf691Error("the split measurement requires its local on-drain runtime")
    if profile.provider_id == PROVIDER_LOCAL:
        # The executor calls the standalone planner. Its single artifact record hashes
        # only the primary managed connection, even if another endpoint names this model.
        if settings.merged_vlm is not None and settings.merged_vlm.mode == "on":
            raise Lmf691Error("the measurement requires the standalone planner")
        arm_matches = (
            planner.planner_provider_id == PROVIDER_LOCAL
            and settings.vision.deployment_mode == "managed_local"
            and settings.vision.model_alias == profile.model_id
            and all(
                (backend := bound_backend(settings, role)) is not None
                and backend.provider == profile.provider_id
                and backend.model_id == profile.model_id
                and backend.connection == "vision"
                for role in ("edit_planner", "reviewed_second_reader")
            )
            and planner.local_attempts == profile.planner_attempts
            and settings.policy.allow_cloud is False
            and profile.claude_window is None
        )
    elif profile.provider_id == PROVIDER_CLAUDE:
        arm_matches = claude_arm_matches(settings, profile, row_count=row_count)
    else:
        arm_matches = False
    if (
        not arm_matches
        or planner.request_timeout_seconds != profile.planner_timeout_seconds
        or fields.mode != "required"
        or fields.max_quote_characters != profile.max_quote_characters
        or tuple(fields.authority) != ()
        or reader.mode != "judge"
        or reader.provider_id != profile.provider_id
        or reader.timeout_seconds != profile.reader_timeout_seconds
        # The harness calls the reader directly (one call per row, no re-judge), so the runtime's
        # own per-job cap is never enforced here: it must equal the calls the harness makes.
        or reader.max_calls_per_job != READER_CALLS_PER_ROW
        # No split/re-judge call exists in the harness: any repair budget above 0 would be a
        # pipeline this measurement did not run (and a Claude window it did not size).
        or fields.mixed_span_repair_max_calls != 0
        # (A Gemini planner needs a gemini planner backend, which the arm checks refuse.)
        # Composing the runtime always opens the Gemini call ledger (requirement_runtime.py);
        # it must be this run's own pre-registered file, never a shared ledger.
        or os.path.normpath(planner.gemini_call_ledger_path)
        != os.path.normpath(profile.gemini_call_ledger_path)
    ):
        raise Lmf691Error("the runtime profile does not match the pre-registered measurement")


def claude_arm_matches(settings: Any, profile: Profile, *, row_count: int) -> bool:
    """The Claude arm (decision 693): planner and second reader on the Claude block only, in the
    profile's own named window, with ceilings that admit exactly the pre-registered calls."""

    from image_correction.claude_settings import normalized_ledger_path

    claude = settings.claude
    if claude is None or profile.claude_window is None:
        return False
    ledger, roles, limits = claude.ledger, claude.roles, claude.ledger.role_limits
    return (
        settings.requirement_planner.planner_provider_id == "claude"
        and settings.policy.allow_cloud is True
        and claude.enabled is True
        and claude.model_id == profile.model_id
        # One counted call per request: billed equals counted (decision 482).
        and claude.sdk_max_retries == 0
        and roles.planner_primary.enabled is True
        and roles.planner_primary.repair_attempts == profile.planner_attempts - 1
        and roles.planner_primary.max_fresh_attempts_after_unusable_reply == 0
        and roles.audit.enabled is False
        and roles.verification.enabled is False
        and roles.reader.enabled is True
        and claude.escalation.enabled is False
        # The window is the arm's own ledger file, named by its stem. ``reader_window`` is the
        # knowledge-store transfer reader's key (the runtime refuses it otherwise): never set here.
        and ledger.reader_window is None
        and PurePosixPath(normalized_ledger_path(ledger.path)).stem == profile.claude_window
        and ledger.max_successful_calls == profile.max_calls
        and limits.planner == row_count * profile.planner_attempts
        and limits.reader == row_count * READER_CALLS_PER_ROW
        and limits.audit == 0
        and limits.verification == 0
    )


def artifact_hashes(
    root: Path, settings: Any, profile: Profile, *, measure: bool
) -> dict[str, Any]:
    """The local arm: the pinned GGUF and projector sha256 and, for a live run, the measured file
    hashes. A cloud arm has no model file: it records the provider and model only, never a GGUF or
    mmproj key, and opens no file (the C11 verifier refuses a cloud report that has them)."""

    if profile.split_measurement:
        raise Lmf691Error("the split measurement cannot use a single-file artifact record")
    if profile.cloud:
        return {"provider_id": profile.provider_id, "model_id": profile.model_id}
    vision = settings.vision
    found: dict[str, Any] = {
        "gguf_path": vision.gguf_model_path,
        "gguf_sha256_pinned": vision.gguf_sha256,
        "mmproj_path": vision.mmproj_path,
        "mmproj_sha256_pinned": vision.mmproj_sha256,
        "gguf_sha256": None,
        "mmproj_sha256": None,
    }
    if not measure:
        return found
    for name in ("gguf", "mmproj"):
        path = inside(root, found[f"{name}_path"])
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        found[f"{name}_sha256"] = digest.hexdigest()
        if found[f"{name}_sha256"] != found[f"{name}_sha256_pinned"]:
            raise Lmf691Error(f"the {name} file differs from its pinned sha256")
    return found


def resolve_settings(
    code_root: Path,
    project_root: Path,
    profile: Profile,
    *,
    row_count: int,
    encoded: bytes | None = None,
) -> Any:
    """Merge the base and overlays (read from ``code_root``) into the runtime profile file under
    ``project_root``, load it through ``load_runtime_settings`` and delete it."""

    from image_correction.config import load_runtime_settings

    target = inside(project_root, profile.runtime_profile_path)
    if profile.split_measurement and (
        target.parent != project_root.resolve() / "configs" / "evaluation"
        or not target.name.endswith(".local.yaml")
    ):
        raise Lmf691Error("the split runtime must be a configs/evaluation/*.local.yaml profile")
    if target.exists():
        raise Lmf691Error(
            f"the runtime profile file already exists: {profile.runtime_profile_path}"
        )
    write_once(target, _runtime_payload(code_root, profile) if encoded is None else encoded)
    try:
        resolved = load_runtime_settings(profile.runtime_profile_path, project_root)
    finally:
        target.unlink(missing_ok=True)
    check_runtime(resolved.settings, profile, row_count=row_count)
    return resolved


def _runtime_payload(code_root: Path, profile: Profile) -> bytes:
    text: str = yaml.safe_dump(
        merged_runtime(code_root, profile), sort_keys=False, allow_unicode=True
    )
    return text.encode("utf-8")


def prepare_split_runtime(
    code_root: Path, project_root: Path, profile: Profile, output: str
) -> Path:
    """Publish the same configuration the split measurement will load, after dry validation."""
    if not profile.split_measurement:
        raise Lmf691Error("prepare requires the Qwen4 split measurement profile")
    if not project_root.is_dir():
        raise Lmf691Error("prepare requires an existing project root")
    check_code_origin(code_root)
    target = inside(project_root, output)
    evaluation_dir = project_root.resolve() / "configs" / "evaluation"
    if (
        target.parent != evaluation_dir
        or not target.name.endswith(".local.yaml")
        or target == inside(project_root, profile.runtime_profile_path)
    ):
        raise Lmf691Error("prepare output must be a distinct configs/evaluation/*.local.yaml")
    frozen_set = load_set(code_root, profile, require_frozen=True)
    encoded = _runtime_payload(code_root, profile)
    resolve_settings(
        code_root, project_root, profile, row_count=len(frozen_set.rows), encoded=encoded
    )
    write_once(target, encoded)
    return target


def _refuse_local_qwen() -> Any:
    """A cloud arm's planner and reader are hosted: any lease of the local Qwen is a defect."""

    raise Lmf691Error("the cloud arm must not lease the local Qwen client")


def _refuse_local_qwen_async(_deadline: float, _cleanup: float) -> Any:
    raise Lmf691Error("the cloud arm must not lease the local Qwen planner client")


def compose_runtime(
    project_root: Path,
    resolved: Any,
    profile: Profile,
    *,
    claude_client_factory: Any = None,
    measurement_artifacts: QwenMeasurementArtifacts | None = None,
) -> Any:
    """The composed runtime of the profile's arm. The local arm is composed as before (no
    credential). A cloud arm refuses every local Qwen lease and reads its credential at call time
    through the project's own ``SecretLoader`` under ``project_root`` (never here)."""

    from image_correction.paths import ProjectPaths
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.secrets import SecretLoader

    if profile.split_measurement:
        from image_correction.qwen_service import managed_qwen_supervisor_pool

        if measurement_artifacts is None or profile.cloud:
            raise Lmf691Error("the split measurement requires a verified local launch proof")
        pool = managed_qwen_supervisor_pool(resolved, measurement_artifacts=measurement_artifacts)
        try:
            return requirement_audit_runtime_from_settings(resolved, managed_pool=pool)
        except BaseException:
            pool.stop()
            raise
    if not profile.cloud:
        return requirement_audit_runtime_from_settings(resolved, secret_loader=None)
    return requirement_audit_runtime_from_settings(
        resolved,
        secret_loader=SecretLoader(ProjectPaths(project_root.resolve())),
        qwen_client_context=_refuse_local_qwen,
        qwen_planner_client_context=_refuse_local_qwen_async,
        claude_client_factory=claude_client_factory,
    )


def split_evidence(resolved: Any, proof: QwenMeasurementArtifacts) -> dict[str, Any]:
    """Bind the verified ordered artifact set and both production role descriptors."""
    from image_correction.vlm_selection import role_call_identity

    launcher_platform = proof.launcher.manifest.platform
    if launcher_platform is None:
        raise Lmf691Error("the split launch proof lacks its native platform")
    reader_stage = resolved.settings.requirement_planner.language_fields.reviewed_second_reader.role

    def records(files: Sequence[Any]) -> list[dict[str, Any]]:
        return [
            {
                "role": entry.role.value,
                "filename": entry.filename,
                "size_bytes": entry.size_bytes,
                "pinned_sha256": entry.sha256,
                "measured_sha256": entry.sha256,
            }
            for entry in files
        ]

    return {
        "manifest_sha256": proof.weights.manifest_sha256,
        "artifact_repository": proof.weights.manifest.repository,
        "artifact_revision": proof.weights.manifest.revision,
        "ordered_files": records(proof.weights.manifest.files),
        "launcher": {
            "manifest_sha256": proof.launcher.manifest_sha256,
            "artifact_repository": proof.launcher.manifest.repository,
            "artifact_revision": proof.launcher.manifest.revision,
            "platform": launcher_platform.as_dict(),
            "distribution": proof.distribution,
            "ordered_files": records(proof.launcher.manifest.installed_files),
        },
        "roles": {
            "edit_planner": role_call_identity(resolved, "planner", backend_role="edit_planner"),
            "reviewed_second_reader": role_call_identity(
                resolved, reader_stage, backend_role="reviewed_second_reader"
            ),
        },
    }


def check_code_origin(code_root: Path) -> None:
    """The measured planner and reader must be this checkout's ``src``, not another checkout's
    editable install (a worktree run would otherwise measure the root checkout's code)."""

    import image_correction

    origin = Path(image_correction.__file__).resolve()
    expected = (code_root / "src" / "image_correction").resolve()
    if origin.parent != expected:
        raise Lmf691Error(f"image_correction is imported from {origin.parent}, not {expected}")


async def live_run(
    code_root: Path, project_root: Path, profile: Profile, *, smoke_rows: int | None
) -> Path:
    check_code_origin(code_root)
    frozen_set = load_set(code_root, profile, require_frozen=smoke_rows is None)
    rows = frozen_set.rows if smoke_rows is None else frozen_set.rows[:smoke_rows]
    resolved = resolve_settings(code_root, project_root, profile, row_count=len(frozen_set.rows))
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    directory = inside(project_root, profile.output_directory) / run_id
    proof: QwenMeasurementArtifacts | None = None
    if profile.split_measurement:
        from image_correction.model_artifacts import ArtifactVerificationError
        from image_correction.qwen_service import verify_qwen_measurement_artifacts

        try:
            proof = verify_qwen_measurement_artifacts(resolved)
            artifacts = split_evidence(resolved, proof)
        except (ArtifactVerificationError, OSError, ValueError) as error:
            raise Lmf691Error(f"split measurement proof failed: {error}") from None
        runtime = compose_runtime(project_root, resolved, profile, measurement_artifacts=proof)
    else:
        artifacts = artifact_hashes(project_root, resolved.settings, profile, measure=True)
        runtime = compose_runtime(project_root, resolved, profile)
    try:
        if runtime.second_reader is None:
            raise Lmf691Error("the composed runtime has no second reader")

        def keep(run: RowRun) -> None:
            body = {"row": run.row_id, "planner": run.planner_status, "reader": run.reader_status}
            write_once(
                directory / "units" / f"{run.row_id}.json",
                json.dumps({**body, **run.detail}, ensure_ascii=False, sort_keys=True).encode(),
            )

        runs, stopped = await run_rows(rows, live_executor(runtime, profile), profile, keep=keep)
    finally:
        await runtime.aclose()
    if proof is not None:
        try:
            if verify_qwen_measurement_artifacts(resolved) != proof:
                raise Lmf691Error("the split proof changed during measurement")
        except (ArtifactVerificationError, Lmf691Error, OSError, ValueError):
            artifacts["final_verification"] = "failed"
            stopped = "the split proof could not be verified after measurement"
        else:
            artifacts["final_verification"] = "verified"
    report = build_report(
        profile=profile,
        frozen_set=frozen_set,
        rows=rows,
        runs=runs,
        artifacts=artifacts,
        smoke=smoke_rows is not None,
        stopped=stopped,
        run_id=run_id,
    )
    target = directory / REPORT_FILE
    write_once(target, encode_report(report))
    return target


def plan_summary(root: Path, profile: Profile) -> dict[str, Any]:
    frozen_set = load_set(root, profile, require_frozen=False)
    entities = [entity for row in frozen_set.rows for entity in row.entities]
    return {
        "set_status": frozen_set.status,
        "frozen": frozen_set.frozen,
        "rows": len(frozen_set.rows),
        "wanted": sum(entity.polarity == WANTED for entity in entities),
        "excluded": sum(entity.polarity == EXCLUDED for entity in entities),
        "worst_case_calls": len(frozen_set.rows) * profile.calls_per_row,
        "cap": profile.max_calls,
        "identity": [profile.provider_id, profile.model_id],
        "claude_window": profile.claude_window,
    }


def main(argv: Sequence[str] | None = None) -> int:
    # The code root is this script's checkout: the profile, overlays, base profile and frozen set
    # are read from it, and its `src` is the code measured. The project root (--project-root) holds
    # the runtime state: the merged runtime file, models/, the ledger and the runs/ output.
    root = Path(__file__).resolve().parents[1]
    for entry in (root / "src", root):  # `scripts.*` siblings, as the tests import them
        if str(entry) not in sys.path:
            sys.path.insert(0, str(entry))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "prepare", "run"), nargs="?", default="plan")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--project-root", default=None)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--smoke-rows", type=int, default=None)
    parser.add_argument("--output", help="Create this project-local bootstrap configuration")
    args = parser.parse_args(argv)
    try:
        profile = load_profile(inside(root, args.profile))
        if args.command == "plan":
            if args.output is not None:
                raise Lmf691Error("--output is only used by prepare")
            print(json.dumps(plan_summary(root, profile), indent=1))
            return 0
        if args.command == "prepare":
            if (
                args.project_root is None
                or args.output is None
                or args.live
                or args.smoke_rows is not None
            ):
                raise Lmf691Error(
                    "prepare needs --project-root and --output, without live or smoke flags"
                )
            print(prepare_split_runtime(root, Path(args.project_root), profile, args.output))
            return 0
        if args.output is not None:
            raise Lmf691Error("--output is only used by prepare")
        if args.smoke_rows is not None and args.smoke_rows < 1:
            raise Lmf691Error("--smoke-rows must be at least 1")
        if not args.live:
            raise Lmf691Error("run needs --live (it leases the local model on the GPU)")
        if args.project_root is None:
            raise Lmf691Error("run needs --project-root (the checkout holding models/ and runs/)")
        project_root = Path(args.project_root).resolve()
        if not project_root.is_dir():
            raise Lmf691Error(f"--project-root is not a directory: {args.project_root}")
        print(asyncio.run(live_run(root, project_root, profile, smoke_rows=args.smoke_rows)))
        return 0
    except Lmf691Error as error:
        print(f"lmf691: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
