"""Opt-in, project-local copy of a visual verifier reply the strict validator refused (b1fix B).

Mirrors the planner ``schema_failure_capture`` (decision 551): the reply is model text about the
user's prompt and image, so it is written once per response digest under a validated ``runs/``
subdirectory, next to the closed reason and wire path that refused it and the identity of the
call; never a header, a key, an image or the request. The record size is bounded by the profile's
``verification.output_failure_capture.max_bytes``. Nothing reads a saved reply back into the
pipeline; a failure to write is a label, never an exception, and never changes the verdict.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Final

from image_correction.capture_directory_guard import (
    NO_NEIGHBOURS,
    CaptureNeighbours,
    write_site_refusal,
)
from image_correction.paths import ProjectPaths
from image_correction.planner_failure_capture import SHA256_PATTERN, reply_sha256
from image_correction.requirement_ledger import PlannerCaptureLabel

_LOG = logging.getLogger(__name__)

# Artifact-bound: the schema tag of a saved record (read by people and offline tools only).
VERIFIER_CAPTURE_SCHEMA_VERSION: Final = "verifier-output-failure-v1"


@dataclass(frozen=True, slots=True, repr=False)
class FailedVerifierReply:
    """A verifier reply the validator refused, with the call identity and the closed reason."""

    content: str
    provider_id: str
    model_id: str
    prompt_revision: str
    prompt_sha256: str
    output_reason: str
    output_field: str | None

    def __repr__(self) -> str:
        return f"FailedVerifierReply(reason={self.output_reason!r}, content=<redacted>)"


@dataclass(frozen=True, slots=True)
class CaptureResult:
    """What the job record carries about a capture: the label and the reply digest."""

    label: PlannerCaptureLabel
    response_sha256: str


class VerifierFailureCapture:
    """Writes a refused reply once per digest; every write error becomes the label ``failed``."""

    def __init__(
        self,
        paths: ProjectPaths,
        directory: str,
        max_bytes: int,
        neighbours: CaptureNeighbours = NO_NEIGHBOURS,
    ) -> None:
        if type(max_bytes) is not int or max_bytes < 1:
            raise ValueError("verifier failure capture max_bytes must be a positive integer")
        self._paths = paths
        self._directory = directory
        self._max_bytes = max_bytes
        self._neighbours = neighbours
        # Refuse an outside or non-``runs`` directory at composition, before any reply exists.
        paths.resolve(directory, approved_directories={"runs"})

    def save(self, reply: FailedVerifierReply) -> CaptureResult:
        """Write ``<response sha256>.json`` with ``xb``; an existing file is left untouched."""

        digest = reply_sha256(reply.content)
        try:
            label = self._write(reply, digest)
        except Exception:  # Any write error: verification fails exactly as without capture.
            label = "failed"
        _LOG.info("verifier output failure capture: %s", label)
        return CaptureResult(label=label, response_sha256=digest)

    def _write(self, reply: FailedVerifierReply, digest: str) -> PlannerCaptureLabel:
        if SHA256_PATTERN.fullmatch(digest) is None:
            return "failed"
        record = _record(reply, digest)
        if len(record) > self._max_bytes:
            return "too_large"
        directory = self._paths.resolve(self._directory, approved_directories={"runs"})
        root = self._paths.root
        if write_site_refusal(root, directory, neighbours=self._neighbours, output_directory=None):
            return "failed"
        directory.mkdir(parents=True, exist_ok=True)
        # Resolve again after creation so a link planted in the directory is caught.
        directory = self._paths.resolve(directory, approved_directories={"runs"})
        if write_site_refusal(root, directory, neighbours=self._neighbours, output_directory=None):
            return "failed"
        target = self._paths.resolve(directory / f"{digest}.json", approved_directories={"runs"})
        if target.parent != directory:
            return "failed"
        try:
            with target.open("xb") as stream:
                stream.write(record)
        except FileExistsError:
            return "exists"
        return "written"


def _record(reply: FailedVerifierReply, digest: str) -> bytes:
    record: dict[str, Any] = {
        "schema_version": VERIFIER_CAPTURE_SCHEMA_VERSION,
        "response_sha256": digest,
        "provider_id": reply.provider_id,
        "model_id": reply.model_id,
        "prompt_revision": reply.prompt_revision,
        "prompt_sha256": reply.prompt_sha256,
        "output_reason": reply.output_reason,
        "output_field": reply.output_field,
        "response_text": reply.content,
    }
    # ASCII escapes keep a lone surrogate of the reply round-trippable through JSON.
    return json.dumps(
        record, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
