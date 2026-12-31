"""Versioned, payload-free generation keyword decisions shared with the S25 reader."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final

NO_REQUESTABLE_KEYWORDS: Final = "no_requestable_keywords"
_DECISION_VERSION: Final = "1"
ZERO_RESOLUTION_VERSION: Final = "2"
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
_ID: Final = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}")

# Protocol-bound vocabulary. No response text or arbitrary error codes enter these rows.
_CODES: Final = {
    "requested": frozenset({"query_requested", "entity_span_affirmed"}),
    "planner": frozenset({"image_reference", "not_plain_noun_phrase", "no_planner_item"}),
    "surface": frozenset(
        {"control_character", "empty_text", "text_too_long", "query_binding_unsupported"}
    ),
    "scope": frozenset(
        {
            "negated",
            "removed",
            "count_zero",
            "count_unproven",
            "negation_scope_unproven",
            "negated_in_original",
        }
    ),
    "judge": frozenset({"judge_not_plain", "negated_by_judge", "judge_unknown", "judge_failed"}),
    "entity_span": frozenset(
        {
            "entity_span_not_plain",
            "entity_span_unknown",
            "entity_span_negated",
            "entity_span_duplicate",
        }
    ),
    "limit": frozenset({"keyword_limit_exceeded", "duplicate_of_original", "duplicate_segment"}),
}
_STAGE_BY_CODE: Final = {code: stage for stage, codes in _CODES.items() for code in codes}


@dataclass(frozen=True, slots=True)
class KeywordDecision:
    source: str
    requirement_id: str
    keyword_id: str | None
    code: str

    def __post_init__(self) -> None:
        if self.code not in _STAGE_BY_CODE:
            raise ValueError("unknown keyword decision code")

    def record(self) -> dict[str, object]:
        return {**asdict(self), "stage": _STAGE_BY_CODE[self.code]}


def _sha(body: Mapping[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


@lru_cache(maxsize=1)
def _reference_source_sha256() -> str:
    """Identity of the generation admission, freeze-client and verification modules."""

    source = Path(__file__).resolve().parent
    files = (
        "auto_reference_client.py",
        "auto_references.py",
        "concept_pool_client.py",
        "concept_selection_prompts.py",
        "concept_selection_schema.py",
        "config.py",
        "generation_concept_selection.py",
        "generation_keyword_evidence.py",
        "generation_keyword_gate.py",
        "generation_keywords.py",
        "generation_pipeline.py",
        "generation_pipeline_runtime.py",
        "generation_reference_verification.py",
        "generation_references.py",
        "generation_retrieval.py",
        "generation_untrusted_keywords.py",
        "json_depth.py",
        "route_a_evidence.py",
        "route_a_provider.py",
    )
    return _sha({name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in files})


def reference_stage_record(stages: Mapping[str, object]) -> dict[str, object]:
    body = {**stages, "record_version": "1", "source_sha256": _reference_source_sha256()}
    return {**body, "sha256": _sha(body)}


def valid_reference_stage_record(
    value: object, *, job_id: str, profile_sha256: str, bundle_sha256: str
) -> bool:
    if not isinstance(value, Mapping):
        return False
    body = {key: item for key, item in value.items() if key != "sha256"}
    try:
        return (
            value.get("job_id") == job_id
            and value.get("profile_sha256") == profile_sha256
            and value.get("bundle_sha256") == bundle_sha256
            and value == reference_stage_record(body)
        )
    except (TypeError, ValueError):
        return False


def keyword_decision_record(
    rows: Sequence[KeywordDecision], *, job_id: str, prompt_sha256: str, bundle_sha256: str
) -> dict[str, object]:
    body: dict[str, object] = {
        "record_version": _DECISION_VERSION,
        "job_id": job_id,
        "prompt_sha256": prompt_sha256,
        "bundle_sha256": bundle_sha256,
        "rows": [row.record() for row in rows],
    }
    return {**body, "sha256": _sha(body)}


def no_request_resolution(
    decisions: Mapping[str, object], candidate_count: int
) -> dict[str, object]:
    return {
        "record_version": ZERO_RESOLUTION_VERSION,
        "reason": NO_REQUESTABLE_KEYWORDS,
        "candidate_count": candidate_count,
        "requested": 0,
        "keyword_decisions_sha256": decisions["sha256"],
    }


def valid_no_request_resolution(
    resolution: Mapping[str, object],
    decisions: Mapping[str, object],
    *,
    job_id: object,
    prompt_sha256: object,
    bundle_sha256: object,
) -> bool:
    """Check a trusted job's nonempty, wholly refused cohort and its evidence binding."""
    rows = decisions.get("rows")
    if (
        not isinstance(rows, list)
        or not rows
        or type(resolution.get("candidate_count")) is not int
        or type(resolution.get("requested")) is not int
        or not isinstance(job_id, str)
        or _ID.fullmatch(job_id) is None
        or not all(
            isinstance(d, str) and _SHA256.fullmatch(d) for d in (prompt_sha256, bundle_sha256)
        )
        or set(decisions)
        != {"record_version", "job_id", "prompt_sha256", "bundle_sha256", "rows", "sha256"}
        or decisions["record_version"] != _DECISION_VERSION
        or decisions["job_id"] != job_id
        or decisions["prompt_sha256"] != prompt_sha256
        or decisions["bundle_sha256"] != bundle_sha256
        or resolution != no_request_resolution(decisions, len(rows))
    ):
        return False
    seen: set[tuple[str, str, str | None, str]] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {
            "source",
            "requirement_id",
            "keyword_id",
            "code",
            "stage",
        }:
            return False
        source, requirement_id, keyword_id, code, stage = (
            row["source"],
            row["requirement_id"],
            row["keyword_id"],
            row["code"],
            row["stage"],
        )
        if (
            source not in ("original", "caller_enhanced")
            or not isinstance(requirement_id, str)
            or _ID.fullmatch(requirement_id) is None
            or (
                keyword_id is not None
                and (not isinstance(keyword_id, str) or _ID.fullmatch(keyword_id) is None)
            )
            or not isinstance(code, str)
            or code not in _STAGE_BY_CODE
            or stage == "requested"
            or stage != _STAGE_BY_CODE[code]
        ):
            return False
        key = (source, requirement_id, keyword_id, code)
        if key in seen:
            return False
        seen.add(key)
    return decisions["sha256"] == _sha(
        {key: value for key, value in decisions.items() if key != "sha256"}
    )
