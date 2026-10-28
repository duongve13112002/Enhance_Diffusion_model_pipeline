"""The follow-up edit half of the generate+edit flow (decision 460, gap G13).

The generate+edit flow has two halves: a generation job with the automatic correction (the
``r3-e2e-generation-plan/2`` run), then the user's follow-up edit prompt on the image that job
delivered. This module holds the pure, fail-closed parts of the second half: the plan schema
``r3-e2e-followup-edit-plan/1``, reading the first half's outcomes, building the edit plan the
existing edit runner executes, and the per-job report with the flow latency against the targets.

A job whose generation did not end ``completed`` with a delivered image that matches its own
digest is a failed job of the flow (``generation_failed``); its follow-up is ``not_run`` and it
stays in every denominator. Nothing is skipped silently and no deliverable is filled in.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded

FOLLOWUP_SCHEMA: Final = "r3-e2e-followup-edit-plan/1"
EDIT_PLAN_SCHEMA: Final = "r3-e2e-edit-plan/1"
# Protocol-bound parser limits.
MAX_PLAN_BYTES: Final = 1_048_576
MAX_CASES: Final = 100
MAX_PROMPT_CHARACTERS: Final = 65_536
MAX_RECORD_BYTES: Final = 4_194_304
MAX_IMAGE_BYTES: Final = 67_108_864
_CASE_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_SHA256: Final = re.compile(r"^[0-9a-f]{64}$")
_PLAN_KEYS: Final = frozenset(
    {
        "schema",
        "registered_set",
        "generation_plan",
        "output_root",
        "job_deadline_seconds",
        "run_deadline_seconds",
        "cancel_grace_seconds",
        "poll_interval_seconds",
        "inter_job_cooldown_seconds",
        "flow_target_seconds",
        "step_limit_seconds",
        "provider_profile_id",
        "policy",
        "cases",
    }
)
_CASE_KEYS: Final = frozenset({"case_id", "edit_prompt"})
# The edit plan keys the existing runner reads; every one is copied from the follow-up plan.
_EDIT_PLAN_COPIED: Final = (
    "registered_set",
    "output_root",
    "job_deadline_seconds",
    "run_deadline_seconds",
    "cancel_grace_seconds",
    "poll_interval_seconds",
    "inter_job_cooldown_seconds",
    "provider_profile_id",
    "policy",
)


class FollowupPlanError(ValueError):
    """A refused follow-up plan or first-half record; ``code`` is a fixed closed code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class FollowupPlan:
    raw: Mapping[str, Any]
    registered_set: str
    generation_plan: str
    flow_target_seconds: float
    step_limit_seconds: float
    prompts: Mapping[str, str]
    case_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GenerationOutcome:
    """What the first half stored for one case."""

    case_id: str
    status: str
    seconds: float | None
    deliverable_path: str | None
    deliverable_sha256: str | None
    problem: str | None


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise FollowupPlanError("followup_duplicate_key")
    return dict(pairs)


def _reject_constant(_: str) -> Any:
    raise FollowupPlanError("followup_not_json")


def _positive(value: object, code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise FollowupPlanError(code)
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise FollowupPlanError(code)
    return number


def parse_followup_plan(data: bytes) -> FollowupPlan:
    """Validate plan bytes strictly: closed keys, exact types, no defaults."""

    if len(data) > MAX_PLAN_BYTES:
        raise FollowupPlanError("followup_too_large")
    if data.startswith(b"\xef\xbb\xbf"):
        raise FollowupPlanError("followup_has_bom")
    try:
        raw = loads_bounded(
            data.decode("utf-8"),
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except UnicodeDecodeError:
        raise FollowupPlanError("followup_not_utf8") from None
    except (json.JSONDecodeError, JsonDepthError):
        raise FollowupPlanError("followup_not_json") from None
    if not isinstance(raw, dict) or set(raw) != _PLAN_KEYS:
        raise FollowupPlanError("followup_keys_invalid")
    if raw["schema"] != FOLLOWUP_SCHEMA:
        raise FollowupPlanError("followup_schema_unsupported")
    for name in ("registered_set", "generation_plan", "output_root", "provider_profile_id"):
        if not isinstance(raw[name], str) or not raw[name].strip():
            raise FollowupPlanError(f"followup_{name}_invalid")
    if not isinstance(raw["policy"], dict):
        raise FollowupPlanError("followup_policy_invalid")
    for name in (
        "job_deadline_seconds",
        "run_deadline_seconds",
        "cancel_grace_seconds",
        "poll_interval_seconds",
    ):
        _positive(raw[name], f"followup_{name}_invalid")
    cooldown = raw["inter_job_cooldown_seconds"]
    if isinstance(cooldown, bool) or not isinstance(cooldown, int | float) or cooldown < 0:
        raise FollowupPlanError("followup_inter_job_cooldown_seconds_invalid")
    flow_target = _positive(raw["flow_target_seconds"], "followup_flow_target_invalid")
    step_limit = _positive(raw["step_limit_seconds"], "followup_step_limit_invalid")
    cases_raw = raw["cases"]
    if not isinstance(cases_raw, list) or not 1 <= len(cases_raw) <= MAX_CASES:
        raise FollowupPlanError("followup_cases_invalid")
    prompts: dict[str, str] = {}
    order: list[str] = []
    for case in cases_raw:
        if not isinstance(case, dict) or set(case) != _CASE_KEYS:
            raise FollowupPlanError("followup_case_keys_invalid")
        case_id, prompt = case["case_id"], case["edit_prompt"]
        if not isinstance(case_id, str) or _CASE_ID.fullmatch(case_id) is None:
            raise FollowupPlanError("followup_case_id_invalid")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARACTERS:
            raise FollowupPlanError("followup_prompt_invalid")
        if case_id in prompts:
            raise FollowupPlanError("followup_case_id_duplicate")
        prompts[case_id] = prompt
        order.append(case_id)
    return FollowupPlan(
        raw=raw,
        registered_set=raw["registered_set"],
        generation_plan=raw["generation_plan"],
        flow_target_seconds=flow_target,
        step_limit_seconds=step_limit,
        prompts=prompts,
        case_ids=tuple(order),
    )


def require_generation_cases(plan: FollowupPlan, generation_case_ids: Sequence[str]) -> None:
    """The follow-up cases are exactly the generation plan's cases (none missing, none extra)."""

    if set(plan.case_ids) != set(generation_case_ids) or len(generation_case_ids) != len(
        set(generation_case_ids)
    ):
        raise FollowupPlanError("followup_cases_differ_from_generation_plan")


def _bounded_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_RECORD_BYTES + 1)
    except OSError:
        raise FollowupPlanError("generation_record_unreadable") from None
    if len(data) > MAX_RECORD_BYTES:
        raise FollowupPlanError("generation_record_too_large")
    try:
        document = loads_bounded(data.decode("utf-8"), max_depth=MAX_STORED_JSON_DEPTH)
    except (UnicodeDecodeError, json.JSONDecodeError, JsonDepthError):
        raise FollowupPlanError("generation_record_not_json") from None
    if not isinstance(document, dict):
        raise FollowupPlanError("generation_record_not_json")
    return document


def read_generation_outcomes(
    run_dir: Path, project_root: Path, case_ids: Sequence[str]
) -> dict[str, GenerationOutcome]:
    """The stored outcome of every first-half case.

    A case is usable only when its ``terminal.json`` says ``completed`` and names a delivered
    image whose bytes match the digest the record states. Anything else is an outcome with a
    ``problem`` (never an exception for one case) so the job stays in the flow's denominator."""

    outcomes: dict[str, GenerationOutcome] = {}
    for case_id in case_ids:
        case_dir = run_dir / case_id
        try:
            row = _bounded_json(case_dir / "terminal.json")
        except FollowupPlanError as error:
            outcomes[case_id] = GenerationOutcome(
                case_id, "no_record", None, None, None, error.code
            )
            continue
        status = row.get("status")
        seconds = row.get("driver_wall_seconds")
        seconds_value = (
            float(seconds)
            if isinstance(seconds, int | float) and not isinstance(seconds, bool)
            else None
        )
        status_text = status if isinstance(status, str) else "no_status"
        name, digest = row.get("deliverable_file"), row.get("deliverable_sha256")
        problem: str | None = None
        path_text: str | None = None
        if status_text != "completed":
            problem = "generation_not_completed"
        elif (
            not isinstance(name, str)
            or "/" in name
            or "\\" in name
            or not isinstance(digest, str)
            or _SHA256.fullmatch(digest) is None
        ):
            problem = "deliverable_missing"
        else:
            try:
                with (case_dir / name).open("rb") as handle:
                    data = handle.read(MAX_IMAGE_BYTES + 1)
            except OSError:
                data = b""
            if not data or len(data) > MAX_IMAGE_BYTES:
                problem = "deliverable_unreadable"
            elif hashlib.sha256(data).hexdigest() != digest:
                problem = "deliverable_digest_mismatch"
            else:
                path_text = (
                    (case_dir / name).resolve().relative_to(project_root.resolve()).as_posix()
                )
        outcomes[case_id] = GenerationOutcome(
            case_id,
            status_text,
            seconds_value,
            path_text if problem is None else None,
            digest if problem is None and isinstance(digest, str) else None,
            problem,
        )
    return outcomes


def build_edit_plan(
    plan: FollowupPlan, outcomes: Mapping[str, GenerationOutcome]
) -> dict[str, Any] | None:
    """The ``r3-e2e-edit-plan/1`` document for the usable cases, in plan order; ``None`` when no
    case is usable (the edit runner is then not started and every job is ``generation_failed``)."""

    cases = [
        {
            "case_id": case_id,
            "prompt": plan.prompts[case_id],
            "source_image": outcome.deliverable_path,
            "source_sha256": outcome.deliverable_sha256,
        }
        for case_id in plan.case_ids
        if (outcome := outcomes[case_id]).problem is None
    ]
    if not cases:
        return None
    document: dict[str, Any] = {"schema": EDIT_PLAN_SCHEMA}
    document.update({name: plan.raw[name] for name in _EDIT_PLAN_COPIED})
    document["cases"] = cases
    return document


def followup_report(
    plan: FollowupPlan,
    outcomes: Mapping[str, GenerationOutcome],
    edit_rows: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Per-job rows and totals; latency is generation seconds plus follow-up seconds against the
    plan's flow target, each step against the plan's step limit."""

    rows: list[dict[str, Any]] = []
    for case_id in plan.case_ids:
        outcome = outcomes[case_id]
        edit = edit_rows.get(case_id)
        edit_seconds = edit.get("driver_wall_seconds") if edit is not None else None
        edit_seconds_value = (
            float(edit_seconds)
            if isinstance(edit_seconds, int | float) and not isinstance(edit_seconds, bool)
            else None
        )
        if outcome.problem is not None:
            verdict = "generation_failed"
        elif edit is None:
            verdict = "edit_not_run"
        else:
            verdict = "completed" if edit.get("status") == "completed" else "edit_not_completed"
        total = (
            outcome.seconds + edit_seconds_value
            if outcome.seconds is not None and edit_seconds_value is not None
            else None
        )
        rows.append(
            {
                "case_id": case_id,
                "verdict": verdict,
                "generation_status": outcome.status,
                "generation_problem": outcome.problem,
                "generation_seconds": outcome.seconds,
                "edit_status": None if edit is None else edit.get("status"),
                "edit_seconds": edit_seconds_value,
                "total_seconds": None if total is None else round(total, 3),
                "within_flow_target": None if total is None else total <= plan.flow_target_seconds,
                "within_step_limit": (
                    None
                    if total is None or outcome.seconds is None or edit_seconds_value is None
                    else max(outcome.seconds, edit_seconds_value) <= plan.step_limit_seconds
                ),
            }
        )
    return {
        "schema": "r3-e2e-followup-edit-report/1",
        "registered_set": plan.registered_set,
        "flow_target_seconds": plan.flow_target_seconds,
        "step_limit_seconds": plan.step_limit_seconds,
        "jobs": len(rows),
        "completed": sum(row["verdict"] == "completed" for row in rows),
        "generation_failed": sum(row["verdict"] == "generation_failed" for row in rows),
        "edit_not_completed": sum(
            row["verdict"] in {"edit_not_completed", "edit_not_run"} for row in rows
        ),
        "within_flow_target": sum(row["within_flow_target"] is True for row in rows),
        "rows": rows,
    }
