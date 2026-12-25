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

import json
import re
from dataclasses import dataclass
from typing import Final

from image_correction.call_limits import valid_limit
from image_correction.claude_call_ledger import claude_window_budget_hash
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import (
    CLAUDE_PRIMARY_REWRITE_ROLE,
    LEGACY_ARM_GRANTS,
    ArmLimits,
    ClaudePrimaryVlmArm,
    ClaudeSettings,
    normalized_ledger_path,
)
from image_correction.job_manifest import MAX_MANIFEST_BYTES, ManifestRules, parse_job_manifest
from image_correction.paths import ProjectPaths

# Protocol-bound manifest schema revision and job modes (the merged step's ``MergedMode`` values).
ARM_MANIFEST_SCHEMA_V1: Final = "r3-haiku-arm-manifest-v1"
ARM_MANIFEST_SCHEMA: Final = "r3-haiku-arm-manifest-v2"
LIMIT_KEYS: Final = frozenset(
    {
        "window_calls",
        "calls_per_job",
        "calls_per_day",
        "calls_per_key_per_day",
        "ledger_path",
        "granted_roles",
    }
)
CALL_LIMIT_KEYS: Final = (
    "window_calls",
    "calls_per_job",
    "calls_per_day",
    "calls_per_key_per_day",
)
ARM_GENERATION_MODE: Final = "generate"
ARM_JOB_MODES: Final = (ARM_GENERATION_MODE, "edit")
ARM_MANIFEST_RULES: Final = ManifestRules(
    schema=ARM_MANIFEST_SCHEMA,
    legacy_schema=ARM_MANIFEST_SCHEMA_V1,
    legacy_decisions=frozenset(LEGACY_ARM_GRANTS),
    modes=ARM_JOB_MODES,
)
NAMED_SAM_MANIFEST_RULES: Final = ManifestRules(
    schema="claude-named-sam-manifest-v1",
    legacy_schema=None,
    legacy_decisions=frozenset(),
    modes=("edit",),
)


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


def bound_arm_limits(raw: object) -> ArmLimits | None:
    """The v2 limit table of a document, or ``None`` when it is malformed."""

    if not isinstance(raw, dict) or set(raw) != LIMIT_KEYS:
        return None
    path, roles = raw["ledger_path"], raw["granted_roles"]
    if (
        any(not valid_limit(raw[key]) for key in CALL_LIMIT_KEYS)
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
    parsed = parse_job_manifest(
        data,
        rules=ARM_MANIFEST_RULES,
        pinned_sha256=arm.job_manifest_sha256,
        decision=arm.authorizing_decision,
        window_calls=arm.max_window_calls,
        parse_limits=bound_arm_limits,
        expected_limits=limits,
        fail=ClaudeSetupError,
    )
    return ArmJobManifest(arm.authorizing_decision, parsed.sha256, parsed.jobs, parsed.limits)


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


def named_sam_manifest_limits(claude: ClaudeSettings, role_cap: int) -> dict[str, object]:
    """Snapshot the window and weighted job policy the SAM manifest authorizes."""

    budget = claude.escalation.budget
    return {
        "reader_window": claude.ledger.reader_window,
        "ledger_path": normalized_ledger_path(claude.ledger.path),
        "ledger_budget_sha256": claude_window_budget_hash(claude.ledger),
        "calls_per_job": budget.max_calls_per_job,
        "calls_per_day": budget.max_calls_per_day,
        "calls_per_key_per_day": budget.max_calls_per_key_per_day,
        "max_api_errors": budget.max_api_errors,
        "day_window_seconds": claude.ledger.escalation_window_seconds,
        "attempts_per_call": claude.attempts_per_call,
        "sam_job_attempt_limit": role_cap,
    }


def load_named_sam_manifest(
    paths: ProjectPaths, claude: ClaudeSettings, role_cap: int
) -> ArmJobManifest:
    grant = claude.escalation.named_sam_concept
    ceilings = claude.ledger.named_escalation_role_limits
    if grant is None or ceilings is None:
        raise ClaudeSetupError("the named SAM concept grant is missing")
    path = paths.resolve(
        normalized_ledger_path(grant.job_manifest_path),
        approved_directories={"configs"},
        require_exists=True,
    )
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError:
        raise ClaudeSetupError("the named SAM job manifest cannot be read") from None
    parsed = parse_job_manifest(
        data,
        rules=NAMED_SAM_MANIFEST_RULES,
        pinned_sha256=grant.job_manifest_sha256,
        decision=grant.authorizing_decision,
        window_calls=ceilings.sam_concept // claude.attempts_per_call,
        # Canonical JSON comparison distinguishes booleans from integers in the limit table.
        parse_limits=lambda raw: json.dumps(raw, sort_keys=True),
        expected_limits=json.dumps(named_sam_manifest_limits(claude, role_cap), sort_keys=True),
        fail=ClaudeSetupError,
    )
    return ArmJobManifest(grant.authorizing_decision, parsed.sha256, parsed.jobs)


# Decision 755: the pre-registered generation jobs of the named primary rewrite and reference
# verification (protocol-bound schema id; generation only, PM answer C10).
NAMED_PRIMARY_MANIFEST_RULES: Final = ManifestRules(
    schema="claude-named-primary-manifest-v1",
    legacy_schema=None,
    legacy_decisions=frozenset(),
    modes=("generate",),
)


def named_primary_manifest_limits(claude: ClaudeSettings) -> dict[str, object]:
    """Snapshot the window, role ceilings and job policy a named primary manifest authorizes.

    Any change to these values (a ceiling, a cap, the window file or its budget hash, the
    granted roles) needs a new manifest and a new pinned digest, never a profile edit alone.
    """

    grant = claude.escalation.named_primary_roles
    ceilings = claude.ledger.named_escalation_role_limits
    if grant is None or ceilings is None:
        raise ClaudeSetupError("the named primary grant is missing")
    budget = claude.escalation.budget
    limits: dict[str, object] = {
        "reader_window": claude.ledger.reader_window,
        "ledger_path": normalized_ledger_path(claude.ledger.path),
        "ledger_budget_sha256": claude_window_budget_hash(claude.ledger),
        "granted_roles": sorted(grant.granted_roles),
        "role_ceilings": {role: ceilings.ceiling(role) for role in sorted(grant.granted_roles)},
        "calls_per_job": budget.max_calls_per_job,
        "calls_per_day": budget.max_calls_per_day,
        "calls_per_key_per_day": budget.max_calls_per_key_per_day,
        "max_api_errors": budget.max_api_errors,
        "day_window_seconds": claude.ledger.escalation_window_seconds,
        "attempts_per_call": claude.attempts_per_call,
        "role_ceilings_partition": ceilings.role_ceilings_partition,
        "rewrite_max_calls_per_job": grant.rewrite_max_calls_per_job,
        "rewrite_max_output_tokens": grant.rewrite_max_output_tokens,
        # The rewrite's thinking and effort (decision 540 row) are part of what was authorized.
        "rewrite_inference": (
            claude.role_inference.for_role(CLAUDE_PRIMARY_REWRITE_ROLE).model_dump()
            if grant.grants(CLAUDE_PRIMARY_REWRITE_ROLE)
            else None
        ),
    }
    if grant.concept_select_max_calls_per_job is not None:
        limits["concept_select_max_calls_per_job"] = grant.concept_select_max_calls_per_job
        limits["concept_select_model_id"] = claude.escalation.model_id
    return limits


def parse_named_primary_manifest(data: bytes, claude: ClaudeSettings) -> ArmJobManifest:
    """Bind manifest bytes to the grant's pinned digest, decision and the limit snapshot."""

    grant = claude.escalation.named_primary_roles
    ceilings = claude.ledger.named_escalation_role_limits
    if grant is None or ceilings is None:
        raise ClaudeSetupError("the named primary grant is missing")
    expected = named_primary_manifest_limits(claude)
    parsed = parse_job_manifest(
        data,
        rules=NAMED_PRIMARY_MANIFEST_RULES,
        pinned_sha256=grant.job_manifest_sha256,
        decision=grant.authorizing_decision,
        # Each registered job needs at least one call of a granted role.
        window_calls=max(ceilings.ceiling(role) or 0 for role in grant.granted_roles)
        // claude.attempts_per_call,
        # Canonical JSON comparison distinguishes booleans from integers in the limit table.
        parse_limits=lambda raw: json.dumps(raw, sort_keys=True),
        expected_limits=json.dumps(expected, sort_keys=True),
        fail=ClaudeSetupError,
    )
    return ArmJobManifest(grant.authorizing_decision, parsed.sha256, parsed.jobs)


def load_named_primary_manifest(paths: ProjectPaths, claude: ClaudeSettings) -> ArmJobManifest:
    """Read the grant's manifest from ``configs/`` (project-contained, bounded) and parse it."""

    grant = claude.escalation.named_primary_roles
    if grant is None:
        raise ClaudeSetupError("the named primary grant is missing")
    path = paths.resolve(
        normalized_ledger_path(grant.job_manifest_path),
        approved_directories={"configs"},
        require_exists=True,
    )
    try:
        with path.open("rb") as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError:
        raise ClaudeSetupError("the named primary job manifest cannot be read") from None
    return parse_named_primary_manifest(data, claude)


@dataclass(frozen=True, slots=True)
class PrimaryJobAdmission:
    """Whether a job may run, and the window share that must hold it when it is not registered."""

    admitted: bool
    share_id: str | None = None


_JOB_REFUSED: Final = PrimaryJobAdmission(admitted=False)
_JOB_REGISTERED: Final = PrimaryJobAdmission(admitted=True)
# Protocol-bound shape of a job's prompt identity (lower-case SHA-256).
_PROMPT_DIGEST: Final = re.compile(r"[0-9a-f]{64}")


def admit_primary_job(
    manifest: ArmJobManifest, claude: ClaudeSettings, *, mode: str, original_sha256: str
) -> PrimaryJobAdmission:
    """The one admission rule of every route that asks a pinned manifest for a job.

    A registered job is admitted as before. An unregistered one is admitted only when the profile's
    named primary grant says ``admit_in_share`` (decision 1087), ``manifest`` is that grant's own
    pinned manifest (never the arm's or the SAM route's), the mode is one the manifest can list and
    the digest is well formed; the answer then names the share. Everything else is refused. Only
    the digest is read, never the prompt text.
    """

    if manifest.admits(mode=mode, original_sha256=original_sha256):
        return _JOB_REGISTERED
    grant = claude.escalation.named_primary_roles
    share_id = claude.unregistered_share_id
    if (
        grant is None
        or share_id is None
        or manifest.sha256 != grant.job_manifest_sha256
        or manifest.authorizing_decision != grant.authorizing_decision
        or mode not in NAMED_PRIMARY_MANIFEST_RULES.modes
        or not isinstance(original_sha256, str)
        or not _PROMPT_DIGEST.fullmatch(original_sha256)
    ):
        return _JOB_REFUSED
    return PrimaryJobAdmission(admitted=True, share_id=share_id)


def named_primary_manifest_document(
    authorizing_decision: str, jobs: list[tuple[str, str]], claude: ClaudeSettings
) -> bytes:
    """Canonical named primary manifest bytes for the PM's registration step."""

    return (
        json.dumps(
            {
                "schema": NAMED_PRIMARY_MANIFEST_RULES.schema,
                "authorizing_decision": authorizing_decision,
                "limits": named_primary_manifest_limits(claude),
                "jobs": [
                    {"mode": mode, "original_sha256": digest} for mode, digest in sorted(jobs)
                ],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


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
    "ARM_MANIFEST_RULES",
    "ARM_MANIFEST_SCHEMA",
    "ARM_MANIFEST_SCHEMA_V1",
    "ArmJobManifest",
    "bound_arm_limits",
    "load_arm_job_manifest",
    "manifest_document",
    "parse_arm_job_manifest",
]
