"""R3-PCR2-MEASURE harness (decisions 450, 451, 452; R-261): judge the same items with the guard
prompts ``pc_r1`` and ``pc_r2`` and compare both with the ground truth.

The PM runs it; an implementer only runs it against doubles. Five commands:

* ``build-items`` (free, needs the knowledge service, so its GPU): fetch one live
  ``concept-pool-v1`` pool per distinct keyword of the spec and write the frozen, hashed item file.
* ``manifest`` (free, offline): write the decision-451 job manifest of the item prompts.
* ``judge`` (PAID, CPU): run every item through the real ``ConceptSelectionStage`` with the arm the
  runtime profile declares, over the frozen pools (a labelled replay), booking every call in the
  window of the profile. It needs ``--confirm-paid``, ``--max-calls`` and the item-file digest, and
  appends each item's row to a ``.jsonl`` journal (fsynced) before the next call, so a crash keeps
  every finished row; the whole run document is written at the end.
* ``smoke`` (free, local VLM, so its GPU): the same items through the ``local`` provider.
* ``report`` (free, offline): per-item verdicts, accuracy, false picks and rejects, closed
  ``reply_failure`` codes, observed reply lengths and the paired comparison of the arms. It reads a
  run document or a journal (a journal without a complete end line is ``partial`` and never paired)
  and refuses runs that differ in kind, provider, model or window.

Every number is a profile value or a required argument. The two arms are two runtime profiles
(the context overlay makes ``pc_r2``); each ``judge`` run belongs to the arm its profile declares,
so the day cap can pace them. Gold source: the PM-confirmed ``kb-keyword-map-v1.json``; it is not
user-labelled, and the keywords and spans are hand-frozen from the prompts.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import math
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import yaml

from image_correction.call_limits import admits, limit_label
from image_correction.claude_arm_manifest import load_arm_job_manifest, manifest_document
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_settings import CLAUDE_ARM_DECISION, ArmLimits
from image_correction.concept_pool_contracts import (
    CONCEPT_POOL_CONTRACT_VERSION,
    ConceptPoolRequest,
    ConceptPoolResponse,
)
from image_correction.concept_selection_prompts import SelectionPromptError, resolve_prompt
from image_correction.concept_selection_schema import PROVIDER_CLAUDE, PROVIDER_LOCAL
from image_correction.config import ResolvedRuntimeSettings, load_runtime_settings
from image_correction.generation_concept_selection import ConceptSelectionStage, PromptSources
from image_correction.generation_pipeline_runtime import (
    concept_pool_client_factory,
    concept_selection_stage_from_settings,
)
from image_correction.generation_references import GenerationKeyword
from image_correction.paths import ProjectPaths
from image_correction.route_a_provider import ProviderReply, SelectionProvider, SelectionRequest
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_provider_ids import same_stored_identity

if __package__:
    from . import pcr2_items as items_module
    from .pcr2_items import (
        Item,
        ItemSet,
        ReplayPoolClient,
        arm_summary,
        build_items_document,
        items_bytes,
        judged_row,
        paired_summary,
        parse_items,
        parse_spec,
        sha256_hex,
    )
    from .tool_config import ToolError, read_bounded, strict_json
else:
    import pcr2_items as items_module
    from pcr2_items import (
        Item,
        ItemSet,
        ReplayPoolClient,
        arm_summary,
        build_items_document,
        items_bytes,
        judged_row,
        paired_summary,
        parse_items,
        parse_spec,
        sha256_hex,
    )
    from tool_config import ToolError, read_bounded, strict_json

# Protocol-bound: the profile schema, the closed context vocabulary and the file areas.
PROFILE_SCHEMA: Final = "r3-pcr2-measure-profile-v1"
CONTEXT_MODES: Final = ("none", "keyword_sentence")
FILE_AREAS: Final = frozenset({"configs", "evaluation-data", "runs"})
_ARM_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
_PROFILE_KEYS = {
    "schema",
    "window_decision",
    "call_budget",
    "spec_path",
    "items_path",
    "manifest_path",
    "output_directory",
    "arms",
}
_ARM_KEYS = {"prompt_id", "prompt_sha256", "pick_relations", "context_mode"}
# Safety-bound: a profile or a run file larger than this is refused, never cut.
MAX_FILE_BYTES: Final = 8 * 1024 * 1024
# Protocol-bound: the stage outcomes after which no further call can succeed in this run.
STOP_OUTCOMES: Final = frozenset(
    {"budget_exhausted", "window_exhausted", "ledger_refused", "cloud_not_allowed"}
)
KIND_JUDGE: Final = "judge"
KIND_SMOKE: Final = "smoke"
# Protocol-bound: the run journal (one JSON object per line, appended as each item completes) and
# the run status a report pairs only when it is ``complete``.
JOURNAL_SCHEMA: Final = "r3-pcr2-journal-v1"
JOURNAL_SUFFIX: Final = ".jsonl"
STATUS_COMPLETE: Final = "complete"
STATUS_PARTIAL: Final = "partial"
STOP_INTERRUPTED: Final = "interrupted"
# The run header fields two runs must share before a report compares them (items_sha256 is held
# against the item file itself): one arm per provider, model and window, never a mixture.
COMPARED_RUN_FIELDS: Final = ("kind", "provider_id", "model_id", "window_decision")
_RUN_KEYS = frozenset(
    {
        "schema",
        "status",
        "kind",
        "created_utc",
        "items_sha256",
        "gold_source",
        "arm",
        "provider_id",
        "model_id",
        "prompt_id",
        "prompt_sha256",
        "context_mode",
        "reply_excerpt_bytes",
        "calls_dispatched",
        "calls_ok",
        "stop",
        "not_run",
        "interrupted_item",
        "seconds",
        "rows",
        "replies",
        "summary",
    }
)
# The row fields ``arm_summary`` and the report read.
_SUMMARY_ROW_KEYS = frozenset(
    {"gated", "context_dependent", "pick", "gold_in_pool", "reply_failure_code"}
)
_ROW_KEYS = frozenset(
    {
        "item_id",
        "case",
        "kind",
        "context_dependent",
        "gated",
        "outcome",
        "pick",
        "verdict",
        "gold_in_pool",
        "reply_failure_code",
        "keyword_row",
        "refusal",
    }
)


@dataclass(frozen=True, slots=True)
class ArmSpec:
    name: str
    prompt_id: str
    prompt_sha256: str
    pick_relations: tuple[str, ...]
    context_mode: str


@dataclass(frozen=True, slots=True)
class HarnessProfile:
    window_decision: str
    call_budget: int
    spec_path: str
    items_path: str
    manifest_path: str
    output_directory: str
    arms: Mapping[str, ArmSpec]


def load_harness_profile(data: bytes) -> HarnessProfile:
    """The harness profile with every value checked; a missing or unknown key is refused."""

    if len(data) > MAX_FILE_BYTES:
        raise ToolError("file_too_large")
    try:
        raw = yaml.safe_load(data)
    except yaml.YAMLError:
        raise ToolError("profile_not_yaml") from None
    if not isinstance(raw, dict) or set(raw) != _PROFILE_KEYS or raw["schema"] != PROFILE_SCHEMA:
        raise ToolError("wrong_profile_shape")
    budget, window = raw["call_budget"], raw["window_decision"]
    if (
        not isinstance(window, str)
        or not CLAUDE_ARM_DECISION.fullmatch(window)
        or not isinstance(budget, int)
        or isinstance(budget, bool)
        or budget < 1
        or not all(
            isinstance(raw[key], str) and raw[key]
            for key in ("spec_path", "items_path", "manifest_path", "output_directory")
        )
        or not isinstance(raw["arms"], dict)
        or not raw["arms"]
    ):
        raise ToolError("wrong_profile_shape")
    arms: dict[str, ArmSpec] = {}
    for name, entry in raw["arms"].items():
        if (
            not isinstance(name, str)
            or not _ARM_NAME.fullmatch(name)
            or not isinstance(entry, dict)
            or set(entry) != _ARM_KEYS
            or not isinstance(entry["pick_relations"], list)
            or entry["context_mode"] not in CONTEXT_MODES
        ):
            raise ToolError("wrong_arm_shape")
        try:
            prompt, relations = resolve_prompt(
                entry["prompt_id"], entry["prompt_sha256"], entry["pick_relations"]
            )
        except SelectionPromptError:
            raise ToolError("arm_prompt_not_registered") from None
        if entry["context_mode"] != "none" and not prompt.context:
            raise ToolError("arm_prompt_has_no_context_field")
        arms[name] = ArmSpec(
            name, prompt.prompt_id, prompt.sha256, relations, entry["context_mode"]
        )
    return HarnessProfile(
        window,
        budget,
        raw["spec_path"],
        raw["items_path"],
        raw["manifest_path"],
        raw["output_directory"],
        arms,
    )


def _read(paths: ProjectPaths, value: str | Path) -> bytes:
    path = paths.resolve(value, approved_directories=FILE_AREAS, require_exists=True)
    return read_bounded(path, MAX_FILE_BYTES)


def _write_new(paths: ProjectPaths, value: str | Path, data: bytes) -> str:
    """Create-only write below an approved area; returns the project-relative path."""

    target = paths.resolve(value, approved_directories=FILE_AREAS)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(data)
    return target.relative_to(paths.root).as_posix()


class RunJournal:
    """A create-only, append-only JSONL file of one run, flushed and fsynced per line.

    A paid call is booked before it is sent, so its result must reach the disk before the next call
    starts: a crash then leaves every finished row and the item that was in flight (``begin`` with
    no ``row``), never a run with booked calls and no evidence.
    """

    def __init__(self, paths: ProjectPaths, value: str | Path) -> None:
        target = paths.resolve(value, approved_directories=FILE_AREAS)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._stream = target.open("xb")
        self.path = target.relative_to(paths.root).as_posix()

    def append(self, entry: Mapping[str, Any]) -> None:
        line = json.dumps(entry, ensure_ascii=False, sort_keys=True, allow_nan=False)
        self._stream.write(line.encode("utf-8") + b"\n")
        self._stream.flush()
        os.fsync(self._stream.fileno())

    def close(self) -> None:
        self._stream.close()


def _utc() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def arm_of(profile: HarnessProfile, selection: Any) -> ArmSpec:
    """The harness arm the runtime profile's route-A block declares (exactly one, or refused)."""

    for arm in profile.arms.values():
        if (
            arm.prompt_id == selection.prompt_id
            and arm.prompt_sha256 == selection.prompt_sha256
            and arm.pick_relations == tuple(selection.pick_relations)
            and arm.context_mode == selection.context_mode
        ):
            return arm
    raise ToolError("runtime_profile_matches_no_arm")


def _selection(resolved: ResolvedRuntimeSettings) -> Any:
    pipeline = resolved.settings.generation_pipeline
    selection = None if pipeline is None else pipeline.retrieval.concept_selection
    if selection is None:
        raise ToolError("runtime_profile_has_no_route_a")
    return selection


def _keyword(item: Item) -> GenerationKeyword:
    return GenerationKeyword(
        keyword_id="k1",
        requirement_id="R1",
        ledger_requirement_id="R1",
        source="original",
        query=item.keyword,
        status="request",
        subject=None,
        source_span=(item.start, item.end),
    )


def job_id_of(arm: str, item: Item) -> str:
    return f"pcr2-{arm}-{item.item_id}"


class MeasuringProvider:
    """A labelled wrapper that records what the provider returned (sizes, timing, failures) and
    delegates everything else; it changes no call, reply or cap."""

    def __init__(self, inner: SelectionProvider, sink: list[dict[str, Any]]) -> None:
        self._inner = inner
        self._sink = sink

    @property
    def provider_id(self) -> str:
        return self._inner.provider_id

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    @property
    def metered(self) -> bool:
        return self._inner.metered

    @property
    def arm(self) -> Any:
        return self._inner.arm

    @property
    def vlm_stage(self) -> str | None:
        return self._inner.vlm_stage

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        return self._inner.admission_refusal(
            allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
        )

    async def call_id(self, job_id: str, keyword_id: str) -> str:
        return await self._inner.call_id(job_id, keyword_id)

    async def reservations(self, job_id: str) -> int | None:
        return await self._inner.reservations(job_id)

    def session(self, seconds: float) -> Any:
        return self._inner.session(seconds)

    async def close(self) -> None:
        closer = getattr(self._inner, "close", None)
        if closer is not None:
            await closer()

    async def complete(
        self,
        request: SelectionRequest,
        validate: Callable[[Mapping[str, Any]], Any],
        *,
        job_id: str,
        deadline: float,
        role_cap: int | None,
        seen: ReplyCapture,
    ) -> ProviderReply:
        started = time.perf_counter()
        try:
            reply = await self._inner.complete(
                request, validate, job_id=job_id, deadline=deadline, role_cap=role_cap, seen=seen
            )
        except BaseException as error:
            text = seen.text
            self._sink.append(
                {
                    "job_id": job_id,
                    "status": "error",
                    "error": type(error).__name__,
                    "bytes": None if text is None else len(text.encode("utf-8")),
                    "characters": None if text is None else len(text),
                    "seconds": round(time.perf_counter() - started, 3),
                }
            )
            raise
        self._sink.append(
            {
                "job_id": job_id,
                "status": "reply",
                "bytes": len(reply.content.encode("utf-8")),
                "characters": len(reply.content),
                "seconds": round(time.perf_counter() - started, 3),
            }
        )
        return reply


StageBuilder = Callable[..., ConceptSelectionStage | None]


def default_stage_builder(
    resolved: ResolvedRuntimeSettings,
    *,
    ledger: ClaudeCallLedger | None,
    managed: Any,
    pool_client: Callable[[], Any],
    observe: Callable[[SelectionProvider], SelectionProvider],
) -> ConceptSelectionStage | None:
    return concept_selection_stage_from_settings(
        resolved, ledger=ledger, managed_clients=managed, pool_client=pool_client, observe=observe
    )


async def execute_arm(
    stage: ConceptSelectionStage,
    itemset: ItemSet,
    arm: ArmSpec,
    *,
    allow_cloud: bool,
    on_begin: Callable[[Item], None] | None = None,
    on_row: Callable[[Item, dict[str, Any], int, int], None] | None = None,
) -> dict[str, Any]:
    """Run every item once through the stage; one keyword per job, one job per item.

    Stops after an outcome no further call can recover from (the window, a cap, a refusal): the
    remaining items are listed as ``not_run`` and never dispatched. ``on_begin`` runs before an
    item's call can be booked and ``on_row`` as soon as its row exists (the run journal).
    """

    rows: list[dict[str, Any]] = []
    not_run: list[str] = []
    stop: str | None = None
    dispatched = ok = 0
    for item in itemset.items:
        if stop is not None:
            not_run.append(item.item_id)
            continue
        if on_begin is not None:
            on_begin(item)
        record = stage.new_record()
        await stage.select(
            job_id=job_id_of(arm.name, item),
            allow_cloud=allow_cloud,
            original_prompt_sha256=item.prompt_sha256,
            keywords=[_keyword(item)],
            record=record,
            sources=PromptSources(
                texts={"original": item.prompt}, sha256={"original": item.prompt_sha256}
            ),
        )
        document = record.as_record()
        rows.append(judged_row(item, itemset.pools[item.keyword], document["keywords"][0]))
        rows[-1]["refusal"] = document.get("refusal")
        dispatched += int(document["calls_dispatched"])
        ok += int(document["calls_ok"])
        if on_row is not None:
            on_row(item, rows[-1], int(document["calls_dispatched"]), int(document["calls_ok"]))
        if document.get("refusal") is not None or rows[-1]["outcome"] in STOP_OUTCOMES:
            stop = str(document.get("refusal") or rows[-1]["outcome"])
    return {
        "rows": rows,
        "not_run": not_run,
        "stop": stop,
        "calls_dispatched": dispatched,
        "calls_ok": ok,
    }


def run_header(
    kind: str, itemset: ItemSet, arm: ArmSpec, selection: Any, **extra: Any
) -> dict[str, Any]:
    """What identifies a run: written first to the journal and kept in the run document."""

    return {
        "schema": items_module.RUN_SCHEMA,
        "kind": kind,
        "created_utc": _utc(),
        "items_sha256": itemset.sha256,
        "gold_source": itemset.gold_source,
        "arm": arm.name,
        "provider_id": selection.provider_id,
        "model_id": selection.model_id,
        "prompt_id": arm.prompt_id,
        "prompt_sha256": arm.prompt_sha256,
        "context_mode": arm.context_mode,
        "reply_excerpt_bytes": selection.reply_excerpt_bytes,
        **extra,
    }


def run_document(
    header: Mapping[str, Any],
    *,
    status: str,
    rows: Sequence[Mapping[str, Any]],
    replies: Sequence[Mapping[str, Any]],
    not_run: Sequence[str],
    stop: str | None,
    calls_dispatched: int,
    calls_ok: int,
    seconds: float | None,
    interrupted_item: str | None = None,
    tail: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The run document: written whole by a finished run, rebuilt from the journal otherwise."""

    return {
        **header,
        "status": status,
        "calls_dispatched": calls_dispatched,
        "calls_ok": calls_ok,
        "stop": stop,
        "not_run": list(not_run),
        "interrupted_item": interrupted_item,
        "seconds": None if seconds is None else round(seconds, 3),
        "rows": list(rows),
        "replies": list(replies),
        "summary": arm_summary(rows, replies),
        **(tail or {}),
    }


def record_run(
    paths: ProjectPaths,
    profile: HarnessProfile,
    header: Mapping[str, Any],
    itemset: ItemSet,
    replies: list[dict[str, Any]],
    execute: Callable[..., dict[str, Any]],
    tail: Callable[[], Mapping[str, Any]],
) -> tuple[str, dict[str, Any]]:
    """Run ``execute(on_begin=, on_row=)`` with every item journaled, then write the run document.

    The journal (``<kind>-<arm>-<UTC>.jsonl``) is created before the first call and gets a line,
    flushed and fsynced, for each item that starts and each row that completes. A run that ends
    in an exception gets a best-effort ``aborted`` end line and the exception propagates; a
    process that dies leaves no end line. Either way ``report`` reads it as ``partial``.
    """

    stem = f"{header['kind']}-{header['arm']}-{_utc()}"
    journal = RunJournal(paths, f"{profile.output_directory}/{stem}{JOURNAL_SUFFIX}")
    try:
        journal.append({"type": "header", "schema": JOURNAL_SCHEMA, "run": dict(header)})
        sent = 0

        def on_begin(item: Item) -> None:
            journal.append({"type": "begin", "item_id": item.item_id})

        def on_row(item: Item, row: dict[str, Any], dispatched: int, ok: int) -> None:
            nonlocal sent
            fresh, sent = replies[sent:], len(replies)
            journal.append(
                {
                    "type": "row",
                    "row": row,
                    "calls_dispatched": dispatched,
                    "calls_ok": ok,
                    "replies": fresh,
                }
            )

        started = time.perf_counter()
        try:
            outcome = execute(on_begin=on_begin, on_row=on_row)
        except BaseException as error:
            with contextlib.suppress(OSError):
                journal.append({"type": "end", "status": "aborted", "error": type(error).__name__})
            raise
        seconds = time.perf_counter() - started
        extra = dict(tail())
        journal.append(
            {
                "type": "end",
                "status": STATUS_COMPLETE,
                "stop": outcome["stop"],
                "not_run": list(outcome["not_run"]),
                "seconds": round(seconds, 3),
                "extra": extra,
            }
        )
    finally:
        journal.close()
    document = run_document(
        header,
        status=STATUS_COMPLETE,
        rows=outcome["rows"],
        replies=replies,
        not_run=outcome["not_run"],
        stop=outcome["stop"],
        calls_dispatched=outcome["calls_dispatched"],
        calls_ok=outcome["calls_ok"],
        seconds=seconds,
        tail=extra,
    )
    written = _write_new(paths, f"{profile.output_directory}/{stem}.json", _json_bytes(document))
    return written, document


def _ledger_view(ledger: ClaudeCallLedger, claude: Any, window: str) -> dict[str, Any]:
    status = ledger.arm_window_status(window)
    return {
        "window": None
        if status is None
        else {
            "ceiling": status.ceiling,
            "limit": status.limit_label,
            "used": status.used,
            "arm_id": status.arm_id,
        },
        "counts": ledger.escalation_counts(),
        "usd": ledger.usd_status(claude.escalation.budget).as_record(),
    }


def plan_judge(
    profile: HarnessProfile,
    itemset: ItemSet,
    arm: ArmSpec,
    resolved: ResolvedRuntimeSettings,
    ledger: ClaudeCallLedger,
    *,
    max_calls: int,
) -> dict[str, Any]:
    """Every pre-flight guard of a paid run; raises ``ToolError`` before any call is made."""

    selection = _selection(resolved)
    claude = resolved.settings.claude
    if selection.provider_id != PROVIDER_CLAUDE or claude is None:
        raise ToolError("runtime_profile_is_not_the_claude_provider")
    window = profile.window_decision
    if (
        selection.window_key != window
        or claude.escalation.primary_vlm_arm.authorizing_decision != window
    ):
        raise ToolError("runtime_profile_is_not_in_the_harness_window")
    planned = len(itemset.items)
    if max_calls < 1 or planned > max_calls or planned > profile.call_budget:
        raise ToolError("planned_calls_exceed_the_call_budget")
    limits = ArmLimits.of(claude)
    manifest = load_arm_job_manifest(
        resolved.project_paths, claude.escalation.primary_vlm_arm, limits
    )
    # The harness window is the one its own item manifest names: the manifest the profile points
    # at must be the very file the runtime arm pins (its decision is the window checked above).
    harness_manifest = _read(resolved.project_paths, profile.manifest_path)
    if hashlib.sha256(harness_manifest).hexdigest() != manifest.sha256:
        raise ToolError("harness_manifest_is_not_the_arms_manifest")
    if not all(
        manifest.admits(mode="generate", original_sha256=item.prompt_sha256)
        for item in itemset.items
    ):
        raise ToolError("job_manifest_does_not_admit_every_item")
    # The manifest is exactly the item prompts as ``command_manifest`` writes it: a wider one (an
    # earlier window's) would admit calls this harness never planned.
    if manifest.jobs != {("generate", item.prompt_sha256) for item in itemset.items}:
        raise ToolError("harness_manifest_is_not_the_item_set")
    before = _ledger_view(ledger, claude, window)
    window_state = before["window"]
    # The limit is the profile's (decisions 315, 457); the ledger counts every call whatever it is.
    limit = limits.window_calls
    used = 0 if window_state is None else window_state["used"]
    left = None if limit is None else max(0, limit - used)
    if window_state is not None and window_state["ceiling"] != limit and not manifest.limits_bound:
        # A raised or removed limit on an open window needs a manifest that binds it (schema v2).
        raise ToolError("the_window_limit_changed_without_a_manifest_that_binds_it")
    counts = before["counts"]
    budget = claude.escalation.budget
    # The ledger itself enforces only max_calls_per_day; the per-key ceiling (never below the day
    # share by validation) is checked here too, so the plan refuses on both before any call.
    if (
        (left is not None and left < planned)
        or counts["in_flight"]
        or not admits(counts["consumed_or_held_24h"] + planned, budget.max_calls_per_day)
        or not admits(counts["consumed_or_held_24h"] + planned, budget.max_calls_per_key_per_day)
    ):
        raise ToolError("the_ledger_has_no_clean_window")
    # The call budget is the harness's whole allowance, across runs and arms: the calls the jobs
    # of every arm already hold (the ledger keeps them after a crash too) count against it.
    held = {
        name: sum(
            ledger.escalation_counts(job_id_of(name, item))["job_consumed_or_held"]
            for item in itemset.items
        )
        for name in profile.arms
    }
    if held[arm.name]:
        raise ToolError("a_job_of_this_arm_already_holds_a_call")
    if sum(held.values()) + planned > profile.call_budget:
        raise ToolError("the_call_budget_is_spent_across_runs")
    return {
        "arm": arm.name,
        "window_decision": window,
        "planned_calls_at_most": planned,
        "call_budget": profile.call_budget,
        "max_calls": max_calls,
        "window_limit": limit_label(limit),
        "window_calls_left": left,
        "limits_bound_by_manifest": manifest.limits_bound,
        "items_sha256": itemset.sha256,
        "ledger_before": before,
    }


def _load_common(
    paths: ProjectPaths, arguments: argparse.Namespace
) -> tuple[HarnessProfile, ItemSet, ResolvedRuntimeSettings]:
    profile = load_harness_profile(_read(paths, arguments.harness_profile))
    itemset = parse_items(_read(paths, profile.items_path), arguments.items_sha256)
    resolved = load_runtime_settings(arguments.runtime_profile, paths.root)
    return profile, itemset, resolved


def _prepare_judge(
    arguments: argparse.Namespace,
) -> tuple[ProjectPaths, HarnessProfile, ItemSet, ResolvedRuntimeSettings, ArmSpec, Any, Any]:
    """Load and guard a judge run; nothing here calls a model or books a ledger row."""

    paths = ProjectPaths(Path(arguments.project_root))
    profile, itemset, resolved = _load_common(paths, arguments)
    arm = arm_of(profile, _selection(resolved))
    claude = resolved.settings.claude
    if claude is None:
        raise ToolError("runtime_profile_is_not_the_claude_provider")
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
    plan = plan_judge(profile, itemset, arm, resolved, ledger, max_calls=arguments.max_calls)
    return paths, profile, itemset, resolved, arm, ledger, plan


def command_plan(arguments: argparse.Namespace) -> dict[str, Any]:
    """What ``judge`` would do for these arguments (free: every guard runs, no call is made)."""

    *_, plan = _prepare_judge(arguments)
    return {"plan": plan}


def command_judge(
    arguments: argparse.Namespace, *, stage_builder: StageBuilder = default_stage_builder
) -> dict[str, Any]:
    if not arguments.confirm_paid:
        # Checked before anything is read: a paid run is never one forgotten flag away.
        raise ToolError("paid_run_needs_confirm_paid")
    paths, profile, itemset, resolved, arm, ledger, plan = _prepare_judge(arguments)
    selection = _selection(resolved)
    claude = resolved.settings.claude
    replies: list[dict[str, Any]] = []
    stage = stage_builder(
        resolved,
        ledger=ledger,
        managed=None,
        pool_client=ReplayPoolClient(itemset.pools),
        observe=lambda inner: MeasuringProvider(inner, replies),
    )
    if stage is None:
        raise ToolError("runtime_profile_has_no_route_a")
    header = run_header(
        KIND_JUDGE,
        itemset,
        arm,
        selection,
        window_decision=profile.window_decision,
        ledger_before=plan["ledger_before"],
    )
    written, document = record_run(
        paths,
        profile,
        header,
        itemset,
        replies,
        lambda **hooks: asyncio.run(execute_arm(stage, itemset, arm, allow_cloud=True, **hooks)),
        lambda: {"ledger_after": _ledger_view(ledger, claude, profile.window_decision)},
    )
    return {"written": written, "arm": arm.name, **_headline(document)}


def command_smoke(
    arguments: argparse.Namespace,
    *,
    stage_builder: StageBuilder = default_stage_builder,
    managed_factory: Callable[[ResolvedRuntimeSettings], Any] | None = None,
) -> dict[str, Any]:
    """The same items through the profile's own VLM role (no cloud, no ledger, no window)."""

    if not arguments.confirm_gpu:
        raise ToolError("smoke_needs_confirm_gpu")
    paths = ProjectPaths(Path(arguments.project_root))
    profile, itemset, resolved = _load_common(paths, arguments)
    selection = _selection(resolved)
    if selection.provider_id != PROVIDER_LOCAL:
        raise ToolError("runtime_profile_is_not_the_vlm_role_provider")
    arm = arm_of(profile, selection)
    managed = (managed_factory or _managed_pool)(resolved)
    replies: list[dict[str, Any]] = []
    try:
        stage = stage_builder(
            resolved,
            ledger=None,
            managed=managed,
            pool_client=ReplayPoolClient(itemset.pools),
            observe=lambda inner: MeasuringProvider(inner, replies),
        )
        if stage is None:
            raise ToolError("runtime_profile_has_no_route_a")
        written, document = record_run(
            paths,
            profile,
            run_header(KIND_SMOKE, itemset, arm, selection),
            itemset,
            replies,
            lambda **hooks: asyncio.run(_run_and_close(stage, itemset, arm, hooks)),
            dict,
        )
    finally:
        if managed is not None:
            managed.stop()
    return {"written": written, "arm": arm.name, **_headline(document)}


async def _run_and_close(
    stage: ConceptSelectionStage, itemset: ItemSet, arm: ArmSpec, hooks: Mapping[str, Any]
) -> dict[str, Any]:
    try:
        return await execute_arm(stage, itemset, arm, allow_cloud=False, **hooks)
    finally:
        await stage.close()


def _managed_pool(resolved: ResolvedRuntimeSettings) -> Any:
    """The shared managed pool of a managed VLM role (nothing starts until the first lease)."""

    from image_correction.qwen_client import managed_qwen_client_pool_from_settings
    from image_correction.vlm_selection import role_settings

    planner = role_settings(resolved, "planner")
    if planner.settings.require_vision().deployment_mode != "managed_local":
        return None
    return managed_qwen_client_pool_from_settings(planner)


def command_build_items(
    arguments: argparse.Namespace,
    *,
    client_factory: Callable[[ResolvedRuntimeSettings], Callable[[], Any]] = (
        concept_pool_client_factory
    ),
) -> dict[str, Any]:
    if not arguments.confirm_live:
        raise ToolError("build_items_needs_confirm_live")
    paths = ProjectPaths(Path(arguments.project_root))
    profile = load_harness_profile(_read(paths, arguments.harness_profile))
    spec_bytes = _read(paths, profile.spec_path)
    spec = parse_spec(spec_bytes)
    resolved = load_runtime_settings(arguments.runtime_profile, paths.root)
    client = client_factory(resolved)()
    keywords = sorted({item.keyword for item in spec.items})

    async def fetch() -> dict[str, ConceptPoolResponse]:
        pools: dict[str, ConceptPoolResponse] = {}
        for index, keyword in enumerate(keywords, start=1):
            request = ConceptPoolRequest(
                contract_version=CONCEPT_POOL_CONTRACT_VERSION,
                job_id=f"pcr2-build-{index:02d}",
                text=keyword,
            )
            pools[keyword] = await client.pool(request)
        return pools

    document = build_items_document(spec_bytes, spec, asyncio.run(fetch()))
    data = items_bytes(document)
    written = _write_new(paths, profile.items_path, data)
    itemset = parse_items(data, sha256_hex(data))
    return {
        "written": written,
        "items_sha256": itemset.sha256,
        "items": len(itemset.items),
        "keywords": len(keywords),
        "gold_missing_from_pool": [
            item.item_id
            for item in itemset.items
            if items_module.gold_in_pool(item, itemset.pools[item.keyword]) is False
        ],
        "empty_pools": [keyword for keyword, pool in itemset.pools.items() if not pool.concepts],
    }


def command_manifest(arguments: argparse.Namespace) -> dict[str, Any]:
    paths = ProjectPaths(Path(arguments.project_root))
    profile = load_harness_profile(_read(paths, arguments.harness_profile))
    spec = parse_spec(_read(paths, profile.spec_path))
    claude = load_runtime_settings(arguments.runtime_profile, paths.root).settings.claude
    if (
        claude is None
        or claude.escalation.primary_vlm_arm.authorizing_decision != profile.window_decision
    ):
        raise ToolError("runtime_profile_is_not_in_the_harness_window")
    limits = ArmLimits.of(claude)
    jobs = sorted({("generate", sha256_hex(item.prompt.encode("utf-8"))) for item in spec.items})
    if limits.window_calls is not None and len(jobs) > limits.window_calls:
        raise ToolError("the_window_cannot_hold_the_manifest")
    data = manifest_document(profile.window_decision, jobs, limits)
    written = _write_new(paths, profile.manifest_path, data)
    return {"written": written, "jobs": len(jobs), "job_manifest_sha256": sha256_hex(data)}


def _json_bytes(document: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(document, ensure_ascii=False, sort_keys=True, indent=1, allow_nan=False) + "\n"
    ).encode("utf-8")


def _headline(document: Mapping[str, Any]) -> dict[str, Any]:
    summary = document["summary"]
    return {
        "calls_dispatched": document["calls_dispatched"],
        "stop": document["stop"],
        "accuracy_gated": summary["accuracy_gated"],
        "verdicts": summary["verdicts"],
    }


def _run_has_shape(run: Mapping[str, Any]) -> bool:
    """Whether the fields a report reads have the types it relies on (no crafted file crashes)."""

    rows, not_run, stop = run["rows"], run["not_run"], run["stop"]
    return (
        isinstance(run.get("arm"), str)
        and isinstance(rows, list)
        and all(
            isinstance(row, dict)
            and isinstance(row.get("item_id"), str)
            and isinstance(row.get("verdict"), str)
            and set(row) >= _SUMMARY_ROW_KEYS
            for row in rows
        )
        and isinstance(not_run, list)
        and all(isinstance(item_id, str) for item_id in not_run)
        and (stop is None or isinstance(stop, str))
        and isinstance(run["replies"], list)
        and all(isinstance(reply, dict) for reply in run["replies"])
    )


def _rows_agree_with_status(run: Mapping[str, Any], itemset: ItemSet) -> bool:
    """Whether a run's own rows prove its status; ``run`` has passed ``_run_has_shape``.

    Any run: no item has two rows, every id is in the item file and no item is both judged and
    ``not_run``. A ``complete`` run also accounts for every item (rows and ``not_run`` together
    are the item ids) and its ``stop`` is the one its rows give: ``execute_arm`` stops after the
    first row that refused or ended in a ``STOP_OUTCOMES`` outcome, so that row is the last one
    and ``not_run`` is non-empty only after it.
    """

    rows, not_run = run["rows"], run["not_run"]
    judged = [row["item_id"] for row in rows]
    known = {item.item_id for item in itemset.items}
    if (
        len(set(judged)) != len(judged)
        or len(set(not_run)) != len(not_run)
        or not (set(judged) | set(not_run)) <= known
        or set(judged) & set(not_run)
    ):
        return False
    if run["status"] != STATUS_COMPLETE:
        return True
    stopping = [
        row for row in rows if row.get("refusal") is not None or row.get("outcome") in STOP_OUTCOMES
    ]
    expected = (
        None if not stopping else str(stopping[0].get("refusal") or stopping[0].get("outcome"))
    )
    return (
        set(judged) | set(not_run) == known
        and run["stop"] == expected
        and (not stopping or (len(stopping) == 1 and stopping[0] is rows[-1]))
        and (bool(stopping) or not not_run)
    )


def build_report(runs: Sequence[Mapping[str, Any]], itemset: ItemSet) -> dict[str, Any]:
    """The comparison of the runs of one item file: per arm and per item, recomputed from rows.

    Every run must be of this item file and share ``COMPARED_RUN_FIELDS`` with the first (one
    kind, provider, model and window): a report never sets one provider's arm beside another's.
    A run is ``complete`` only if its own rows prove it (``_rows_agree_with_status``), never by its
    status field. Only two runs that both judged every item are paired; a partial run or one that
    stopped early is listed and never paired.
    """

    arms: dict[str, dict[str, Any]] = {}
    for run in runs:
        if (
            not isinstance(run, Mapping)
            or run.get("schema") != items_module.RUN_SCHEMA
            or run.get("items_sha256") != itemset.sha256
        ):
            raise ToolError("run_is_not_of_this_item_file")
        if (
            _RUN_KEYS - set(run)
            or run["status"] not in (STATUS_COMPLETE, STATUS_PARTIAL)
            or not _run_has_shape(run)
        ):
            raise ToolError("run_is_malformed")
        if not _rows_agree_with_status(run, itemset):
            raise ToolError("run_rows_disagree_with_status")
        for field in COMPARED_RUN_FIELDS:
            # A stored run may carry a retired provider spelling (``claude-api``); it is the same
            # arm as the current id (decision 456), never a mixture.
            same = (
                same_stored_identity(run.get(field), runs[0].get(field))
                if field == "provider_id"
                else run.get(field) == runs[0].get(field)
            )
            if not same:
                raise ToolError(f"runs_differ_in_{field}")
        name = run["arm"]
        if name in arms:
            raise ToolError("two_runs_for_one_arm")
        arms[name] = {
            "status": run["status"],
            "interrupted_item": run["interrupted_item"],
            "kind": run["kind"],
            "provider_id": run["provider_id"],
            "model_id": run["model_id"],
            "prompt_id": run["prompt_id"],
            "context_mode": run["context_mode"],
            "calls_dispatched": run["calls_dispatched"],
            "stop": run["stop"],
            "not_run": run["not_run"],
            "summary": arm_summary(run["rows"], run["replies"]),
            "verdict_of": {row["item_id"]: row["verdict"] for row in run["rows"]},
            "ledger_before": run.get("ledger_before"),
            "ledger_after": run.get("ledger_after"),
        }
    per_item = []
    for item in itemset.items:
        row: dict[str, Any] = {
            "item_id": item.item_id,
            "case": item.case,
            "kind": item.kind,
            "context_dependent": item.context_dependent,
            "keyword": item.keyword,
        }
        for name, arm in arms.items():
            row[name] = arm["verdict_of"].get(item.item_id)
        per_item.append(row)
    names = sorted(arms)
    paired = None
    refused = None
    if len(names) > 2:
        refused = "more_than_two_runs"
    elif len(names) == 2:
        first, second = arms[names[0]], arms[names[1]]
        every_item = {item.item_id for item in itemset.items}
        if STATUS_PARTIAL in (first["status"], second["status"]):
            refused = "a_run_is_partial"
        elif any(set(arm["verdict_of"]) != every_item for arm in (first, second)):
            refused = "a_run_stopped_early"
        else:
            paired = paired_summary(first["verdict_of"], second["verdict_of"])
    return {
        "items_sha256": itemset.sha256,
        "gold_source": itemset.gold_source,
        "arms": {
            name: {key: value for key, value in arm.items() if key != "verdict_of"}
            for name, arm in arms.items()
        },
        "paired": None if paired is None else {"first": names[0], "second": names[1], **paired},
        "paired_refused": refused,
        "per_item": per_item,
    }


def _journal_lines(data: bytes) -> list[dict[str, Any]]:
    """The journal's lines; a torn last line (a crash mid-write) is dropped, others are refused."""

    lines = data.split(b"\n")
    # Whatever follows the last newline is empty in an intact journal and a torn line after a crash.
    lines.pop()
    entries: list[dict[str, Any]] = []
    for line in lines:
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            raise ToolError("journal_is_corrupt") from None
        if not isinstance(entry, dict) or "type" not in entry:
            raise ToolError("journal_is_corrupt")
        entries.append(entry)
    return entries


def run_from_journal(data: bytes, itemset: ItemSet) -> dict[str, Any]:
    """The run document a journal holds: ``complete`` only with an ``end`` line that says so.

    Anything else (no end line, an ``aborted`` one, a torn tail) is ``partial``: the items that
    finished keep their rows, the item that had begun without a row is ``interrupted_item`` (its
    call may be booked in the ledger) and the rest are ``not_run``.
    """

    entries = _journal_lines(data)
    if (
        not entries
        or entries[0].get("type") != "header"
        or entries[0].get("schema") != JOURNAL_SCHEMA
        or not isinstance(entries[0].get("run"), dict)
    ):
        raise ToolError("journal_is_corrupt")
    header: dict[str, Any] = entries[0]["run"]
    rows: list[dict[str, Any]] = []
    replies: list[dict[str, Any]] = []
    dispatched = ok = 0
    begun: str | None = None
    end: dict[str, Any] | None = None
    known = {item.item_id for item in itemset.items}
    for entry in entries[1:]:
        if end is not None:
            raise ToolError("journal_is_corrupt")
        kind = entry["type"]
        if (
            kind == "begin"
            and isinstance(entry.get("item_id"), str)
            and entry["item_id"] in known - {row["item_id"] for row in rows}
            and begun is None
        ):
            begun = entry["item_id"]
        elif (
            kind == "row"
            and isinstance(entry.get("row"), dict)
            and set(entry["row"]) == _ROW_KEYS
            and entry["row"]["item_id"] == begun
            and isinstance(entry.get("replies"), list)
            and isinstance(entry.get("calls_dispatched"), int)
            and isinstance(entry.get("calls_ok"), int)
        ):
            rows.append(entry["row"])
            replies.extend(entry["replies"])
            dispatched += entry["calls_dispatched"]
            ok += entry["calls_ok"]
            begun = None
        elif kind == "end" and entry.get("status") in (STATUS_COMPLETE, "aborted"):
            end = entry
        else:
            raise ToolError("journal_is_corrupt")
    done = {row["item_id"] for row in rows}
    if end is not None and end["status"] == STATUS_COMPLETE:
        seconds = end.get("seconds")
        if (
            begun is not None
            or not isinstance(end.get("extra"), dict)
            or _RUN_KEYS & set(end["extra"])
            or not isinstance(end.get("not_run"), list)
            or not {"stop", "seconds"} <= set(end)
            or isinstance(seconds, bool)
            or not isinstance(seconds, int | float)
            or not math.isfinite(seconds)
        ):
            raise ToolError("journal_is_corrupt")
        document = run_document(
            header,
            status=STATUS_COMPLETE,
            rows=rows,
            replies=replies,
            not_run=end["not_run"],
            stop=end["stop"],
            calls_dispatched=dispatched,
            calls_ok=ok,
            seconds=seconds,
            tail=end["extra"],
        )
        if not _run_has_shape(document):
            raise ToolError("journal_is_corrupt")
        # The end line is a claim: the rows the journal holds must prove it.
        if not _rows_agree_with_status(document, itemset):
            raise ToolError("journal_end_disagrees_with_rows")
        return document
    return run_document(
        header,
        status=STATUS_PARTIAL,
        rows=rows,
        replies=replies,
        not_run=[item.item_id for item in itemset.items if item.item_id not in done | {begun}],
        stop=STOP_INTERRUPTED if end is None else str(end.get("error", "aborted")),
        calls_dispatched=dispatched,
        calls_ok=ok,
        seconds=None,
        interrupted_item=begun,
    )


def command_report(arguments: argparse.Namespace) -> dict[str, Any]:
    paths = ProjectPaths(Path(arguments.project_root))
    profile = load_harness_profile(_read(paths, arguments.harness_profile))
    itemset = parse_items(_read(paths, profile.items_path), arguments.items_sha256)
    runs = [
        run_from_journal(_read(paths, path), itemset)
        if str(path).lower().endswith(JOURNAL_SUFFIX)
        else _run_document_json(_read(paths, path))
        for path in arguments.run
    ]
    return build_report(runs, itemset)


def _run_document_json(data: bytes) -> Any:
    """A run document's JSON; every parse failure is one closed code, never a raw exception."""

    try:
        return strict_json(data)
    except ToolError:
        raise
    except (ValueError, RecursionError):
        raise ToolError("run_file_is_not_valid_json") from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    commands = parser.add_subparsers(dest="command", required=True)

    def common(sub: argparse.ArgumentParser, *, runtime: bool = True) -> None:
        sub.add_argument("--harness-profile", required=True)
        if runtime:
            sub.add_argument("--runtime-profile", required=True)

    build = commands.add_parser("build-items")
    common(build)
    build.add_argument("--confirm-live", action="store_true")
    manifest = commands.add_parser("manifest")
    common(manifest)
    plan = commands.add_parser("plan")
    common(plan)
    plan.add_argument("--items-sha256", required=True)
    plan.add_argument("--max-calls", required=True, type=int)
    judge = commands.add_parser("judge")
    common(judge)
    judge.add_argument("--items-sha256", required=True)
    judge.add_argument("--max-calls", required=True, type=int)
    judge.add_argument("--confirm-paid", action="store_true")
    smoke = commands.add_parser("smoke")
    common(smoke)
    smoke.add_argument("--items-sha256", required=True)
    smoke.add_argument("--confirm-gpu", action="store_true")
    report = commands.add_parser("report")
    common(report, runtime=False)
    report.add_argument("--items-sha256", required=True)
    report.add_argument("--run", action="append", required=True)
    return parser


COMMANDS: Final[Mapping[str, Callable[..., dict[str, Any]]]] = {
    "build-items": command_build_items,
    "manifest": command_manifest,
    "plan": command_plan,
    "judge": command_judge,
    "smoke": command_smoke,
    "report": command_report,
}


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        result = COMMANDS[arguments.command](arguments)
    except ToolError as error:
        # Only the closed code is printed: never a prompt, a reply or a credential.
        print(f"pcr2_measure: refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
