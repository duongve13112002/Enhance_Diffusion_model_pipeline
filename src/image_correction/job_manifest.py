"""The provider-neutral core of a pre-registered job list (decisions 412, 456, 457).

A metered VLM provider's window is opened only for jobs the PM registered beforehand: a JSON
manifest under ``configs/`` whose SHA-256 digest the profile pins. A job is its mode and the
digest of its original prompt text. The Claude Haiku arm (``claude_arm_manifest``) and the Gemini
VLM window (``gemini_vlm_manifest``) are the two users; each supplies its own ``ManifestRules``
(schema names, job modes, error type), so a list written for one provider is never a valid list
for the other: the schema string differs and the loader refuses a foreign one.

The core refuses a file that does not match the pinned digest, repeats a job, names another
decision, binds other call limits than the profile's, or lists more jobs than the window has
calls. It does not know any limit table's shape: the caller passes a parser for the table the
file carries and the table the profile expects.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

# Parser bound of one manifest file (a hostile or wrong file stays small); not a policy cap.
MAX_MANIFEST_BYTES: Final = 1_048_576
_DIGEST = re.compile(r"[0-9a-f]{64}")
_JOB_KEYS: Final = frozenset({"mode", "original_sha256"})


def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def reject_constant(_name: str) -> Any:
    raise ValueError("non-finite number")


@dataclass(frozen=True, slots=True)
class ManifestRules:
    """What one provider's manifest looks like.

    ``schema`` is the current schema string (it carries the limit table); ``legacy_schema`` is an
    older one without a table, valid only for ``legacy_decisions`` (``None``: no legacy form).
    ``modes`` are the job modes the provider's stages run.
    """

    schema: str
    legacy_schema: str | None
    legacy_decisions: frozenset[str]
    modes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ParsedManifest[T]:
    """The verified content of a manifest: its digest, jobs and (current schema) limit table."""

    sha256: str
    jobs: frozenset[tuple[str, str]]
    limits: T | None


def parse_job_manifest[T](
    data: bytes,
    *,
    rules: ManifestRules,
    pinned_sha256: str,
    decision: str,
    window_calls: int | None,
    parse_limits: Callable[[object], T | None],
    expected_limits: T,
    fail: Callable[[str], Exception],
) -> ParsedManifest[T]:
    """Parse and bind manifest bytes to the profile's pinned digest, decision, window size and
    (current schema) call limits.

    ``parse_limits`` turns the file's table into the caller's limits type (``None`` when it is
    malformed); ``expected_limits`` is the profile's table; ``fail`` builds the caller's setup
    error from a message.
    """

    if len(data) > MAX_MANIFEST_BYTES:
        raise fail("the arm job manifest is too large")
    digest = hashlib.sha256(data).hexdigest()
    if digest != pinned_sha256:
        raise fail("the arm job manifest does not match its pinned digest")
    try:
        document = loads_bounded(
            data,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        raise fail("the arm job manifest is not valid JSON") from None
    if not isinstance(document, dict):
        raise fail("the arm job manifest has the wrong shape or decision")
    schema = document.get("schema")
    keys = {"schema", "authorizing_decision", "jobs"}
    if schema == rules.schema:
        keys = keys | {"limits"}
    # A legacy schema binds no limit table, ledger file or grants, so it is valid only for the
    # decisions whose committed manifests have it; every other window needs the current schema.
    known = {rules.schema} if rules.legacy_schema is None else {rules.schema, rules.legacy_schema}
    if (
        schema not in known
        or (
            rules.legacy_schema is not None
            and schema == rules.legacy_schema
            and decision not in rules.legacy_decisions
        )
        or set(document) != keys
        or document["authorizing_decision"] != decision
        or not isinstance(document["jobs"], list)
    ):
        raise fail("the arm job manifest has the wrong shape or decision")
    bound: T | None = None
    if schema == rules.schema:
        bound = parse_limits(document["limits"])
        if bound is None:
            raise fail("the arm job manifest has an invalid limit table")
        if bound != expected_limits:
            # The profile's limits are not the ones the pre-registered manifest bound.
            raise fail("the arm job manifest binds other call limits than the profile")
    jobs: set[tuple[str, str]] = set()
    for entry in document["jobs"]:
        if (
            not isinstance(entry, dict)
            or set(entry) != _JOB_KEYS
            or entry["mode"] not in rules.modes
            or not isinstance(entry["original_sha256"], str)
            or not _DIGEST.fullmatch(entry["original_sha256"])
        ):
            raise fail("the arm job manifest has an invalid job")
        job = (entry["mode"], entry["original_sha256"])
        if job in jobs:
            raise fail("the arm job manifest repeats a job")
        jobs.add(job)
    if not jobs or (window_calls is not None and len(jobs) > window_calls):
        # A job needs at least one call, so more jobs than calls could never all run.
        raise fail("the arm job manifest must list between one job and the window size")
    return ParsedManifest(digest, frozenset(jobs), bound)


__all__ = [
    "MAX_MANIFEST_BYTES",
    "ManifestRules",
    "ParsedManifest",
    "parse_job_manifest",
    "reject_constant",
    "reject_duplicate_keys",
]
