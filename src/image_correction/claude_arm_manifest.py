"""The pre-registered job list of the primary Haiku VLM arm (decision 412).

The PM registers the arm's jobs before the window opens: a JSON manifest under ``configs/`` whose
SHA-256 digest the profile pins (``claude.escalation.primary_vlm_arm``). A job is its mode and the
digest of its original prompt text, the identity the merged step sees. The loader refuses a file
that does not match the pinned digest, repeats a job, names another decision or lists more jobs
than the window has calls, and ``admits`` answers only for a registered job, so an arm call for
any other job is refused before the ledger is touched.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Final

from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import ClaudePrimaryVlmArm
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPaths

# Protocol-bound manifest schema revision and job modes (the merged step's ``MergedMode`` values).
ARM_MANIFEST_SCHEMA: Final = "r3-haiku-arm-manifest-v1"
ARM_JOB_MODES: Final = ("generate", "edit")
# Parser bound of one manifest file (a hostile or wrong file stays small); not a policy cap.
_MAX_MANIFEST_BYTES: Final = 1_048_576
_DIGEST = re.compile(r"[0-9a-f]{64}")


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_constant(_name: str) -> Any:
    raise ValueError("non-finite number")


@dataclass(frozen=True, slots=True)
class ArmJobManifest:
    """The registered jobs of one authorizing decision; ``sha256`` is the file's digest."""

    authorizing_decision: str
    sha256: str
    jobs: frozenset[tuple[str, str]]

    def admits(self, *, mode: str, original_sha256: str) -> bool:
        """Whether a job of ``mode`` whose original prompt has this digest is registered."""

        return (mode, original_sha256) in self.jobs


def parse_arm_job_manifest(data: bytes, arm: ClaudePrimaryVlmArm) -> ArmJobManifest:
    """Parse and bind manifest bytes to the profile's pinned digest, decision and window size."""

    if (
        not arm.declared
        or arm.job_manifest_sha256 is None
        or arm.authorizing_decision is None
        or arm.max_window_calls is None
    ):
        raise ClaudeSetupError("the primary VLM arm declares no job manifest")
    if len(data) > _MAX_MANIFEST_BYTES:
        raise ClaudeSetupError("the arm job manifest is too large")
    digest = hashlib.sha256(data).hexdigest()
    if digest != arm.job_manifest_sha256:
        raise ClaudeSetupError("the arm job manifest does not match its pinned digest")
    try:
        document = loads_bounded(
            data,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError):
        raise ClaudeSetupError("the arm job manifest is not valid JSON") from None
    if (
        not isinstance(document, dict)
        or set(document) != {"schema", "authorizing_decision", "jobs"}
        or document["schema"] != ARM_MANIFEST_SCHEMA
        or document["authorizing_decision"] != arm.authorizing_decision
        or not isinstance(document["jobs"], list)
    ):
        raise ClaudeSetupError("the arm job manifest has the wrong shape or decision")
    jobs: set[tuple[str, str]] = set()
    for entry in document["jobs"]:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"mode", "original_sha256"}
            or entry["mode"] not in ARM_JOB_MODES
            or not isinstance(entry["original_sha256"], str)
            or not _DIGEST.fullmatch(entry["original_sha256"])
        ):
            raise ClaudeSetupError("the arm job manifest has an invalid job")
        job = (entry["mode"], entry["original_sha256"])
        if job in jobs:
            raise ClaudeSetupError("the arm job manifest repeats a job")
        jobs.add(job)
    if not jobs or len(jobs) > arm.max_window_calls:
        # A job needs at least one call, so more jobs than calls could never all run.
        raise ClaudeSetupError("the arm job manifest must list between one job and the window size")
    return ArmJobManifest(arm.authorizing_decision, digest, frozenset(jobs))


def load_arm_job_manifest(paths: ProjectPaths, arm: ClaudePrimaryVlmArm) -> ArmJobManifest:
    """Read the pinned manifest from ``configs/`` (project-contained) and parse it."""

    if arm.job_manifest_path is None:
        raise ClaudeSetupError("the primary VLM arm declares no job manifest")
    path = paths.resolve(
        arm.job_manifest_path.replace("\\", "/"),
        approved_directories={"configs"},
        require_exists=True,
    )
    try:
        data = path.read_bytes()
    except OSError:
        raise ClaudeSetupError("the arm job manifest cannot be read") from None
    return parse_arm_job_manifest(data, arm)


def manifest_document(authorizing_decision: str, jobs: list[tuple[str, str]]) -> bytes:
    """Canonical manifest bytes for the PM's registration step (sorted, deterministic)."""

    return (
        json.dumps(
            {
                "schema": ARM_MANIFEST_SCHEMA,
                "authorizing_decision": authorizing_decision,
                "jobs": [
                    {"mode": mode, "original_sha256": digest} for mode, digest in sorted(jobs)
                ],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


__all__ = [
    "ARM_JOB_MODES",
    "ARM_MANIFEST_SCHEMA",
    "ArmJobManifest",
    "load_arm_job_manifest",
    "manifest_document",
    "parse_arm_job_manifest",
]
