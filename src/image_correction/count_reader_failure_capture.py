"""Opt-in, project-local copy of a prompt count-reader reply that failed validation (RC-4).

Mirrors ``audit_reply_failure.py`` and ``verifier_failure_capture.py`` (decisions 551, 555):
a rejected count-reader reply is written once per response SHA-256 under a validated ``runs/``
subdirectory, next to the closed rejection codes and call identity; never a header, key, image,
or prompt text. Bounded by ``requirement_planner.count_reader_failure_capture.max_bytes``.
Nothing reads a saved reply back; any write error becomes a closed label and never changes the
review outcome.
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

# Artifact-bound: schema version of a saved count-reader failure capture record.
COUNT_READER_CAPTURE_SCHEMA_VERSION: Final = "count-reader-failure-v1"


@dataclass(frozen=True, slots=True, repr=False)
class FailedCountReaderReply:
    """A count-reader reply rejected by contract checks, with closed rejection codes."""

    content: str
    model_id: str
    model_identity: str | None
    prompt_revision: str
    prompt_sha256: str
    rejection_codes: tuple[str, ...]
    abstained_ids: tuple[str, ...] = ()

    def __repr__(self) -> str:
        return (
            f"FailedCountReaderReply(rejection_codes={self.rejection_codes!r}, content=<redacted>)"
        )


@dataclass(frozen=True, slots=True)
class CountReaderCaptureResult:
    """Outcome summary stored or surfaced for an attempted failure capture."""

    label: PlannerCaptureLabel
    response_sha256: str


class CountReaderFailureCapture:
    """Writes a rejected count-reader reply once per digest; write errors yield ``failed``."""

    def __init__(
        self,
        paths: ProjectPaths,
        directory: str,
        max_bytes: int,
        neighbours: CaptureNeighbours = NO_NEIGHBOURS,
    ) -> None:
        if type(max_bytes) is not int or max_bytes < 1:
            raise ValueError("count-reader failure capture max_bytes must be a positive integer")
        self._paths = paths
        self._directory = directory
        self._max_bytes = max_bytes
        self._neighbours = neighbours
        # Refuse an outside or non-``runs`` directory at composition, before any reply arrives.
        paths.resolve(directory, approved_directories={"runs"})

    def save(
        self, reply: FailedCountReaderReply, *, output_directory: str | None = None
    ) -> CountReaderCaptureResult:
        """Write ``<response sha256>.json`` with ``xb``; existing files stay untouched."""

        digest = reply_sha256(reply.content)
        try:
            label = self._write(reply, digest, output_directory=output_directory)
        except Exception:
            label = "failed"
        _LOG.info("count reader failure capture: %s", label)
        return CountReaderCaptureResult(label=label, response_sha256=digest)

    def _write(
        self,
        reply: FailedCountReaderReply,
        digest: str,
        *,
        output_directory: str | None,
    ) -> PlannerCaptureLabel:
        if SHA256_PATTERN.fullmatch(digest) is None:
            return "failed"
        record = _record(reply, digest)
        if len(record) > self._max_bytes:
            return "too_large"
        directory = self._paths.resolve(self._directory, approved_directories={"runs"})
        root = self._paths.root
        if write_site_refusal(
            root, directory, neighbours=self._neighbours, output_directory=output_directory
        ):
            return "failed"
        directory.mkdir(parents=True, exist_ok=True)
        # Re-resolve after mkdir to catch any symlink or junction planted in the directory.
        directory = self._paths.resolve(directory, approved_directories={"runs"})
        if write_site_refusal(
            root, directory, neighbours=self._neighbours, output_directory=output_directory
        ):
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


def _record(reply: FailedCountReaderReply, digest: str) -> bytes:
    record: dict[str, Any] = {
        "schema_version": COUNT_READER_CAPTURE_SCHEMA_VERSION,
        "response_sha256": digest,
        "model_id": reply.model_id,
        "model_identity": reply.model_identity,
        "prompt_revision": reply.prompt_revision,
        "prompt_sha256": reply.prompt_sha256,
        "rejection_codes": list(reply.rejection_codes),
        "abstained_ids": list(reply.abstained_ids),
        "response_text": reply.content,
    }
    return json.dumps(
        record, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def count_reader_failure_capture_from_settings(
    paths: ProjectPaths,
    planner: Any,
    neighbours: CaptureNeighbours = NO_NEIGHBOURS,
    *,
    extra_directories: tuple[tuple[str, str], ...] = (),
) -> CountReaderFailureCapture | None:
    """Build the opt-in count-reader failure capture when enabled in ``requirement_planner``."""

    capture = planner.count_reader_failure_capture
    if not capture.enabled:
        return None
    sibling_directories = (
        (
            "requirement_planner.schema_failure_capture.directory",
            planner.schema_failure_capture.directory,
        ),
        (
            "requirement_planner.audit_failure_capture.directory",
            planner.audit_failure_capture.directory,
        ),
        *extra_directories,
    )
    extended = CaptureNeighbours(
        (*neighbours.directories, *sibling_directories),
        neighbours.files,
    )
    return CountReaderFailureCapture(paths, capture.directory, capture.max_bytes, extended)
