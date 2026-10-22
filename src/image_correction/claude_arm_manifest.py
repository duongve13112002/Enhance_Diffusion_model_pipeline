"""The pre-registered job list of the primary Haiku VLM arm (decision 412).

The PM registers the arm's jobs before the window opens: a JSON manifest under ``configs/`` whose
SHA-256 digest the profile pins (``claude.escalation.primary_vlm_arm``). A job is its mode and the
digest of its original prompt text, the identity the merged step sees. The loader refuses a file
that does not match the pinned digest, repeats a job, names another decision or lists more jobs
than the window has calls, and ``admits`` answers only for a registered job, so an arm call for
any other job is refused before the ledger is touched.

Schema v2 (decisions 315, 457) also writes the call limits in force (``ArmLimits``: window, per
job, per day, per key per day; ``null`` is unlimited), the ledger file the window is counted in and
the roles allowed to book it. The loader refuses a v2 file whose table differs from the profile's,
so raising or removing a limit, naming another ledger file or widening the role grants needs a new
manifest and a new pinned digest, never a profile edit alone. Schema v1 files (the decision 412 to
451 manifests) carry no table and stay valid, but only for those four decisions (the keys of
``LEGACY_ARM_GRANTS``); every other decision needs v2. ``limits_bound`` tells a report which kind
it holds.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Final

from image_correction.call_limits import valid_limit
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import (
    LEGACY_ARM_GRANTS,
    ArmLimits,
    ClaudePrimaryVlmArm,
    normalized_ledger_path,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPaths

# Protocol-bound manifest schema revision and job modes (the merged step's ``MergedMode`` values).
ARM_MANIFEST_SCHEMA_V1: Final = "r3-haiku-arm-manifest-v1"
ARM_MANIFEST_SCHEMA: Final = "r3-haiku-arm-manifest-v2"
_LIMIT_KEYS: Final = frozenset(
    {
        "window_calls",
        "calls_per_job",
        "calls_per_day",
        "calls_per_key_per_day",
        "ledger_path",
        "granted_roles",
    }
)
_CALL_LIMIT_KEYS: Final = (
    "window_calls",
    "calls_per_job",
    "calls_per_day",
    "calls_per_key_per_day",
)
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
    # The call limits the file binds (schema v2), or ``None`` for a legacy v1 file.
    limits: ArmLimits | None = None

    @property
    def limits_bound(self) -> bool:
        return self.limits is not None

    def admits(self, *, mode: str, original_sha256: str) -> bool:
        """Whether a job of ``mode`` whose original prompt has this digest is registered."""

        return (mode, original_sha256) in self.jobs


def _bound_limits(raw: object) -> ArmLimits | None:
    """The v2 limit table of a document, or ``None`` when it is malformed."""

    if not isinstance(raw, dict) or set(raw) != _LIMIT_KEYS:
        return None
    path, roles = raw["ledger_path"], raw["granted_roles"]
    if (
        any(not valid_limit(raw[key]) for key in _CALL_LIMIT_KEYS)
        or not isinstance(path, str)
        or normalized_ledger_path(path) != path
        or not isinstance(roles, list)
        or any(not isinstance(role, str) for role in roles)
        or roles != sorted(set(roles))
    ):
        return None
    return ArmLimits(
        window_calls=raw["window_calls"],
        calls_per_job=raw["calls_per_job"],
        calls_per_day=raw["calls_per_day"],
        calls_per_key_per_day=raw["calls_per_key_per_day"],
        ledger_path=path,
        granted_roles=tuple(roles),
    )


def parse_arm_job_manifest(
    data: bytes, arm: ClaudePrimaryVlmArm, limits: ArmLimits
) -> ArmJobManifest:
    """Parse and bind manifest bytes to the profile's pinned digest, decision, window size and
    (schema v2) call limits; ``limits`` is the profile's table (``ArmLimits.of``)."""

    if (
        not arm.declared
        or arm.job_manifest_sha256 is None
        or arm.authorizing_decision is None
        or limits.window_calls != arm.max_window_calls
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
    if not isinstance(document, dict):
        raise ClaudeSetupError("the arm job manifest has the wrong shape or decision")
    schema = document.get("schema")
    keys = {"schema", "authorizing_decision", "jobs"}
    if schema == ARM_MANIFEST_SCHEMA:
        keys = keys | {"limits"}
    # Schema v1 binds no limit table, ledger file or grants, so it is valid only for the four
    # decisions whose committed manifests are v1; every other window needs v2.
    if (
        schema not in {ARM_MANIFEST_SCHEMA, ARM_MANIFEST_SCHEMA_V1}
        or (schema == ARM_MANIFEST_SCHEMA_V1 and arm.authorizing_decision not in LEGACY_ARM_GRANTS)
        or set(document) != keys
        or document["authorizing_decision"] != arm.authorizing_decision
        or not isinstance(document["jobs"], list)
    ):
        raise ClaudeSetupError("the arm job manifest has the wrong shape or decision")
    bound: ArmLimits | None = None
    if schema == ARM_MANIFEST_SCHEMA:
        bound = _bound_limits(document["limits"])
        if bound is None:
            raise ClaudeSetupError("the arm job manifest has an invalid limit table")
        if bound != limits:
            # The profile's limits are not the ones the pre-registered manifest bound.
            raise ClaudeSetupError("the arm job manifest binds other call limits than the profile")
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
    if not jobs or (arm.max_window_calls is not None and len(jobs) > arm.max_window_calls):
        # A job needs at least one call, so more jobs than calls could never all run.
        raise ClaudeSetupError("the arm job manifest must list between one job and the window size")
    return ArmJobManifest(arm.authorizing_decision, digest, frozenset(jobs), bound)


def load_arm_job_manifest(
    paths: ProjectPaths, arm: ClaudePrimaryVlmArm, limits: ArmLimits
) -> ArmJobManifest:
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
    return parse_arm_job_manifest(data, arm, limits)


def manifest_document(
    authorizing_decision: str, jobs: list[tuple[str, str]], limits: ArmLimits
) -> bytes:
    """Canonical manifest bytes (schema v2) for the PM's registration step (sorted,
    deterministic); ``limits`` is the profile's call-limit table the file binds."""

    return (
        json.dumps(
            {
                "schema": ARM_MANIFEST_SCHEMA,
                "authorizing_decision": authorizing_decision,
                "limits": limits.as_record(),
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
    "ARM_MANIFEST_SCHEMA_V1",
    "ArmJobManifest",
    "load_arm_job_manifest",
    "manifest_document",
    "parse_arm_job_manifest",
]
