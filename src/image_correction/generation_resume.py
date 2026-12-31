"""Pure helpers of the generation resume path (R-241, decisions 245 and 246).

``generation_pipeline.store.interruption_policy: resume`` continues an interrupted job from its
last durable stage. This module only builds and parses the durable documents (request, plan,
prompt, progress) and reduces the generator calls to the seeds still missing; every refusal is a
:class:`ResumeRefusedError` with a precise code that the orchestrator turns into ``failed``.
Nothing here reads a store, a clock or a service, so each rule is testable on plain values.

Fail-closed allowlist: a document that is not exactly the expected shape is refused; there is no
repair, no default and no partial reading.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, TypeGuard

from image_correction.generation_jobs import MAX_CANDIDATES_PER_JOB
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

# Protocol-bound: schema names of the stored resume documents.
PLAN_SCHEMA: Final = "generation_plan_v1"
PLAN_INTENT_SCHEMA: Final = "generation_plan_v2"
PLAN_COUNT_SCHEMA: Final = "generation_plan_v3"
PROMPT_SCHEMA: Final = "generation_prompt_v1"
REQUEST_SCHEMA: Final = "generation_request_v2"
# Request schemas of a retired request contract (``generation-jobs/1``).
RETIRED_REQUEST_SCHEMAS: Final = frozenset({"generation_request_v1"})

# Protocol-bound: the precise causes a refused resume ends with (``failed`` / ``<cause>``).
REQUEST_UNAVAILABLE: Final = "resume_request_unavailable"
REQUEST_SCHEMA_RETIRED: Final = "resume_request_schema_retired"
# A declared request image whose stored bytes are missing, purged or not the declared ones.
REQUEST_IMAGE_UNAVAILABLE: Final = "resume_request_image_unavailable"
PLAN_UNAVAILABLE: Final = "resume_plan_unavailable"
PROMPT_UNAVAILABLE: Final = "resume_prompt_unavailable"
RETRIEVAL_UNAVAILABLE: Final = "resume_retrieval_unavailable"
RETRIEVAL_PARTIAL: Final = "resume_retrieval_partial"
RETRIEVAL_EXPIRED: Final = "resume_retrieval_expired"
# R3-REF-VERIFY: a stored bundle with references that no verification kept, under mode on.
REFERENCE_VERIFICATION_MISSING: Final = "resume_reference_verification_missing"
CANDIDATE_UNAVAILABLE: Final = "resume_candidate_unavailable"
CANDIDATE_TAMPERED: Final = "resume_candidate_tampered"
PROGRESS_UNREADABLE: Final = "resume_progress_unreadable"
GENERATOR_CHANGED: Final = "resume_generator_identity_changed"
GENERATOR_UNAVAILABLE: Final = "resume_generator_unavailable"
CLOUD_RIGHTS_UNAVAILABLE: Final = "resume_cloud_rights_unavailable"
STATE_NOT_RESUMABLE: Final = "resume_state_not_resumable"
RESUME_FAILED: Final = "resume_failed"
# Protocol-bound: why a hosted generation is not sent again after a restart. A hosted call
# that may have reached the provider stays charged and is never re-sent (GEN-GEMINI-WIRING).
CLOUD_DISPATCH_INTERRUPTED: Final = "cloud_dispatch_interrupted"
CLOUD_NOT_REDISPATCHED: Final = "cloud_resume_not_redispatched"

# Protocol-bound: states of a hosted call in the dispatch ledger of a job record.
CLOUD_DISPATCHING: Final = "dispatching"
CLOUD_FINISHED: Final = "finished"

_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_CODE = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
# Protocol-bound: the most seeds, failed seeds and hosted-call entries one progress document may
# list, the most candidates one job can hold (hosted calls are far fewer: the per-job cloud cap);
# a larger one is not a document this orchestrator wrote.
_MAX_ITEMS: Final = MAX_CANDIDATES_PER_JOB


class ResumeRefusedError(RuntimeError):
    """A resume that must not run; ``reason`` is the job's precise failure code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class ProgressCandidate:
    index: int
    seed: int
    sha256: str


@dataclass(frozen=True, slots=True)
class Progress:
    """The durable generation progress: candidates written (or about to be), seeds a call
    failed for, the last failure and the hosted-call dispatch ledger."""

    candidates: tuple[ProgressCandidate, ...]
    failed_seeds: tuple[int, ...]
    last_failure: str | None
    cloud_calls: tuple[Mapping[str, Any], ...]


def encode_document(document: Mapping[str, Any]) -> bytes:
    return json.dumps(
        document, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def historical_ledger_sha256(ledger_json: str) -> str:
    """Bind the original stored ledger bytes before applying current review rules."""
    value = loads_bounded(ledger_json, max_depth=MAX_STORED_JSON_DEPTH)
    if not isinstance(value, dict):
        raise ValueError("stored ledger must be an object")
    return hashlib.sha256(
        encode_document({name: item for name, item in value.items() if name != "planner_attempts"})
    ).hexdigest()


def decode_document(
    raw: bytes, *, schema: str | tuple[str, ...], job_id: str, reason: str
) -> dict[str, Any]:
    """One stored document: bounded JSON, an object of this schema written for this job."""

    try:
        document = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
    except (ValueError, RecursionError):
        raise ResumeRefusedError(reason) from None
    schemas = (schema,) if isinstance(schema, str) else schema
    if (
        not isinstance(document, dict)
        or document.get("schema") not in schemas
        or document.get("job_id") != job_id
    ):
        raise ResumeRefusedError(reason)
    return document


def request_document(job_id: str, submission: Mapping[str, Any]) -> dict[str, Any]:
    return {"schema": REQUEST_SCHEMA, "job_id": job_id, "submission": dict(submission)}


def decode_request(raw: bytes, *, job_id: str) -> dict[str, Any]:
    """A stored request of the current schema; a request this job stored under a retired
    schema is refused by name (its digest document differs, so it can never re-verify)."""

    try:
        return decode_document(
            raw, schema=REQUEST_SCHEMA, job_id=job_id, reason=REQUEST_UNAVAILABLE
        )
    except ResumeRefusedError:
        try:
            document = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
        except (ValueError, RecursionError):
            document = None
        if (
            isinstance(document, dict)
            and document.get("schema") in RETIRED_REQUEST_SCHEMAS
            and document.get("job_id") == job_id
        ):
            raise ResumeRefusedError(REQUEST_SCHEMA_RETIRED) from None
        raise


_NONE = type(None)
_REQUEST_FIELDS: Final[Mapping[str, tuple[type, ...]]] = {
    "contract": (str,),
    "prompt": (str,),
    "enhanced_prompt": (str, _NONE),
    "seed": (int, _NONE),
    "input_image": (dict, _NONE),
    "user_references": (list, _NONE),
    "requested": (dict,),
    "resolved": (dict,),
}
# The caller's values as sent (None = absent) and the values the profile resolved them to.
_REQUESTED_FIELDS: Final[Mapping[str, tuple[type, ...]]] = {
    "n": (int, _NONE),
    "generator_id": (str, _NONE),
    "allow_cloud": (bool, _NONE),
    "aspect_ratio": (str, _NONE),
    "size": (str, _NONE),
    "text_check": (str, _NONE),
}
# Present only when the request carried ``expected_text`` (list of texts), so a request without
# it keeps its digest document, and its stored shape, unchanged.
_OPTIONAL_REQUEST_FIELDS: Final[Mapping[str, tuple[type, ...]]] = {"expected_text": (list,)}
# The caller's restore choice has no resolved twin: the correction route's profile decides it.
_OPTIONAL_REQUESTED_FIELDS: Final[Mapping[str, tuple[type, ...]]] = {
    **_OPTIONAL_REQUEST_FIELDS,
    "keep_unchanged": (bool,),
}
_RESOLVED_FIELDS: Final[Mapping[str, tuple[type, ...]]] = {
    **_REQUESTED_FIELDS,
    "n": (int,),
    "generator_id": (str,),
    "allow_cloud": (bool,),
}
_IMAGE_FIELDS: Final[Mapping[str, tuple[type, ...]]] = {
    "sha256": (str,),
    "media_type": (str,),
    "label": (str, _NONE),
}
# The input image never carries a label (only a user reference may).
_INPUT_IMAGE_FIELDS: Final[Mapping[str, tuple[type, ...]]] = {**_IMAGE_FIELDS, "label": (_NONE,)}
# The grant is written only for true. Older requests have no such field or authority.
_OPTIONAL_USER_REFERENCE_FIELDS: Final[Mapping[str, tuple[type, ...]]] = {
    "allow_cloud_comparison": (bool,),
}


def _exactly_typed(
    value: object,
    fields: Mapping[str, tuple[type, ...]],
    optional: Mapping[str, tuple[type, ...]] | None = None,
) -> TypeGuard[dict[str, Any]]:
    extra = optional or {}
    return (
        isinstance(value, dict)
        and set(fields) <= set(value) <= set(fields) | set(extra)
        and all(type(value[key]) in accepted for key, accepted in fields.items())
        and all(type(value[key]) in extra[key] for key in set(value) - set(fields))
    )


def parse_request(document: Mapping[str, Any]) -> dict[str, Any]:
    """The digest document of a stored request, exactly typed (``bool`` is not an ``int``)."""

    value = document.get("submission")
    if not (
        _exactly_typed(value, _REQUEST_FIELDS)
        and _exactly_typed(value["requested"], _REQUESTED_FIELDS, _OPTIONAL_REQUESTED_FIELDS)
        and _exactly_typed(value["resolved"], _RESOLVED_FIELDS, _OPTIONAL_REQUEST_FIELDS)
        and all(
            type(text) is str
            for part in (value["requested"], value["resolved"])
            for text in part.get("expected_text", ())
        )
        and (
            value["input_image"] is None
            or _exactly_typed(value["input_image"], _INPUT_IMAGE_FIELDS)
        )
        and (
            value["user_references"] is None
            or all(
                _exactly_typed(item, _IMAGE_FIELDS, _OPTIONAL_USER_REFERENCE_FIELDS)
                for item in value["user_references"]
            )
        )
    ):
        raise ResumeRefusedError(REQUEST_UNAVAILABLE)
    references = value["user_references"] or []
    if any("allow_cloud_comparison" in item for item in references) and (
        value["input_image"] is None
        or value["requested"]["allow_cloud"] is not True
        or value["resolved"]["allow_cloud"] is not True
        or not all(item.get("allow_cloud_comparison") is True for item in references)
    ):
        raise ResumeRefusedError(REQUEST_UNAVAILABLE)
    return dict(value)


def plan_document(
    job_id: str,
    *,
    ledger_json: str,
    provider_id: str,
    model_id: str,
    likeness_intent: Mapping[str, Any] | None = None,
    prompt_counts: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema": PLAN_SCHEMA if likeness_intent is None else PLAN_INTENT_SCHEMA,
        "job_id": job_id,
        "ledger_json": ledger_json,
        "planner_provider_id": provider_id,
        "planner_model_id": model_id,
    }
    if likeness_intent is not None:
        document["likeness_intent"] = dict(likeness_intent)
    if prompt_counts is not None:
        document.update(schema=PLAN_COUNT_SCHEMA, prompt_counts=dict(prompt_counts))
    return document


def parse_plan(document: Mapping[str, Any]) -> tuple[str, str, str]:
    """``(ledger_json, planner_provider_id, planner_model_id)`` of a stored plan."""

    ledger = document.get("ledger_json")
    provider = document.get("planner_provider_id")
    model = document.get("planner_model_id")
    fields = {"schema", "job_id", "ledger_json", "planner_provider_id", "planner_model_id"}
    schema = document.get("schema")
    if schema == PLAN_COUNT_SCHEMA:
        fields.add("prompt_counts")
        if not isinstance(document.get("prompt_counts"), Mapping):
            raise ResumeRefusedError(PLAN_UNAVAILABLE)
    if schema == PLAN_INTENT_SCHEMA or (
        schema == PLAN_COUNT_SCHEMA and "likeness_intent" in document
    ):
        fields.add("likeness_intent")
        if not isinstance(document.get("likeness_intent"), Mapping):
            raise ResumeRefusedError(PLAN_UNAVAILABLE)
    elif schema not in {PLAN_SCHEMA, PLAN_COUNT_SCHEMA}:
        raise ResumeRefusedError(PLAN_UNAVAILABLE)
    if (
        set(document) != fields
        or not isinstance(ledger, str)
        or not isinstance(provider, str)
        or not isinstance(model, str)
    ):
        raise ResumeRefusedError(PLAN_UNAVAILABLE)
    return ledger, provider, model


_PROMPT_KEYS: Final = frozenset(
    {
        "schema",
        "job_id",
        "generator_prompt",
        "enhanced_prompt",
        "send_references",
        "cap_reasons",
        "enhancer_saw",
        "lineage",
    }
)


def prompt_document(
    job_id: str,
    *,
    generator_prompt: str,
    enhanced_prompt: str | None,
    send_references: bool,
    cap_reasons: Sequence[str],
    enhancer_saw: Sequence[int],
    lineage: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "schema": PROMPT_SCHEMA,
        "job_id": job_id,
        "generator_prompt": generator_prompt,
        "enhanced_prompt": enhanced_prompt,
        "send_references": send_references,
        "cap_reasons": list(cap_reasons),
        "enhancer_saw": list(enhancer_saw),
        "lineage": dict(lineage),
    }


def parse_prompt(document: Mapping[str, Any]) -> dict[str, Any]:
    """The prompt-outcome fields of a stored prompt, exactly typed."""

    generator = document.get("generator_prompt")
    enhanced = document.get("enhanced_prompt")
    send = document.get("send_references")
    caps = document.get("cap_reasons")
    saw = document.get("enhancer_saw")
    lineage = document.get("lineage")
    if (
        set(document) != _PROMPT_KEYS
        or not isinstance(generator, str)
        or not (enhanced is None or isinstance(enhanced, str))
        or type(send) is not bool
        or not isinstance(caps, list)
        or not all(isinstance(item, str) for item in caps)
        or not isinstance(saw, list)
        or not all(type(item) is int for item in saw)
        or not isinstance(lineage, dict)
    ):
        raise ResumeRefusedError(PROMPT_UNAVAILABLE)
    return {
        "generator_prompt": generator,
        "enhanced_prompt": enhanced,
        "send_references": send,
        "cap_reasons": tuple(caps),
        "enhancer_saw": tuple(saw),
        "lineage": lineage,
    }


def progress_document(
    candidates: Sequence[ProgressCandidate],
    failed_seeds: Sequence[int],
    last_failure: str | None,
    cloud_calls: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    return {
        "candidates": [
            {"index": item.index, "seed": item.seed, "sha256": item.sha256} for item in candidates
        ],
        "failed_seeds": list(failed_seeds),
        "last_failure": last_failure,
        "cloud_calls": [dict(item) for item in cloud_calls],
    }


def _is_seed(value: object) -> bool:
    return type(value) is int and value >= 0


def parse_progress(value: object) -> Progress:
    """The progress document of a record, or a refusal: indexes are ``0..k-1`` in order, every
    seed is distinct and every digest is a SHA-256 hex string."""

    if not isinstance(value, Mapping) or set(value) != {
        "candidates",
        "failed_seeds",
        "last_failure",
        "cloud_calls",
    }:
        raise ResumeRefusedError(PROGRESS_UNREADABLE)
    raw_candidates = value["candidates"]
    failed = value["failed_seeds"]
    last = value["last_failure"]
    calls = value["cloud_calls"]
    if (
        not isinstance(raw_candidates, list)
        or not isinstance(failed, list)
        or not isinstance(calls, list)
        or max(len(raw_candidates), len(failed), len(calls)) > _MAX_ITEMS
        or not (last is None or (isinstance(last, str) and _CODE.fullmatch(last) is not None))
        or not all(_is_seed(item) for item in failed)
    ):
        raise ResumeRefusedError(PROGRESS_UNREADABLE)
    candidates: list[ProgressCandidate] = []
    for position, item in enumerate(raw_candidates):
        if (
            not isinstance(item, Mapping)
            or set(item) != {"index", "seed", "sha256"}
            or item["index"] != position
            or type(item["index"]) is not int
            or not _is_seed(item["seed"])
            or not isinstance(item["sha256"], str)
            or _DIGEST.fullmatch(item["sha256"]) is None
        ):
            raise ResumeRefusedError(PROGRESS_UNREADABLE)
        candidates.append(ProgressCandidate(position, item["seed"], item["sha256"]))
    seeds = [item.seed for item in candidates] + list(failed)
    if len(set(seeds)) != len(seeds):
        raise ResumeRefusedError(PROGRESS_UNREADABLE)
    entries: list[Mapping[str, Any]] = []
    for entry in calls:
        if (
            not isinstance(entry, Mapping)
            or set(entry) != {"seed", "n", "status"}
            or not _is_seed(entry["seed"])
            or type(entry["n"]) is not int
            or entry["n"] < 1
            or entry["status"] not in {CLOUD_DISPATCHING, CLOUD_FINISHED}
        ):
            raise ResumeRefusedError(PROGRESS_UNREADABLE)
        entries.append(dict(entry))
    return Progress(tuple(candidates), tuple(failed), last, tuple(entries))


def remaining_ranges(
    calls: Sequence[tuple[int, int]], covered: set[int]
) -> tuple[tuple[int, int], ...]:
    """The ``(seed, n)`` runs of the planned calls whose seeds are not covered yet.

    Every run stays inside one planned call, so the generator's per-call ``max_n`` and the
    consecutive seed order of the original plan hold; the seeds are the original ones, never
    new ones (decision 246 a).
    """

    runs: list[tuple[int, int]] = []
    for seed, count in calls:
        start: int | None = None
        for value in range(seed, seed + count):
            if value in covered:
                if start is not None:
                    runs.append((start, value - start))
                    start = None
            elif start is None:
                start = value
        if start is not None:
            runs.append((start, seed + count - start))
    return tuple(runs)


__all__ = [
    "CANDIDATE_TAMPERED",
    "CANDIDATE_UNAVAILABLE",
    "CLOUD_DISPATCHING",
    "CLOUD_DISPATCH_INTERRUPTED",
    "CLOUD_FINISHED",
    "CLOUD_NOT_REDISPATCHED",
    "CLOUD_RIGHTS_UNAVAILABLE",
    "GENERATOR_CHANGED",
    "GENERATOR_UNAVAILABLE",
    "PLAN_INTENT_SCHEMA",
    "PLAN_SCHEMA",
    "PLAN_UNAVAILABLE",
    "PROGRESS_UNREADABLE",
    "PROMPT_SCHEMA",
    "PROMPT_UNAVAILABLE",
    "REFERENCE_VERIFICATION_MISSING",
    "REQUEST_IMAGE_UNAVAILABLE",
    "REQUEST_SCHEMA",
    "REQUEST_SCHEMA_RETIRED",
    "REQUEST_UNAVAILABLE",
    "RESUME_FAILED",
    "RETIRED_REQUEST_SCHEMAS",
    "RETRIEVAL_EXPIRED",
    "RETRIEVAL_PARTIAL",
    "RETRIEVAL_UNAVAILABLE",
    "STATE_NOT_RESUMABLE",
    "Progress",
    "ProgressCandidate",
    "ResumeRefusedError",
    "decode_document",
    "decode_request",
    "encode_document",
    "parse_plan",
    "parse_progress",
    "parse_prompt",
    "parse_request",
    "plan_document",
    "progress_document",
    "prompt_document",
    "remaining_ranges",
    "request_document",
]
