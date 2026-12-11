"""Decision-712 live runner: per-row outcomes of the edit second reader (R-261; dec. 712, 717, 725).

Smoke = the same composition with ``--rows E01 --max-calls 3`` and the output directory the full
run will reuse (a ledger call without its unit record there stops the run: ``lost``). The
runner enforces the 3; the ledger cap stays the profile's 135. Decision 725: ``bar_725`` judges
the 717 bar on the rows that are not remove/replace and reports those classes apart ("audit path
not measured"); ``outcomes.json`` holds exact-span matches only, so
``edit712_measurement.py score`` on it scores all 45 rows without the 725 split and cannot see
unlabelled or failed rows: quote ``bar_725``.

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
The runner's composed profile disables catalogue selection for this admission-only measurement.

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
import math
import os
import re
import struct
import sys
import time
import zlib
from collections import defaultdict
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import Any, Final

import yaml

# Artifact-bound: the one pre-registered composition the 712 measurement is defined over (decision
# 717; the compose order named in the edit overlay's own header, pinned by a test). There is no
# smoke composition: the ledger window hash covers the caps, so a window file created under any
# other cap refuses to open under this one. The smoke is this composition with ``--rows E01
# --max-calls 3`` (the runner enforces the 3; the ledger cap stays 135).
BASE_PROFILE: Final = "configs/evaluation/r3-gen-8gb-correction.example.yaml"
EDIT_FLOW: Final = "configs/overlays/demo-8gb-edit-flow.yaml"
EDIT_OVERLAY: Final = "configs/overlays/c11-haiku-laptop-edit.example.yaml"
PINNED_COMPOSITION: Final = (BASE_PROFILE, EDIT_FLOW, EDIT_OVERLAY)
# Safety-bound: the runtime profile file this run writes under configs/ (the loader approves only
# that directory) and deletes again; a left-over file is refused, never overwritten.
RUNTIME_PROFILE: Final = "configs/edit712-run.local.yaml"
LOCK_SUFFIX: Final = ".lock"
# Protocol-bound: the tag becomes part of a request id and a call id (ASCII, short, no separator
# that the id grammar uses).
RUN_TAG_PATTERN: Final = re.compile(r"[a-z0-9]{1,16}")
UNIT_FIELDS: Final = (
    "row",
    "frozen_sha256",
    "window",
    "call_ids",
    "status",
    "requested",
    "unlabelled",
)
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
    """Row id -> class, read from the set bytes only after their digest equals the pinned one."""

    from scripts.edit712_measurement import FROZEN_SET_PATH, FROZEN_SET_SHA256

    data = (root / FROZEN_SET_PATH).read_bytes()
    if hashlib.sha256(data).hexdigest() != FROZEN_SET_SHA256:
        raise Edit712RunError("the frozen edit set is not the pinned bytes")
    document = json.loads(data.decode("utf-8"))
    return {str(raw["id"]): str(raw["class"]) for raw in document["rows"]}


def load_pinned_set(root: Path) -> Any:
    """The frozen set, refused unless its digest is the pinned one (``load_set`` only flags it)."""

    from scripts.edit712_measurement import FROZEN_SET_SHA256, load_set

    frozen = load_set(root)
    if frozen.sha256 != FROZEN_SET_SHA256:
        raise Edit712RunError("the frozen edit set is not the pinned bytes")
    return frozen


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


def composed_document(code_root: Path) -> dict[str, Any]:
    from image_correction.config import load_profile_yaml
    from image_correction.vast_flow_profile import merge_overlay

    # The strict profile loader (duplicate keys, an empty call limit and over-deep nesting are
    # refused), as every reader that merges and re-dumps a profile must use.
    names = PINNED_COMPOSITION
    document = load_profile_yaml(inside(code_root, names[0]).read_text(encoding="utf-8"))
    for name in names[1:]:
        merge_overlay(
            document, load_profile_yaml(inside(code_root, name).read_text(encoding="utf-8"))
        )
    references = document["correction"]["references"]
    if "catalogue" not in references:
        raise Edit712RunError(
            "the composed edit profile must declare correction.references.catalogue"
        )
    # Measure the second reader's admission at the refused retrieval boundary.
    references["catalogue"] = None
    return document  # type: ignore[no-any-return]


def resolve_settings(code_root: Path, project_root: Path) -> Any:
    """Write the composed profile under ``project_root``/configs, load it, delete it."""

    from image_correction.config import load_runtime_settings

    target = inside(project_root, RUNTIME_PROFILE)
    if target.exists():
        raise Edit712RunError(f"the runtime profile file already exists: {RUNTIME_PROFILE}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(composed_document(code_root), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    try:
        return load_runtime_settings(RUNTIME_PROFILE, project_root)
    finally:
        target.unlink(missing_ok=True)


def check_runtime(settings: Any, frozen: Any) -> None:
    """Refuse a runtime that would not make exactly the pre-registered calls of this composition."""

    from image_correction.claude_settings import normalized_ledger_path

    claude = settings.claude
    planner = settings.requirement_planner
    references = None if settings.correction is None else settings.correction.references
    rows = len(frozen.rows)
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
        and roles.planner_primary.max_fresh_attempts_after_unusable_reply == 0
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
        and references.catalogue is None
        and references.negation_judgement.mode == "second_reader"
        and references.frozen_reuse_unproven_negation == "refuse"
        and reader.mode == "judge"
        and reader.provider_id == "claude"
        and reader.max_calls_per_job == 1
        and planner.language_fields.mixed_span_repair_max_calls == 0
        and not references.synthesize_absent_add
        # The placeholder PNG is never sent to the planner; the planner reads the prompt only.
        and planner.include_source_image is False
        and planner.language_fields.mode == "required"
        # A refused reply is kept (the 712 full run kept none): capture must be on.
        and planner.schema_failure_capture.enabled is True
        and (settings.merged_vlm is None or settings.merged_vlm.mode == "off")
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

    # An absent window file holds no call (the first row of a fresh window).
    if not path.is_file():
        return frozenset()
    return frozenset(read_ledger_call_ids(path, settings.claude.ledger))


def request_id_of(row_id: str, run_tag: str = "") -> str:
    """The request id of a row; a rerun tag (``--run-tag``) gives the rerun its own call ids."""

    return f"edit712-{row_id}" if not run_tag else f"edit712-{row_id}-{run_tag}"


def check_run_tag(run_tag: str, frozen: Any) -> str:
    """A rerun tag: lowercase letters and digits, bounded length, and never one that makes a
    tagged request id equal to a row's untagged one. Returns the tag."""

    if not RUN_TAG_PATTERN.fullmatch(run_tag):
        raise Edit712RunError(f"--run-tag must match {RUN_TAG_PATTERN.pattern}")
    untagged = {request_id_of(row.row_id) for row in frozen.rows}
    if any(request_id_of(row.row_id, run_tag) in untagged for row in frozen.rows):
        raise Edit712RunError("--run-tag collides with the request id of another row")
    return run_tag


def owner_run_id_of(row_id: str, run_tag: str = "") -> str:
    # Protocol-bound: the stage's own owner run id for its negation judgement
    # (auto_reference_stage.py: ``f"{request.request_id}.auto-reference-negation"[:256]``).
    return f"{request_id_of(row_id, run_tag)}.auto-reference-negation"[:256]


def owned_prefixes(row_id: str, reader_provider: str, run_tag: str = "") -> tuple[str, str]:
    """The call-id prefixes a row owns: the planner's (deterministic) and the reader's (random
    suffix)."""

    from image_correction.claude_requirement_provider import planner_call_id_prefix

    digest = hashlib.sha256(owner_run_id_of(row_id, run_tag).encode()).hexdigest()[:32]
    return planner_call_id_prefix(request_id_of(row_id, run_tag)), (
        f"audit-{reader_provider}:{digest}:"
    )


def unit_path(directory: Path, row_id: str) -> Path:
    return directory / "units" / f"{row_id}.json"


def read_unit(
    directory: Path, row_id: str, frozen_sha256: str, window: str, run_tag: str = ""
) -> dict[str, Any]:
    """One unit record, refused unless it is whole, names this row and binds this set, window and
    rerun tag. Units written before the tag existed carry no ``run_tag`` and read as untagged."""

    path = unit_path(directory, row_id)
    try:
        unit = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Edit712RunError(f"{path}: unreadable unit record ({type(error).__name__})") from None
    if (
        not isinstance(unit, dict)
        or any(name not in unit for name in UNIT_FIELDS)
        or unit["row"] != row_id
        or unit["frozen_sha256"] != frozen_sha256
        or unit["window"] != window
        or unit.get("run_tag", "") != run_tag
    ):
        raise Edit712RunError(f"{path}: the unit record is not this row, set or window")
    if (
        not isinstance(unit["status"], str)
        or not _strings(unit["call_ids"])
        or not _strings(unit["requested"])
        or not isinstance(unit["unlabelled"], list)
    ):
        raise Edit712RunError(f"{path}: the unit record has a field of the wrong type")
    first = unit.get("first_failure")
    if first is not None and (
        not isinstance(first, dict)
        or not isinstance(first.get("status"), str)
        or not isinstance(first.get("run_tag"), str)
    ):
        raise Edit712RunError(f"{path}: the unit record has a malformed first_failure")
    return unit


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def first_failure_of(unit: Mapping[str, Any]) -> dict[str, Any]:
    """The first failed attempt a rerun of this row replaces: the earlier unit's own status,
    failure reason and tag. A unit that is itself a rerun already names the first failure; that one
    is kept, never the later one."""

    kept = unit.get("first_failure")
    if isinstance(kept, dict):
        return dict(kept)
    return {
        "status": unit["status"],
        "failure": unit.get("failure"),
        "run_tag": str(unit.get("run_tag", "")),
    }


def rerun_entries(
    units: Mapping[str, Mapping[str, Any]], base_units: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Every row of ``units`` that is a tagged rerun, with the first failure it replaced: the
    unit's own stamp, else derived from the earlier record. A rerun with neither is refused (a
    verdict never reads a rerun whose first failure is unknown)."""

    entries: list[dict[str, Any]] = []
    for row_id in sorted(units):
        unit = units[row_id]
        tag = str(unit.get("run_tag", ""))
        if not tag:
            continue
        if isinstance(unit.get("first_failure"), dict):
            first = dict(unit["first_failure"])
        elif row_id in base_units:
            first = first_failure_of(base_units[row_id])
        else:
            raise Edit712RunError(f"{row_id}: a rerun record without its first failure")
        entries.append({"row": row_id, "run_tag": tag, "first_failure": first})
    return entries


def classify_unit(
    directory: Path,
    row_id: str,
    held: frozenset[str],
    reader_provider: str,
    *,
    frozen_sha256: str,
    window: str,
    run_tag: str = "",
) -> str | None:
    """``recorded`` (a valid record: skip), ``lost`` (the ledger holds a call the row owns but no
    record exists: no new call) or ``None`` (run it). A present but invalid record is refused."""

    if unit_path(directory, row_id).exists():
        read_unit(directory, row_id, frozen_sha256, window, run_tag)
        return UNIT_RECORDED
    prefixes = owned_prefixes(row_id, reader_provider, run_tag)
    return UNIT_LOST if any(item.startswith(prefixes) for item in held) else None


def write_once(path: Path, data: bytes) -> None:
    """Create ``path`` whole and never replace it: a sibling temp file is hard-linked into place
    (the link fails if the target exists), so a crash never leaves a truncated record."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_bytes(data)
    try:
        os.link(temporary, path)
    except FileExistsError:
        raise Edit712RunError(f"{path.name}: a record exists and is never overwritten") from None
    finally:
        temporary.unlink(missing_ok=True)


def write_derived(path: Path, data: bytes) -> None:
    """A derived snapshot (the partial outcomes): replaced atomically, never a record."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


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
    runtime: Any,
    row: Any,
    *,
    project_root: Path,
    work: Path,
    planner: Planner = real_planner,
    run_tag: str = "",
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
    request_id = request_id_of(row.row_id, run_tag)
    png = placeholder_png()
    digest = hashlib.sha256(png).hexdigest()
    source_path = work / f"{row.row_id}-source.png"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_bytes(png)
    envelope = generation_prompt_envelope(request_id, PromptRole.ORIGINAL, row.instruction)
    record: dict[str, Any] = {
        "row": row.row_id,
        "request_id": request_id,
        "run_tag": run_tag,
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
    record["planner_attempts"] = [item.model_dump(mode="json") for item in ledger.planner_attempts]
    record["language_record"] = (
        None if ledger.language_fields is None else ledger.language_fields.model_dump(mode="json")
    )
    # Review evidence (what the ledger said when it was not complete): a row that ends in review
    # keeps the status, the coverage verdict and every diagnostic, not only the hash.
    record["decision"] = str(getattr(planned.decision, "value", planned.decision))
    record["ledger_status"] = ledger.status.value
    record["coverage_verdict"] = ledger.coverage_verdict.value
    record["diagnostics"] = [
        {"code": item.code, "message": item.message} for item in ledger.diagnostics
    ]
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
    except Exception as error:
        record["failure"] = f"stage_error:{type(error).__name__}"
        record["seconds"] = round(time.perf_counter() - started, 3)
        return record
    # The paid evidence is kept first; the checks below only decide the row's status.
    try:
        record.update(interpret_stage(result, ledger, row.entities))
    except Exception as error:
        record["status"] = "failed"
        record["failure"] = f"stage_error:{type(error).__name__}:{error}"
        record["requested"] = []
        record["unlabelled"] = []
        record["replies"] = [
            {"stage": item.stage, "sha256": item.sha256, "content": item.content}
            for item in getattr(result, "replies", ())
        ]
    record["seconds"] = round(time.perf_counter() - started, 3)
    return record


def interpret_stage(result: Any, ledger: Any, entities: Sequence[Any]) -> dict[str, Any]:
    """What one stage result says about a row. Fail closed: anything that is not exactly "the
    reader judged and every request stopped at the refused retrieval" is a failed row with no
    requested keyword, and the received evidence stays in the record."""

    evidence = result.evidence
    judgement = evidence.negation_judgement
    fields: dict[str, Any] = {
        "status": "failed",
        "failure": None,
        "requested": [],
        "unlabelled": [],
        "keywords": [item.model_dump(mode="json") for item in evidence.keywords],
        "excluded": [item.model_dump(mode="json") for item in evidence.excluded],
        "negation_judgement": None if judgement is None else judgement.model_dump(mode="json"),
        "retrieval_failure": evidence.retrieval_failure,
        "replies": [
            {"stage": item.stage, "sha256": item.sha256, "content": item.content}
            for item in result.replies
        ],
    }
    try:
        asked, other = requested_from_evidence(evidence.keywords)
    except Edit712RunError as error:
        fields["failure"] = f"stage_error:{error}"
        return fields
    fields["not_requested"] = [item.keyword_id for item in other]
    if judgement is not None and judgement.failure is not None:
        fields["failure"] = f"reader_failure:{judgement.failure}"
    elif judgement is not None and judgement.mode != "second_reader":
        fields["failure"] = f"stage_error:unexpected_judgement_mode:{judgement.mode}"
    elif asked and (evidence.retrieval_failure != RETRIEVAL_REFUSED or judgement is None):
        fields["failure"] = "stage_error:requested_without_reader_and_refused_retrieval"
    elif not asked and evidence.retrieval_failure is not None:
        fields["failure"] = f"stage_failure:{evidence.retrieval_failure}"
    else:
        try:
            by_id = {item.id: item for item in ledger.requirements}
            spans = [
                (
                    by_id[item.requirement_id].source.start,
                    by_id[item.requirement_id].source.end,
                    by_id[item.requirement_id].source.excerpt,
                )
                for item in asked
            ]
            labelled, unlabelled = map_requested(spans, entities)
        except (KeyError, AttributeError, TypeError) as error:
            fields["failure"] = f"stage_error:{type(error).__name__}:{error}"
            return fields
        fields.update(status="measured", requested=labelled, unlabelled=unlabelled)
    return fields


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
    run_tag: str = "",
    earlier: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Any]], str | None]:
    """Run rows one at a time. Stops (never skips) before a row that could cross a cap, on the
    deadline,
    after N consecutive failed rows, and on a lost row. Returns the unit records of this run.
    ``earlier`` are the records a tagged rerun replaces: each rerun record is stamped with the
    first failure it replaces."""

    path = ledger_file(project_root, settings)
    provider = settings.requirement_planner.language_fields.reviewed_second_reader.provider_id
    started = clock()
    streak = 0
    done: dict[str, dict[str, Any]] = {}
    for row in rows:
        held = ledger_ids(path, settings)
        state = classify_unit(
            directory,
            row.row_id,
            held,
            provider,
            frozen_sha256=frozen.sha256,
            window=frozen.window,
            run_tag=run_tag,
        )
        if state == UNIT_RECORDED:
            continue
        if state == UNIT_LOST:
            return done, (
                f"{row.row_id}: the ledger holds a call this row owns but "
                f"{unit_path(directory, row.row_id)} does not exist (use the output directory "
                "of the earlier run)"
            )
        spent = ledger_spent(path, settings)
        if spent + frozen.calls_per_row > min(limits.max_calls, frozen.call_cap):
            return done, f"call cap would be crossed ({spent} spent)"
        if clock() - started >= limits.deadline_seconds:
            return done, f"deadline {limits.deadline_seconds} s reached"
        record = await run_row(
            runtime,
            row,
            project_root=project_root,
            work=directory / "work",
            planner=planner,
            run_tag=run_tag,
        )
        after = ledger_ids(path, settings)
        record["ledger_calls_total"] = ledger_spent(path, settings)
        # Only this row's own prefixes: another process's call is never attributed to it (the
        # ledger-scoped run lock also keeps a second runner out).
        prefixes = owned_prefixes(row.row_id, provider, run_tag)
        record["call_ids"] = sorted(item for item in after - held if item.startswith(prefixes))
        record["frozen_sha256"] = frozen.sha256
        record["window"] = frozen.window
        if run_tag and earlier and row.row_id in earlier:
            record["first_failure"] = first_failure_of(earlier[row.row_id])
        write_once(
            unit_path(directory, row.row_id),
            json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8"),
        )
        done[row.row_id] = record
        if len(record["call_ids"]) > frozen.calls_per_row:
            return done, f"{row.row_id}: more calls than the per-row bound"
        streak = 0 if record["status"] == "measured" else streak + 1
        if streak >= limits.max_consecutive_failures:
            return done, f"{streak} consecutive failed rows"
    return done, None


def read_units(directory: Path, frozen: Any, run_tag: str = "") -> dict[str, dict[str, Any]]:
    """Every unit record of the directory, each validated; a file that is not a frozen row is
    refused."""

    known = {row.row_id for row in frozen.rows}
    units: dict[str, dict[str, Any]] = {}
    for path in sorted((directory / "units").glob("*.json")):
        if path.stem not in known:
            raise Edit712RunError(f"{path}: not a row of the frozen set")
        units[path.stem] = read_unit(directory, path.stem, frozen.sha256, frozen.window, run_tag)
    return units


def verify_units_against_ledger(
    units: Mapping[str, Mapping[str, Any]],
    held: frozenset[str],
    reader_provider: str,
    superseded: Sequence[Mapping[str, Any]] = (),
) -> None:
    """The records and the window ledger must say the same: every recorded call id is in the
    ledger and owned by its row (under the record's own rerun tag), and the ledger holds no call
    that no record names. ``superseded`` are the earlier records a tagged rerun replaced: their
    calls stay in the ledger and stay named."""

    named: set[str] = set()
    pairs = [(unit["row"], unit) for unit in superseded] + list(units.items())
    for row_id, unit in pairs:
        prefixes = owned_prefixes(row_id, reader_provider, str(unit.get("run_tag", "")))
        if unit["status"] == "measured" and not unit["call_ids"]:
            raise Edit712RunError(f"{row_id}: a measured row owns no ledger call")
        for call_id in unit["call_ids"]:
            if call_id not in held or not call_id.startswith(prefixes):
                raise Edit712RunError(f"{row_id}: call id {call_id} is not this row's ledger call")
            named.add(call_id)
    if named != set(held):
        raise Edit712RunError("the window ledger holds calls that no unit record names")


def rerun_counts(
    units: Mapping[str, Mapping[str, Any]],
    reruns: Sequence[Mapping[str, Any]],
    scope: Collection[str],
) -> dict[str, int]:
    """Rows of ``scope`` measured at the first attempt, and rows measured only by a rerun. A rerun
    that failed again is in neither (it stays a failed row)."""

    rerun_rows = {item["row"] for item in reruns}
    measured = {row_id for row_id in scope if units[row_id]["status"] == "measured"}
    return {
        "first_pass_measured": len(measured - rerun_rows),
        "rerun_measured": len(measured & rerun_rows),
    }


def bar_725(
    frozen: Any,
    classes: Mapping[str, str],
    units: Mapping[str, Mapping[str, Any]],
    calls_used: int,
    reruns: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Decision 725: the 717 bar judged by ``score`` (unchanged) on the rows outside the classes
    that need the image audit path; those classes are reported apart, never hidden and never part
    of the pass.

    ``outcomes.json`` carries only keywords that equal a labelled entity's span, so ``score`` alone
    cannot see an unlabelled request (a wider phrase around an excluded entity) or a failed row
    (recorded as nothing requested). The verdict ``passes_717_bar`` is therefore the score's pass
    AND no failed judged row AND no unlabelled keyword among the judged rows; ``blocked_by`` names
    what stopped it, and the raw score stays under ``score_ungated``.

    A rerun row (``reruns``: row, tag, first failure) is judged on its rerun record, as the bar has
    always done; it stays visible here with its first failure, and the judged rows split into
    ``first_pass_measured`` and ``rerun_measured``. Whether a rerun may pass the bar is not decided
    here. ``passes_725_subset_bar`` is the same value as ``passes_717_bar`` under the name that says
    what is judged."""

    from scripts.edit712_measurement import PASS_BAR_717, score

    every = {row.row_id for row in frozen.rows}
    if set(units) != every or set(classes) != every:
        raise Edit712RunError("the 725 bar needs every frozen row in the units and the classes")
    outcomes = {row_id: {"requested": list(unit["requested"])} for row_id, unit in units.items()}
    rest = tuple(row for row in frozen.rows if classes[row.row_id] not in AUDIT_PATH_CLASSES)
    subset = replace(frozen, rows=rest)
    chosen = {row.row_id: outcomes[row.row_id] for row in rest}
    table = class_breakdown(frozen, classes, outcomes)
    raw = score(subset, chosen, calls_used=calls_used, bar=PASS_BAR_717)
    judged = {row.row_id for row in rest}
    failed = sorted(r for r in judged if units[r]["status"] != "measured")
    unlabelled = sorted(r for r in judged if units[r]["unlabelled"])
    blocked = {"failed_rows": failed, "unlabelled_rows": unlabelled}
    passes = bool(raw["passes_717_bar"]) and not failed and not unlabelled
    return {
        "rows_judged": len(rest),
        "passes_717_bar": passes,
        "passes_725_subset_bar": passes,
        "blocked_by": {name: rows for name, rows in blocked.items() if rows},
        "reruns": [dict(item, judged=item["row"] in judged) for item in reruns],
        **rerun_counts(units, reruns, judged),
        "score_ungated": raw,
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
    held: frozenset[str] | None = None,
    *,
    reader_provider: str,
    superseded: Sequence[Mapping[str, Any]] = (),
    reruns: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """``outcomes.json`` (written once; an identical rewrite is accepted) only when every frozen
    row has a unit record and, if ``held`` is given, the records match the window ledger; else the
    derived ``partial-outcomes.json`` (replaced each time). The 725 bar is added for a complete,
    ledger-bound run with a ledger call count. ``reruns`` (row, tag, first failure) keep every
    rerun row visible with the failure it replaced, in the summary and in the bar."""

    if held is not None:
        verify_units_against_ledger(units, held, reader_provider, superseded)
    outcomes = {row_id: {"requested": list(unit["requested"])} for row_id, unit in units.items()}
    complete = {row.row_id for row in frozen.rows} == set(units)
    name = OUTCOMES_FILE if complete else PARTIAL_FILE
    target = directory / name
    data = json.dumps(outcomes, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if not complete:
        write_derived(target, data)
    elif target.exists() and target.read_bytes() == data:
        pass
    else:
        write_once(target, data)
        (directory / PARTIAL_FILE).unlink(missing_ok=True)
    failed = sorted(row_id for row_id, unit in units.items() if unit["status"] != "measured")
    bound = complete and calls_used is not None and held is not None
    bar = (
        bar_725(frozen, classes, units, calls_used, reruns)  # type: ignore[arg-type]
        if bound
        else None
    )
    rerun_rows = {item["row"] for item in reruns}
    return {
        "bar_725": bar,
        "file": name,
        "complete": complete,
        "rows": len(units),
        "failed_rows": failed,
        "failed_count": len(failed),
        "reruns": [dict(item) for item in reruns],
        # Rows whose first attempt failed: the rows still failed that were not rerun, plus every
        # rerun row (only a failed row is rerun), so a rerun never hides its first failure.
        "first_attempt_failed_count": len(set(failed) - rerun_rows) + len(rerun_rows),
        **rerun_counts(units, reruns, set(units)),
        "unlabelled": {
            row_id: unit["unlabelled"] for row_id, unit in units.items() if unit["unlabelled"]
        },
        "class_breakdown": class_breakdown(frozen, classes, outcomes),
    }


# ---------------------------------------------------------------------------------------------
# Decision 729: offline rescoring of recorded units (no provider, no runtime, no ledger).
# ---------------------------------------------------------------------------------------------

SCORE729_FILE: Final = "score729.json"
SCORE729_SCHEMA: Final = "edit712-score729-v1"


def reader_spans(unit: Mapping[str, Any], row: Any) -> list[tuple[int, int, str]]:
    """Every reader span a unit recorded, as ``(start, end, excerpt)`` code-point offsets of the
    instruction: a requested entity text carries that entity's own offsets, every other span is in
    ``unlabelled``. Fail closed: a requested text that is no entity, or an offset outside the
    instruction, refuses the row."""

    by_text = {entity.text: entity for entity in row.entities}
    if len(by_text) != len(row.entities):
        raise Edit712RunError(f"{row.row_id}: entity texts repeat; spans cannot be told apart")
    spans: list[tuple[int, int, str]] = []
    for text in unit["requested"]:
        entity = by_text.get(text)
        if entity is None:
            raise Edit712RunError(f"{row.row_id}: requested text {text!r} is no labelled entity")
        spans.append((entity.start, entity.end, text))
    for item in unit["unlabelled"]:
        fields = item if isinstance(item, dict) else {}
        start, end, excerpt = fields.get("start"), fields.get("end"), fields.get("excerpt")
        if (
            type(start) is not int
            or type(end) is not int
            or not isinstance(excerpt, str)
            or not 0 <= start < end <= len(row.instruction)
        ):
            raise Edit712RunError(f"{row.row_id}: a recorded span is malformed or out of range")
        spans.append((start, end, excerpt))
    return spans


def assign_spans(row: Any, spans: Sequence[tuple[int, int, str]]) -> dict[str, Any]:
    """Decision 729, by offsets only (no text compare, no case or language rule). A span contains an
    entity iff ``start <= entity.start`` and ``entity.end <= end``. In this order: it contains an
    ``excluded`` or ``deictic`` entity -> ``leaked`` (credits no one); else it contains exactly one
    labelled entity -> credited to it; else two or more -> ``multi_entity`` (credits no one,
    listed); else ``unassigned`` (listed, never counted). A leaked span that also holds another
    labelled entity is listed under ``multi_entity`` as well."""

    from scripts.edit712_measurement import NEVER_REQUESTED_LABELS

    credited: list[str] = []
    leaked: list[dict[str, Any]] = []
    multi: list[dict[str, Any]] = []
    unassigned: list[dict[str, Any]] = []
    for start, end, excerpt in spans:
        inside_span = [e for e in row.entities if start <= e.start and e.end <= end]
        shown = {"start": start, "end": end, "excerpt": excerpt}
        never = [e.text for e in inside_span if e.label in NEVER_REQUESTED_LABELS]
        if never:
            leaked.append(dict(shown, entities=never))
        if len(inside_span) >= 2:
            multi.append(dict(shown, entities=[e.text for e in inside_span]))
        if never or len(inside_span) >= 2:
            continue
        if inside_span:
            if inside_span[0].text not in credited:
                credited.append(inside_span[0].text)
        else:
            unassigned.append(shown)
    return {"credited": credited, "leaked": leaked, "multi_entity": multi, "unassigned": unassigned}


def requested_729(assigned: Mapping[str, Any]) -> list[str]:
    """The requested-entity list the pass-bar scorer reads for the 729 column: the credited
    entities plus every excluded or deictic entity a leaked span contains (so the scorer counts it
    as admitted)."""

    out = list(assigned["credited"])
    for item in assigned["leaked"]:
        out.extend(text for text in item["entities"] if text not in out)
    return out


def output_directory_729(project_root: Path, value: str, protected: Sequence[Path]) -> Path:
    """The output directory: below the project root, not a run directory, not inside one, and
    not inside an input directory. A directory (or an ancestor below the root) that holds a
    ``units`` directory or an outcomes file is a run directory and is refused."""

    directory = inside(project_root, value)
    root = project_root.resolve()
    if directory == root:
        raise Edit712RunError("--output-directory must be a directory below the project root")
    for guard in protected:
        if directory == guard or directory.is_relative_to(guard) or guard.is_relative_to(directory):
            raise Edit712RunError("--output-directory must not be or contain an input directory")
    for candidate in (directory, *directory.parents):
        if candidate == root or not candidate.is_relative_to(root):
            break
        if (candidate / "units").exists() or any(
            (candidate / name).exists() for name in (OUTCOMES_FILE, PARTIAL_FILE)
        ):
            raise Edit712RunError(
                f"--output-directory is inside the run directory {candidate.name}"
            )
    return directory


def score_729(code_root: Path, project_root: Path, args: argparse.Namespace) -> dict[str, Any]:
    """Rescore recorded units under decision 729 and write ``score729.json`` once. Reads only unit
    records and the pinned set: no settings, runtime, provider client or ledger is touched. The
    base run and an optional tagged rerun are merged as ``live_run`` merges them (the first failure
    of every rerun row stays in the report)."""

    from scripts.edit712_measurement import PASS_BAR_717, score

    frozen = load_pinned_set(code_root)
    classes = row_classes(code_root)
    tag = getattr(args, "run_tag", None) or ""
    rerun_name = getattr(args, "rerun_directory", None)
    if bool(tag) != bool(rerun_name):
        raise Edit712RunError("--run-tag and --rerun-directory go together")
    base_dir = inside(project_root, args.base_directory)
    rerun_dir = inside(project_root, rerun_name) if rerun_name else None
    if rerun_dir is not None:
        check_run_tag(tag, frozen)
        if rerun_dir == base_dir:
            raise Edit712RunError("--rerun-directory must differ from --base-directory")
    protected = [base_dir] + ([rerun_dir] if rerun_dir is not None else [])
    out_dir = output_directory_729(project_root, args.output_directory, protected)
    base_units = read_units(base_dir, frozen)
    units = dict(base_units)
    entries: list[dict[str, Any]] = []
    if rerun_dir is not None:
        rerun_units = read_units(rerun_dir, frozen, tag)
        for row_id in rerun_units:
            if base_units.get(row_id, {}).get("status", "measured") == "measured":
                raise Edit712RunError(f"{row_id}: only a failed row of the base run is rerun")
        units.update(rerun_units)
        entries = rerun_entries(rerun_units, base_units)
    if set(units) != {row.row_id for row in frozen.rows}:
        raise Edit712RunError("the units do not cover every frozen row")
    totals_used: list[int] = []
    for unit in units.values():
        recorded = unit.get("ledger_calls_total")
        if type(recorded) is not int:
            raise Edit712RunError(f"{unit['row']}: the unit has no integer ledger_calls_total")
        totals_used.append(recorded)
    calls_used = max(totals_used)
    rows_report: list[dict[str, Any]] = []
    exact_outcomes: dict[str, dict[str, list[str]]] = {}
    new_outcomes: dict[str, dict[str, list[str]]] = {}
    new_units: dict[str, dict[str, Any]] = {}
    lists: dict[str, list[dict[str, Any]]] = {"leaked": [], "unassigned": [], "multi_entity": []}
    for row in frozen.rows:
        unit = units[row.row_id]
        assigned = assign_spans(row, reader_spans(unit, row))
        asked_new = requested_729(assigned)
        exact_outcomes[row.row_id] = {"requested": list(unit["requested"])}
        new_outcomes[row.row_id] = {"requested": asked_new}
        new_units[row.row_id] = dict(unit, requested=asked_new, unlabelled=[])
        for name in lists:
            lists[name].extend(dict(item, row=row.row_id) for item in assigned[name])

        def correct(asked: Sequence[str], row: Any = row) -> int:
            return sum(int((e.text in asked) == e.expect_request) for e in row.entities)

        rows_report.append(
            {
                "row": row.row_id,
                "class": classes[row.row_id],
                "judged": classes[row.row_id] not in AUDIT_PATH_CLASSES,
                "status": unit["status"],
                "entities": len(row.entities),
                "exact": {
                    "requested": list(unit["requested"]),
                    "correct": correct(unit["requested"]),
                },
                "729": {
                    "requested": asked_new,
                    "correct": correct(asked_new),
                    "leaked": assigned["leaked"],
                    "multi_entity": assigned["multi_entity"],
                    "unassigned": assigned["unassigned"],
                },
            }
        )
    files = {
        f"{directory.relative_to(project_root).as_posix()}/units/{path.name}": hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for directory in protected
        for path in sorted((directory / "units").glob("*.json"))
    }
    report = {
        "schema": SCORE729_SCHEMA,
        "decision": 729,
        "calls": 0,
        "provider_constructions": 0,
        "frozen_set_sha256": frozen.sha256,
        "window": frozen.window,
        "run_tag": tag,
        "calls_used": calls_used,
        "calls_used_source": "largest ledger_calls_total in the unit records (ledger not read)",
        "ledger_binding": "not_checked_offline",
        "input_unit_sha256": files,
        "reruns": entries,
        "failed_rows": sorted(r for r, u in units.items() if u["status"] != "measured"),
        "rows": rows_report,
        "score_all_rows": {
            "exact": score(frozen, exact_outcomes, calls_used=calls_used, bar=PASS_BAR_717),
            "729": score(frozen, new_outcomes, calls_used=calls_used, bar=PASS_BAR_717),
        },
        "bar_725": {
            "exact": bar_725(frozen, classes, units, calls_used, entries),
            "729": bar_725(frozen, classes, new_units, calls_used, entries),
        },
        "leaked": lists["leaked"],
        "multi_entity": lists["multi_entity"],
        "unassigned": lists["unassigned"],
    }
    target = out_dir / SCORE729_FILE
    data = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")
    write_once(target, data)
    return {
        "file": target.relative_to(project_root).as_posix(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "calls": 0,
        "bar_725_exact": report["bar_725"]["exact"]["passes_725_subset_bar"],
        "bar_725_729": report["bar_725"]["729"]["passes_725_subset_bar"],
        "leaked": len(lists["leaked"]),
        "multi_entity": len(lists["multi_entity"]),
        "unassigned": len(lists["unassigned"]),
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
        "composition": list(PINNED_COMPOSITION),
        "plan_source": "none",
        "live_run": "not_run",
    }


def rerun_base(
    args: argparse.Namespace, frozen: Any, project_root: Path, directory: Path
) -> tuple[str, dict[str, dict[str, Any]]]:
    """The rerun tag and the earlier run's records. Without a tag: ``("", {})``. With one, the
    earlier run's directory is required (a different one), the rows must be named, and each must be
    a ``failed`` row of the earlier run: a measured row is never run again."""

    tag = getattr(args, "run_tag", None) or ""
    base_name = getattr(args, "base_directory", None)
    if not tag:
        if base_name:
            raise Edit712RunError("--base-directory is only for a --run-tag rerun")
        return "", {}
    check_run_tag(tag, frozen)
    if not base_name or not args.rows:
        raise Edit712RunError("--run-tag needs --base-directory and --rows")
    base = inside(project_root, base_name)
    if base == directory:
        raise Edit712RunError("--base-directory must differ from --output-directory")
    earlier = read_units(base, frozen)
    for row_id in args.rows:
        unit = earlier.get(row_id)
        if unit is None or unit["status"] == "measured":
            raise Edit712RunError(f"{row_id}: only a failed row of the earlier run is rerun")
    return tag, earlier


def unbound_summary(
    error: Exception, rows: int, entries: Sequence[Mapping[str, Any]] | None
) -> dict[str, Any]:
    """The summary of a run whose verdict could not be bound. ``entries`` is ``None`` when the
    rerun list itself was refused: the reruns are then unknown (``reruns`` null, the refusal
    reason in ``reruns_unknown``), never an empty list that reads as "no rerun"."""

    summary: dict[str, Any] = {"bar_725": None, "unbound": str(error), "rows": rows}
    if entries is None:
        summary["reruns"] = None
        summary["reruns_unknown"] = str(error)
    else:
        summary["reruns"] = [dict(item) for item in entries]
    return summary


async def live_run(args: argparse.Namespace, code_root: Path, project_root: Path) -> dict[str, Any]:
    check_code_origin(code_root)
    from image_correction.vlm_arm import vlm_arm_from_settings

    frozen = load_pinned_set(code_root)
    classes = row_classes(code_root)
    rows = select_rows(frozen, args.rows)
    if args.max_calls < frozen.calls_per_row or args.max_calls > frozen.call_cap:
        raise Edit712RunError(f"--max-calls must be between {frozen.calls_per_row} and the cap")
    directory = inside(project_root, args.output_directory)
    if directory == project_root.resolve() or not directory.is_relative_to(project_root.resolve()):
        raise Edit712RunError("--output-directory must be a directory below the project root")
    tag, base_units = rerun_base(args, frozen, project_root, directory)
    resolved = resolve_settings(code_root, project_root)
    check_runtime(resolved.settings, frozen)
    settings = resolved.settings
    path = ledger_file(project_root, settings)
    provider = settings.requirement_planner.language_fields.reviewed_second_reader.provider_id
    # The lock sits beside the shared window ledger (not the output directory), so two runners
    # with different output directories exclude each other; it is taken before the ledger is read.
    lock = path.with_name(f"{path.name}{LOCK_SUFFIX}")
    write_once(lock, str(os.getpid()).encode())
    try:
        # Every row, not only the selected ones, must be either recorded here or untouched in the
        # ledger; a call without a record here ends the run before any call.
        held = ledger_ids(path, settings)
        for row in frozen.rows:
            state = classify_unit(
                directory,
                row.row_id,
                held,
                provider,
                frozen_sha256=frozen.sha256,
                window=frozen.window,
                run_tag=tag,
            )
            if state == UNIT_LOST:
                raise Edit712RunError(
                    f"{row.row_id}: ledger calls without {unit_path(directory, row.row_id)}; "
                    "use the output directory of the earlier run"
                )
        # Existing records must bind to the ledger now: foreign ids, stray files and mismatched
        # call ids end the run before any call. A tagged rerun also names the earlier records of
        # the rows it replaces and of the rows it leaves.
        existing = read_units(directory, frozen, tag) if (directory / "units").is_dir() else {}
        verify_units_against_ledger(existing, held, provider, tuple(base_units.values()))
        spent = ledger_spent(path, settings)
        if spent + frozen.calls_per_row > min(args.max_calls, frozen.call_cap):
            raise Edit712RunError(f"--max-calls {args.max_calls} leaves no room ({spent} spent)")
        directory.mkdir(parents=True, exist_ok=True)
        runtime = compose_runtime(project_root, resolved)
        try:
            done, stopped = await run_rows(
                runtime,
                rows,
                frozen,
                settings=settings,
                project_root=project_root,
                directory=directory,
                limits=RunLimits(
                    args.max_calls, args.deadline_seconds, args.max_consecutive_failures
                ),
                run_tag=tag,
                earlier=base_units,
            )
        finally:
            await runtime.aclose()
        held = ledger_ids(path, settings)
        units = read_units(directory, frozen, tag)
        # A tagged rerun replaces only the rows it ran; the earlier record of every other row
        # stands, and the replaced records stay named for the ledger check.
        merged = {**base_units, **units}
        replaced = [base_units[row_id] for row_id in units if row_id in base_units]
        entries: list[dict[str, Any]] | None = None
        try:
            entries = rerun_entries(units, base_units)
            summary = write_outcomes(
                directory,
                frozen,
                classes,
                merged,
                calls_used=ledger_spent(path, settings) or None,
                held=held,
                reader_provider=provider,
                superseded=replaced,
                reruns=entries,
            )
        except Edit712RunError as error:
            # The paid rows are recorded; say so and why no verdict is made (never a traceback).
            summary = unbound_summary(error, len(units), entries)
    finally:
        lock.unlink(missing_ok=True)
    # The arm and role table the profile ran (decision 412 sibling sweep): no unlabelled artifact.
    summary["vlm_arm"] = vlm_arm_from_settings(settings).as_record()
    summary["stopped"] = stopped
    summary["ledger_calls_total"] = ledger_spent(path, resolved.settings)
    summary["run_rows"] = sorted(done)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("plan", "run", "score"), default="plan")
    parser.add_argument("--root", type=Path, required=True, help="the code root (this checkout)")
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--rows", type=lambda value: value.split(","))
    parser.add_argument(
        "--max-calls",
        type=int,
        help="cumulative ledger calls the window may hold after this run (smoke: 3); the "
        "ledger cap stays the profile's",
    )
    parser.add_argument("--deadline-seconds", type=float)
    parser.add_argument("--max-consecutive-failures", type=int)
    parser.add_argument("--output-directory")
    parser.add_argument(
        "--run-tag",
        help="rerun the named failed rows under new request ids (needs --base-directory)",
    )
    parser.add_argument(
        "--base-directory",
        help="the earlier run's output directory (run --run-tag) or the base run (score)",
    )
    parser.add_argument(
        "--rerun-directory", help="score: the tagged rerun's output directory (with --run-tag)"
    )
    parser.add_argument("--live", action="store_true")
    return parser


REQUIRED_RUN_FLAGS: Final = (
    "project_root",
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
    from image_correction.claude_call_ledger import ClaudeLedgerError
    from image_correction.config import ConfigurationError
    from scripts.edit712_measurement import Edit712Error

    try:
        if args.command == "plan":
            print(json.dumps(plan_summary(args.root.resolve()), indent=1))
            return 0
        if args.command == "score":
            # Offline decision-729 rescoring of recorded units: no --live, no provider, 0 calls.
            if args.live or args.project_root is None or not args.base_directory:
                raise Edit712RunError("score needs --project-root and --base-directory, no --live")
            if args.output_directory is None or not str(args.output_directory).strip():
                raise Edit712RunError("score needs --output-directory")
            print(
                json.dumps(
                    score_729(args.root.resolve(), args.project_root.resolve(), args),
                    ensure_ascii=False,
                    indent=1,
                )
            )
            return 0
        if not args.live:
            raise Edit712RunError("run needs --live (it makes paid Haiku calls)")
        missing = [name for name in REQUIRED_RUN_FLAGS if getattr(args, name) is None]
        if (
            missing
            or args.max_calls < 1
            or not math.isfinite(args.deadline_seconds)
            or args.deadline_seconds <= 0
            or args.max_consecutive_failures < 1
            or not str(args.output_directory).strip()
        ):
            raise Edit712RunError(f"run needs valid values for: {missing or 'positive limits'}")
        summary = asyncio.run(live_run(args, args.root.resolve(), args.project_root.resolve()))
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return 0 if summary.get("stopped") is None and "unbound" not in summary else 1
    except (
        Edit712RunError,
        Edit712Error,
        ConfigurationError,
        ClaudeLedgerError,
        OSError,
        ValueError,
    ) as error:
        print(f"edit712_run: refused: {type(error).__name__}: {error}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
