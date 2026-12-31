"""File contract shared by the R3 evidence writer and offline readers."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Final

from image_correction.correction_jobs import CorrectionJobState
from image_correction.generation_jobs import TERMINAL_STATES
from image_correction.generation_pipeline import REQUEST_CONTRACT

JOB_FILE: Final = "job.json"
TERMINAL_FILE: Final = "terminal.json"
PLAN_FILE: Final = "plan.json"
MIGRATION_FILE: Final = "job.migration.json"
PLAN_SCHEMA: Final = "r3-e2e-generation-plan/2"
EDIT_PLAN_SCHEMA: Final = "r3-e2e-edit-plan/1"
PLAN_WRAPPER_KEYS: Final = frozenset({"plan_sha256", "plan"})
GENERATION_CASE_KEYS: Final = frozenset(
    {"case_id", "prompt", "n", "generator_id", "seed", "allow_cloud", "aspect_ratio", "size"}
)
EDIT_CASE_KEYS: Final = frozenset({"case_id", "prompt", "source_image", "source_sha256"})
# A generation case that sends images (an edit through the pipeline). Its stored plan names each
# image by project path and digest, and the prompt by digest only.
IMAGE_CASE_KEYS: Final = frozenset({"input_image", "user_references"})
# Decision 1211: an image case may state the user's restore choice; most say nothing.
RESTORE_CASE_KEY: Final = "keep_unchanged"
INPUT_IMAGE_KEYS: Final = frozenset({"path", "sha256", "media_type"})
REFERENCE_KEYS: Final = INPUT_IMAGE_KEYS | {"label", "allow_cloud_comparison"}
STORED_IMAGE_CASE_KEYS: Final = (
    (GENERATION_CASE_KEYS - {"prompt"}) | {"prompt_sha256"} | IMAGE_CASE_KEYS
)
EDIT_RECORD_KEYS: Final = frozenset({"original_prompt_sha256", "source_sha256", "request_id"})
GENERATION_MARKERS: Final = ("retrieval", "prompt")
KIND_GENERATION: Final = "generation"
KIND_EDIT: Final = "edit"
KIND_UNKNOWN: Final = "unknown"
INTENT_MET: Final = "intent_met"
HASH: Final = re.compile(r"^[0-9a-f]{64}$")
CASE_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
RUN_ID: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# Driver terminal status vocabulary, independent of the job state.
EVIDENCE_INCOMPLETE: Final = "evidence_incomplete"
DEADLINE_CANCELLED: Final = "deadline_cancelled"
DEADLINE_NOT_TERMINAL: Final = "deadline_not_terminal"
JOB_DEADLINE_SCOPE: Final = "job"
RUN_DEADLINE_SCOPE: Final = "run"
DEADLINE_STATUSES: Final = tuple(
    f"{outcome}_{scope}"
    for outcome in (DEADLINE_CANCELLED, DEADLINE_NOT_TERMINAL)
    for scope in (JOB_DEADLINE_SCOPE, RUN_DEADLINE_SCOPE)
)


class EvidenceError(ValueError):
    def __init__(self, file: str, error: str, *, field: str | None = None) -> None:
        super().__init__(error)
        self.file = file
        self.field = field


def is_hash(value: object) -> bool:
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def prompt_sha256(prompt: str) -> str:
    """Bind the driver's submitted UTF-8 bytes, preserving every code point."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def edit_record(request_id: str, prompt_digest: str, source_sha256: str) -> dict[str, str]:
    return {
        "original_prompt_sha256": prompt_digest,
        "source_sha256": source_sha256,
        "request_id": request_id,
    }


def edit_request_id(run_id: str, case_id: str) -> str:
    return f"{run_id}-{case_id}"


def generation_request(record: Mapping[str, Any]) -> Mapping[str, Any] | None:
    request = record.get("request")
    if isinstance(request, Mapping) and request.get("contract") == REQUEST_CONTRACT:
        return request
    return None


def kind_markers(job: Mapping[str, Any], terminal: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    record = job.get("record")
    generation: list[str] = []
    edit: list[str] = []
    if isinstance(record, Mapping):
        generation.extend(marker for marker in GENERATION_MARKERS if marker in record)
        if generation_request(record) is not None:
            generation.append("request.contract")
        if record.keys() >= EDIT_RECORD_KEYS:
            edit.append("record.edit_request")
    if "candidate_review_mode" in job:
        edit.append("candidate_review_mode")
    deliverable = terminal.get("deliverable_kind")
    if deliverable == KIND_GENERATION:
        generation.append("terminal.deliverable_kind")
    elif deliverable == KIND_EDIT:
        edit.append("terminal.deliverable_kind")
    detail = {"generation_markers": generation, "edit_markers": edit}
    if generation and not edit:
        return KIND_GENERATION, detail
    if edit and not generation:
        return KIND_EDIT, detail
    return KIND_UNKNOWN, detail


@dataclass(frozen=True, slots=True)
class PlannedCase:
    kind: str
    prompt_sha256: str
    source_sha256: str | None


def _project_source(value: object, project_root: Path | None) -> bool:
    if not isinstance(value, str) or not value or "\x00" in value:
        return False
    locator = value.replace("\\", "/")
    if locator.startswith("//") or ".." in locator.split("/"):
        return False
    path = Path(locator)
    if path.is_absolute():
        if project_root is None or not path.is_relative_to(project_root):
            return False
        locator = path.relative_to(project_root).as_posix()
    parts = PurePosixPath(locator).parts
    if not parts:
        return False
    first, *rest = parts
    return (
        first in {"data", "runs"}
        and bool(rest)
        and all(
            part not in {"", ".", ".."}
            and not part.endswith((".", " "))
            and not any(char in part for char in ':*?"<>|')
            and not PureWindowsPath(part).is_reserved()
            and part.casefold() != ".secrets"
            for part in rest
        )
    )


def _plan_body(document: Mapping[str, Any]) -> Mapping[str, Any]:
    if set(document) != PLAN_WRAPPER_KEYS or not is_hash(document.get("plan_sha256")):
        raise EvidenceError(PLAN_FILE, "plan_wrapper_invalid")
    plan = document.get("plan")
    if not isinstance(plan, Mapping) or plan.get("schema") not in (PLAN_SCHEMA, EDIT_PLAN_SCHEMA):
        raise EvidenceError(PLAN_FILE, "plan_schema_invalid")
    return plan


def plan_kind(document: Mapping[str, Any]) -> str:
    return KIND_EDIT if _plan_body(document)["schema"] == EDIT_PLAN_SCHEMA else KIND_GENERATION


def _stored_images_valid(case: Mapping[str, Any], project_root: Path | None) -> bool:
    references = case.get("user_references")
    if not isinstance(references, list):
        return False
    return all(
        isinstance(image, Mapping)
        and set(image) == keys
        and is_hash(image.get("sha256"))
        and _project_source(image.get("path"), project_root)
        for image, keys in (
            (case.get("input_image"), INPUT_IMAGE_KEYS),
            *((item, REFERENCE_KEYS) for item in references),
        )
    )


def planned_case(
    document: Mapping[str, Any], case_id: str, *, project_root: Path | None = None
) -> PlannedCase:
    plan = _plan_body(document)
    is_edit = plan["schema"] == EDIT_PLAN_SCHEMA
    cases = plan.get("cases")
    if not isinstance(cases, list) or not cases:
        raise EvidenceError(PLAN_FILE, "cases_missing")
    case_keys = (
        (EDIT_CASE_KEYS,)
        if is_edit
        else (
            GENERATION_CASE_KEYS,
            STORED_IMAGE_CASE_KEYS,
            STORED_IMAGE_CASE_KEYS | {RESTORE_CASE_KEY},
        )
    )
    by_id: dict[str, Mapping[str, Any]] = {}
    for case in cases:
        if not isinstance(case, Mapping) or frozenset(case) not in case_keys:
            raise EvidenceError(PLAN_FILE, "plan_case_keys_invalid")
        identifier = case.get("case_id")
        if not isinstance(identifier, str) or CASE_ID.fullmatch(identifier) is None:
            raise EvidenceError(PLAN_FILE, "plan_case_id_invalid")
        if identifier in by_id:
            raise EvidenceError(PLAN_FILE, "plan_case_not_found_once")
        by_id[identifier] = case
    selected = by_id.get(case_id)
    if selected is None:
        raise EvidenceError(PLAN_FILE, "plan_case_not_found_once")
    if "input_image" in selected:
        stored = selected.get("prompt_sha256")
        if not is_hash(stored):
            raise EvidenceError(PLAN_FILE, "plan_prompt_invalid")
        if not _stored_images_valid(selected, project_root):
            raise EvidenceError(PLAN_FILE, "plan_source_invalid")
        return PlannedCase(KIND_GENERATION, str(stored), None)
    prompt = selected.get("prompt")
    if not isinstance(prompt, str) or not prompt:
        raise EvidenceError(PLAN_FILE, "plan_prompt_invalid")
    try:
        digest = prompt_sha256(prompt)
    except UnicodeEncodeError as error:
        raise EvidenceError(PLAN_FILE, "plan_prompt_utf8_invalid") from error
    if not is_edit:
        return PlannedCase(KIND_GENERATION, digest, None)
    source = selected.get("source_sha256")
    if not is_hash(source) or not _project_source(selected.get("source_image"), project_root):
        raise EvidenceError(PLAN_FILE, "plan_source_invalid")
    return PlannedCase(KIND_EDIT, digest, str(source))


def _settled(kind: str, state: str, *, candidate_review_mode: object = None) -> bool:
    if kind == KIND_GENERATION:
        return state in TERMINAL_STATES
    try:
        value = CorrectionJobState(state)
    except ValueError:
        return False
    return value.is_terminal or (value.is_review_pause and candidate_review_mode != "automatic")


def _bind_generation_prompt(job: Mapping[str, Any], record: Mapping[str, Any], digest: str) -> None:
    request = generation_request(record)
    if "request" in record:
        if request is None:
            raise EvidenceError(JOB_FILE, "generation_request_invalid")
        durable = job.get("request_sha256")
        request_sha = request.get("request_sha256")
        if durable is not None and (not is_hash(durable) or durable != request_sha):
            raise EvidenceError(JOB_FILE, "request_digest_mismatch", field="request_sha256")
        if request.get("prompt_sha256") != digest:
            raise EvidenceError(JOB_FILE, "prompt_digest_mismatch", field="request.prompt_sha256")
    if "original_prompt_sha256" in record:
        if record["original_prompt_sha256"] != digest:
            raise EvidenceError(JOB_FILE, "prompt_digest_mismatch", field="original_prompt_sha256")
    elif request is None:
        raise EvidenceError(JOB_FILE, "original_prompt_sha256_missing")


def bind_receipt(
    job_dir: Path, job: Mapping[str, Any], terminal: Mapping[str, Any], planned: PlannedCase
) -> str:
    record = job.get("record")
    job_id = job.get("job_id")
    if not isinstance(record, Mapping) or not isinstance(job_id, str) or not job_id:
        raise EvidenceError(JOB_FILE, "record_or_job_id_missing")
    if "record_omitted" in record:
        raise EvidenceError(JOB_FILE, "record_omitted")
    for key, expected in (("job_id", job_id), ("case_id", job_dir.name)):
        if terminal.get(key) != expected:
            raise EvidenceError(
                TERMINAL_FILE, "terminal_identity_mismatch", field=f"terminal.{key}"
            )
    kind, _ = kind_markers(job, terminal)
    if kind != planned.kind:
        raise EvidenceError(JOB_FILE, "job_kind_mismatch", field="kind")
    state = job.get("state")
    # After a cancellation timeout, the driver's final read may observe a settled state.
    if (
        not isinstance(state, str)
        or not _settled(kind, state, candidate_review_mode=job.get("candidate_review_mode"))
        or terminal.get("state") != state
        or terminal.get("status") not in (state, EVIDENCE_INCOMPLETE, *DEADLINE_STATUSES)
    ):
        raise EvidenceError(TERMINAL_FILE, "terminal_status_unsettled")
    if kind == KIND_GENERATION:
        _bind_generation_prompt(job, record, planned.prompt_sha256)
        return job_id
    if set(record) != EDIT_RECORD_KEYS or "candidate_review_mode" not in job:
        raise EvidenceError(JOB_FILE, "edit_record_keys_invalid")
    run_id = job_dir.parent.name
    if (
        RUN_ID.fullmatch(run_id) is None
        or job_id != record["request_id"]
        or job_id != edit_request_id(run_id, job_dir.name)
    ):
        raise EvidenceError(JOB_FILE, "edit_request_id_mismatch", field="request_id")
    if record["original_prompt_sha256"] != planned.prompt_sha256:
        raise EvidenceError(JOB_FILE, "prompt_digest_mismatch", field="original_prompt_sha256")
    if record["source_sha256"] != planned.source_sha256:
        raise EvidenceError(JOB_FILE, "source_digest_mismatch", field="source_sha256")
    return job_id
