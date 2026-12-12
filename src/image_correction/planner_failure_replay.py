"""Offline replay of one saved failing planner reply (decision 551): no network, no model.

Not imported by the runtime. It reads a record written by ``planner_failure_capture`` and runs
its text through the live strict parse, ``RequirementPlannerPayload`` validation and the fixed-code
classifier, so a validator or classifier change can be checked against a real failing reply.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.merged_vlm_contract import MergedReplyError, validate_merged_plan
from image_correction.planner_failure_capture import (
    CAPTURE_SCHEMA_VERSION,
    SHA256_PATTERN,
    reply_sha256,
)
from image_correction.planner_schema_diagnostics import (
    PlannerErrorDetail,
    PlannerSchemaClassification,
    classify_planner_validation_error,
    planner_error_details,
)
from image_correction.qwen_client import (
    JsonStructureError,
    QwenClientError,
    parse_single_json_object,
)
from image_correction.requirement_ledger import (
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    PLANNER_PAYLOAD_CONTRACT_VERSION,
    RequirementPlannerPayload,
    decode_planner_reply,
)

# Protocol-bound: the most Pydantic errors one replay lists (the saved classification keeps 8).
REPLAY_DETAIL_LIMIT = 32


@dataclass(frozen=True, slots=True, repr=False)
class SavedReply:
    """A saved record read back for the replay only."""

    response_sha256: str
    provider_id: str
    model_id: str
    call_id: str | None
    attempt: str
    path: str
    classification: dict[str, Any] | None
    response_text: str
    planner_payload_version: str | None = None
    coverage_issue_codes: tuple[str, ...] = ()

    def __repr__(self) -> str:
        return f"SavedReply(sha256={self.response_sha256!r}, text=<redacted>)"


@dataclass(frozen=True, slots=True)
class ReplayReport:
    """What the current validator and classifier say about a saved reply (never a value)."""

    category: str
    note: str | None
    classification: PlannerSchemaClassification | None
    details: tuple[PlannerErrorDetail, ...]


def _text_field(record: dict[str, Any], key: str) -> str:
    value = record.get(key)
    if not isinstance(value, str):
        raise ValueError("saved reply has an invalid shape")
    return value


def load_saved_reply(raw: bytes) -> SavedReply:
    """Parse one saved record; an unknown schema tag, a bad shape or a wrong digest is refused."""

    try:
        record = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        raise ValueError("saved reply is not JSON") from None
    if not isinstance(record, dict) or record.get("schema_version") != CAPTURE_SCHEMA_VERSION:
        raise ValueError("saved reply has an unknown schema version")
    sha = _text_field(record, "response_sha256")
    text = _text_field(record, "response_text")
    path = _text_field(record, "path")
    call_id = record.get("call_id")
    classification = record.get("classification")
    planner_payload_version = record.get("planner_payload_version")
    coverage = record.get("coverage_issue_codes", [])
    if not isinstance(coverage, list) or not all(
        isinstance(code, str) and re.fullmatch(r"[a-z_]{1,64}", code) for code in coverage
    ):
        raise ValueError("saved reply has an invalid shape")
    if (
        SHA256_PATTERN.fullmatch(sha) is None
        or not (call_id is None or isinstance(call_id, str))
        or not (classification is None or isinstance(classification, dict))
        or planner_payload_version
        not in (None, PLANNER_PAYLOAD_CONTRACT_VERSION, CONTEXTUAL_PLANNER_PAYLOAD_VERSION)
        or (path == "merged" and planner_payload_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION)
    ):
        raise ValueError("saved reply has an invalid shape")
    if reply_sha256(text) != sha:
        raise ValueError("saved reply digest does not match its text")
    return SavedReply(
        response_sha256=sha,
        provider_id=_text_field(record, "provider_id"),
        model_id=_text_field(record, "model_id"),
        call_id=call_id,
        attempt=_text_field(record, "attempt"),
        path=path,
        classification=classification,
        response_text=text,
        planner_payload_version=planner_payload_version,
        coverage_issue_codes=tuple(coverage),
    )


def replay_saved_reply(saved: SavedReply, *, max_response_bytes: int) -> ReplayReport:
    """Run the saved text through the live parse, payload validation and classifier."""

    try:
        parsed = parse_single_json_object(saved.response_text, max_response_bytes)
    except JsonStructureError:
        return ReplayReport(
            "json_structure", None, PlannerSchemaClassification("json_structure", ()), ()
        )
    except QwenClientError:
        return ReplayReport("unparseable", "the text cannot be parsed within the bound", None, ())
    candidate: object = parsed
    merged_refusal: str | None = None
    if saved.path == "merged":
        if saved.planner_payload_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
            return ReplayReport(
                "merged_plan_shape", "merged_planner_wire_v16_unsupported", None, ()
            )
        # The merged reply nests the planner payload under ``plan``; ``validate_merged_plan``
        # owns the key check and adds the version and stage.
        plan = parsed.get("plan") if isinstance(parsed, dict) else None
        try:
            validate_merged_plan(plan, historical=saved.planner_payload_version is None)
        except MergedReplyError as refused:
            if not isinstance(plan, dict) or set(plan) - {"clarification"} != {
                "requirements",
                "non_visual",
            }:
                return ReplayReport(
                    "merged_plan_shape", refused.code, refused.schema_classification, ()
                )
            merged_refusal = refused.code
            candidate = {
                "contract_version": "4"
                if saved.planner_payload_version is None
                else PLANNER_PAYLOAD_CONTRACT_VERSION,
                "stage": "requirement_planning",
                **plan,
            }
        else:
            return ReplayReport("valid", "the plan passes the current validator", None, ())
    try:
        if saved.path == "merged":
            RequirementPlannerPayload.model_validate(candidate)
        elif saved.planner_payload_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
            decode_planner_reply(candidate, wire_revision="v16")
        elif saved.planner_payload_version is not None or (
            isinstance(candidate, dict)
            and candidate.get("contract_version") == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        ):
            decode_planner_reply(candidate, wire_revision="v15")
        else:
            RequirementPlannerPayload.model_validate(candidate)
    except ValidationError as invalid:
        return ReplayReport(
            "payload_validation",
            None,
            classify_planner_validation_error(invalid),
            planner_error_details(invalid, limit=REPLAY_DETAIL_LIMIT),
        )
    note = "the payload passes the current validator"
    if saved.coverage_issue_codes:
        note = (
            "the payload passes the schema validator; the saved attempt failed coverage or "
            f"binding: {', '.join(saved.coverage_issue_codes)}"
        )
    if merged_refusal is not None:
        note = (
            f"the payload model accepts the plan; the merged contract refuses it: {merged_refusal}"
        )
    return ReplayReport("valid", note, None, ())
