"""Validated loader for `memory_hooks.json`, the agent-workflow settings (decision 353).

Every field is required; there is no source default. A missing or invalid field does not fail the whole file: `get()`
raises `NotConfigured` for that field only, so a consumer switches off the block that needs it and prints
`not configured: <field> (<reason>)`. Consumers outside the package (hooks run with `python -B -I`, which keeps the script
directory off `sys.path`) load this module by file path. Standard library only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent / "memory_hooks.json"
# Output budgets are operational settings, not asserted transport limits.
BRANCH_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
# The reserved host-owned subtree is read-only in the Antigravity profile.
MAILBOX_ROOT = "mailboxes"
QUEUE_NAME = re.compile(r"queue-[a-z0-9_-]+")


class NotConfigured(Exception):  # noqa: N818 - a state name, not an error type; consumers catch Exception
    """A required settings field is missing or invalid."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"not configured: {field} ({reason})")
        self.field = field
        self.reason = reason


def _int(minimum: int, maximum: int | None = None) -> Callable[[object], int]:
    def check(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("must be an integer")
        if value < minimum:
            raise ValueError(f"must be at least {minimum}")
        if maximum is not None and value > maximum:
            raise ValueError(f"must be at most {maximum}")
        return value

    return check


def _branch(value: object) -> str:
    if (
        not isinstance(value, str)
        or not BRANCH_NAME.fullmatch(value)
        or ".." in value
        or value.endswith((".lock", "/", "."))
    ):
        raise ValueError("must be a plain Git branch name")
    return value


def _queue_name(value: object) -> str:
    if not isinstance(value, str) or not QUEUE_NAME.fullmatch(value):
        raise ValueError("must be a queue- name using lowercase ASCII letters, digits, _ or -")
    return value


def _text_list(minimum_items: int, prefix: str = "") -> Callable[[object], tuple[str, ...]]:
    def check(value: object) -> tuple[str, ...]:
        if (
            not isinstance(value, list)
            or len(value) < minimum_items
            or not all(isinstance(item, str) and item.strip() for item in value)
            or not all(item.startswith(prefix) for item in value)
        ):
            raise ValueError(
                f"must be a list of at least {minimum_items} non-empty strings"
                + (f" starting with {prefix!r}" if prefix else "")
            )
        return tuple(value)

    return check


# Claude Code's documented character limit for hook additionalContext.
HOOK_CONTEXT_MAX_CHARS = 10_000

SPEC: dict[str, Callable[[object], object]] = {
    "batch_branch": _branch,
    "git_timeout_seconds": _int(1),
    "max_branch_lines": _int(1),
    "max_worktree_lines": _int(1),
    "total_inject_chars": _int(1, HOOK_CONTEXT_MAX_CHARS),
    "standing_rules_chars": _int(1, HOOK_CONTEXT_MAX_CHARS),
    "note_inject_chars": _int(1),
    "decisions_default": _int(0),
    "decisions_max": _int(1),
    "decision_text_chars": _int(20),
    "inject_headings": _text_list(1, "## "),
    "inflight_snapshot_chars": _int(1),
    "precompact_git_timeout_seconds": _int(1),
    "precompact_git_status_lines": _int(1),
    "settled_max_chars": _int(1),
    "settled_head_chars": _int(1),
    "settled_line_chars": _int(20),
    "settled_keywords_per_row": _int(1),
    "applied_from_decision": _int(1),
    "pending_rows_max": _int(1),
    "mailbox_queue": _queue_name,
    "inbox_max_chars": _int(1),
    "worker_inbox_max_chars": _int(1, HOOK_CONTEXT_MAX_CHARS),
    "pm_events_max_chars": _int(1, HOOK_CONTEXT_MAX_CHARS),
    "pm_compaction_near": _int(1),
    "worker_loop_window": _int(0),
    "pm_loop_window": _int(0),
    "recall_chunk_chars": _int(1),
    "recall_limit": _int(1),
    "recall_excerpt_chars": _int(1),
    "cache_miss_min_shrink_tokens": _int(0),
    "worker_log_read_chunk_bytes": _int(1),
    "worker_ownerless_lock_grace_seconds": _int(1),
    "ctx_nudge_read_chunk_bytes": _int(1),
    "precompact_replace_attempts": _int(1),
    "session_context_min_cut_keep_chars": _int(1),
    "session_context_notice_reserve_chars": _int(1),
    "purge_archive_max_report_bytes": _int(1),
    "test_slot_max_count": _int(1),
    "test_slot_missing_max_count": _int(1),
    "test_slot_ownerless_lock_grace_seconds": _int(1),
    "shared_file_lock_timeout_seconds": _int(1),
    "shared_file_lock_retry_milliseconds": _int(1),
    "codex_usage_read_chunk_bytes": _int(1),
}


class Settings:
    def __init__(
        self,
        values: dict[str, object],
        problems: dict[str, str],
        unknown: tuple[str, ...],
        file_problem: str | None,
    ) -> None:
        self.values = values
        self.problems = problems
        self.unknown = unknown
        self.file_problem = file_problem

    def get(self, field: str) -> object:
        if field not in SPEC:
            raise KeyError(field)  # a programming error, not a configuration problem
        if field in self.values:
            return self.values[field]
        raise NotConfigured(field, self.file_problem or self.problems.get(field, "missing"))

    def int_(self, field: str) -> int:
        value = self.get(field)
        assert isinstance(value, int)
        return value

    def str_(self, field: str) -> str:
        value = self.get(field)
        assert isinstance(value, str)
        return value

    def tuple_(self, field: str) -> tuple[str, ...]:
        value = self.get(field)
        assert isinstance(value, tuple)
        return value

    def mailbox_dir(self, state_dir: Path) -> Path:
        return state_dir / MAILBOX_ROOT / self.str_("mailbox_queue")

    def notes(self) -> list[str]:
        """File-level problems worth one visible line each (unreadable file, unknown fields)."""
        out = []
        if self.file_problem:
            out.append(f"memory_hooks.json unusable: {self.file_problem}")
        if self.unknown:
            out.append("memory_hooks.json has unknown field(s): " + ", ".join(self.unknown))
        return out

    @staticmethod
    def bound_context(text: str) -> str:
        if len(text) <= HOOK_CONTEXT_MAX_CHARS:
            return text
        marker = " [cut: hook context limit]"
        return text[: HOOK_CONTEXT_MAX_CHARS - len(marker)] + marker


def load(path: Path | None = None) -> Settings:
    path = CONFIG_PATH if path is None else path
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return Settings({}, {}, (), f"{type(exc).__name__} reading {path.name}")
    if not isinstance(data, dict):
        return Settings({}, {}, (), f"{path.name} is not a JSON object")
    values: dict[str, object] = {}
    problems: dict[str, str] = {}
    for field, check in SPEC.items():
        if field not in data:
            problems[field] = "missing"
            continue
        try:
            values[field] = check(data[field])
        except ValueError as exc:
            problems[field] = str(exc)
    unknown = tuple(sorted(k for k in data if k not in SPEC and not k.startswith("_")))
    inbox = values.get("inbox_max_chars")
    events = values.get("pm_events_max_chars")
    if isinstance(inbox, int) and isinstance(events, int) and inbox > events:
        values.pop("inbox_max_chars")
        problems["inbox_max_chars"] = "must not exceed pm_events_max_chars"
    slot_max = values.get("test_slot_max_count")
    missing_count = values.get("test_slot_missing_max_count")
    if isinstance(slot_max, int) and isinstance(missing_count, int) and missing_count > slot_max:
        values.pop("test_slot_missing_max_count")
        problems["test_slot_missing_max_count"] = "must not exceed test_slot_max_count"
    total = values.get("total_inject_chars")
    reserve = values.get("session_context_notice_reserve_chars")
    keep = values.get("session_context_min_cut_keep_chars")
    if isinstance(total, int) and isinstance(reserve, int):
        if reserve >= total:
            values.pop("session_context_notice_reserve_chars")
            problems["session_context_notice_reserve_chars"] = "must be below total_inject_chars"
        elif isinstance(keep, int) and keep > total - reserve:
            values.pop("session_context_min_cut_keep_chars")
            problems["session_context_min_cut_keep_chars"] = "must fit in the unreserved context"
    return Settings(values, problems, unknown, None)
