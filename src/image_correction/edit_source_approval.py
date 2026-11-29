"""User approval of the edit-flow source images (decision 485, R-258).

The edit sources are generated on the laptop (or replaced by a real photo) and used only after the
user approves each image. The approval is one JSON document that binds, per edit case, the case
id, the project path of the source, its SHA-256, where it came from and ``approved: true``. A plan
whose digests are not exactly the approved ones never runs: every parser here is fail-closed
(closed keys, no duplicates, no zero digest, no missing or extra case) and returns a closed code,
never a path or a digest value.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded

APPROVAL_SCHEMA: Final = "r3-e2e-edit-source-approval/1"
# Protocol-bound parser limits.
MAX_APPROVAL_BYTES: Final = 262_144
MAX_ENTRIES: Final = 1_000
MAX_TEXT_CHARACTERS: Final = 256
# Protocol-bound vocabulary of the record: where an approved source image came from.
ORIGINS: Final = frozenset({"flux2-laptop", "user-photo"})
NAMED_EDIT_ORIGINS: Final = ORIGINS | {"codex-image-tool"}
_TOP_KEYS: Final = frozenset({"schema", "approved_by", "approved_at", "entries"})
_ENTRY_KEYS: Final = frozenset({"case_id", "source_image", "source_sha256", "origin", "approved"})
_CASE_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_SHA256: Final = re.compile(r"^[0-9a-f]{64}$")
_MOMENT: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_OFFSET_MOMENT: Final = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-](?:[01]\d|2[0-3]):[0-5]\d$"
)
# Safety-bound: an all-zero digest is the template placeholder, never the digest of a real file.
ZERO_SHA256: Final = "0" * 64


class SourceApprovalError(ValueError):
    """A refused approval or a plan that does not match it; ``code`` is a fixed closed code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ApprovedSource:
    case_id: str
    source_image: str
    source_sha256: str
    origin: str


@dataclass(frozen=True, slots=True)
class SourceApproval:
    approved_by: str
    approved_at: str
    sources: tuple[ApprovedSource, ...]
    sha256: str

    def by_case(self) -> dict[str, ApprovedSource]:
        return {source.case_id: source for source in self.sources}


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise SourceApprovalError("approval_duplicate_key")
    return dict(pairs)


def _reject_constant(_: str) -> Any:
    raise SourceApprovalError("approval_not_json")


def _text(value: object, code: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT_CHARACTERS:
        raise SourceApprovalError(code)
    return value


def _entry(raw: object, origins: frozenset[str]) -> ApprovedSource:
    if not isinstance(raw, dict) or set(raw) != _ENTRY_KEYS:
        raise SourceApprovalError("approval_entry_keys_invalid")
    case_id = raw["case_id"]
    if not isinstance(case_id, str) or _CASE_ID.fullmatch(case_id) is None:
        raise SourceApprovalError("approval_case_id_invalid")
    digest = raw["source_sha256"]
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise SourceApprovalError("approval_digest_invalid")
    if digest == ZERO_SHA256:
        raise SourceApprovalError("approval_digest_unset")
    if raw["approved"] is not True:
        # Not approved is not a state this file can carry: an entry is present only when approved.
        raise SourceApprovalError("approval_entry_not_approved")
    origin = raw["origin"]
    if not isinstance(origin, str) or origin not in origins:
        raise SourceApprovalError("approval_origin_invalid")
    return ApprovedSource(
        case_id=case_id,
        source_image=_text(raw["source_image"], "approval_source_image_invalid"),
        source_sha256=digest,
        origin=origin,
    )


def parse_source_approval(data: bytes, *, named_edit: bool = False) -> SourceApproval:
    """Validate approval bytes strictly; the result carries the SHA-256 of those exact bytes."""

    if len(data) > MAX_APPROVAL_BYTES:
        raise SourceApprovalError("approval_too_large")
    if data.startswith(b"\xef\xbb\xbf"):
        raise SourceApprovalError("approval_has_bom")
    try:
        decoded = loads_bounded(
            data.decode("utf-8"),
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except UnicodeDecodeError:
        raise SourceApprovalError("approval_not_utf8") from None
    except (json.JSONDecodeError, JsonDepthError):
        raise SourceApprovalError("approval_not_json") from None
    if not isinstance(decoded, dict) or set(decoded) != _TOP_KEYS:
        raise SourceApprovalError("approval_keys_invalid")
    if decoded["schema"] != APPROVAL_SCHEMA:
        raise SourceApprovalError("approval_schema_unsupported")
    moment = decoded["approved_at"]
    if not isinstance(moment, str) or (
        _MOMENT.fullmatch(moment) is None and not (named_edit and _OFFSET_MOMENT.fullmatch(moment))
    ):
        raise SourceApprovalError("approval_time_invalid")
    if named_edit:
        try:
            datetime.fromisoformat(moment)
        except ValueError:
            raise SourceApprovalError("approval_time_invalid") from None
    entries_raw = decoded["entries"]
    if not isinstance(entries_raw, list) or not 1 <= len(entries_raw) <= MAX_ENTRIES:
        raise SourceApprovalError("approval_entries_invalid")
    origins = NAMED_EDIT_ORIGINS if named_edit else ORIGINS
    sources = tuple(_entry(item, origins) for item in entries_raw)
    if len({source.case_id for source in sources}) != len(sources):
        raise SourceApprovalError("approval_case_id_duplicate")
    if len({source.source_image for source in sources}) != len(sources):
        raise SourceApprovalError("approval_source_image_duplicate")
    return SourceApproval(
        approved_by=_text(decoded["approved_by"], "approval_approver_invalid"),
        approved_at=moment,
        sources=sources,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def verify_plan_sources(
    approval: SourceApproval,
    cases: Sequence[tuple[str, str, str]],
    *,
    allow_subset: bool = False,
) -> None:
    """Refuse unless ``(case_id, source_image, source_sha256)`` of every plan case is exactly the
    approved source: the same case ids (none missing, none extra), the same path and the same
    non-zero digest. The file bytes are checked against the digest by the plan reader.

    ``allow_subset`` is for a derived plan that runs the first N cases of an approved plan (a
    Vast experiment arm, decision 505): the plan may name fewer cases than the approval, never a
    case the approval does not name, and every named case still matches path and digest."""

    approved = approval.by_case()
    plan_ids = [case_id for case_id, _, _ in cases]
    if len(set(plan_ids)) != len(plan_ids):
        raise SourceApprovalError("plan_case_id_duplicate")
    if allow_subset:
        if not plan_ids or not set(plan_ids) <= set(approved):
            raise SourceApprovalError("approval_cases_differ_from_plan")
    elif set(plan_ids) != set(approved):
        raise SourceApprovalError("approval_cases_differ_from_plan")
    for case_id, source_image, digest in cases:
        source = approved[case_id]
        if digest == ZERO_SHA256:
            raise SourceApprovalError("plan_source_digest_unset")
        if source.source_image != source_image:
            raise SourceApprovalError("approval_source_image_differs_from_plan")
        if source.source_sha256 != digest:
            raise SourceApprovalError("approval_digest_differs_from_plan")


def bind_template(template: Mapping[str, Any], approval: SourceApproval) -> dict[str, Any]:
    """The runnable edit plan: ``template`` with each case's zero digest replaced by the approved
    one. The template must be a template (every digest zero) and name exactly the approved cases
    and paths; nothing else in the plan changes."""

    cases_raw = template.get("cases")
    if not isinstance(cases_raw, list) or not cases_raw:
        raise SourceApprovalError("template_cases_invalid")
    template_cases: list[tuple[str, str, str]] = []
    for case in cases_raw:
        if not isinstance(case, dict):
            raise SourceApprovalError("template_cases_invalid")
        case_id, image, digest = (
            case.get("case_id"),
            case.get("source_image"),
            case.get("source_sha256"),
        )
        if not (isinstance(case_id, str) and isinstance(image, str) and isinstance(digest, str)):
            raise SourceApprovalError("template_cases_invalid")
        if digest != ZERO_SHA256:
            raise SourceApprovalError("template_digest_already_set")
        template_cases.append((case_id, image, digest))
    approved = approval.by_case()
    if {case_id for case_id, _, _ in template_cases} != set(approved):
        raise SourceApprovalError("approval_cases_differ_from_plan")
    for case_id, image, _ in template_cases:
        if approved[case_id].source_image != image:
            raise SourceApprovalError("approval_source_image_differs_from_plan")
    bound = dict(template)
    bound["cases"] = [
        {**case, "source_sha256": approved[case["case_id"]].source_sha256} for case in cases_raw
    ]
    return bound
