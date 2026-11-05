"""Fixed-label diagnosis and opt-in capture of an audit reply that failed validation (decision 555).

Same rules as the planner capture of decision 551: the diagnosis names a closed category, closed
error codes and closed locations, never an input value or a message of the reply; the saved copy is
model text about the user's prompt, so it is written once per response digest under a validated
``runs/`` subdirectory, bounded in size, never read back by the pipeline, and a failure to write
is a label, not an exception. It serves every audit provider (local, Claude, Gemini).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal

from pydantic import ValidationError

from image_correction.capture_directory_guard import (
    NO_NEIGHBOURS,
    CaptureNeighbours,
    write_site_refusal,
)
from image_correction.observation_audit import ObservationAuditError
from image_correction.paths import ProjectPaths
from image_correction.planner_failure_capture import SHA256_PATTERN, reply_sha256
from image_correction.requirement_ledger import PlannerCaptureLabel

if TYPE_CHECKING:
    from image_correction.config import RequirementPlannerSettings

_LOG = logging.getLogger(__name__)

# Artifact-bound: the schema tag of a saved record.
AUDIT_CAPTURE_SCHEMA_VERSION: Final = "audit-reply-failure-v1"
AuditReplyCategory = Literal["json_structure", "payload_validation", "contract", "other"]
# Protocol-bound: how much of a diagnosis one record keeps.
_MAX_LOCATIONS: Final = 8
_MAX_LOCATION_PARTS: Final = 4
# Protocol-bound: pydantic's closed error types (``pydantic_core`` error-type table); an unlisted
# type (a custom validator's) is reported as ``other_validation``, never as its own text.
_PYDANTIC_ERROR_TYPES: Final = frozenset(
    {
        "bool_type",
        "dict_type",
        "enum",
        "extra_forbidden",
        "float_type",
        "greater_than",
        "greater_than_equal",
        "int_type",
        "int_parsing",
        "less_than",
        "less_than_equal",
        "list_type",
        "literal_error",
        "missing",
        "string_pattern_mismatch",
        "string_too_long",
        "string_too_short",
        "string_type",
        "too_long",
        "too_short",
        "tuple_type",
        "value_error",
        "assertion_error",
        "model_type",
        "none_required",
        "union_tag_invalid",
        "union_tag_not_found",
    }
)
# Protocol-bound: the wire keys of the observation, edit-proposal, placement and selection replies
# that are not fields of the ``AuditPlan`` wire models (those come from ``_known_fields``).
_WIRE_KEYS: Final = frozenset(
    {"requirement", "evidence", "answer", "instruction", "scope", "target", "operation"}
    | {"remove_count", "selection", "indices", "placements", "box_xyxy_norm"}
)
_SLUG = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True, slots=True)
class AuditReplyClassification:
    """Closed labels of one failure; no message, value or reply text."""

    category: AuditReplyCategory
    locations: tuple[str, ...]
    codes: tuple[str, ...]

    def summary(self) -> str:
        """A short fixed-vocabulary line safe for a reason code (``category:code,code``)."""

        return f"{self.category}:{','.join(self.codes[:3])}" if self.codes else self.category


def _known_fields() -> frozenset[str]:
    from image_correction.qwen_client import _KNOWN_SCHEMA_LOCATION_PARTS

    return frozenset(_KNOWN_SCHEMA_LOCATION_PARTS) | _WIRE_KEYS


def classify_audit_reply_error(error: BaseException) -> AuditReplyClassification:
    """Fixed labels of a validation failure; never the input, a message or a value."""

    if isinstance(error, ValidationError):
        known = _known_fields()
        locations: list[str] = []
        codes: list[str] = []
        seen: set[tuple[str, str]] = set()
        for item in error.errors(include_url=False, include_context=False, include_input=False):
            parts = [
                "item"
                if isinstance(part, int)
                else part
                if isinstance(part, str) and part in known
                else "unknown"
                for part in item["loc"]
            ]
            label = ".".join(parts[:_MAX_LOCATION_PARTS]) or "root"
            raw = str(item.get("type", ""))
            code = raw if raw in _PYDANTIC_ERROR_TYPES else "other_validation"
            if (label, code) not in seen:
                seen.add((label, code))
                locations.append(label)
                codes.append(code)
            if len(locations) == _MAX_LOCATIONS:
                break
        return AuditReplyClassification("payload_validation", tuple(locations), tuple(codes))
    if isinstance(error, ObservationAuditError):
        # The contract parsers raise fixed sentences, so a slug of the sentence is a closed code.
        slug = _SLUG.sub("_", str(error).lower()).strip("_")[:60] or "contract_other"
        return AuditReplyClassification("contract", ("root",), (slug,))
    client_code = getattr(error, "code", None)
    if isinstance(client_code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", client_code):
        # ``JsonStructureError`` and the other fixed client codes.
        return AuditReplyClassification("json_structure", ("root",), (client_code,))
    return AuditReplyClassification("other", ("root",), ("other_validation",))


@dataclass(frozen=True, slots=True, repr=False)
class FailedAuditReply:
    """A reply the audit contract refused, with the identity of the call that produced it."""

    content: str
    sha256: str
    provider_id: str
    model_id: str
    request_id: str
    call_id_sha256: str | None
    stage: str
    failure_code: str
    classification: AuditReplyClassification | None

    def __repr__(self) -> str:
        return f"FailedAuditReply(stage={self.stage!r}, content=<redacted>)"


class AuditReplyCapture:
    """Writes a failing audit reply once; a failure to write is a label, never an exception."""

    def __init__(
        self,
        paths: ProjectPaths,
        directory: str,
        max_bytes: int,
        neighbours: CaptureNeighbours = NO_NEIGHBOURS,
    ) -> None:
        if type(max_bytes) is not int or max_bytes < 1:
            raise ValueError("audit capture max_bytes must be a positive integer")
        self._paths = paths
        self._directory = directory
        self._max_bytes = max_bytes
        self._neighbours = neighbours
        # Refuse an outside or non-``runs`` directory at composition, before any reply exists.
        paths.resolve(directory, approved_directories={"runs"})

    def save(
        self, reply: FailedAuditReply, *, output_directory: str | None = None
    ) -> PlannerCaptureLabel:
        """Write ``<response sha256>.json`` with ``xb``; an existing file is left untouched.

        ``output_directory`` is the request's run directory: a capture directory that equals,
        contains or sits inside it (or any configured neighbour) writes nothing.
        """

        try:
            label = self._write(reply, output_directory)
        except Exception:  # Any write error: the audit fails exactly as without capture.
            label = "failed"
        _LOG.info("audit reply failure capture: %s", label)
        return label

    def _write(self, reply: FailedAuditReply, output_directory: str | None) -> PlannerCaptureLabel:
        if SHA256_PATTERN.fullmatch(reply.sha256) is None or reply_sha256(reply.content) != (
            reply.sha256
        ):
            return "failed"
        record = _record(reply)
        if len(record) > self._max_bytes:
            return "too_large"
        directory = self._paths.resolve(self._directory, approved_directories={"runs"})
        root = self._paths.root
        if write_site_refusal(
            root, directory, neighbours=self._neighbours, output_directory=output_directory
        ):
            return "failed"
        directory.mkdir(parents=True, exist_ok=True)
        # Resolve again after creation so a link planted in the directory is caught.
        directory = self._paths.resolve(directory, approved_directories={"runs"})
        if write_site_refusal(
            root, directory, neighbours=self._neighbours, output_directory=output_directory
        ):
            return "failed"
        target = self._paths.resolve(
            directory / capture_file_name(reply), approved_directories={"runs"}
        )
        if target.parent != directory:
            return "failed"
        try:
            with target.open("xb") as stream:
                stream.write(record)
        except FileExistsError:
            return "exists"
        return "written"


def capture_file_name(reply: FailedAuditReply) -> str:
    """``<provider>-<key>.json``: the same reply text from another provider, model, job or call
    is another record (the planner capture's bare reply digest would drop it as ``exists``)."""

    identity = "\x00".join(
        (
            reply.provider_id,
            reply.model_id,
            reply.request_id,
            reply.call_id_sha256 or "",
            reply.sha256,
        )
    )
    key = hashlib.sha256(identity.encode("utf-8", errors="surrogatepass")).hexdigest()
    return f"{reply.provider_id}-{key}.json"


def _record(reply: FailedAuditReply) -> bytes:
    classification = reply.classification
    record: dict[str, Any] = {
        "schema_version": AUDIT_CAPTURE_SCHEMA_VERSION,
        "response_sha256": reply.sha256,
        "provider_id": reply.provider_id,
        "model_id": reply.model_id,
        "request_id": reply.request_id,
        "call_id_sha256": reply.call_id_sha256,
        "stage": reply.stage,
        "failure_code": reply.failure_code,
        "classification": (
            None
            if classification is None
            else {
                "category": classification.category,
                "locations": list(classification.locations),
                "codes": list(classification.codes),
            }
        ),
        "response_text": reply.content,
    }
    # ASCII escapes keep a lone surrogate of the reply round-trippable through JSON.
    return json.dumps(
        record, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def audit_reply_capture_from_settings(
    paths: ProjectPaths,
    planner: RequirementPlannerSettings | None,
    neighbours: CaptureNeighbours = NO_NEIGHBOURS,
) -> AuditReplyCapture | None:
    """The writer a profile selects, or ``None`` when the switch is off or there is no planner.

    ``neighbours`` are the profile's other owned directories (``RuntimeSettings
    .capture_neighbours()``); the writer compares them by resolved path at every write.
    """

    if planner is None or not planner.audit_failure_capture.enabled:
        return None
    capture = planner.audit_failure_capture
    return AuditReplyCapture(paths, capture.directory, capture.max_bytes, neighbours)
