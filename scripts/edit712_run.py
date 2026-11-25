"""Decision-712 live runner: per-row outcomes of the edit second reader (R-261; dec. 712, 717).

LABELLED LIVE SCRIPT. ``plan`` (default) loads and checks everything and sends nothing. ``run``
needs
``--live``: it composes the production runtime of the edit overlay
(``requirement_audit_runtime_from_settings``
over the 8 GB correction profile, the demo edit flow and ``c11-haiku-laptop-edit.example.yaml``) and
runs the
frozen 712 rows one at a time through the REAL requirement planner and the REAL
``AutoReferenceStage``
(the stage the runtime composed, with the overlay's Claude reader as its second reader). Every
provider call is
made and counted by the production Claude client in the ledger window ``c11-edit712``; this file
only reads that
ledger.

What is injected, and why (decision 717, "no audit plan"): the frozen set has no images, so no audit
runs. The
stage receives a typed ``AuditPlan`` that mirrors the planner's own requirements as ``unverifiable``
with NO edits
(``plan_source: none``): the stage then reads no REMOVE edit, so the ``remove`` and ``replace`` rows
lose the one
exclusion path only the image audit gives. No REMOVE edit is ever derived from a label or a word.
Retrieval is
refused at construction (the knowledge client is never built, no key file is read): a requested
keyword ends
``retrieval_unavailable`` in the stage evidence, which is how this runner reads "requested".

``outcomes.json`` (``{"<row>": {"requested": [entity text, ...]}}``, what ``edit712_measurement.py
score`` reads
unchanged) is written only when every frozen row has a unit record; any other run writes ``partial-
outcomes.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import struct
import sys
import time
import zlib
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, Final

import yaml

# Protocol-bound: the overlay triple the edit second reader is defined over (the same triple the
# overlay's own tests pin) and the optional smoke fragment composed after it.
BASE_PROFILE: Final = "configs/evaluation/r3-gen-8gb-correction.example.yaml"
EDIT_FLOW: Final = "configs/overlays/demo-8gb-edit-flow.yaml"
EDIT_OVERLAY: Final = "configs/overlays/c11-haiku-laptop-edit.example.yaml"
SMOKE_OVERLAY: Final = "configs/overlays/c11-edit712-smoke.example.yaml"
COMPOSITIONS: Final = {
    "full": (BASE_PROFILE, EDIT_FLOW, EDIT_OVERLAY),
    "smoke": (BASE_PROFILE, EDIT_FLOW, EDIT_OVERLAY, SMOKE_OVERLAY),
}
# Safety-bound: the runtime profile file this run writes under configs/ (the loader approves only
# that
# directory) and deletes again; a left-over file is refused, never overwritten.
RUNTIME_PROFILE: Final = "configs/edit712-run.local.yaml"
# Protocol-bound: the stage evidence reasons this runner understands (see
# ``requested_from_evidence``).
REQUESTED_REASON: Final = "retrieval_unavailable"
NOT_REQUESTED_REASONS: Final = frozenset({"query_unsupported", "keyword_limit_exceeded"})
RETRIEVAL_REFUSED: Final = "client_setup_failed"
UNIT_RECORDED: Final = "recorded"
UNIT_LOST: Final = "lost"
# Artifact-bound (decision 725): the row classes of the frozen set whose exclusion path is the image
# audit, which this run does not have (plan_source none); reported apart under the label below.
AUDIT_PATH_CLASSES: Final = frozenset({"remove", "replace"})
AUDIT_PATH_LABEL: Final = "audit path not measured"
OUTCOMES_FILE: Final = "outcomes.json"
PARTIAL_FILE: Final = "partial-outcomes.json"
# Artifact-bound: the placeholder source PNG (the planner profile sends no image; the stage reads
# none here).
PLACEHOLDER_SIZE: Final = 8


class Edit712RunError(RuntimeError):
    """The composition, the set, the ledger or a record is not what the measurement needs."""


def inside(root: Path, value: str | Path) -> Path:
    """``value`` resolved below ``root``; an outside path is refused."""

    path = (root / value).resolve()
    if not path.is_relative_to(root.resolve()):
        raise Edit712RunError(f"{value}: outside the project root")
    return path


def placeholder_png() -> bytes:
    """A deterministic 8 x 8 grey PNG (zlib + struct only)."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    row = b"\x00" + bytes([128]) * PLACEHOLDER_SIZE
    header = struct.pack(">IIBBBBB", PLACEHOLDER_SIZE, PLACEHOLDER_SIZE, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * PLACEHOLDER_SIZE))
        + chunk(b"IEND", b"")
    )


# ---------------------------------------------------------------------------------------------
# Set, classes and the requested-keyword mapping (pure).
# ---------------------------------------------------------------------------------------------


def row_classes(root: Path) -> dict[str, str]:
    """Row id -> class, read from the pinned set bytes (``load_set`` verified the digest first)."""

    from scripts.edit712_measurement import FROZEN_SET_PATH

    document = json.loads((root / FROZEN_SET_PATH).read_bytes().decode("utf-8"))
    return {str(raw["id"]): str(raw["class"]) for raw in document["rows"]}


def select_rows(frozen: Any, wanted: Sequence[str] | None) -> tuple[Any, ...]:
    """The rows to run, in set order; an unknown id is refused, never skipped."""

    if wanted is None:
        return tuple(frozen.rows)
    known = {row.row_id for row in frozen.rows}
    missing = sorted(set(wanted) - known)
    if missing or not wanted or len(set(wanted)) != len(wanted):
        raise Edit712RunError(f"--rows names unknown or repeated rows: {missing or list(wanted)}")
    return tuple(row for row in frozen.rows if row.row_id in set(wanted))


def requested_from_evidence(keywords: Sequence[Any]) -> tuple[list[Any], list[Any]]:
    """Split the stage's keyword outcomes into requested and not requested.

    Fail-closed allowlist: with retrieval refused every ``request`` candidate ends
    ``retrieval_unavailable``; the two other candidate statuses end with their own reason. Any other
    reason means the stage reached a branch this measurement did not plan for: the row is refused.
    """

    asked: list[Any] = []
    other: list[Any] = []
    for item in keywords:
        if item.decision_reason == REQUESTED_REASON:
            asked.append(item)
        elif item.decision_reason in NOT_REQUESTED_REASONS:
            other.append(item)
        else:
            raise Edit712RunError(f"unplanned keyword outcome reason: {item.decision_reason}")
    return asked, other


def map_requested(
    requested_spans: Sequence[tuple[int, int, str]], entities: Sequence[Any]
) -> tuple[list[str], list[dict[str, Any]]]:
    """Exact span equality (decision Q4): a requested ``(start, end, excerpt)`` is the entity whose
    span equals it; any other is reported ``unlabelled``, never dropped and never matched by
    overlap."""

    by_span = {(entity.start, entity.end): entity.text for entity in entities}
    labelled: list[str] = []
    unlabelled: list[dict[str, Any]] = []
    for start, end, excerpt in requested_spans:
        text = by_span.get((start, end))
        if text is None:
            unlabelled.append({"start": start, "end": end, "excerpt": excerpt})
        elif text not in labelled:
            labelled.append(text)
    return labelled, unlabelled


def class_breakdown(
    frozen: Any, classes: Mapping[str, str], outcomes: Mapping[str, Mapping[str, Sequence[str]]]
) -> dict[str, dict[str, int]]:
    """Per row class: rows, entities and entities decided as the set expects (the ``score``
    rule)."""

    table: dict[str, dict[str, int]] = defaultdict(lambda: {"rows": 0, "entities": 0, "correct": 0})
    for row in frozen.rows:
        if row.row_id not in outcomes:
            continue
        asked = set(outcomes[row.row_id]["requested"])
        entry = table[classes[row.row_id]]
        entry["rows"] += 1
        for entity in row.entities:
            entry["entities"] += 1
            entry["correct"] += int((entity.text in asked) == entity.expect_request)
    return dict(sorted(table.items()))


# ---------------------------------------------------------------------------------------------
# Composition (the production runtime; nothing else is reimplemented).
# ---------------------------------------------------------------------------------------------


def composed_document(code_root: Path, composition: str) -> dict[str, Any]:
    from image_correction.vast_flow_profile import merge_overlay

    names = COMPOSITIONS[composition]
    document = yaml.safe_load(inside(code_root, names[0]).read_text(encoding="utf-8"))
    for name in names[1:]:
        merge_overlay(document, yaml.safe_load(inside(code_root, name).read_text(encoding="utf-8")))
    return document  # type: ignore[no-any-return]


def resolve_settings(code_root: Path, project_root: Path, composition: str) -> Any:
    """Write the composed profile under ``project_root``/configs, load it, delete it."""

    from image_correction.config import load_runtime_settings

    target = inside(project_root, RUNTIME_PROFILE)
    if target.exists():
        raise Edit712RunError(f"the runtime profile file already exists: {RUNTIME_PROFILE}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(
            composed_document(code_root, composition), sort_keys=False, allow_unicode=True
        ),
        encoding="utf-8",
    )
    try:
        return load_runtime_settings(RUNTIME_PROFILE, project_root)
    finally:
        target.unlink(missing_ok=True)


def check_runtime(settings: Any, frozen: Any, composition: str) -> None:
    """Refuse a runtime that would not make exactly the pre-registered calls of this composition."""

    from image_correction.claude_settings import normalized_ledger_path

    claude = settings.claude
    planner = settings.requirement_planner
    references = None if settings.correction is None else settings.correction.references
    rows = len(frozen.rows) if composition == "full" else 1
    if claude is None or planner is None or references is None:
        raise Edit712RunError("the runtime has no claude, planner or references section")
    ledger, roles, limits = claude.ledger, claude.roles, claude.ledger.role_limits
    reader = planner.language_fields.reviewed_second_reader
    per_row_planner = frozen.calls_per_row - 1
    ok = (
        settings.policy.allow_cloud is True
        and tuple(planner.chain_kinds) == ("claude",)
        and claude.enabled is True
        and claude.sdk_max_retries == 0
        and roles.planner_primary.enabled is True
        and roles.planner_primary.repair_attempts == per_row_planner - 1
        and roles.planner_fallback.enabled is False
        and roles.audit.enabled is False
        and roles.verification.enabled is False
        and roles.reader.enabled is True
        and claude.escalation.enabled is False
        and ledger.reader_window is None
        and PurePosixPath(normalized_ledger_path(ledger.path)).stem == frozen.window
        and ledger.max_successful_calls == rows * frozen.calls_per_row
        and limits.planner == rows * per_row_planner
        and limits.reader == rows
        and limits.audit == 0
        and limits.verification == 0
        and references.mode == "auto"
        and references.negation_judgement.mode == "second_reader"
        and references.frozen_reuse_unproven_negation == "refuse"
        and reader.mode == "judge"
        and reader.provider_id == "claude"
        and reader.max_calls_per_job == 1
        and planner.language_fields.mixed_span_repair_max_calls == 0
        and not references.synthesize_absent_add
    )
    if not ok:
        raise Edit712RunError("the runtime profile does not match the pre-registered measurement")


def _refuse_local_qwen() -> Any:
    raise Edit712RunError("the cloud arm must not lease the local Qwen client")


def _refuse_local_qwen_async(_deadline: float, _cleanup: float) -> Any:
    raise Edit712RunError("the cloud arm must not lease the local Qwen planner client")


def _refuse_retrieval() -> Any:
    """The knowledge client is never built: no retrieval, no key file read (the stage records
    it)."""

    raise Edit712RunError("retrieval is refused in this measurement")


def compose_runtime(
    project_root: Path,
    resolved: Any,
    *,
    claude_client_factory: Any = None,
    secret_loader: Any = None,
) -> Any:
    from image_correction.paths import ProjectPaths
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.secrets import SecretLoader

    return requirement_audit_runtime_from_settings(
        resolved,
        secret_loader=secret_loader or SecretLoader(ProjectPaths(project_root.resolve())),
        qwen_client_context=_refuse_local_qwen,
        qwen_planner_client_context=_refuse_local_qwen_async,
        claude_client_factory=claude_client_factory,
        auto_reference_client_factory=_refuse_retrieval,
    )


def check_code_origin(code_root: Path) -> None:
    import image_correction

    origin = Path(image_correction.__file__).resolve()
    expected = (code_root / "src" / "image_correction").resolve()
    if origin.parent != expected:
        raise Edit712RunError(f"image_correction is imported from {origin.parent}, not {expected}")


# ---------------------------------------------------------------------------------------------
# Ledger binding and resume (read only).
# ---------------------------------------------------------------------------------------------


def ledger_file(project_root: Path, settings: Any) -> Path:
    return inside(project_root, settings.claude.ledger.path)


def ledger_spent(path: Path, settings: Any) -> int:
    from scripts.edit712_measurement import ledger_calls_used

    return ledger_calls_used(path, settings.claude.ledger) if path.is_file() else 0


def ledger_ids(path: Path, settings: Any) -> frozenset[str]:
    from image_correction.claude_call_ledger import read_ledger_call_ids

    return frozenset(read_ledger_call_ids(path, settings.claude.ledger))


def request_id_of(row_id: str) -> str:
    return f"edit712-{row_id}"


def owner_run_id_of(row_id: str) -> str:
    # Protocol-bound: the stage's own owner run id for its negation judgement
    # (auto_reference_stage.py: ``f"{request.request_id}.auto-reference-negation"[:256]``).
    return f"{request_id_of(row_id)}.auto-reference-negation"[:256]


def owned_prefixes(row_id: str, reader_provider: str) -> tuple[str, str]:
    """The call-id prefixes a row owns: the planner's (deterministic) and the reader's (random
    suffix)."""

    from image_correction.claude_requirement_provider import planner_call_id_prefix

    digest = hashlib.sha256(owner_run_id_of(row_id).encode()).hexdigest()[:32]
    return planner_call_id_prefix(request_id_of(row_id)), f"audit-{reader_provider}:{digest}:"


def classify_unit(
    directory: Path, row_id: str, held: frozenset[str], reader_provider: str
) -> str | None:
    """``recorded`` (skip), ``lost`` (the ledger holds a call the row owns but no record: no new
    call)
    or ``None`` (run it)."""

    if (directory / "units" / f"{row_id}.json").exists():
        return UNIT_RECORDED
    prefixes = owned_prefixes(row_id, reader_provider)
    return UNIT_LOST if any(item.startswith(prefixes) for item in held) else None


def write_once(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        raise Edit712RunError(f"{path.name}: a record exists and is never overwritten") from None


# ---------------------------------------------------------------------------------------------
# One row.
# ---------------------------------------------------------------------------------------------

Planner = Callable[[Any, Any], Awaitable[Any]]


def unaudited_plan(ledger: Any, original_prompt: str, policy: Any) -> Any:
    """A typed ``AuditPlan`` that mirrors the ledger's requirements as ``unverifiable`` with no
    edits."""

    from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext

    requirements = [
        {
            "id": item.id,
            "kind": item.kind.value,
            "text": item.text,
            "source": {
                "kind": "user_prompt",
                "ref": "original_prompt",
                "span": item.source.excerpt,
            },
            "depends_on": list(item.depends_on),
            "status": "unverifiable",
            "evidence": "No image audit was run for this measurement.",
            "observation_type": "not_observed",
        }
        for item in ledger.requirements
    ]
    payload = {
        "schema_version": "0.5",
        "stage": "audit_plan",
        "requirements": requirements,
        "entities": [],
        "knowledge_decisions": [],
        "regions": [],
        "edits": [],
        "retrieval_requests": [],
        "recommendation": "review",
        "open_questions": [],
        "coverage_notes": "No image audit was run for this measurement (plan_source none).",
    }
    context = AuditPlanValidationContext(original_prompt=original_prompt, policy=policy)
    return AuditPlan.validate_payload(payload, context=context)


async def real_planner(runtime: Any, invocation: Any) -> Any:
    return await runtime.planner.plan(invocation)


def stage_of(runtime: Any) -> Any:
    from image_correction.auto_reference_stage import AutoReferenceStage

    stage = getattr(runtime.coordinator, "_auto_references", None)
    if not isinstance(stage, AutoReferenceStage):
        raise Edit712RunError("the composed runtime has no automatic reference stage")
    return stage


async def run_row(
    runtime: Any, row: Any, *, project_root: Path, work: Path, planner: Planner = real_planner
) -> dict[str, Any]:
    """Plan and run the stage for one row; every failure is a recorded outcome, never an
    exception."""

    from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
    from image_correction.generation_planning import generation_prompt_envelope
    from image_correction.prompts import PromptRole
    from image_correction.qwen_client import LocalImageAttachment
    from image_correction.requirement_planner import PlannerImage, RequirementPlanningInvocation
    from image_correction.vlm_prompts import ImageManifestEntry

    started = time.perf_counter()
    request_id = request_id_of(row.row_id)
    png = placeholder_png()
    digest = hashlib.sha256(png).hexdigest()
    source_path = work / f"{row.row_id}-source.png"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_bytes(png)
    envelope = generation_prompt_envelope(request_id, PromptRole.ORIGINAL, row.instruction)
    record: dict[str, Any] = {
        "row": row.row_id,
        "request_id": request_id,
        "plan_source": "none",
        "placeholder_source": True,
        "placeholder_sha256": digest,
        "status": "failed",
        "failure": None,
        "requested": [],
        "unlabelled": [],
    }
    policy = CorrectionPolicy(allow_cloud=True, max_extra_vlm_calls=0)
    invocation = RequirementPlanningInvocation(
        request_id=request_id,
        escalation_job_id=request_id,
        allow_cloud=True,
        original_prompt=envelope,
        enhanced_prompt=None,
        edit_instruction=True,
        source_image=PlannerImage(
            image_id="source-1",
            sha256=digest,
            media_type="image/png",
            width=PLACEHOLDER_SIZE,
            height=PLACEHOLDER_SIZE,
            data=png,
        ),
    )
    try:
        planned = await planner(runtime, invocation)
        ledger = planned.ledger
    except Exception as error:
        record["failure"] = f"planner_error:{type(error).__name__}"
        record["seconds"] = round(time.perf_counter() - started, 3)
        return record
    record["ledger_sha256"] = ledger.sha256
    record["requirements"] = [
        {
            "id": item.id,
            "kind": item.kind.value,
            "start": item.source.start,
            "end": item.source.end,
            "excerpt": item.source.excerpt,
        }
        for item in ledger.requirements
    ]
    record["language_record"] = (
        None if ledger.language_fields is None else ledger.language_fields.model_dump(mode="json")
    )
    if getattr(planned.decision, "value", None) != "complete" or ledger.status.value != "complete":
        record["failure"] = "planner_incomplete"
        record["seconds"] = round(time.perf_counter() - started, 3)
        return record
    manifest = ImageManifestEntry(
        label="SOURCE",
        image_id="source-1",
        sha256=digest,
        width=PLACEHOLDER_SIZE,
        height=PLACEHOLDER_SIZE,
    )
    request = CorrectionRequest(
        request_id=request_id,
        original_prompt=row.instruction,
        enhanced_prompt=None,
        source_image_id="source-1",
        source_sha256=digest,
        source_size=ImageSize(width=PLACEHOLDER_SIZE, height=PLACEHOLDER_SIZE),
        user_selections={},
        explicit_reference_ids=(),
        policy=policy,
        provider_profile_id="edit712-run",
        output_dir=str(work.relative_to(project_root).as_posix()),
        upstream_metadata={"measurement": "edit712"},
    )
    try:
        from image_correction.audit_plan import AuditPlanValidationContext

        plan = unaudited_plan(ledger, row.instruction, policy)
        stage = stage_of(runtime)
        result = await asyncio.to_thread(
            stage.run,
            request=request,
            original=envelope,
            source=LocalImageAttachment(manifest, source_path),
            explicit_references=False,
            ledger=ledger,
            plan=plan,
            context=AuditPlanValidationContext(original_prompt=row.instruction, policy=policy),
        )
        evidence = result.evidence
        asked, other = requested_from_evidence(evidence.keywords)
        if asked and evidence.retrieval_failure != RETRIEVAL_REFUSED:
            raise Edit712RunError("a requested keyword without the refused-retrieval record")
        by_id = {item.id: item for item in ledger.requirements}
        spans = [
            (
                by_id[item.requirement_id].source.start,
                by_id[item.requirement_id].source.end,
                by_id[item.requirement_id].source.excerpt,
            )
            for item in asked
        ]
    except Exception as error:
        record["failure"] = f"stage_error:{type(error).__name__}"
        record["seconds"] = round(time.perf_counter() - started, 3)
        return record
    labelled, unlabelled = map_requested(spans, row.entities)
    judgement = evidence.negation_judgement
    record.update(
        status="measured",
        requested=labelled,
        unlabelled=unlabelled,
        keywords=[item.model_dump(mode="json") for item in evidence.keywords],
        excluded=[item.model_dump(mode="json") for item in evidence.excluded],
        negation_judgement=None if judgement is None else judgement.model_dump(mode="json"),
        retrieval_failure=evidence.retrieval_failure,
        stage_failure=None,
        replies=[
            {"stage": item.stage, "sha256": item.sha256, "content": item.content}
            for item in result.replies
        ],
        not_requested=[item.keyword_id for item in other],
    )
    if judgement is not None and judgement.failure is not None:
        record["status"] = "failed"
        record["failure"] = f"reader_failure:{judgement.failure}"
    record["seconds"] = round(time.perf_counter() - started, 3)
    return record


# ---------------------------------------------------------------------------------------------
# The run loop and the outputs.
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RunLimits:
    max_calls: int
    deadline_seconds: float
    max_consecutive_failures: int


async def run_rows(
    runtime: Any,
    rows: Sequence[Any],
    frozen: Any,
    *,
    settings: Any,
    project_root: Path,
    directory: Path,
    limits: RunLimits,
    planner: Planner = real_planner,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[dict[str, dict[str, Any]], str | None]:
    """Run rows one at a time. Stops (never skips) before a row that could cross a cap, on the
    deadline,
    after N consecutive failed rows, and on a lost row. Returns the unit records of this run."""

    path = ledger_file(project_root, settings)
    provider = settings.requirement_planner.language_fields.reviewed_second_reader.provider_id
    started = clock()
    streak = 0
    done: dict[str, dict[str, Any]] = {}
    for row in rows:
        held = ledger_ids(path, settings)
        state = classify_unit(directory, row.row_id, held, provider)
        if state == UNIT_RECORDED:
            continue
        if state == UNIT_LOST:
            return done, f"{row.row_id}: the ledger holds a call this row owns but no record exists"
        spent = ledger_spent(path, settings)
        if spent + frozen.calls_per_row > min(limits.max_calls, frozen.call_cap):
            return done, f"call cap would be crossed ({spent} spent)"
        if clock() - started >= limits.deadline_seconds:
            return done, f"deadline {limits.deadline_seconds} s reached"
        record = await run_row(
            runtime, row, project_root=project_root, work=directory / "work", planner=planner
        )
        after = ledger_ids(path, settings)
        record["ledger_calls_total"] = ledger_spent(path, settings)
        record["call_ids"] = sorted(after - held)
        write_once(
            directory / "units" / f"{row.row_id}.json",
            json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8"),
        )
        done[row.row_id] = record
        if len(record["call_ids"]) > frozen.calls_per_row:
            return done, f"{row.row_id}: more calls than the per-row bound"
        streak = 0 if record["status"] == "measured" else streak + 1
        if streak >= limits.max_consecutive_failures:
            return done, f"{streak} consecutive failed rows"
    return done, None


def read_units(directory: Path) -> dict[str, dict[str, Any]]:
    units: dict[str, dict[str, Any]] = {}
    for path in sorted((directory / "units").glob("*.json")):
        units[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    return units


def bar_725(
    frozen: Any,
    classes: Mapping[str, str],
    outcomes: Mapping[str, Mapping[str, Sequence[str]]],
    calls_used: int,
) -> dict[str, Any]:
    """Decision 725: the 717 bar judged by ``score`` (unchanged) on the rows outside the classes
    that need the image audit path; those classes are reported apart, never hidden and never part
    of the pass."""

    from scripts.edit712_measurement import PASS_BAR_717, score

    rest = tuple(row for row in frozen.rows if classes[row.row_id] not in AUDIT_PATH_CLASSES)
    subset = replace(frozen, rows=rest)
    chosen = {row.row_id: outcomes[row.row_id] for row in rest}
    table = class_breakdown(frozen, classes, outcomes)
    return {
        "rows_judged": len(rest),
        "score": score(subset, chosen, calls_used=calls_used, bar=PASS_BAR_717),
        "audit_path_not_measured": {
            name: dict(entry, label=AUDIT_PATH_LABEL)
            for name, entry in table.items()
            if name in AUDIT_PATH_CLASSES
        },
    }


def write_outcomes(
    directory: Path,
    frozen: Any,
    classes: Mapping[str, str],
    units: Mapping[str, Mapping[str, Any]],
    calls_used: int | None = None,
) -> dict[str, Any]:
    """``outcomes.json`` only when every frozen row has a unit record, else
    ``partial-outcomes.json``; the 725 bar is added for a complete run with a ledger call count."""

    outcomes = {row_id: {"requested": list(unit["requested"])} for row_id, unit in units.items()}
    complete = {row.row_id for row in frozen.rows} == set(units)
    name = OUTCOMES_FILE if complete else PARTIAL_FILE
    target = directory / name
    write_once(target, json.dumps(outcomes, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    failed = sorted(row_id for row_id, unit in units.items() if unit["status"] != "measured")
    return {
        "bar_725": (
            bar_725(frozen, classes, outcomes, calls_used)
            if complete and calls_used is not None
            else None
        ),
        "file": name,
        "complete": complete,
        "rows": len(units),
        "failed_rows": failed,
        "failed_count": len(failed),
        "unlabelled": {
            row_id: unit["unlabelled"] for row_id, unit in units.items() if unit["unlabelled"]
        },
        "class_breakdown": class_breakdown(frozen, classes, outcomes),
    }


def plan_summary(root: Path) -> dict[str, Any]:
    from scripts.edit712_measurement import load_set

    frozen = load_set(root)
    return {
        "sha256": frozen.sha256,
        "rows": len(frozen.rows),
        "window": frozen.window,
        "call_cap": frozen.call_cap,
        "calls_per_row": frozen.calls_per_row,
        "compositions": {name: list(items) for name, items in COMPOSITIONS.items()},
        "plan_source": "none",
        "live_run": "not_run",
    }


async def live_run(args: argparse.Namespace, code_root: Path, project_root: Path) -> dict[str, Any]:
    from scripts.edit712_measurement import load_set

    check_code_origin(code_root)
    frozen = load_set(code_root)
    rows = select_rows(frozen, args.rows)
    if args.max_calls < frozen.calls_per_row:
        raise Edit712RunError("--max-calls is below the calls of one row")
    resolved = resolve_settings(code_root, project_root, args.composition)
    check_runtime(resolved.settings, frozen, args.composition)
    path = ledger_file(project_root, resolved.settings)
    spent = ledger_spent(path, resolved.settings)
    if spent + frozen.calls_per_row > min(args.max_calls, frozen.call_cap):
        raise Edit712RunError(f"--max-calls {args.max_calls} leaves no room ({spent} spent)")
    directory = inside(project_root, args.output_directory)
    runtime = compose_runtime(project_root, resolved)
    try:
        done, stopped = await run_rows(
            runtime,
            rows,
            frozen,
            settings=resolved.settings,
            project_root=project_root,
            directory=directory,
            limits=RunLimits(args.max_calls, args.deadline_seconds, args.max_consecutive_failures),
        )
    finally:
        await runtime.aclose()
    summary = write_outcomes(
        directory,
        frozen,
        row_classes(code_root),
        read_units(directory),
        calls_used=ledger_spent(path, resolved.settings) or None,
    )
    summary["stopped"] = stopped
    summary["ledger_calls_total"] = ledger_spent(path, resolved.settings)
    summary["run_rows"] = sorted(done)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("plan", "run"), default="plan")
    parser.add_argument("--root", type=Path, required=True, help="the code root (this checkout)")
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--composition", choices=sorted(COMPOSITIONS))
    parser.add_argument("--rows", type=lambda value: value.split(","))
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--deadline-seconds", type=float)
    parser.add_argument("--max-consecutive-failures", type=int)
    parser.add_argument("--output-directory")
    parser.add_argument("--live", action="store_true")
    return parser


REQUIRED_RUN_FLAGS: Final = (
    "project_root",
    "composition",
    "max_calls",
    "deadline_seconds",
    "max_consecutive_failures",
    "output_directory",
)


def main(argv: Sequence[str] | None = None) -> int:
    code_root = Path(__file__).resolve().parents[1]
    for entry in (code_root / "src", code_root):
        if str(entry) not in sys.path:
            sys.path.insert(0, str(entry))
    args = build_parser().parse_args(argv)
    try:
        if args.command == "plan":
            print(json.dumps(plan_summary(args.root.resolve()), indent=1))
            return 0
        if not args.live:
            raise Edit712RunError("run needs --live (it makes paid Haiku calls)")
        missing = [name for name in REQUIRED_RUN_FLAGS if getattr(args, name) is None]
        if (
            missing
            or args.max_calls < 1
            or args.deadline_seconds <= 0
            or args.max_consecutive_failures < 1
        ):
            raise Edit712RunError(f"run needs valid values for: {missing or 'positive limits'}")
        summary = asyncio.run(live_run(args, args.root.resolve(), args.project_root.resolve()))
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0 if summary["stopped"] is None else 1
    except Edit712RunError as error:
        print(f"edit712_run: refused: {error}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
