"""Per-completion VLM usage and reasoning evidence under an ignored ``runs/`` directory.

User decision 17 (``tasks/STATUS.md``): separated reasoning text is evaluation evidence
only. It is written here only when ``vision.reasoning_evidence.persist_reasoning_text``
is enabled, never into a contract, job result or the audited raw-response artifacts.
Token counts are recorded for every completion, whatever the flag.

Retention is explicit (R2 WP10 QA P2-1): after each write the sink prunes its own
records oldest-first by age (``retention_seconds``) and count (``max_records``). Pruning
touches only regular files and owner directories whose names match the names this sink
creates, never follows a symlink or junction and stays inside the configured root.

The retention bounds apply to the whole root, not to one owner (WP10 QA P3-5): each
write scans every owner directory under ``output_directory`` and prunes the oldest
records of any owner, including records written by another run or process that shares
the same root. Give a run its own ``output_directory`` when its records must survive
other runs' writes; the WP10 driver does this per label.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

from .vlm_runtime import ReasoningTokenSource, VlmRequestParameters, VlmRuntime, VlmStageRole

# ``warn_and_continue`` keeps the completion and logs a warning; the failure is marked
# only on the internal raw response, never in a job result (renamed from
# ``record_in_result`` by WP10 QA P3-3 because nothing reaches the result).
EvidenceWriteFailurePolicy = Literal["fail", "warn_and_continue"]
EVIDENCE_WRITE_FAILURE_POLICIES: tuple[EvidenceWriteFailurePolicy, ...] = (
    "fail",
    "warn_and_continue",
)
VLM_COMPLETION_EVIDENCE_SCHEMA = "vlm-completion-evidence-v1"
_SAFE_NAME = re.compile(r"[^A-Za-z0-9_-]")
# Parser-bound: file-name fragments stay short and portable on Windows and Linux.
_MAX_NAME_FRAGMENT = 64
# Names this sink creates; pruning never touches anything else (safety-bound).
_OWNER_DIRECTORY = re.compile(r"^[A-Za-z0-9_-]{1,64}-[0-9a-f]{12}$")
_RECORD_STEM = r"[A-Za-z0-9_-]{1,64}-[0-9a-f]{12}-[0-9a-f]{16}-[0-9a-f]{12}"
_RECORD_FILE = re.compile(rf"^({_RECORD_STEM})\.json$")
_REASONING_FILE = re.compile(rf"^({_RECORD_STEM})\.reasoning\.txt$")
# Protocol-bound validation limits for the configured retention values.
MAX_RETENTION_SECONDS = 31_536_000
MAX_EVIDENCE_RECORDS = 1_000_000

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CompletionUsageRecord:
    """Counts and hashes for one completion; never the reasoning text itself."""

    prompt_tokens: int | None
    completion_tokens: int | None
    reasoning_tokens: int | None
    reasoning_tokens_source: ReasoningTokenSource
    reasoning_present: bool
    reasoning_utf8_bytes: int
    reasoning_sha256: str | None


class VlmEvidenceError(RuntimeError):
    """The evidence record could not be written."""


class VlmCompletionEvidenceSink:
    """Write one immutable JSON record per completion, plus opt-in reasoning text."""

    def __init__(
        self,
        output_directory: Path,
        *,
        persist_reasoning_text: bool,
        on_write_failure: EvidenceWriteFailurePolicy,
        retention_seconds: int,
        max_records: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if (
            not isinstance(output_directory, Path)
            or type(persist_reasoning_text) is not bool
            or on_write_failure not in EVIDENCE_WRITE_FAILURE_POLICIES
            or type(retention_seconds) is not int
            or not 1 <= retention_seconds <= MAX_RETENTION_SECONDS
            or type(max_records) is not int
            or not 1 <= max_records <= MAX_EVIDENCE_RECORDS
            or not callable(clock)
        ):
            raise ValueError("VLM evidence sink settings are invalid")
        self._root = output_directory
        self._persist_reasoning_text = persist_reasoning_text
        self._on_write_failure: EvidenceWriteFailurePolicy = on_write_failure
        self._retention_seconds = retention_seconds
        self._max_records = max_records
        self._clock = clock
        self._lock = Lock()

    @property
    def persist_reasoning_text(self) -> bool:
        return self._persist_reasoning_text

    @property
    def on_write_failure(self) -> EvidenceWriteFailurePolicy:
        return self._on_write_failure

    @property
    def output_directory(self) -> Path:
        return self._root

    def record(
        self,
        *,
        owner_run_id: str,
        stage: str,
        stage_role: VlmStageRole,
        runtime: VlmRuntime,
        request: VlmRequestParameters,
        model: str,
        finish_reason: str,
        content_sha256: str,
        content_utf8_bytes: int,
        usage: CompletionUsageRecord,
        reasoning_text: str | None,
        call_identity: Mapping[str, Any] | None = None,
    ) -> Path:
        """Persist the record, prune old records and return the record path.

        Raises ``VlmEvidenceError`` when the record cannot be written. A pruning
        failure is logged without payload and never fails the completion.
        """

        directory = self._root / _safe_fragment(owner_run_id)
        stem = f"{_safe_fragment(stage)}-{content_sha256[:16]}-{uuid4().hex[:12]}"
        text_name: str | None = None
        with self._lock:
            try:
                directory.mkdir(parents=True, exist_ok=True)
                if self._persist_reasoning_text and reasoning_text:
                    text_name = f"{stem}.reasoning.txt"
                    _write_once(directory / text_name, reasoning_text.encode("utf-8"))
                payload: dict[str, Any] = {
                    "schema": VLM_COMPLETION_EVIDENCE_SCHEMA,
                    "recorded_at_utc": datetime.now(UTC).isoformat(),
                    "owner_run_id": owner_run_id,
                    "stage": stage,
                    "stage_role": stage_role,
                    "runtime": runtime,
                    "model": model,
                    "call_identity": dict(call_identity) if call_identity is not None else None,
                    "finish_reason": finish_reason,
                    "content_sha256": content_sha256,
                    "content_utf8_bytes": content_utf8_bytes,
                    "request": {
                        "thinking": request.thinking,
                        "thinking_budget_tokens": request.thinking_budget_tokens,
                        "max_output_tokens": request.max_output_tokens,
                    },
                    "usage": {
                        "prompt_tokens": usage.prompt_tokens,
                        "completion_tokens": usage.completion_tokens,
                        "reasoning_tokens": usage.reasoning_tokens,
                        "reasoning_tokens_source": usage.reasoning_tokens_source,
                    },
                    "reasoning": {
                        "present": usage.reasoning_present,
                        "utf8_bytes": usage.reasoning_utf8_bytes,
                        "sha256": usage.reasoning_sha256,
                        "text_persisted": text_name is not None,
                        "text_file": text_name,
                    },
                }
                target = directory / f"{stem}.json"
                _write_once(
                    target,
                    json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8"),
                )
            except OSError as error:
                raise VlmEvidenceError("VLM completion evidence could not be written") from error
            try:
                self._prune_locked()
            except OSError:
                _LOGGER.warning("vlm_evidence_prune_failed")
        return target

    def prune(self) -> int:
        """Apply the retention bounds now and return the number of records removed."""

        with self._lock:
            return self._prune_locked()

    def _prune_locked(self) -> int:
        root = self._root
        if not root.is_dir() or _is_link(root):
            return 0
        real_root = os.path.realpath(root)
        records: list[tuple[int, str, Path, Path]] = []
        orphans: list[tuple[int, Path]] = []
        owners: list[Path] = []
        with os.scandir(root) as owner_entries:
            for owner in owner_entries:
                if (
                    not _OWNER_DIRECTORY.fullmatch(owner.name)
                    or not owner.is_dir(follow_symlinks=False)
                    or _is_link(Path(owner.path))
                ):
                    continue
                owners.append(Path(owner.path))
                stems: dict[str, Path] = {}
                texts: dict[str, tuple[int, Path]] = {}
                with os.scandir(owner.path) as entries:
                    for entry in entries:
                        if not entry.is_file(follow_symlinks=False) or _is_link(Path(entry.path)):
                            continue
                        record_match = _RECORD_FILE.fullmatch(entry.name)
                        text_match = _REASONING_FILE.fullmatch(entry.name)
                        if record_match is not None:
                            mtime = entry.stat(follow_symlinks=False).st_mtime_ns
                            stems[record_match.group(1)] = Path(entry.path)
                            records.append((mtime, entry.name, Path(entry.path), Path(owner.path)))
                        elif text_match is not None:
                            mtime = entry.stat(follow_symlinks=False).st_mtime_ns
                            texts[text_match.group(1)] = (mtime, Path(entry.path))
                for text_stem, item in texts.items():
                    if text_stem not in stems:
                        orphans.append(item)
        cutoff_ns = int((self._clock() - self._retention_seconds) * 1_000_000_000)
        records.sort(key=lambda item: (item[0], item[1]))
        excess = max(0, len(records) - self._max_records)
        removed = 0
        for index, (mtime, _name, path, _owner) in enumerate(records):
            if index >= excess and mtime >= cutoff_ns:
                continue
            text = path.with_name(path.name[: -len(".json")] + ".reasoning.txt")
            for candidate in (text, path):
                if candidate.exists() and _contained(real_root, candidate):
                    candidate.unlink(missing_ok=True)
            removed += 1
        for mtime, path in orphans:
            if mtime < cutoff_ns and _contained(real_root, path):
                path.unlink(missing_ok=True)
        for owner_path in owners:
            # Only an owner directory idle past retention is removed, so another sink
            # instance that has just created it can still write its record there.
            try:
                if owner_path.stat(follow_symlinks=False).st_mtime_ns < cutoff_ns:
                    owner_path.rmdir()
            except OSError:
                pass  # Not empty or already gone: the owner directory is kept.
        return removed


def _is_link(path: Path) -> bool:
    return path.is_symlink() or os.path.isjunction(path)


def _contained(real_root: str, path: Path) -> bool:
    if _is_link(path):
        return False
    real = os.path.realpath(path)
    try:
        common = os.path.commonpath([real_root, real])
    except ValueError:
        # Different Windows drives, or a mix of absolute and relative paths, share no
        # root; such a path is never inside the evidence root (WP10 QA P3-2).
        return False
    return common == real_root and real != real_root


def _safe_fragment(value: str) -> str:
    """Return a portable name that stays unique for distinct identifiers."""

    readable = _SAFE_NAME.sub("_", value)[:_MAX_NAME_FRAGMENT] or "id"
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
    return f"{readable}-{digest}"


def _write_once(target: Path, content: bytes) -> None:
    descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | _binary_flag(), 0o600)
    with os.fdopen(descriptor, "wb", closefd=True) as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def _binary_flag() -> int:
    return getattr(os, "O_BINARY", 0)
