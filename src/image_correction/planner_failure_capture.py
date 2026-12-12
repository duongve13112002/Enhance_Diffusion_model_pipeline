"""Opt-in, project-local copy of a planner reply that failed the schema (decision 551) or, with
``coverage_codes``, passed it and then failed coverage or binding (edplan).

The reply is model text about the user's prompt. It is written once per response digest under a
validated ``runs/`` subdirectory, next to its fixed-label classification and the identity of the
call that produced it; never a header, a key or the request. Nothing here reads a saved reply
back into the pipeline: ``scripts/replay_planner_schema_failure.py`` replays it offline.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal

from image_correction.capture_directory_guard import (
    NO_NEIGHBOURS,
    CaptureNeighbours,
    write_site_refusal,
)
from image_correction.paths import ProjectPaths
from image_correction.planner_schema_diagnostics import PlannerSchemaClassification
from image_correction.requirement_ledger import (
    PLANNER_PAYLOAD_CONTRACT_VERSION,
    PlannerCaptureLabel,
)

if TYPE_CHECKING:
    from image_correction.config import RequirementPlannerSettings

_LOG = logging.getLogger(__name__)

# Artifact-bound: the schema tag of a saved record, read by the offline replay only.
CAPTURE_SCHEMA_VERSION: Final = "planner-schema-failure-v1"
CapturePath = Literal["local", "claude", "merged", "other"]
CaptureAttempt = Literal["first", "repair"]
SHA256_PATTERN: Final = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True, repr=False)
class FailedReply:
    """A reply the schema refused, with the identity of the call that produced it."""

    content: str
    sha256: str
    provider_id: str
    model_id: str
    call_id: str | None
    attempt: CaptureAttempt
    path: CapturePath
    classification: PlannerSchemaClassification | None
    # The merged reply's closed refusal code (it may name a failure other than the plan's).
    failure_code: str | None = None
    planner_payload_version: Literal["5", "6"] = PLANNER_PAYLOAD_CONTRACT_VERSION
    # Closed codes of the blocking issues of a schema-valid reply that failed coverage or binding
    # (``classification`` is then ``None``); empty for a schema refusal.
    coverage_codes: tuple[str, ...] = ()

    def __repr__(self) -> str:
        return f"FailedReply(path={self.path!r}, attempt={self.attempt!r}, content=<redacted>)"


def reply_sha256(content: str) -> str:
    """The digest a provider records for ``content`` (a lone surrogate still hashes)."""

    return hashlib.sha256(content.encode("utf-8", errors="surrogatepass")).hexdigest()


class PlannerFailureCapture:
    """Writes a failing reply once; a failure to write is a label, never an exception."""

    def __init__(
        self,
        paths: ProjectPaths,
        directory: str,
        neighbours: CaptureNeighbours = NO_NEIGHBOURS,
    ) -> None:
        self._paths = paths
        self._directory = directory
        self._neighbours = neighbours
        # Refuse an outside or non-``runs`` directory at composition, before any reply exists.
        paths.resolve(directory, approved_directories={"runs"})

    def save(
        self, reply: FailedReply, *, max_bytes: int, output_directory: str | None = None
    ) -> PlannerCaptureLabel:
        """Write ``<response sha256>.json`` with ``xb``; an existing file is left untouched.

        ``output_directory`` is a request's run directory when the caller knows one (planning
        does not); a capture directory that equals, contains or sits inside it, or any configured
        neighbour, writes nothing.
        """

        try:
            label = self._write(reply, max_bytes, output_directory)
        except Exception:  # Any write error: planning continues exactly as without capture.
            label = "failed"
        _LOG.info("planner schema failure capture: %s", label)
        return label

    def _write(
        self, reply: FailedReply, max_bytes: int, output_directory: str | None
    ) -> PlannerCaptureLabel:
        if SHA256_PATTERN.fullmatch(reply.sha256) is None or reply_sha256(reply.content) != (
            reply.sha256
        ):
            return "failed"
        # The bound is on the saved record: ASCII escapes make it up to about 3x the reply text.
        record = _record(reply)
        if len(record) > max_bytes:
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
            directory / f"{reply.sha256}.json", approved_directories={"runs"}
        )
        if target.parent != directory:
            return "failed"
        try:
            with target.open("xb") as stream:
                stream.write(record)
        except FileExistsError:
            return "exists"
        return "written"


def _record(reply: FailedReply) -> bytes:
    classification = reply.classification
    record: dict[str, Any] = {
        "schema_version": CAPTURE_SCHEMA_VERSION,
        "response_sha256": reply.sha256,
        "provider_id": reply.provider_id,
        "model_id": reply.model_id,
        "call_id": reply.call_id,
        "attempt": reply.attempt,
        "path": reply.path,
        "planner_payload_version": reply.planner_payload_version,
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
    if reply.coverage_codes:
        # Only a coverage failure carries the key, so a schema-refusal record keeps its bytes.
        record["coverage_issue_codes"] = list(reply.coverage_codes)
    # ASCII escapes keep a lone surrogate of the reply round-trippable through JSON.
    return json.dumps(
        record, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def planner_failure_capture_from_settings(
    paths: ProjectPaths,
    planner: RequirementPlannerSettings | None,
    neighbours: CaptureNeighbours = NO_NEIGHBOURS,
) -> PlannerFailureCapture | None:
    """The writer a profile selects, or ``None`` when the switch is off or there is no planner.

    ``neighbours`` are the profile's other owned directories (``RuntimeSettings
    .capture_neighbours()``); the writer compares them by resolved path at every write.
    """

    if planner is None or not planner.schema_failure_capture.enabled:
        return None
    return PlannerFailureCapture(paths, planner.schema_failure_capture.directory, neighbours)
