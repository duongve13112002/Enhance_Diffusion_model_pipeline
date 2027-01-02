"""The pre-registered job list of the Gemini VLM window (decisions 412, 456, 457).

The same mechanism as the Claude Haiku arm (``job_manifest``) with Gemini's own rules: the schema
string differs, so a list written for one provider is never a valid list for the other, and there
is no legacy form. The manifest binds the call limits in force (the shared ``ArmLimits`` table,
``granted_roles`` being the stages), so raising a limit, naming another ledger file or widening
the stages needs a new manifest and a new pinned digest.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final

from image_correction.claude_arm_manifest import bound_arm_limits
from image_correction.claude_settings import ArmLimits
from image_correction.gemini_vlm_settings import GeminiVlmError, GeminiVlmSettings
from image_correction.job_manifest import ManifestRules, parse_job_manifest
from image_correction.paths import ProjectPaths

# Protocol-bound manifest schema revision and job modes (the merged step's ``MergedMode`` values).
GEMINI_MANIFEST_SCHEMA: Final = "r3-gemini-vlm-manifest-v1"
GEMINI_JOB_MODES: Final = ("generate", "edit")
GEMINI_MANIFEST_RULES: Final = ManifestRules(
    schema=GEMINI_MANIFEST_SCHEMA,
    legacy_schema=None,
    legacy_decisions=frozenset(),
    modes=GEMINI_JOB_MODES,
)


@dataclass(frozen=True, slots=True)
class GeminiJobManifest:
    """The registered jobs of one authorizing decision; ``sha256`` is the file's digest."""

    authorizing_decision: str
    sha256: str
    jobs: frozenset[tuple[str, str]]
    limits: ArmLimits

    def admits(self, *, mode: str, original_sha256: str) -> bool:
        """Whether a job of ``mode`` whose original prompt has this digest is registered."""

        return (mode, original_sha256) in self.jobs


def parse_gemini_job_manifest(data: bytes, settings: GeminiVlmSettings) -> GeminiJobManifest:
    """Parse and bind manifest bytes to the profile's pinned digest, decision, window size (every
    job needs room for one call with its retries) and call-limit table."""

    window = settings.window
    limits = settings.arm_limits()
    parsed = parse_job_manifest(
        data,
        rules=GEMINI_MANIFEST_RULES,
        pinned_sha256=window.job_manifest_sha256,
        decision=window.authorizing_decision,
        window_calls=window.max_window_calls,
        parse_limits=bound_arm_limits,
        expected_limits=limits,
        fail=GeminiVlmError,
    )
    ceiling = window.max_window_calls
    needed = len(parsed.jobs) * settings.attempts_per_call
    if ceiling is not None and needed > ceiling:
        # The shared rule counts one call per job. A call here reserves all its attempts at once,
        # so a job without room for them could never send even its first one.
        raise GeminiVlmError(
            f"the Gemini job manifest needs {needed} calls for one call of each job with "
            f"transport.max_retries, window allows {ceiling}"
        )
    assert parsed.limits is not None  # the current schema always carries its table
    return GeminiJobManifest(window.authorizing_decision, parsed.sha256, parsed.jobs, parsed.limits)


def load_gemini_job_manifest(paths: ProjectPaths, settings: GeminiVlmSettings) -> GeminiJobManifest:
    """Read the pinned manifest from ``configs/`` (project-contained) and parse it."""

    path = paths.resolve(
        settings.window.job_manifest_path.replace("\\", "/"),
        approved_directories={"configs"},
        require_exists=True,
    )
    try:
        data = path.read_bytes()
    except OSError:
        raise GeminiVlmError("the Gemini job manifest cannot be read") from None
    return parse_gemini_job_manifest(data, settings)


def gemini_manifest_document(
    authorizing_decision: str, jobs: list[tuple[str, str]], limits: ArmLimits
) -> bytes:
    """Canonical manifest bytes for the PM's registration step (sorted, deterministic)."""

    return (
        json.dumps(
            {
                "schema": GEMINI_MANIFEST_SCHEMA,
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
    "GEMINI_JOB_MODES",
    "GEMINI_MANIFEST_RULES",
    "GEMINI_MANIFEST_SCHEMA",
    "GeminiJobManifest",
    "gemini_manifest_document",
    "load_gemini_job_manifest",
    "parse_gemini_job_manifest",
]
