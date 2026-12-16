"""PM launcher for Claude Code CLI worker sessions (decision 232). Documentation: tools/agent-workflow/README.md.

Each worker is one persistent CLI conversation. The PM starts it with a brief and keeps
talking to it with `send` (same session id), so the 1-hour prompt cache is reused.
Workers get an explicit tool allowlist without Agent/Task/Workflow (no subagents), MCP
servers per --mcp (default: unchanged; minimal: none), and permission rules passed through
--settings. Only the PM commits or pushes.

Usage (run through the PowerShell tool with run_in_background; --profile <role> is the normal path, decision 379):
  python -B cli_worker.py start --name w1 --profile dev-small --model sonnet --effort high --cwd <worktree> --message-file <brief>
  python -B cli_worker.py send  --name w1 --message-file <msg> [--effort xhigh] [--timeout-minutes 240]
  python -B cli_worker.py status
  python -B cli_worker.py retire --name w1 [--force] [--purge-transcript]
Codex workers (decision 596; README.md "Codex workers") use the same commands with `--backend codex`:
  python -B cli_worker.py start --backend codex --profile codex-dev --codex-config <local codex_profiles copy> --name c1 --cwd <worktree> --message-file <brief>
Model, effort, web mode and timeout come from the validated Codex config; `notify` is not available for them.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import datetime as dt
import errno
import importlib.util
import json
import math
import os
import re
import signal
import subprocess
import sys
import time
import traceback
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
# Native Windows exposes this builtin independently of mutable sys.platform/os.name strings.
NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")
PLATFORM = sys.platform  # Receipt metadata, independent of native process dispatch.
WINDOWS_PID_MAX = (1 << 32) - 1  # Win32 DWORD.
POSIX_PID_MAX = (1 << 31) - 1  # Signed pid_t on supported POSIX hosts.
PID_MAX = WINDOWS_PID_MAX if NATIVE_WINDOWS else POSIX_PID_MAX
REGISTRY = ROOT / ".tmp" / "pm-state" / "cli-workers.json"
LOCK = REGISTRY.with_suffix(".lock")
JOBS = ROOT / ".tmp" / "cli-jobs"


# Claude Code keeps each session as <projects>/<cwd-slug>/<session_id>.jsonl plus a <session_id>/ directory;
# only `retire --purge-transcript` deletes them.
def claude_projects() -> Path:
    """Explicit external transcript source; never enumerate credential stores."""
    return Path(guard_config()["worker_runtime"]["claude_projects"]).expanduser().resolve()


EFFORTS = ("low", "medium", "high", "xhigh", "max")
# Registry critical sections last milliseconds: a lock file older than this belongs to a launcher that died.
# `os.replace` onto a registry that a reader holds open fails on Windows (no delete sharing); readers hold it for milliseconds.
REPLACE_ATTEMPTS = 40
REPLACE_WAIT_SECONDS = 0.05
# Tail of a live log read by `status`: the last assistant event is far smaller than this.
# The normal subagent tool set (decision 233), minus orchestration, scheduling, cross-session and publishing tools.
TOOLS = (
    "Bash,Edit,Glob,Grep,Monitor,NotebookEdit,PowerShell,Read,ReportFindings,Skill,TaskStop,ToolSearch,"
    "WebFetch,WebSearch,Write,ListMcpResourcesTool,ReadMcpResourceTool,ReadMcpResourceDirTool"
)
DENIED_TOOLS = "Agent,Task,Workflow,SendMessage,ListAgents,CronCreate,CronDelete,RemoteTrigger,ScheduleWakeup,PushNotification,Artifact,ArtifactComments,ArtifactData,DesignSync,EnterWorktree,ExitWorktree"


def permission_path(path: Path) -> str:
    """Absolute path in Claude Code permission-rule syntax: `//d/dir` on Windows, `//dir` on POSIX."""
    posix = path.as_posix()
    if path.drive:
        return "//" + path.drive[0].lower() + posix[2:]
    return "/" + posix


SETTINGS = {
    "permissions": {
        "allow": [
            *TOOLS.split(","),
            "mcp__claude_ai_Context7",
            "mcp__claude_ai_Hugging_Face__hub_repo_search",
            "mcp__claude_ai_Hugging_Face__hub_repo_details",
            "mcp__claude_ai_Claude_Docs__read",
            "mcp__claude_ai_Claude_Docs__query",
            "mcp__claude_ai_Claude_Docs__guide",
        ],
        "deny": [
            "Read(**/.secrets/**)",
            "Edit(**/.secrets/**)",
            "Write(**/.secrets/**)",
            "Grep(**/.secrets/**)",
            "Glob(**/.secrets/**)",
            f"Read({permission_path(ROOT)}/.secrets/**)",
            # Read-only research connectors only: no Drive, no document writes, no HF filesystem or Spaces.
            "mcp__claude_ai_Google_Drive",
            "mcp__claude_ai_Claude_Docs__create",
            "mcp__claude_ai_Claude_Docs__delete",
            "mcp__claude_ai_Claude_Docs__update",
            "mcp__claude_ai_Claude_Docs__batch",
            "mcp__claude_ai_Claude_Docs__export",
            "mcp__claude_ai_Hugging_Face__hf_fs",
            "mcp__claude_ai_Hugging_Face__dynamic_space",
            "mcp__claude_ai_Hugging_Face__hf_whoami",
            "mcp__plugin_bio-research_biorxiv",
            "mcp__plugin_bio-research_c-trials",
            "mcp__plugin_bio-research_chembl",
            "mcp__plugin_bio-research_consensus",
            "mcp__plugin_bio-research_ot",
            "mcp__plugin_bio-research_pubmed",
            "mcp__plugin_pdf-viewer_pdf",
        ],
    }
}


# Prefix git denies for workers without the tool guard (started before it existed, or `--tool-guard off`); they are not a
# boundary (`git -C . commit` passes), which hooks/tool_guard.py's argv allowlist replaces.
LEGACY_GIT_DENIES = [
    "Bash(git commit:*)",
    "Bash(git push:*)",
    "PowerShell(git commit*)",
    "PowerShell(git push*)",
]
LEGACY_SETTINGS = {
    "permissions": {
        **SETTINGS["permissions"],
        "deny": [*SETTINGS["permissions"]["deny"], *LEGACY_GIT_DENIES],
    }
}
GIT_GUARD_MODES = ("readonly", "merge")
HOOKS = Path(__file__).resolve().parent / "hooks"
MCP_MODES = ("default", "minimal")
# `--mcp minimal` with --strict-mcp-config: the worker sees no MCP server (no tool schemas or server instructions).
MINIMAL_MCP_CONFIG = json.dumps({"mcpServers": {}})
# Documented range of the window (claude --help: "100k-1M tokens"; env-vars and settings docs: 100000-1000000).
AUTOCOMPACT_MIN, AUTOCOMPACT_MAX = 100_000, 1_000_000
AUTOCOMPACT_ENV = "CLAUDE_CODE_AUTO_COMPACT_WINDOW"
# Per-role window, nudge and cache TTL (decision 379); `start --profile <role>` reads it, an explicit flag overrides.
PROFILES = Path(__file__).resolve().parent / "worker_profiles.json"
PROFILE_REQUIRED = (
    "autocompact_window",
    "ctx_nudge",
    "cache_ttl",
    "loop_warning",
    "timeout_minutes",
    "advisor",
)
PROFILE_OPTIONAL = ("model", "effort")
# Required in every role of the file but no start flag (n7idle): the minutes without progress after which
# `interactive_worker.py wait` reports the worker idle at its prompt; `start` stores the role's value in the row.
PROFILE_FILE_REQUIRED = ("wait_idle_minutes",)
CACHE_TTLS = ("5m", "1h")
BACKENDS = ("claude", "codex", "agy")
# One JSONL row per worker turn (usage_snapshot.append_ledger); same state directory as the registry.
LEDGER = ROOT / ".tmp" / "pm-state" / "worker-ledger.jsonl"


def sibling(name: str) -> Any:
    """Load a module that sits next to this script (codex_backend, usage_snapshot); the script runs without a package."""
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().parent / f"{name}.py"
        )
        if spec is None or spec.loader is None:
            raise SystemExit(f"cannot load {name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


def workflow_int(field: str) -> int:
    config = sibling("memory_hooks_config")
    try:
        return int(config.load().int_(field))
    except config.NotConfigured as exc:
        raise SystemExit(f"cli_worker: {exc}") from None


def venv_python() -> str:
    exe = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not exe.is_file():
        raise SystemExit(f"project interpreter missing: {exe}")
    return exe.as_posix()


def validate_ctx_nudge(text: str) -> str:
    """Same grammar as hooks/ctx_nudge.py: `off` or strictly ascending positive token counts."""
    if text.strip().lower() in ("off", "none", ""):
        return "off"
    try:
        values = [int(p) for p in text.split(",")]
    except ValueError:
        raise SystemExit(
            f"--ctx-nudge must be 'off' or comma-separated integers: {text!r}"
        ) from None
    if any(v <= 0 for v in values) or values != sorted(set(values)):
        raise SystemExit(f"--ctx-nudge values must be positive and strictly ascending: {text!r}")
    return ",".join(str(v) for v in values)


def guard_config() -> dict[str, Any]:
    """The validated hooks/guard_config.py configuration (the same file the guard hooks read)."""
    spec = importlib.util.spec_from_file_location("guard_config", HOOKS / "guard_config.py")
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {HOOKS / 'guard_config.py'}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        return module.load()  # type: ignore[no-any-return]
    except module.ConfigError as exc:
        raise SystemExit(f"guard config: {exc}") from None


def validate_task_file(text: str | None, cwd: Path, worktrees: Path) -> str | None:
    """`--task-file`: an existing .md file inside the worker's own checkout (the PreCompact progress block goes there).

    A worktree worker given the root copy of its task file wrote progress into the root (PM mistake #30), so the
    file must sit under `cwd`, and a worker in the root may not point into a worktree.
    """
    if not text:
        return None
    path = Path(text).resolve()
    if not path.is_relative_to(ROOT) or path.suffix.lower() != ".md" or not path.is_file():
        raise SystemExit(
            f"--task-file must be an existing .md file inside the project root: {text!r}"
        )
    if not path.is_relative_to(cwd) or (
        not cwd.is_relative_to(worktrees) and path.is_relative_to(worktrees)
    ):
        raise SystemExit(
            f"--task-file must be inside the worker's checkout {cwd.as_posix()}: {text!r}"
        )
    return path.as_posix()


def validate_autocompact_window(text: str) -> int | None:
    """`off` (None: Claude Code's own window applies) or an integer token count inside the documented range."""
    if text.strip().lower() in ("off", "none", ""):
        return None
    try:
        value = int(text)
    except ValueError:
        raise SystemExit(
            f"--autocompact-window must be 'off' or an integer token count: {text!r}"
        ) from None
    if not AUTOCOMPACT_MIN <= value <= AUTOCOMPACT_MAX:
        raise SystemExit(
            f"--autocompact-window must be between {AUTOCOMPACT_MIN} and {AUTOCOMPACT_MAX}: {text!r}"
        )
    return value


def nudge_window_error(nudge: str, window: int | None) -> str | None:
    """The nudge must fire before compaction: its last threshold stays below the window (either `off` skips the check)."""
    if window is not None and nudge != "off" and int(nudge.split(",")[-1]) >= window:
        return (
            f"--ctx-nudge {nudge} must stay below --autocompact-window {window}: "
            "the nudge would fire only after compaction "
            "(a lower window than the profile's also needs an explicit lower --ctx-nudge)"
        )
    return None


def validate_wait_idle_minutes(value: Any) -> float:
    """A console `wait` idle threshold (n7idle): `wait_idle.minutes`, the one validator the agy and Codex role files
    use too, its refusal raised as SystemExit."""
    try:
        return float(sibling("wait_idle").minutes(value))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None


def _profile_field(role: str, field: str, check: Any, value: Any) -> Any:
    try:
        return check(value)
    except SystemExit as exc:
        raise SystemExit(f"worker profile {role!r}, field {field!r}: {exc.code}") from None


def model_id(value: object, field: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value.startswith("-")
        or any(c.isspace() or not c.isprintable() for c in value)
    ):
        raise SystemExit(f"{field} requires a model ID" + (" or off" if field == "advisor" else ""))
    return value


def load_worker_profiles(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Validate worker_profiles.json (decision 379) and return role -> normalised settings.

    Every role must carry the six execution settings; `model` and `effort` are optional
    (absent: the matching start flag stays required). Unknown keys, missing fields, invalid values and a nudge
    that does not stay below the window are refused with the role and field named.
    """
    path = PROFILES if path is None else path
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"worker profiles {path}: unreadable or not JSON: {exc}") from None
    if not isinstance(raw, dict) or not raw:
        raise SystemExit(f"worker profiles {path}: expected a non-empty object of role -> settings")
    profiles: dict[str, dict[str, Any]] = {}
    for role, entry in raw.items():
        if not isinstance(entry, dict):
            raise SystemExit(f"worker profile {role!r}: expected an object")
        known = {*PROFILE_REQUIRED, *PROFILE_FILE_REQUIRED, *PROFILE_OPTIONAL}
        unknown = sorted(set(entry) - known)
        if unknown:
            raise SystemExit(f"worker profile {role!r}: unknown key(s) {', '.join(unknown)}")
        for field in (*PROFILE_REQUIRED, *PROFILE_FILE_REQUIRED):
            if field not in entry:
                raise SystemExit(f"worker profile {role!r}: missing field {field!r}")
        window_raw, nudge_raw = entry["autocompact_window"], entry["ctx_nudge"]
        if isinstance(window_raw, bool) or not isinstance(window_raw, (int, str)):
            raise SystemExit(
                f"worker profile {role!r}, field 'autocompact_window': expected an integer or 'off'"
            )
        if not isinstance(nudge_raw, str):
            raise SystemExit(f"worker profile {role!r}, field 'ctx_nudge': expected a string")
        window = _profile_field(
            role, "autocompact_window", validate_autocompact_window, str(window_raw)
        )
        nudge = _profile_field(role, "ctx_nudge", validate_ctx_nudge, nudge_raw)
        problem = nudge_window_error(nudge, window)
        if problem:
            raise SystemExit(f"worker profile {role!r}, field 'ctx_nudge': {problem}")
        ttl = entry["cache_ttl"]
        if ttl not in CACHE_TTLS:
            raise SystemExit(
                f"worker profile {role!r}, field 'cache_ttl': must be one of {', '.join(CACHE_TTLS)}: {ttl!r}"
            )
        resolved: dict[str, Any] = {
            "autocompact_window": window,
            "ctx_nudge": nudge,
            "cache_ttl": ttl,
            "wait_idle_minutes": _profile_field(
                role, "wait_idle_minutes", validate_wait_idle_minutes, entry["wait_idle_minutes"]
            ),
        }
        for key in ("loop_warning", "timeout_minutes"):
            v = entry[key]
            if type(v) is not int or v < (0 if key == "loop_warning" else 1):
                raise SystemExit(f"worker profile {role!r}, field {key!r}: invalid integer")
            resolved[key] = v
        for key in ("advisor", "model"):
            if key in entry:
                resolved[key] = model_id(entry[key], f"worker profile {role!r}, field {key!r}")
        if "effort" in entry and entry["effort"] not in EFFORTS:
            raise SystemExit(
                f"worker profile {role!r}, field 'effort': must be one of {', '.join(EFFORTS)}: {entry['effort']!r}"
            )
        if "effort" in entry:
            resolved["effort"] = entry["effort"]
        profiles[role] = resolved
    return profiles


def resolve_profile(role: str, path: Path | None = None) -> dict[str, Any]:
    profiles = load_worker_profiles(path)
    if role not in profiles:
        raise SystemExit(f"unknown worker profile {role!r}; known: {', '.join(sorted(profiles))}")
    return profiles[role]


def apply_profile(ap: argparse.ArgumentParser, a: argparse.Namespace) -> None:
    """Fill explicit start settings from the selected profile and refuse missing values."""
    # An empty --profile is an unknown role (refused), never "no profile".
    profile = resolve_profile(a.profile) if a.profile is not None else {}
    for attr in ("model", "effort", *PROFILE_REQUIRED):
        if getattr(a, attr, None) is None and attr in profile:
            value = profile[attr]
            setattr(
                a,
                attr,
                value
                if attr in ("loop_warning", "timeout_minutes")
                else ("off" if value is None else str(value)),
            )  # window None means `off`
    for attr in ("model", "effort", *PROFILE_REQUIRED):
        if getattr(a, attr, None) is None:
            ap.error(f"start needs --{attr.replace('_', '-')} (or a --profile that sets it)")


def _hook(py: str, script: str, *args: str) -> dict[str, Any]:
    return {
        "type": "command",
        "command": py,
        "args": ["-B", "-I", (HOOKS / script).as_posix(), *args],
        "timeout": guard_config()["worker_runtime"]["hook_timeout_seconds"],
    }


def hook_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """Bind the shell admission hook on every turn and add the selected optional hooks."""
    wants_nudge = cfg.get("ctx_nudge", "off") != "off" or cfg.get("loop_window", 0) > 0
    tool_guard = bool(cfg.get("tool_guard"))
    settings = SETTINGS if tool_guard else LEGACY_SETTINGS
    py = venv_python()
    hooks: dict[str, Any] = {}
    if cfg.get("process_guard"):
        hooks["PreToolUse"] = [
            {"matcher": "Bash|PowerShell", "hooks": [_hook(py, "process_guard.py")]}
        ]
    merge = cfg.get("git_guard") == "merge"
    guard_args = (
        ["--git-mode", "worker-merge", "--worktree", str(cfg["cwd"])]
        if merge
        else ["--git-mode", "worker"]
    )
    if not tool_guard:
        guard_args.append("--nested-only")
    hooks.setdefault("PreToolUse", []).append(
        {"matcher": "Bash|PowerShell|Monitor", "hooks": [_hook(py, "tool_guard.py", *guard_args)]}
    )
    if tool_guard:
        hooks["PostToolUse"] = [{"matcher": "*", "hooks": [_hook(py, "tool_monitor.py")]}]
        hooks["PostToolUseFailure"] = [{"matcher": "*", "hooks": [_hook(py, "tool_monitor.py")]}]
        hooks["SessionStart"] = [{"hooks": [_hook(py, "tool_health.py", "session-start")]}]
    if cfg.get("task_file"):
        hooks["PreCompact"] = [
            {"hooks": [_hook(py, "worker_progress.py", "--task-file", str(cfg["task_file"]))]}
        ]
    if wants_nudge:
        hooks.setdefault("PostToolUse", []).insert(
            0,
            {
                "matcher": "*",
                "hooks": [
                    {
                        "type": "command",
                        "command": py,
                        "timeout": guard_config()["worker_runtime"]["hook_timeout_seconds"],
                        "args": [
                            "-B",
                            "-I",
                            (HOOKS / "ctx_nudge.py").as_posix(),
                            "--thresholds",
                            cfg.get("ctx_nudge", "off"),
                            "--loop-window",
                            str(cfg.get("loop_window", 0)),
                            *(
                                ["--autocompact-window", str(cfg["autocompact_window"])]
                                if cfg.get("autocompact_window")
                                else []
                            ),
                        ],
                    }
                ],
            },
        )
    return {**settings, "hooks": hooks} if hooks else settings


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


# Which `send` is a complete brief (full lint) is decided by brief_lint.is_brief_message: a `[NEW TASK` line in any
# case or a `Kind:` header. Feedback and retest messages without a `Kind:` header keep the always-rules only.
LINT_WAIVE_HELP = (
    "launch although brief_lint reports findings; the reason is required and logged to "
    ".tmp/pm-state/lint-waivers.jsonl"
)


def lint_gate(command: str, name: str, message: str, waive: str | None) -> None:
    """Refuse to launch on a brief_lint finding (T-MEM); `--lint-waive "<reason>"` logs the override instead.

    A crash of the linter refuses the launch; unavailable validation is never permission."""
    try:
        spec = importlib.util.spec_from_file_location(
            "brief_lint", Path(__file__).resolve().parent / "brief_lint.py"
        )
        if spec is None or spec.loader is None:
            raise ImportError("brief_lint.py")
        lint = importlib.util.module_from_spec(spec)
        sys.modules.setdefault("brief_lint", lint)
        spec.loader.exec_module(lint)
        full = command == "start" or lint.is_brief_message(message)
        task_text, extra = lint.task_file_findings(message, ROOT) if full else (None, [])
        footer = None
        with contextlib.suppress(OSError):
            footer = (ROOT / "tasks" / "AGENT_BRIEF_FOOTER.md").read_text(encoding="utf-8-sig")
        findings = lint.lint_message(message, full=full, footer=footer, task_file_text=task_text)
        findings = sorted([*findings, *extra], key=lambda f: (f.line, f.rule))
    except Exception as exc:
        raise SystemExit(
            f"brief lint validation unavailable for {name}: {type(exc).__name__}"
        ) from exc
    if not findings:
        return
    lines = [f"  {f.line}: [{f.rule}] {f.message}" for f in findings]
    if not (waive and waive.strip()):
        raise SystemExit(
            f"brief lint refused {command} {name} ({len(findings)} finding(s); fix the brief or pass "
            '--lint-waive "<reason>"):\n' + "\n".join(lines)
        )
    log_waiver(
        {
            "command": command,
            "worker": name,
            "reason": waive.strip(),
            "rules": sorted({f.rule for f in findings}),
        }
    )
    print(
        f"WARNING: brief lint WAIVED for {name} ({waive.strip()}):\n" + "\n".join(lines),
        file=sys.stderr,
    )


def log_waiver(entry: dict[str, Any]) -> None:
    path = ROOT / ".tmp" / "pm-state" / "lint-waivers.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps({"time": now(), **entry}, ensure_ascii=False) + "\n").encode("utf-8")
    sibling("shared_file").append_bytes(path, data)


def _valid_pid(pid: int, maximum: int = PID_MAX) -> bool:
    return type(pid) is int and 0 < pid <= maximum


def pid_alive(pid: int) -> bool | None:
    """Return None if existence is uncertain. Windows uses a query handle."""
    if not _valid_pid(pid):
        return False
    if NATIVE_WINDOWS:
        import ctypes
        from ctypes import wintypes

        # A private WinDLL instance: declared types must not leak into the shared ctypes.windll.kernel32.
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False if ctypes.get_last_error() == WINDOWS_INVALID_PARAMETER else None
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
        finally:
            kernel32.CloseHandle(handle)
        return code.value == STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists but belongs to another user
    except OSError:
        return None
    return True


# Process identity. A PID alone is not an identity: after a reboot or a long run the OS hands the number of a dead
# worker to an unrelated program, and acting on it (refusing `send` forever, or worse, killing it) is wrong. A
# recorded process counts as ours only if a process with that PID exists AND its creation time equals the one
# recorded beside the PID (`launcher_created`, `worker_created`). The tolerance absorbs the one-second granularity of
# Linux `btime` and clock-tick rounding; it is a safety-bound identity limit (a reused PID must also have been created
# within it of the original, i.e. the original must have died that fast), not a deployment choice.
PROCESS_TIME_TOLERANCE_SECONDS = 2.0
ALIVE, GONE, UNKNOWN, NO_PID = "alive", "gone", "unknown", "none"
WINDOWS_EPOCH_OFFSET_100NS = 116_444_736_000_000_000  # 1601-01-01 to 1970-01-01 in FILETIME ticks
STILL_ACTIVE = 259
WINDOWS_INVALID_PARAMETER = 87  # OpenProcess reports an invalid PID.
PROCESS_KEYS = ("launcher_pid", "launcher_created", "worker_pid", "worker_created")


class IdentityUnavailable(Exception):  # noqa: N818 (a condition the caller maps to UNKNOWN, not an error)
    """The process exists but its creation time cannot be read (or this platform offers none)."""


def filetime_to_epoch(ticks: int) -> float:
    return (ticks - WINDOWS_EPOCH_OFFSET_100NS) / 1e7


def parse_stat_start(stat_text: str, btime: int, ticks_per_second: int) -> float | None:
    """Creation time (epoch seconds) from the text of `/proc/<pid>/stat`; None for a zombie (it has exited).

    `comm` (field 2) may contain spaces and parentheses, so fields are counted after the LAST `)`. Field 22
    (`starttime`, clock ticks since boot) is then index 19 of the remainder, whose first item is field 3 (`state`).
    """
    rest = stat_text.rpartition(")")[2].split()
    if len(rest) < 20 or ticks_per_second <= 0:
        raise IdentityUnavailable("unparsable /proc stat text")
    if rest[0] in ("Z", "X"):
        return None
    try:
        return btime + int(rest[19]) / ticks_per_second
    except ValueError:
        raise IdentityUnavailable("unparsable /proc starttime") from None


def posix_process_start(pid: int, proc: Path = Path("/proc")) -> float | None:
    if not _valid_pid(pid, POSIX_PID_MAX):
        return None
    if not (proc / "stat").is_file():  # no procfs (macOS): existence is knowable, identity is not
        if pid_alive(pid) is not False:
            raise IdentityUnavailable("no /proc on this platform")
        return None
    try:
        text = (proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, ProcessLookupError, NotADirectoryError):
        return None
    except OSError as exc:
        raise IdentityUnavailable(str(exc)) from exc
    btime = proc_btime(proc)
    if btime is None:
        raise IdentityUnavailable("no btime in /proc/stat")
    ticks = os.sysconf("SC_CLK_TCK")  # type: ignore[attr-defined, unused-ignore]  # POSIX only
    return parse_stat_start(text, btime, ticks)


def proc_btime(proc: Path = Path("/proc")) -> int | None:
    """System boot time (epoch seconds) from `/proc/stat`, None when unreadable."""
    try:
        lines = (proc / "stat").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    found = None
    for line in lines:
        parts = line.split()
        if len(parts) == 2 and parts[0] == "btime" and parts[1].isdigit():
            found = int(parts[1])
    return found


def boot_time() -> float | None:
    """When the system booted (epoch seconds), None when this platform does not tell."""
    if NATIVE_WINDOWS:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        return time.time() - float(kernel32.GetTickCount64()) / 1000
    return proc_btime()


def windows_process_start(pid: int) -> float | None:
    if not _valid_pid(pid, WINDOWS_PID_MAX):
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        # Win32 wire code: invalid PID (87) proves absence; access/query failures do not.
        if ctypes.get_last_error() == WINDOWS_INVALID_PARAMETER:
            return None
        raise IdentityUnavailable("OpenProcess could not establish process identity")
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise IdentityUnavailable("GetExitCodeProcess failed")
        if code.value != STILL_ACTIVE:
            return None
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(exited),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            raise IdentityUnavailable("GetProcessTimes failed")
    finally:
        kernel32.CloseHandle(handle)
    return filetime_to_epoch((created.dwHighDateTime << 32) | created.dwLowDateTime)


def process_start(pid: int) -> float | None:
    """Creation time (epoch seconds) of the RUNNING process with this PID; None when none runs. Raises
    IdentityUnavailable when it runs but its creation time cannot be read."""
    return windows_process_start(pid) if NATIVE_WINDOWS else posix_process_start(pid)


def own_start(pid: int) -> float | None:
    """Creation time to record beside a PID this program just obtained; None when unreadable (the entry is then
    judged as a legacy one)."""
    try:
        return process_start(pid)
    except IdentityUnavailable:
        return None


def as_time(value: object) -> float | None:
    """A recorded epoch time, or None when damaged (bool, text, NaN, non-positive)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if math.isfinite(value) and value > 0 else None
    except OverflowError:
        return None


def process_state(
    pid: int, recorded: float | None, legacy: Callable[[float], str] | None = None
) -> str:
    """ALIVE only for a running process whose creation time equals `recorded` (within the tolerance); GONE for no
    process or another one (a reused PID); UNKNOWN when identity cannot be established. Without a recorded time
    (entries written before this check) `legacy` judges the creation time against the entry's own turn start."""
    try:
        started = process_start(pid)
    except IdentityUnavailable:
        return UNKNOWN
    if started is None:
        return GONE
    if recorded is not None:
        return ALIVE if abs(started - recorded) <= PROCESS_TIME_TOLERANCE_SECONDS else GONE
    return legacy(started) if legacy is not None else UNKNOWN


def turn_start_epoch(entry: dict[str, Any]) -> float | None:
    """When the current turn began: `last_used`, written in the same registry update that records `launcher_pid`."""
    try:
        return dt.datetime.fromisoformat(str(entry["last_used"])).timestamp()
    except (KeyError, ValueError, OverflowError, OSError):
        return None


def entry_process_state(entry: dict[str, Any], role: str) -> tuple[int | None, str]:
    """(pid, state) of the `launcher` or `worker` process recorded in a registry entry.

    Legacy entries (a PID with no `<role>_created`) are judged against the turn start, `last_used`:
    - launcher: it wrote `last_used` after it started, so a live process created later than that cannot be it (GONE);
      one created earlier must have been alive at that moment, and PIDs are unique among live processes, so it is it
      (ALIVE; this only makes `send`/`retire` refuse, nothing ever kills it).
    - worker: it was started after `last_used`, so a process created before that cannot be it (GONE); a later one
      cannot be told apart from a reused PID (UNKNOWN).
    No readable `last_used` leaves a legacy entry UNKNOWN, as does a recorded time that is damaged.
    """
    raw_pid = entry.get(f"{role}_pid")
    pid = as_pid(raw_pid)
    recorded = entry.get(f"{role}_created")
    if pid is None:
        return None, NO_PID if raw_pid is None and recorded is None else UNKNOWN
    if recorded is not None and as_time(recorded) is None:
        return pid, UNKNOWN
    turn = turn_start_epoch(entry)
    legacy: Callable[[float], str] | None = None
    if turn is not None:
        slack = PROCESS_TIME_TOLERANCE_SECONDS
        if role == "launcher":
            legacy = lambda started: ALIVE if started <= turn + slack else GONE  # noqa: E731
        else:
            legacy = lambda started: GONE if started < turn - slack else UNKNOWN  # noqa: E731
    return pid, process_state(pid, as_time(recorded), legacy)


def kill_tree(pid: int, created: float | None) -> bool:
    """Kill the process tree of a worker process this launcher started (by PID, never by name), but only while the
    process with that PID still has the creation time recorded for it. Anything else is not ours and is left alone.
    Returns whether a kill was issued. The check and the kill are not atomic; the window is microseconds."""
    if not _valid_pid(pid) or created is None or process_state(pid, created) != ALIVE:
        return False
    if NATIVE_WINDOWS:
        try:
            cfg = guard_config()
            policy = cfg["native_taskkill"]
            native = sibling("native_authority")
            result = native.run(
                ROOT,
                [native.configured_path(policy["command"]), "/T", "/F", "/PID", str(pid)],
                policy["timeout_seconds"],
                native.controlled_run,
                state_dir=cfg["native_state_dir"],
                policy=cfg,
            )
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return False
        return bool(result.returncode == 0)
    else:
        with contextlib.suppress(OSError):
            os.killpg(pid, signal.SIGKILL)  # type: ignore[attr-defined, unused-ignore]  # POSIX only
    return True


def stop_worker(proc: subprocess.Popen[Any], created: float | None) -> None:
    """Stop the prebound Windows job; retain the existing POSIX identity/group path."""
    owned_stop = getattr(proc, "_owned_stop", None)
    if owned_stop is not None:
        owned_stop()
        return
    if NATIVE_WINDOWS:
        raise sibling("owned_process_tree").TreeError(
            "Windows tree stop requires ownership established before process execution"
        )
    if not _valid_pid(proc.pid):
        raise ValueError("invalid worker PID")
    if not kill_tree(proc.pid, created) and proc.poll() is None:
        proc.kill()


def interactive_slots() -> int:
    """Live consoles of interactive_worker.py: the project busy cap is shared both ways (task cliint, review F7).
    Its refusal on an unknown console identity refuses this admission too."""
    return int(sibling("interactive_worker").registry_slots())


def require_admission(data: dict[str, Any], cap: int) -> None:
    """Called only under RegistryLock, immediately before the shared reservation.

    Live reservations and quarantined trees occupy capacity across every backend.
    Unclassified identity still refuses admission.
    """
    if type(cap) is not int or cap <= 0:
        raise SystemExit("project_busy_cap must be a positive integer")
    occupied = 0
    for name, entry in data.items():
        if not isinstance(entry, dict):
            raise SystemExit(f"worker {name}: malformed registry identity")
        status = entry.get("status")
        if not isinstance(status, str) or (
            status not in {"idle", "busy", "retired"} and not status.startswith("error ")
        ):
            raise SystemExit(f"worker {name}: registry status unknown; admission refused")
        if status != "retired" and entry.get("backend") not in BACKENDS:
            raise SystemExit(f"worker {name}: backend identity unknown; admission refused")
        if entry.get("tree_unverified") is True:
            print(f"worker {name}: unverified owned tree occupies one slot", file=sys.stderr)
            occupied += 1
            continue
        states = [entry_process_state(entry, role)[1] for role in ("launcher", "worker")]
        if (
            UNKNOWN in states
            or entry.get("tree_unverified")
            or (status == "busy" and all(v == NO_PID for v in states))
        ):
            raise SystemExit(f"worker {name}: process identity unknown; admission refused")
        if ALIVE in states:
            occupied += 1
    occupied += interactive_slots()
    if occupied >= cap:
        raise SystemExit(f"project worker capacity reached ({occupied}/{cap}); admission refused")


class RegistryLock:
    """Exclusive registry lock: a file holding `<pid> <token>` of its owner.

    A lock whose owner is alive is never broken (on POSIX `rename` succeeds on an open file, so age alone would
    steal it from a stalled holder). The owner is alive only if its PID runs AND the process has the creation time
    recorded in the lock (`<pid> <token> <created>`): after a reboot an unrelated process may hold the old PID. A lock
    of a dead or reused owner is broken at once; one without a readable owner (a crash between create and write) is
    broken by age. A legacy lock (no creation time) whose PID runs is held only if the file was written after the
    system booted (a lock older than the boot cannot have a surviving owner); with no boot time known it is held.
    """

    token = ""

    def __enter__(self) -> RegistryLock:
        LOCK.parent.mkdir(parents=True, exist_ok=True)
        # Keep a stable inode locked while reclaiming old lock files. Without it two
        # reclaimers can temporarily remove a successor's lock and both enter.
        self.mutex = os.open(LOCK.with_suffix(".mutex"), os.O_CREAT | os.O_RDWR)
        try:
            for _ in range(600):
                if self.acquire_mutex():
                    return self.acquire_record()
                time.sleep(0.1)
            raise SystemExit(f"registry lock busy (owner {lock_owner()}): {LOCK}")
        except BaseException:
            os.close(self.mutex)
            raise

    def acquire_mutex(self) -> bool:
        try:
            if NATIVE_WINDOWS:
                import msvcrt

                msvcrt.locking(self.mutex, msvcrt.LK_NBLCK, 1)
            else:
                fcntl = importlib.import_module("fcntl")
                fcntl.flock(self.mutex, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EACCES):
                raise
            return False
        return True

    def acquire_record(self) -> RegistryLock:
        created = own_start(os.getpid())
        self.token = f"{os.getpid()} {uuid.uuid4().hex}" + (
            "" if created is None else f" {created!r}"
        )
        for _ in range(600):
            try:
                self.fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                self.break_stale()
                time.sleep(0.1)
                continue
            try:
                os.write(self.fd, self.token.encode("ascii"))
            except BaseException:
                os.close(self.fd)
                LOCK.unlink(missing_ok=True)
                raise
            return self
        raise SystemExit(f"registry lock busy (owner {lock_owner()}): {LOCK}")

    @staticmethod
    def break_stale() -> None:
        """Remove the lock of a dead owner or an ownerless lock past its configured grace. The file is moved aside
        first and compared with what was judged, so a lock another process created in between is put back."""
        grace = workflow_int("worker_ownerless_lock_grace_seconds")
        seen = lock_identity()
        if seen is None:
            return
        pid, token, ino, mtime_ns = seen
        if pid is not None:
            if lock_owner_holds(pid, token, mtime_ns):
                return
        elif time.time() - mtime_ns / 1e9 <= grace:
            return
        graveyard = LOCK.with_name(f"{LOCK.name}.stale-{os.getpid()}")
        try:
            os.replace(LOCK, graveyard)
        except OSError:
            return
        try:
            moved = os.stat(graveyard)
            if (moved.st_ino, moved.st_mtime_ns) != (ino, mtime_ns):
                # Not the lock that was judged: a fresh lock was created between the check and the move. Restore it
                # without clobbering a newer one (`link` fails when LOCK exists again).
                with contextlib.suppress(OSError):
                    os.link(graveyard, LOCK)
        finally:
            graveyard.unlink(missing_ok=True)

    def __exit__(self, *exc: object) -> None:
        try:
            os.close(self.fd)
            # The owner record remains compatible with older launchers and status readers.
            owner = lock_identity()
            if owner is not None and owner[1] == self.token:
                LOCK.unlink(missing_ok=True)
        finally:
            os.close(self.mutex)


def lock_identity() -> tuple[int | None, str, int, int] | None:
    """(owner pid or None, token, inode, mtime_ns) of the lock file, None when it does not exist."""
    try:
        info = LOCK.stat()
        text = LOCK.read_text(encoding="ascii", errors="replace").strip()
    except OSError:
        return None
    head = text.split(" ", 1)[0]
    return (
        (int(head) if head.isdigit() and int(head) > 0 else None),
        text,
        info.st_ino,
        info.st_mtime_ns,
    )


def lock_owner_holds(pid: int, token: str, mtime_ns: int) -> bool:
    """Whether the process named in a lock file still holds it: same PID and creation time, or (legacy lock without a
    time, or a damaged one) a running PID and a file not older than the system boot. Unreadable identity holds."""
    parts = token.split()
    recorded = None
    if len(parts) > 2:
        try:
            recorded = as_time(float(parts[2]))
        except ValueError:
            recorded = None
    state = process_state(pid, recorded)
    if state != UNKNOWN or recorded is not None:
        return state != GONE
    booted = boot_time()
    return booted is None or mtime_ns / 1e9 >= booted - PROCESS_TIME_TOLERANCE_SECONDS


def lock_owner() -> str:
    identity = lock_identity()
    return "unknown" if identity is None else f"pid {identity[0]}" if identity[0] else "no pid"


def load() -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for key, value in pairs:
            if key in values:
                raise ValueError("duplicate registry key")
            values[key] = value
        return values

    try:
        raw = REGISTRY.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError) as exc:
        raise SystemExit(f"registry unavailable: {type(exc).__name__}") from exc
    try:
        data = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise SystemExit(f"invalid worker registry: {exc}") from exc
    if not isinstance(data, dict):
        raise SystemExit("invalid worker registry: expected an object")
    return data


def save(data: dict[str, Any]) -> None:
    """Replace the registry atomically: hooks, `status` and the supervisor read it without the lock and must never see
    a truncated file."""
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY.with_name(f"{REGISTRY.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(tmp, REGISTRY)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(REPLACE_WAIT_SECONDS)


def child_env(ttl: str, autocompact_window: int | None = None) -> dict[str, str]:
    # The desktop host sets ANTHROPIC_BASE_URL for its own session; the CLI must use its own login.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith("ANTHROPIC") and k.upper() != "CLAUDE_CODE_PROMPT_CACHE_TTL"
    }
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Keep the cached prefix byte-identical across --resume turns (cache_check.py, 2026-10-10):
    # explicit TTL, no startup git snapshot (the worktree changes between turns), no auto
    # memory in the context. CLAUDE.md stays (workers need the rules; it does not change).
    # A cache write costs more than plain input (1h about 2x, 5m about 1.25x; a read about
    # 0.1x), so 1h pays only when a later turn or a long tool run reuses the prefix after
    # more than 5 minutes (user, 2026-10-10). Short one-shot jobs use the 5m default.
    if ttl == "1h":
        env["CLAUDE_CODE_PROMPT_CACHE_TTL"] = "1h"
    env["CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS"] = "1"
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    # Per-process only: the environment variable takes precedence over the user's autoCompactWindow setting (and over
    # an ambient value), and nothing is written to ~/.claude. Unset (None) leaves Claude Code's own window untouched.
    if autocompact_window is not None:
        env[AUTOCOMPACT_ENV] = str(autocompact_window)
    return env


def model_usage_summary(result_event: dict[str, Any]) -> dict[str, Any]:
    """Per-model tokens and list cost of one turn from the `result` event's `modelUsage`; advisor calls appear
    under the advisor's model (uncached input), so a pilot can compare them with the main model's share."""
    usage = result_event.get("modelUsage")
    if not isinstance(usage, dict):
        return {}
    keys = (
        "inputTokens",
        "outputTokens",
        "cacheReadInputTokens",
        "cacheCreationInputTokens",
        "costUSD",
    )
    return {
        str(model): {k: v.get(k) for k in keys} for model, v in usage.items() if isinstance(v, dict)
    }


CLI_RUNTIME = Path(__file__).resolve().parent / "cli_runtime.json"
# `claude --version` prints `x.y.z (Claude Code)`; the bare number is accepted too (protocol-bound grammar).
CLAUDE_VERSION_SUFFIXES = ("", " (Claude Code)")
CLAUDE_ENV_HOME = "CLAUDE_CONFIG_DIR"


def claude_runtime() -> dict[str, Any]:
    """The validated `claude` block of cli_runtime.json with `~` expanded once (the row stores absolute paths)."""
    module = sibling("cli_binary")
    try:
        cli = dict(module.load_runtime(CLI_RUNTIME, "claude"))
    except module.BinaryError as exc:
        raise SystemExit(f"cli_runtime.json: {exc}") from exc
    cli["install_dirs"] = module.expand_install_dirs(cli["install_dirs"])
    return cli


def claude_home_path(home: str) -> Path:
    """The Claude home as a path (never opened here): `default` is Claude's own `~/.claude`, anything else the
    configured path (`~` expanded, relative to the project root)."""
    if home == sibling("cli_binary").DEFAULT_HOME:
        return Path.home() / ".claude"
    path = Path(os.path.expanduser(home))
    return path if path.is_absolute() else ROOT / path


def claude_env(cli: dict[str, Any], ttl: str, autocompact_window: int | None) -> dict[str, str]:
    """`child_env` plus the home policy: an ambient CLAUDE_CONFIG_DIR never survives; `default` binds the child to the
    profile the launcher derived `~/.claude` from (refused when it differs), a path is exported."""
    module = sibling("cli_binary")
    env = child_env(ttl, autocompact_window)
    for key in [k for k in env if k.upper() == CLAUDE_ENV_HOME]:
        del env[key]
    home = claude_home_path(cli["home"])
    try:
        module.refuse_link_components(home)
        if cli["home"] == module.DEFAULT_HOME:
            module.refuse_home_divergence(env, Path.home())
    except module.BinaryError as exc:
        raise SystemExit(f"Claude home refused: {exc}") from exc
    if cli["home"] != module.DEFAULT_HOME:
        env[CLAUDE_ENV_HOME] = str(home)
    return env


def claude_identify(
    cli: dict[str, Any],
    cwd: Path,
    runner: Callable[..., Any] = subprocess.run,
    search_path: str | None = None,
    recorded: dict[str, Any] | None = None,
) -> dict[str, str]:
    """The Claude Code that would run now ({path, version, sha256}), after every binary check; a refusal exits.
    `recorded` (the stored identity, passed under `binary_change=refuse`) is compared to the hashed bytes before
    `--version` runs, so a replaced binary is never executed; `--version` runs in the project root."""
    module = sibling("cli_binary")
    env = claude_env(cli, "5m", None)
    try:
        found = module.identify(
            [cli["command"]],
            protected=[cwd, ROOT, ROOT / ".venv", JOBS],
            install_dirs=cli["install_dirs"],
            search_path=os.environ.get("PATH") if search_path is None else search_path,
            env=env,
            timeout=cli["check_timeout_seconds"],
            version_prefix="",
            version_suffixes=CLAUDE_VERSION_SUFFIXES,
            runner=runner,
            cwd=ROOT,
            expected=recorded,
        )
    except module.BinaryError as exc:
        raise SystemExit(f"Claude binary refused: {exc}") from exc
    if cli["version"] != module.INSTALLED_VERSION and found["version"] != cli["version"]:
        raise SystemExit(
            f"Claude binary refused: version pins {cli['version']} but the installed claude is "
            f'{found["version"]}; update cli_runtime.json or set "{module.INSTALLED_VERSION}"'
        )
    return {key: found[key] for key in ("path", "version", "sha256")}


def stored_claude_problem(entry: object) -> str | None:
    """Why a stored Claude row cannot run under decision 647 (None when it can); nothing is filled or rewritten."""
    module = sibling("cli_binary")
    if not isinstance(entry, dict):
        return "the worker row is not an object"
    cli, binary = entry.get("cli"), entry.get("binary")
    if not isinstance(cli, dict) or not isinstance(binary, dict):
        return "it was started before decision 647 and has no recorded CLI binary (`cli`, `binary`)"
    try:
        if set(cli) != set(module.RUNTIME_BLOCKS["claude"]):
            return "its stored `cli` block is incomplete or has unknown keys"
        owner = "stored cli"
        module.validate_command(owner, cli["command"])
        module.validate_version_policy(owner, cli["version"])
        module.validate_binary_change(owner, cli["binary_change"])
        module.validate_install_dirs(owner, cli["install_dirs"])
        if not isinstance(cli["home"], str) or not cli["home"].strip():
            return "its stored `cli.home` is empty"
        if type(cli["check_timeout_seconds"]) is not int or cli["check_timeout_seconds"] <= 0:
            return "its stored `cli.check_timeout_seconds` is not a positive integer"
        settle = cli["owned_exit_settle_milliseconds"]
        if type(settle) is not int or settle <= 0:
            return "its stored `cli.owned_exit_settle_milliseconds` is not a positive integer"
    except module.BinaryError as exc:
        return f"its stored `cli` block is invalid ({exc})"
    problem = module.recorded_binary_problem(binary)
    return f"its stored `binary` is invalid ({problem})" if problem else None


def claude_send_gate(name: str, entry: dict[str, Any]) -> None:
    """Before any `send` turn of a Claude worker: the row is current, the installed binary passes every check, and a
    changed binary (new path or hash) is refused (`refuse`) or recorded after the full re-verification (`reverify`)."""
    problem = stored_claude_problem(entry)
    if problem:
        raise SystemExit(f"worker {name}: {problem}; retire and restart it")
    guard_config()
    module = sibling("cli_binary")
    recorded = entry["binary"]
    if entry["cli"]["binary_change"] == "refuse":
        current = claude_identify(entry["cli"], Path(entry["cwd"]), recorded=recorded)
    else:
        current = claude_identify(entry["cli"], Path(entry["cwd"]))
    if module.same_binary(recorded, current):
        return
    if entry["cli"]["binary_change"] == "refuse":
        raise SystemExit(
            f"worker {name}: the claude binary changed since it started ({recorded['version']} "
            f"{recorded['sha256'][:12]} -> {current['version']} {current['sha256'][:12]}); "
            "retire and restart the worker (binary_change=refuse)"
        )
    update_entry(name, entry["session_id"], {"binary": current})
    entry["binary"] = current


def build_command(worker: dict[str, Any], message: str, resume: bool) -> list[str]:
    """The `claude -p` command line of one worker turn (the message is the last argument). The executable is the
    one recorded at start and verified for this turn; there is no bare name left for the OS to resolve."""
    binary = worker.get("binary")
    if not isinstance(binary, dict) or not isinstance(binary.get("path"), str):
        raise SystemExit("the worker has no recorded claude binary; retire and restart it")
    cmd = [
        binary["path"],
        "-p",
        "--model",
        model_id(worker["model"], "model"),
        "--effort",
        worker["effort"],
        "--tools",
        TOOLS,
        "--disallowedTools",
        DENIED_TOOLS,
        "--settings",
        json.dumps(
            hook_settings(
                {
                    **(worker.get("hooks") or {}),
                    "autocompact_window": worker.get("autocompact_window"),
                    "cwd": worker.get("cwd"),
                }
            )
        ),
        "--permission-mode",
        "dontAsk",
        "--add-dir",
        str(ROOT),
        "--output-format",
        "stream-json",
        "--verbose",
        "--exclude-dynamic-system-prompt-sections",
    ]
    if worker.get("mcp", "default") == "minimal":
        cmd += ["--strict-mcp-config", "--mcp-config", MINIMAL_MCP_CONFIG]
    advisor = worker.get("advisor")
    if advisor is not None:
        # Claude Code advisor tool (decision 266 pilot): the main model consults this model when it decides to.
        cmd += ["--advisor", model_id(advisor, "advisor")]
    cmd += ["--resume", worker["session_id"]] if resume else ["--session-id", worker["session_id"]]
    return [*cmd, message]


def context_of(usage: dict[str, Any]) -> int | None:
    """Context size of one API call: uncached input plus cache reads plus cache writes; None for malformed counts."""
    try:
        return sum(
            int(usage.get(k) or 0)
            for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        )
    except (TypeError, ValueError, OverflowError):
        return None


def stream_events(text: str) -> Iterator[dict[str, Any]]:
    """JSON objects of a stream log, oldest first. Splits on LF only (`str.splitlines` also breaks a line at U+2028,
    U+0085 and form feed, which a JSON line may hold raw) and skips damaged or non-object lines."""
    for line in text.split("\n"):
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(event, dict):
            yield event


def assistant_usage(event: dict[str, Any]) -> dict[str, Any] | None:
    message = event.get("message")
    if event.get("type") != "assistant" or not isinstance(message, dict):
        return None
    usage = message.get("usage")
    return usage if isinstance(usage, dict) else None


def as_pid(value: object) -> int | None:
    """A recorded PID, or None when absent or damaged."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        pid = int(value)
    except ValueError:
        return None
    return pid if _valid_pid(pid) else None


def is_link(path: Path) -> bool:
    return path.is_symlink() or os.path.isjunction(path)


def remove_entry(
    path: Path, action: Callable[[], None], removed: list[Path], failed: list[str]
) -> bool:
    """Run one removal; an OSError (e.g. a read-only file) is recorded in `failed` and the purge goes on.
    Permissions and read-only flags are never changed."""
    try:
        action()
    except OSError as exc:
        failed.append(f"{path}: {exc.__class__.__name__}: {exc}")
        return False
    removed.append(path)
    return True


def remove_tree_no_follow(path: Path, removed: list[Path], failed: list[str]) -> bool:
    """Delete a directory tree; a nested link or junction is removed itself, its target is never entered.
    Failures are collected in `failed`; a directory with a failed child is kept. True when `path` is gone."""
    try:
        with os.scandir(path) as it:
            children = [Path(e.path) for e in it]
    except OSError as exc:
        failed.append(f"{path}: {exc.__class__.__name__}: {exc}")
        return False
    clean = True
    for child in children:
        if is_link(child):
            # a junction is dropped as a directory entry, its target stays
            ok = remove_entry(
                child, child.unlink if child.is_symlink() else child.rmdir, removed, failed
            )
        elif child.is_dir():
            ok = remove_tree_no_follow(child, removed, failed)
        else:
            ok = remove_entry(child, child.unlink, removed, failed)
        clean = clean and ok
    return clean and remove_entry(path, path.rmdir, removed, failed)


def project_slug(path: Path) -> str:
    """Claude Code's project folder name for a working directory: every non-alphanumeric character becomes `-`."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def protected_project_slugs() -> set[str]:
    """Folders of the main repository (the PM session lives there); a worktree of it maps back to its main root."""
    roots = [ROOT]
    if ROOT.parent.name == "worktrees" and ROOT.parent.parent.name == ".tmp":
        roots.append(ROOT.parents[2])
    return {project_slug(r).lower() for r in roots}


def purge_transcript(
    session_id: str, projects: Path | None = None, failed: list[str] | None = None
) -> list[Path]:
    """Delete the Claude transcript `<session_id>.jsonl` of a retired worker, its `<session_id>/` directory
    (tool results, subagents) and then its project folder when that is empty (decision 501).

    Fail closed: the id must be a canonical lowercase UUID; only a regular file or a real directory (no link)
    directly inside one project folder of `projects` is removed, and links inside the directory are never
    followed. The project folder of the main repository and `memory/` stay. Turn logs under `.tmp/cli-jobs`
    (cache_check.py input) stay. Returns every removed path; an entry that cannot be removed does not stop the
    purge and is appended to `failed` (the caller reports it).
    """
    failed = failed if failed is not None else []
    try:
        canonical = str(uuid.UUID(session_id))
    except (ValueError, TypeError, AttributeError):
        canonical = ""
    if not session_id or canonical != session_id:
        raise SystemExit(f"session id {session_id!r} is not a canonical UUID; nothing deleted")
    base = (projects if projects is not None else claude_projects()).resolve()
    removed: list[Path] = []
    protected = protected_project_slugs()
    for folder in sorted(p for p in base.glob("*") if p.is_dir() and not is_link(p)):
        if folder.resolve().parent != base:
            continue
        before = len(removed)
        log = folder / f"{canonical}.jsonl"
        if log.is_file() and not is_link(log):
            remove_entry(log.resolve(), log.unlink, removed, failed)
        session_dir = folder / canonical
        if session_dir.is_dir() and not is_link(session_dir):
            remove_tree_no_follow(session_dir, removed, failed)
        if (
            len(removed) > before
            and folder.name.lower() not in protected
            and folder.name != "memory"
            and not any(folder.iterdir())
        ):
            remove_entry(folder, folder.rmdir, removed, failed)
    return removed


def live_processes(entry: dict[str, Any]) -> list[str]:
    """Recorded processes of a worker entry that still run: its launcher and its `claude` child (which outlives a
    launcher that was killed without its process tree)."""
    return recorded_processes(entry, ALIVE)


def recorded_processes(entry: dict[str, Any], state: str) -> list[str]:
    found = []
    for role in ("launcher", "worker"):
        pid, got = entry_process_state(entry, role)
        if got == state and (pid is not None or state == UNKNOWN):
            found.append(f"{role}_pid {pid if pid is not None else 'malformed'}")
    return found


TREE_RECEIPT_SCHEMA = "agy-tree-owner/1"  # Artifact-bound: OwnedTree.record() schema.
# Artifact-bound: the OwnedTree.record() states of an owned tree whose exit was never
# proven; `closed` (proven, then unlinked) and the Agy `gated` state are excluded.
RECOVERABLE_RECEIPT_STATES = frozenset({"assigned", "running", "exit-unverified", "close-failed"})
# Protocol-bound: the registry `backend` discriminator selects the turn path. Only the
# Claude path leaves the owned tree as its sole unfinished obligation; a native path also
# leaves its worktree lease, post-turn ACL check and scratch cleanup, which no row field
# records as done, so a lease lock's absence cannot stand in for this (`recover_tree`).
TREE_ONLY_BACKEND = "claude"


# Protocol-bound: the native turn paths (every registered backend but the tree-only one).
NATIVE_TREE_BACKENDS = tuple(b for b in BACKENDS if b != TREE_ONLY_BACKEND)
NATIVE_UNFINISHED = (
    "a native row also left its worktree lease, post-turn ACL check and scratch cleanup unfinished"
)


NO_LEASE_REASON = (
    "no retained worktree lease exists, so the unfinished turn-end work cannot be shown done; "
    "there is no tool path: the PM inspects the worktree permissions and scratch by hand and "
    "the user decides the registry fix"
)


def native_refusal(reason: str) -> str:
    return f"recover-tree refused: {NATIVE_UNFINISHED}; {reason}"


def native_binding(entry: dict[str, Any]) -> tuple[Path, Path, Any]:
    """(project root, worktree, ACL policy) a stored native row names, or a refusal.

    The row's own validated configuration is the only source: no path, policy or
    backend is assumed here, and a row bound to another project root is not ours.
    """
    backend = entry.get("backend")
    try:
        # Protocol-bound: the registry backend discriminators, selected explicitly.
        if backend not in NATIVE_TREE_BACKENDS:
            raise ValueError("backend has no native binding")
        if backend == "codex":
            cx: Any = entry.get("codex")
            problem = sibling("codex_backend").stored_codex_problem(cx)
            if problem:
                raise ValueError(problem)
            root, policy = Path(cx["project_root"]), cx["acl"]
        elif backend == "agy":
            ax = sibling("agy_backend").require_worker(entry)
            root, policy = Path(ax["root"]), ax["config"]["runtime"]["acl"]
        else:
            raise ValueError("native backend not handled")
        cwd = entry["cwd"]
        if not isinstance(cwd, str) or not cwd:
            raise ValueError("no worktree recorded")
        if any(sibling("worktree_acl").native.is_unc(str(p)) for p in (root, cwd)):
            raise ValueError("UNC path refused before metadata")
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise SystemExit(native_refusal(f"stored native binding unusable ({exc})")) from exc
    if os.path.normcase(str(root.resolve())) != os.path.normcase(str(ROOT.resolve())):
        raise SystemExit(native_refusal("the row is bound to another project root"))
    return root, Path(cwd), policy


def require_exclusive_worktree(data: dict[str, Any], name: str, cwd: Path) -> None:
    """Refuse while any other non-retired row names the same canonical worktree."""
    here = os.path.normcase(str(cwd.resolve()))
    for other, row in data.items():
        if other == name:
            continue
        if not isinstance(row, dict):
            raise SystemExit(native_refusal(f"worker {other}: malformed registry identity"))
        if row.get("status") == "retired" or not isinstance(row.get("cwd"), str):
            continue
        if os.path.normcase(str(Path(row["cwd"]).resolve())) == here:
            raise SystemExit(native_refusal(f"worktree is shared by worker {other}"))


def tree_evidence(name: str, entry: dict[str, Any]) -> tuple[Any, Any, Path, dict[str, Any]]:
    """Gone launcher and worker identities plus a receipt binding this row, or a refusal."""
    launcher_pid, launcher = entry_process_state(entry, "launcher")
    if as_time(entry.get("launcher_created")) is None or launcher != GONE:
        raise SystemExit(f"recover-tree refused: launcher identity is {launcher}, not gone")
    worker_pid, worker = entry_process_state(entry, "worker")
    if worker not in {GONE, NO_PID}:
        raise SystemExit(f"recover-tree refused: worker identity is {worker}")
    raw = entry.get("tree_owner")
    receipt = Path(raw) if isinstance(raw, str) and raw else None
    owner_dir = (JOBS / name).resolve()
    if (
        receipt is None
        or receipt.is_symlink()
        or not receipt.is_file()
        or receipt.resolve().parent != owner_dir
    ):
        raise SystemExit(
            "recover-tree refused: tree-owner receipt missing or outside the job directory"
        )
    try:
        body = json.loads(receipt.read_text(encoding="utf8"))
    except (OSError, ValueError) as exc:
        raise SystemExit("recover-tree refused: tree-owner receipt unreadable") from exc
    if (
        not isinstance(body, dict)
        or body.get("schema") != TREE_RECEIPT_SCHEMA
        # Process-state probes above are host-local: a receipt from another platform binds nothing here.
        or body.get("platform") != PLATFORM
        or body.get("worker") != entry.get("session_id")
        or body.get("host_pid") != launcher_pid
        or body.get("pid") != worker_pid
        # The receipt's `created` is the value on_spawn recorded as `worker_created`.
        or body.get("created") != entry.get("worker_created")
        or body.get("state") not in RECOVERABLE_RECEIPT_STATES
    ):
        raise SystemExit(
            "recover-tree refused: receipt does not bind this row's session and processes"
        )
    return launcher_pid, worker_pid, receipt, body


def recover_tree(name: str, worktree_only: bool = False) -> int:
    """Release a row left `tree_unverified`, on mechanical evidence only.

    The launcher created the job unnamed and non-inheritable and never duplicated
    its handle, so when the recorded launcher identity (pid plus creation time) is
    gone its only job handle is closed and kill-on-close ended every member. The
    worker leader must be gone too, and the tree-owner receipt must bind this row's
    session and processes. Any other state refuses and changes nothing. The row
    keeps its error status: the turn was never validated, so it is retired, not
    resumed.

    A native (Codex, Agy) row also left its worktree lease, post-turn ACL check and
    scratch cleanup unfinished. Phase A releases the row (and its slot) once the
    retained lease names the recorded launcher; phase B (`release_worktree`)
    releases the worktree itself only after the ACL check and the scratch cleanup
    both pass, and `worktree_only` reruns it alone on a row that phase A recovered.
    """
    if worktree_only:
        return release_worktree(name)
    held = load().get(name)
    if isinstance(held, dict) and "lease_retained" in held and not held.get("tree_unverified"):
        return release_retained_turn(name)
    with RegistryLock():
        data = load()
        entry = data.get(name)
        if not isinstance(entry, dict) or entry.get("tree_unverified") is not True:
            hint = (
                f"; its worktree is quarantined, run `recover-tree --name {name} --worktree-only`"
                if isinstance(entry, dict) and entry.get("worktree_quarantined") is True
                else ""
            )
            raise SystemExit(f"recover-tree: worker {name} has no unverified owned tree{hint}")
        backend = entry.get("backend")
        native = backend in NATIVE_TREE_BACKENDS
        if backend != TREE_ONLY_BACKEND and not native:
            raise SystemExit(native_refusal("its backend is not recoverable"))
        target = None
        if native:
            _root, cwd, policy = native_binding(entry)
            require_exclusive_worktree(data, name, cwd)
        launcher_pid, worker_pid, receipt, body = tree_evidence(name, entry)
        if native:
            acl = sibling("worktree_acl")
            try:
                target = acl.lease_target(ROOT, cwd, policy)
                holder = acl.retained_lease_owner(target)
            except FileNotFoundError as exc:
                # No lease, so no record that the post-turn ACL check and scratch cleanup ever ran.
                raise SystemExit(native_refusal(NO_LEASE_REASON)) from exc
            except (OSError, ValueError) as exc:
                raise SystemExit(
                    native_refusal(f"retained worktree lease unusable ({exc})")
                ) from exc
            if holder != str(launcher_pid):
                raise SystemExit(
                    native_refusal("the retained worktree lease names another launcher")
                )
        entry["tree_recovered"] = {
            "at": now(),
            "launcher": [launcher_pid, entry.get("launcher_created")],
            "worker": [worker_pid, entry.get("worker_created")],
            "receipt": str(receipt),
            "receipt_state": body["state"],
        }
        if target is not None:
            entry["tree_recovered"].update(
                session=entry.get("session_id"), platform=PLATFORM, lease=str(target)
            )
            # The lease stays until phase B proves the ACL check and the scratch cleanup.
            entry["worktree_quarantined"] = True
        for key in (*PROCESS_KEYS, "tree_owner", "tree_unverified", "tree_stop_error"):
            entry.pop(key, None)
        save(data)
    try:
        receipt.unlink()
    except OSError as exc:
        # The row is already released; a stale receipt is inert because the row no longer names it.
        print(f"warning: recovered {name} but could not remove {receipt}: {exc}", file=sys.stderr)
    if target is not None:
        print(f"worker {name}: owned tree released; releasing its worktree lease next")
        return release_worktree(name)
    print(
        f"worker {name}: owned tree released on gone launcher and worker identities; retire it next"
    )
    return 0


def native_scratch_leftovers(entry: dict[str, Any]) -> list[str]:
    """Entries the owned, marked scratch cleanup could not remove; empty only when none remain."""
    if entry["backend"] == "codex":
        return clean_scratch(entry["codex"], str(entry["cwd"]))
    if entry.get("backend") != "agy":
        raise ValueError("backend has no native scratch cleanup")
    backend = sibling("agy_backend")
    backend.clean_scratch(entry)
    scratch = Path(backend.require_worker(entry)["scratch"])
    return [f"{scratch}: still present"] if scratch.exists() or is_link(scratch) else []


def worktree_blocked(name: str, cwd: Path, stage: str, why: object) -> int:
    print(
        f"worker {name}: row released, but worktree {cwd} stays quarantined with its lease kept: "
        f"{stage} did not pass ({why}). Nothing was retried or elevated. User-only fix: reset the "
        f"permissions of that folder tree as its owner or an administrator outside this tool, then "
        f"run `recover-tree --name {name} --worktree-only`.",
        file=sys.stderr,
    )
    return 1


def require_recovery_integrity(entry: dict[str, Any], root: Path, cwd: Path, policy: Any) -> None:
    if entry["backend"] != "agy":
        return
    integrity = sibling("worktree_integrity")
    integrity.require_usable(root, cwd, policy)
    backend = sibling("agy_backend")
    ax = backend.require_worker(entry)
    runtime = ax["config"]["runtime"]
    if backend.integrity_enabled(runtime, ax["executable"]["sha256"]):
        violation = entry.get("agy_hook_violation")
        if type(violation) is not bool:
            raise ValueError("unknown agy hook violation state; PM disposition required")
        reason = integrity.check(root, cwd, runtime, hook_violation=violation)
        if reason is not None:
            raise ValueError(f"worktree integrity refused: {reason}")


def release_worktree(name: str) -> int:
    """Phase B: with the retained lease still held, run the post-turn ACL check and the owned
    scratch cleanup; only when both pass, unlink the exact lease and clear the quarantine.

    Long work runs outside the registry lock (the lease file already isolates the worktree and
    this never calls `lease`, so the lease-then-registry order cannot invert).
    """
    acl = sibling("worktree_acl")
    with RegistryLock():
        data = load()
        entry = data.get(name)
        recovered = entry.get("tree_recovered") if isinstance(entry, dict) else None
        if (
            not isinstance(entry, dict)
            or entry.get("worktree_quarantined") is not True
            or not isinstance(recovered, dict)
            or entry.get("tree_unverified")
        ):
            raise SystemExit(f"recover-tree: worker {name} has no quarantined worktree")
        if entry.get("backend") not in NATIVE_TREE_BACKENDS:
            raise SystemExit(native_refusal("its backend is not recoverable"))
        launcher = recovered.get("launcher")
        owner = launcher[0] if isinstance(launcher, list) and launcher else None
        if (
            recovered.get("platform") != PLATFORM
            or recovered.get("session") != entry.get("session_id")
            or as_pid(owner) is None
        ):
            raise SystemExit(native_refusal("the recorded recovery does not bind this row"))
        root, cwd, policy = native_binding(entry)
        require_exclusive_worktree(data, name, cwd)
        try:
            target = acl.lease_target(ROOT, cwd, policy)
        except (OSError, ValueError) as exc:
            raise SystemExit(native_refusal(f"retained worktree lease unusable ({exc})")) from exc
        if recovered.get("lease") != str(target):
            raise SystemExit(native_refusal("the recorded worktree lease is not this worktree's"))
        try:
            holder = acl.retained_lease_owner(target)
        except FileNotFoundError as exc:
            # A lease removed by hand after a failed ACL check or scratch cleanup looks the same as
            # one unlinked after both passed: absence proves nothing, so nothing is cleared.
            raise SystemExit(native_refusal(NO_LEASE_REASON)) from exc
        except (OSError, ValueError) as exc:
            raise SystemExit(native_refusal(f"retained worktree lease unusable ({exc})")) from exc
        if holder != str(owner):
            raise SystemExit(native_refusal("the retained worktree lease names another launcher"))
        snapshot = copy.deepcopy(entry)
    if snapshot.get("backend") == "codex":
        backend = sibling("codex_backend")
        try:
            # The retained lease names the recorded launcher, which phase A proved gone.
            backend.purge_unreadable(snapshot, root, owner_pid=as_pid(owner))
        except backend.purge_module().PurgeRefusedError as exc:
            return worktree_blocked(name, cwd, "the unreadable scratch purge", exc)
    try:
        require_recovery_integrity(snapshot, root, cwd, policy)
    except (OSError, ValueError) as exc:
        return worktree_blocked(name, cwd, "the worktree integrity check", exc)
    try:
        acl.check(root, cwd, policy, after=True)
    except (OSError, ValueError) as exc:
        return worktree_blocked(name, cwd, "the post-turn ACL check", exc)
    try:
        leftovers = native_scratch_leftovers(snapshot)
    except (OSError, ValueError) as exc:
        return worktree_blocked(name, cwd, "the scratch cleanup", exc)
    if leftovers:
        return worktree_blocked(name, cwd, "the scratch cleanup", "; ".join(leftovers))
    with RegistryLock():
        data = load()
        if data.get(name) != snapshot:
            raise SystemExit(
                native_refusal("registry entry changed during recovery; the lease is kept")
            )
        try:
            acl.release_retained_lease(target, owner)
        except (OSError, ValueError) as exc:
            return worktree_blocked(name, cwd, "the lease release", exc)
        current = data[name]
        current.pop("worktree_quarantined")
        current["tree_recovered"]["worktree_released_at"] = now()
        save(data)
    print(
        f"worker {name}: worktree lease released after the ACL check and scratch cleanup; retire it next"
    )
    return 0


def release_retained_turn(name: str) -> int:
    """Release the lease an Agy turn kept after a CLEAN owned-tree exit (a link finding or ACL residue).

    Mechanical evidence only: the marker binds this row's session, platform, lease file and owner; the lease
    file still names that owner; the owner process (pid plus creation time) is gone; every recorded reason is
    proven again (fresh link scan, `acl.check(after=True)`); the owned scratch is gone. Every refusal
    before the scratch cleanup changes nothing; a later one (registry changed, release failed) keeps the
    lease and the marker, but the owned scratch is already removed, as in phase B. The row keeps its status: the turn was never validated, so it is retired.
    """
    acl, backend, tc = sibling("worktree_acl"), sibling("agy_backend"), sibling("agy_turn_check")
    with RegistryLock():
        entry = load().get(name)
        marker = entry.get("lease_retained") if isinstance(entry, dict) else None
        if (
            not isinstance(entry, dict)
            or not isinstance(marker, dict)
            or entry.get("backend") != "agy"
            or entry.get("tree_unverified")
            or entry.get("worktree_quarantined")
        ):
            raise SystemExit(f"recover-tree: worker {name} has no retained worktree lease marker")
        reasons = marker.get("reasons")
        owner = as_pid(marker.get("owner"))
        if (
            not isinstance(reasons, list)
            or not reasons
            or any(r not in LEASE_REASONS for r in reasons)
            or marker.get("platform") != sys.platform
            or marker.get("session") != entry.get("session_id")
            or owner is None
        ):
            raise SystemExit(native_refusal("the retained-lease marker does not bind this row"))
        root, cwd, policy = native_binding(entry)
        require_exclusive_worktree(load(), name, cwd)
        try:
            target = acl.lease_target(ROOT, cwd, policy)
        except (OSError, ValueError) as exc:
            raise SystemExit(native_refusal(f"retained worktree lease unusable ({exc})")) from exc
        if marker.get("lease") != str(target):
            raise SystemExit(native_refusal("the recorded worktree lease is not this worktree's"))
        try:
            holder = acl.retained_lease_owner(target)
        except FileNotFoundError as exc:
            raise SystemExit(native_refusal(NO_LEASE_REASON)) from exc
        except (OSError, ValueError) as exc:
            raise SystemExit(native_refusal(f"retained worktree lease unusable ({exc})")) from exc
        if holder != str(owner):
            raise SystemExit(native_refusal("the retained worktree lease names another launcher"))
        # Without a recorded creation time a running process of that pid cannot be told from the owner: alive.
        alive = process_state(owner, as_time(marker.get("owner_created")), lambda _started: ALIVE)
        if alive != GONE:
            raise SystemExit(
                native_refusal(f"the lease owner process {owner} is {alive}, not gone")
            )
        snapshot = copy.deepcopy(entry)
        ax = backend.require_worker(entry)
        rt = ax["config"]["runtime"]
    check = rt["turn_check"]
    tc.configure_head(check["head_reason_chars"], check["head_item_chars"], check["head_items"])
    if "links" in reasons:
        found = tc.link_scan(cwd, check["link_scan_max_entries"])
        if found:
            raise SystemExit(native_refusal(not_plain_message(tc, found)))
    try:
        require_recovery_integrity(snapshot, root, cwd, policy)
    except (OSError, ValueError) as exc:
        raise SystemExit(
            native_refusal(f"the worktree integrity check did not pass ({exc})")
        ) from exc
    if "acl" in reasons:
        try:
            acl.check(root, cwd, policy, after=True)
        except (OSError, ValueError) as exc:
            raise SystemExit(
                native_refusal(f"the post-turn ACL check did not pass ({exc})")
            ) from exc
    try:
        leftovers = native_scratch_leftovers(snapshot)
    except (OSError, ValueError) as exc:
        raise SystemExit(native_refusal(f"the scratch cleanup did not pass ({exc})")) from exc
    if leftovers:
        raise SystemExit(native_refusal("scratch cleanup: " + "; ".join(leftovers)))
    with RegistryLock():
        data = load()
        if data.get(name) != snapshot:
            raise SystemExit(
                native_refusal("registry entry changed during recovery; the lease is kept")
            )
        try:
            acl.release_retained_lease(target, owner)
        except (OSError, ValueError) as exc:
            raise SystemExit(native_refusal(f"the lease release failed ({exc})")) from exc
        data[name].pop("lease_retained")
        data[name]["lease_retained_released_at"] = now()
        save(data)
    print(
        f"worker {name}: retained worktree lease released after {' and '.join(reasons)} re-proved "
        "clean and the lease owner gone; retire it next"
    )
    return 0


def unverifiable_message(name: str, found: list[str]) -> str:
    """The refusal for recorded PIDs that cannot be matched to a process (legacy entry, PID possibly reused)."""
    return (
        f"worker {name}: process identity unknown ({', '.join(found)}); inspect ownership before "
        f"running `retire --name {name} --force`"
    )


def next_log_number(job_dir: Path, turns: int) -> int:
    """First unused log number: a worker name started again after `retire` must not overwrite its predecessor's logs."""
    used = [int(p.stem) for p in job_dir.glob("[0-9][0-9][0-9].jsonl")]
    return max(turns, max(used, default=0)) + 1


def live_log(log: Path) -> dict[str, Any]:
    """Size, idle time and current context of a running worker, read from the log file itself.

    Directory listings of a file another process is writing show size 0 and a stale time on Windows; an open handle
    (`fstat`, `seek`) is exact. Reads backwards until the latest valid usage or the start.
    """
    chunk_bytes = workflow_int("worker_log_read_chunk_bytes")
    reverse_lines = sibling("workflow_log").reverse_lf_lines
    tokens = None
    try:
        with log.open("rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            mtime = os.fstat(fh.fileno()).st_mtime
            for line in reverse_lines(fh, size, chunk_bytes):
                event = next(stream_events(line.decode("utf-8", errors="replace")), None)
                usage = assistant_usage(event) if event is not None else None
                tokens = context_of(usage) if usage is not None else None
                if tokens is not None:
                    break
    except OSError:
        return {}
    return {
        "log": log.name,
        "log_bytes": size,
        "log_idle_minutes": round(max(0.0, time.time() - mtime) / 60, 1),
        "live_context_tokens": tokens,
    }


def update_entry(
    name: str, session_id: str, changes: dict[str, Any], drop: tuple[str, ...] = ()
) -> bool:
    """Update a registry entry only while it still belongs to this session (it may have been retired and restarted)."""
    with RegistryLock():
        data = load()
        entry = data.get(name)
        if not isinstance(entry, dict) or entry.get("session_id") != session_id:
            return False
        entry.update(changes)
        for key in drop:
            entry.pop(key, None)
        save(data)
    return True


def mark_error(name: str, status: str, session_id: str) -> None:
    update_entry(name, session_id, {"status": status}, drop=PROCESS_KEYS)


def status_rows(include_retired: bool) -> list[dict[str, Any]]:
    rows = []
    for name, w in load().items():
        if w.get("status") == "retired" and not include_retired:
            continue
        if w.get("backend") == "codex" and w.get("status") != "retired":
            sibling("codex_backend").require_worker(w)
        if w.get("backend") == "agy" and w.get("status") != "retired":
            sibling("agy_backend").require_worker(w)
        row: dict[str, Any] = {
            "name": name,
            "backend": w.get("backend", "unknown"),
            "model": w.get("model"),
            "effort": w.get("effort"),
            "advisor": w.get("advisor"),
            "status": w.get("status"),
            "context_tokens": w.get("context_tokens"),
            "window": w.get(
                "autocompact_window", "unset"
            ),  # unset: registered before the flag; null: off
            "turns": w.get("turns", 0),
            "label": w.get("label"),
            "profile": w.get("profile"),
            "last_used": w.get("last_used"),
        }
        if w.get("status") == "busy":
            # `*_alive` is True/False only when the identity is proven either way; None is "no PID" or "unknown"
            # (see `*_state`, which tells them apart).
            for role in ("launcher", "worker"):
                pid, state = entry_process_state(w, role)
                row[f"{role}_pid"] = pid
                row[f"{role}_state"] = state
                row[f"{role}_alive"] = {ALIVE: True, GONE: False}.get(state)
            row["current_log"] = w.get("current_log")
            if w.get("current_log"):
                row.update(live_log(JOBS / name / w["current_log"]))
        rows.append(row)
    return rows


def format_row(row: dict[str, Any]) -> str:
    idle = ""
    if row["last_used"] and row["status"] == "idle":
        elapsed = dt.datetime.now() - dt.datetime.fromisoformat(row["last_used"])
        idle = f"idle {int(elapsed.total_seconds() // 60)} min"
    window = "off" if row["window"] is None else row["window"]
    context = row["context_tokens"]
    live = ""
    if row["status"] == "busy":
        if row.get("live_context_tokens") is not None:
            context = f"{row['live_context_tokens']}(live)"
        names = {ALIVE: "alive", GONE: "DEAD", UNKNOWN: "unknown", NO_PID: "unknown"}
        live = f" launcher={names[row.get('launcher_state', NO_PID)]}"
        if row.get("worker_state", NO_PID) != NO_PID:
            live += f" worker={names[row['worker_state']]}"
        if "log" in row:
            live = (
                f" log={row['log']} {row['log_bytes'] // 1024}KB "
                f"active {row['log_idle_minutes']} min ago" + live
            )
    return (
        f"{row['name']}: {str(row['backend']) + ':' if row.get('backend') in {'codex', 'agy'} else ''}{row['model']}/{row['effort']}"
        f"{'+advisor:' + row['advisor'] if row.get('advisor') else ''} {row['status']} {idle} ctx={context} "
        f"window={window} turns={row['turns']} task={row['label']}"
        f"{' profile=' + row['profile'] if row.get('profile') else ''}{live}"
    )


def launch_turn(
    name: str,
    worker: dict[str, Any],
    cmd: list[str],
    env: dict[str, str],
    log: Path,
    timeout_minutes: float,
    stdin_file: Path | None = None,
    stderr_file: Path | None = None,
    shutdown_timeout_seconds: int | None = None,
) -> int:
    """Run one worker turn's process, its output in `log`; returns the exit code (-9 after a timeout kill).

    The recorded PID and creation time make `send` refuse while the child runs, even if this launcher is killed;
    a timeout or an interrupted launcher stops the child's whole process tree (sandbox children included)."""
    if worker.get("backend") == "agy":
        return launch_agy_process(name, worker, cmd, env, log, timeout_minutes, stderr_file)
    if worker.get("backend") == "codex":
        if cmd[: len(worker["codex"]["command"])] != worker["codex"]["command"]:
            raise ValueError("host command differs from qualified executable")
        sibling("codex_backend").executable_identity(worker["codex"])
    if NATIVE_WINDOWS:
        return launch_windows_process(
            name,
            worker,
            cmd,
            env,
            log,
            timeout_minutes,
            stdin_file,
            stderr_file,
            shutdown_timeout_seconds,
        )
    try:
        with log.open("w", encoding="utf-8") as out, contextlib.ExitStack() as stack:
            stdin = stack.enter_context(stdin_file.open("rb")) if stdin_file else subprocess.DEVNULL
            errors = (
                stack.enter_context(stderr_file.open("w", encoding="utf-8"))
                if stderr_file
                else subprocess.STDOUT
            )
            proc = subprocess.Popen(
                cmd,
                # Worker CLI cwd is session context (Codex resume has no -C here).
                # Native authority queries use their separate fixed host cwd.
                cwd=worker["cwd"],
                env=env,
                stdout=out,
                stderr=errors,
                stdin=stdin,
                start_new_session=True,
            )
            created = None
            worker["_owned_process_exit"] = False
            try:
                created = own_start(proc.pid)
                recorded: dict[str, Any] = {"worker_pid": proc.pid}
                if created is not None:
                    recorded["worker_created"] = created
                update_entry(name, worker["session_id"], recorded)
                rc = proc.wait(timeout=timeout_minutes * 60)
                worker["_owned_process_exit"] = True
            except subprocess.TimeoutExpired:
                stop_worker(
                    proc, created
                )  # only this worker's own process, verified by creation time
                if shutdown_timeout_seconds is not None:
                    proc.wait(timeout=shutdown_timeout_seconds)
                    worker["_owned_process_exit"] = True
                rc = -9
            except BaseException:
                stop_worker(
                    proc, created
                )  # interrupted launcher: never leave the worker running unsupervised
                if shutdown_timeout_seconds is not None:
                    proc.wait(timeout=shutdown_timeout_seconds)
                    worker["_owned_process_exit"] = True
                raise
    except BaseException as exc:
        # A launcher that dies here (missing executable, Ctrl-C) must not leave the worker `busy` forever.
        mark_error(name, f"error {type(exc).__name__}", worker["session_id"])
        raise
    return rc


def launch_windows_process(
    name: str,
    worker: dict[str, Any],
    cmd: list[str],
    env: dict[str, str],
    log: Path,
    timeout_minutes: float,
    stdin_file: Path | None,
    stderr_file: Path | None,
    shutdown_timeout_seconds: int | None,
) -> int:
    """Own native startup as well as all descendants; no parent-only exit attestation."""
    owner = sibling("owned_process_tree")
    # Backend profile value (no default; refused before any spawn when absent): how long a natural exit waits for
    # the hidden console host to leave the job before a member counts as an outliving descendant.
    settle_milliseconds = (worker["codex"] if worker.get("backend") == "codex" else worker["cli"])[
        "owned_exit_settle_milliseconds"
    ]
    cleanup_seconds = (
        shutdown_timeout_seconds
        if shutdown_timeout_seconds is not None
        else worker["codex"]["check_timeout_seconds"]
        if worker.get("backend") == "codex"
        else timeout_minutes * 60
    )
    tree = owner.factory(
        worker,
        log.parent,
        Path(sys.executable),
        Path(__file__),
        lambda pid, created: process_state(pid, created) == ALIVE,
    )
    rc, natural = -1, False

    def on_spawn(proc: Any, receipt: Path) -> float | None:
        created = own_start(proc.pid)
        fields: dict[str, Any] = {
            "worker_pid": proc.pid,
            "tree_owner": str(receipt),
            "tree_unverified": True,
        }
        if created is not None:
            fields["worker_created"] = created
        worker.update(fields)
        proc._owned_stop = lambda: None if tree.empty else tree.finish(cleanup_seconds, None, False)
        if not update_entry(name, worker["session_id"], fields):
            raise owner.TreeError("registry binding changed before native process release")
        return created

    try:
        with log.open("w", encoding="utf8") as out, contextlib.ExitStack() as stack:
            stdin = stack.enter_context(stdin_file.open("rb")) if stdin_file else subprocess.DEVNULL
            errors = (
                stack.enter_context(stderr_file.open("w", encoding="utf8"))
                if stderr_file
                else subprocess.STDOUT
            )
            try:
                tree.start_direct(
                    cmd,
                    {
                        "cwd": worker["cwd"],
                        "env": env,
                        "stdout": out,
                        "stderr": errors,
                        "stdin": stdin,
                    },
                    on_spawn,
                    popen=subprocess.Popen,
                    cleanup_timeout_seconds=cleanup_seconds,
                )
                rc = tree.proc.wait(timeout=timeout_minutes * 60)
                natural = True
            except subprocess.TimeoutExpired:
                rc = -9
                stop_worker(tree.proc, tree.created)
            finally:
                leaked = (
                    False
                    if tree.empty
                    else tree.finish(cleanup_seconds, None, natural, settle_milliseconds)
                )
                if leaked:
                    raise owner.TreeError(
                        "owned descendants outlived the worker; turn is incomplete"
                    )
        update_entry(
            name,
            worker["session_id"],
            {},
            drop=(*PROCESS_KEYS, "tree_owner", "tree_unverified", "tree_stop_error"),
        )
    except BaseException as exc:
        update_entry(
            name,
            worker["session_id"],
            {
                "status": f"error {type(exc).__name__}",
                **{
                    key: worker[key]
                    for key in ("tree_owner", "tree_unverified", "tree_stop_error")
                    if key in worker
                },
            },
            drop=(*PROCESS_KEYS, "tree_owner", "tree_unverified", "tree_stop_error")
            if worker.get("_owned_process_exit") is True
            else (),
        )
        raise
    return rc


def terminal_cause(worker: dict[str, Any], cause: str) -> None:
    """Record why the agy poll loop ended (`natural`, `watcher` or `deadline`) and the wall/monotonic instant,
    before teardown: the deadline otherwise collapses into rc -9 and a near-deadline natural exit looks the same
    (agy786 F06). In memory only; popped with `_watch` after the turn, so it is never written to the registry."""
    worker["_terminal"] = {
        "cause": cause,
        "wall_ns": time.time_ns(),
        "mono_ns": time.monotonic_ns(),
    }


def launch_agy_process(
    name: str,
    worker: dict[str, Any],
    cmd: list[str],
    env: dict[str, str],
    log: Path,
    timeout_minutes: float,
    stderr_file: Path | None,
) -> int:
    backend = sibling("agy_backend")
    ax = backend.require_worker(worker)
    runtime = ax["config"]["runtime"]
    tree: Any = None
    rc, natural_exit = -1, False
    worker["_owned_process_exit"] = True  # No process has been spawned yet.
    observe_stderr = worker.get("_observe_stderr")

    def sample_stderr() -> None:
        if observe_stderr is not None and stderr_file is not None:
            observe_stderr(stderr_file)

    def on_spawn(proc: Any, owner: Path) -> float | None:
        created = own_start(proc.pid)
        tree.created = created
        fields: dict[str, Any] = {
            "worker_pid": proc.pid,
            "tree_owner": str(owner),
            "tree_unverified": True,
        }
        if created is not None:
            fields["worker_created"] = created
        worker.update(fields)
        tree.record("gated")
        if not update_entry(name, worker["session_id"], fields):
            raise ValueError("registry binding changed before wrapper release")
        return created

    try:
        try:
            if stderr_file is None:
                raise ValueError("Agy requires its separate stderr artifact")
            _, python = sibling("codex_backend").venv_layout(
                backend.contained(Path(ax["root"]), runtime["venv_dir"])
            )
            sibling("native_authority").bootstrap_identity(
                Path(ax["root"]), python, policy=ax["config"]["runtime"]["acl"]
            )
            tree = sibling("owned_process_tree").factory(
                worker,
                backend.contained(Path(ax["root"]), runtime["hooks"]["policy_dir"]),
                python,
                Path(__file__).with_name("agy_spawn.py"),
                lambda pid, created: process_state(pid, created) == ALIVE,
            )
            backend.qualification(ax)
            if cmd[0] != runtime["agy_command"]:
                raise ValueError("Agy host command differs from qualified executable")
            settings_arg = cmd[cmd.index("--settings") + 1] if "--settings" in cmd else "{"
            if not settings_arg.startswith("{"):  # a path, not inline JSON
                sibling("agy_hooks").verify_settings_file(ax, Path(settings_arg))
            # Refused before any spawn: the outer wrapper line and the inner agy line both
            # pass CreateProcess.
            backend.check_launch_limits(
                cmd,
                tree.wrapped(cmd),
                env,
                {
                    "cwd": worker["cwd"],
                    "executable": cmd[0],
                    "python": str(tree.python),
                    "wrapper": str(tree.wrapper),
                },
            )
            with (
                log.open("w", encoding="utf8") as out,
                stderr_file.open("w", encoding="utf8") as errors,
            ):
                sample_stderr()
                tree.start(
                    cmd,
                    {"cwd": worker["cwd"], "env": env, "stdout": out, "stderr": errors},
                    on_spawn,
                    popen=subprocess.Popen,
                    cleanup_timeout_seconds=runtime["shutdown_timeout_seconds"],
                )
                # Poll instead of one blocking wait so a host watcher can stop the owned tree at the first
                # protected denial; the deadline is unchanged (decision 722, class 13).
                watch = worker.get("_watch")
                deadline = time.monotonic() + timeout_minutes * 60
                interval = runtime["tree_poll_milliseconds"] / 1000
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        terminal_cause(worker, "deadline")
                        raise subprocess.TimeoutExpired(cmd, timeout_minutes * 60)
                    try:
                        rc = tree.proc.wait(timeout=min(interval, left))
                        natural_exit = True
                        terminal_cause(worker, "natural")
                        break
                    except subprocess.TimeoutExpired:
                        sample_stderr()
                        reason = watch() if watch is not None else None
                        if reason:
                            worker["_early_stop"] = reason
                            terminal_cause(worker, "watcher")
                            rc = -9
                            break
        except subprocess.TimeoutExpired:
            rc = -9
        finally:
            if tree is not None:
                try:
                    sample_stderr()
                finally:
                    leaked = tree.finish(
                        runtime["shutdown_timeout_seconds"],
                        runtime["tree_poll_milliseconds"],
                        natural_exit,
                        runtime["owned_exit_settle_milliseconds"],
                    )
                    sample_stderr()
                if leaked:
                    raise ValueError("owned descendants outlived the worker; turn is incomplete")
    except BaseException as exc:
        update_entry(
            name,
            worker["session_id"],
            {
                "status": f"error {type(exc).__name__}",
                **{
                    key: worker[key]
                    for key in ("tree_owner", "tree_unverified", "tree_stop_error")
                    if key in worker
                },
            },
            drop=PROCESS_KEYS if worker.get("_owned_process_exit") is True else (),
        )
        raise
    return rc


def claude_token_totals(model_usage: dict[str, Any]) -> dict[str, int | None]:
    """Ledger counts of a Claude turn from `modelUsage`: input is the whole prompt (uncached + cache reads + writes)."""
    keys = ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "outputTokens")
    sums = dict.fromkeys(keys, 0)
    seen = False
    for usage in model_usage.values():
        for key in keys:
            value = usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                sums[key] += value
                seen = True
    if not seen:
        return dict.fromkeys(
            ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
        )
    return {
        "input_tokens": sums["inputTokens"]
        + sums["cacheReadInputTokens"]
        + sums["cacheCreationInputTokens"],
        "cached_input_tokens": sums["cacheReadInputTokens"],
        "cache_write_input_tokens": sums["cacheCreationInputTokens"],
        "output_tokens": sums["outputTokens"],
    }


def record_ledger(
    worker: dict[str, Any],
    name: str,
    turn: int,
    seconds: float,
    result: str,
    tokens: dict[str, int | None] | None,
    usage_before: dict[str, Any] | None,
    usage_after: dict[str, Any] | None,
    basis: str,
    unreported_turns: int = 0,
) -> None:
    """Append the turn's ledger row and warn on a low cache share from the worker's second turn (not for an
    `aggregate` row: it mixes several turns, so its share says nothing about this one). A ledger failure never hides
    the turn: it is printed."""
    if worker.get("backend") == "codex":
        sibling("codex_backend").require_worker(worker)
    if worker.get("backend") == "agy":
        sibling("agy_backend").require_worker(worker)
    settings = worker.get("_usage")
    if not settings:
        return
    snap = sibling("usage_snapshot")
    counts = tokens or {}
    warning = (
        None
        if basis == "aggregate"
        else snap.cache_warning(
            turn,
            counts.get("input_tokens"),
            counts.get("cached_input_tokens"),
            settings["cache_warn_ratio"],
        )
    )
    row = {
        "time": now(),
        "task": worker.get("label") or None,
        "worker": name,
        "backend": worker.get("backend", "unknown"),
        "model": worker.get("model"),
        "effort": worker.get("effort"),
        "turn": turn,
        "seconds": round(seconds, 1),
        **{
            key: counts.get(key)
            for key in (
                "input_tokens",
                "cached_input_tokens",
                "cache_write_input_tokens",
                "output_tokens",
            )
        },
        # The executable this turn ran (decision 647): path, version and SHA-256 recorded at start or last re-verified.
        "binary": worker.get("binary") or (worker.get("codex") or {}).get("binary"),
        "usage_basis": basis,
        "unreported_turns_included": unreported_turns,
        "result": result,
        "usage_before": usage_before,
        "usage_after": usage_after,
        "warnings": [warning] if warning else [],
    }
    if warning:
        print(f"WARNING: {name} turn {turn}: {warning}", file=sys.stderr)
    try:
        snap.append_ledger(LEDGER, row)
    except OSError as exc:
        print(f"WARNING: ledger row not written ({exc})", file=sys.stderr)


def clean_scratch(cx: dict[str, Any], cwd: str, drop_directory: bool = False) -> list[str]:
    """Remove the contents of the worker's own scratch directory after a turn (Codex cannot delete what it created
    there). Only a directory this launcher created and marked (`codex_backend.scratch_problem`): an unmarked, linked
    or foreign one is never deleted. The marker stays so the next turn reuses the directory, unless `drop_directory`
    (retire) removes the directory too; returns the entries not removed."""
    problem = sibling("codex_backend").scratch_problem(cx, Path(cwd))
    if problem:
        return [f"{problem}; not removed"]
    scratch = Path(cx["scratch"])
    failed: list[str] = []
    if not scratch.exists() and not is_link(scratch):
        return failed
    marker = sibling("codex_backend").SCRATCH_WORKER_MARKER
    for entry in sorted(scratch.iterdir()):
        if entry.name == marker:
            continue
        if is_link(entry):  # dropped as an entry, its target is never entered
            remove_entry(entry, entry.unlink if entry.is_symlink() else entry.rmdir, [], failed)
        elif entry.is_dir():
            remove_tree_no_follow(entry, [], failed)
        else:
            remove_entry(entry, entry.unlink, [], failed)
    if drop_directory and not failed:
        remove_entry(scratch / marker, (scratch / marker).unlink, [], failed)
        remove_entry(scratch, scratch.rmdir, [], failed)
    return failed


def run_codex_turn(
    name: str,
    worker: dict[str, Any],
    message: str,
    resume: bool,
    timeout_minutes: float,
    log_number: int,
) -> int:
    """One Codex turn: `codex exec` / `exec resume` with the prompt on stdin, outcome from the `--json` events."""
    backend, snap = sibling("codex_backend"), sibling("usage_snapshot")
    backend.require_worker(worker)
    backend.require_resolved(worker["codex"])
    cx = worker["codex"]
    job_dir = JOBS / name
    job_dir.mkdir(parents=True, exist_ok=True)
    turn = worker.get("turns", 0) + 1
    log = job_dir / f"{log_number:03d}.jsonl"
    result_file = job_dir / f"{log_number:03d}.result.md"
    prompt_file = job_dir / f"{log_number:03d}.prompt.md"
    prompt_file.write_text(
        message, encoding="utf-8"
    )  # stdin, never argv: byte-stable and unlimited by the command line
    try:
        policy_file = backend.hook_module().prepare(worker)
        cmd = backend.build_command(worker, resume, result_file)
        env = backend.child_env(worker, os.environ, ROOT)
    except (SystemExit, OSError, ValueError):
        mark_error(
            name, "error refused", worker["session_id"]
        )  # the worker was marked busy: never leave it so
        raise
    module = sibling("cli_binary")
    try:
        module.verify_recorded(cx["binary"])  # the last check before the launch
    except module.BinaryError as exc:
        mark_error(name, "error refused", worker["session_id"])
        raise SystemExit(f"Codex binary refused at launch: {exc}") from exc
    home, stale = Path(cx["home"]), worker["_usage"]["stale_minutes"]
    session_file_limit = worker["_usage"]["session_file_limit"]
    before = snap.ledger_usage(snap.codex_snapshot(home, time.time(), stale, session_file_limit))
    started = time.monotonic()
    backend.acl_check(worker)
    rc = launch_turn(name, worker, cmd, env, log, timeout_minutes, stdin_file=prompt_file)
    seconds = time.monotonic() - started
    try:
        # Sandbox-owned 0o700 entries the host cannot read or delete (task r3-cxpurge); the next start retries.
        backend.purge_unreadable(worker, ROOT)
    except backend.purge_module().PurgeRefusedError as exc:  # the one error contract of the purge
        print(f"WARNING: unreadable scratch not purged: {exc}", file=sys.stderr)
    leftovers = clean_scratch(cx, worker["cwd"])
    if leftovers:
        print("WARNING: scratch not fully removed: " + "; ".join(leftovers), file=sys.stderr)
    parsed = backend.parse_log(log.read_text(encoding="utf-8", errors="replace"))
    thread_id = worker.get("thread_id") or parsed["thread_id"]
    problems = []
    if rc != 0:
        problems.append(f"exit code {rc}")
    if not parsed["completed"]:
        problems.append("no turn.completed event")
    problems += [f"event: {text}" for text in parsed["fatal"]]
    if not thread_id:
        problems.append("no thread id in the event stream (not resumable)")
    context = None
    images: list[str] = []
    try:
        context, images = backend.hook_module().read_receipts(worker, policy_file, thread_id)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # Transfers that completed before the failure stay recorded.
        images = list(getattr(exc, "moved", []))
        problems.append(f"host hook receipts/image custody: {exc}")
    ok = not problems
    given = backend.usage_fields(parsed["usage"]) if parsed["usage"] else None
    gap = worker.get("codex_usage_gap", 0)
    gap = gap if isinstance(gap, int) and not isinstance(gap, bool) and gap >= 0 else 0
    delta, basis, folded = backend.attribute_usage(given, worker.get("codex_usage_total"), gap)
    text = ""
    try:
        text = (
            result_file.read_text(encoding="utf-8", errors="replace")
            if result_file.is_file()
            else ""
        )
    except OSError:
        text = ""
    if not text.strip():
        result_file.write_text(
            parsed["result"]
            or f"(no agent message; {'; '.join(problems) or 'empty'}; see {log.name})",
            encoding="utf-8",
        )
    after = snap.ledger_usage(snap.codex_snapshot(home, time.time(), stale, session_file_limit))
    with RegistryLock():
        data = load()
        w = data.get(name)
        if not isinstance(w, dict) or w.get("session_id") != worker["session_id"]:
            print(f"worker {name}: registry entry changed during the turn; result not recorded")
            print(f"result file: {result_file}")
            return 0 if ok else 1
        backend.require_worker(w)
        for key in PROCESS_KEYS:
            w.pop(key, None)
        w.pop("current_log", None)
        w.update(
            turns=turn,
            last_used=now(),
            status="idle" if ok else f"error rc={rc}",
            context_tokens=context,
            generated_images=images,
            thread_id=thread_id,
            minutes_last_turn=round(seconds / 60, 1),
        )
        if given is not None:
            w["codex_usage_total"] = given
            w.pop("codex_usage_gap", None)
        else:
            # This turn's tokens will arrive inside a later cumulative total.
            w["codex_usage_gap"] = gap + 1
        save(data)
    record_ledger(
        {**worker, "thread_id": thread_id},
        name,
        turn,
        seconds,
        "ok" if ok else "error: " + "; ".join(problems),
        delta,
        before,
        after,
        basis,
        folded,
    )
    print(
        f"worker {name} turn {turn} rc={rc} {'ok' if ok else 'ERROR ' + '; '.join(problems)} thread={thread_id}"
    )
    print(f"result file: {result_file}")
    return 0 if ok else 1


# protocol-bound: sidecar text marker
TRACEBACK_CUT_MARKER = b"\n[traceback cut to the configured byte cap]\n"


def write_driver_traceback(path: Path, exc: BaseException, max_bytes: int) -> str:
    """Write the traceback (cause chain included, no locals) of a driver exception to `path`, at most `max_bytes`.

    `str(exc)` alone loses the frame (an argument-less MemoryError renders as an empty string). Diagnostic only:
    the sidecar never changes a verdict, and a failure to write it is reported in the head, never raised."""
    try:
        data = "".join(traceback.format_exception(exc)).encode("utf-8", errors="replace")
        if len(data) > max_bytes:
            keep = max_bytes - len(TRACEBACK_CUT_MARKER)
            if keep <= 0:
                data = data[-max_bytes:].decode("utf-8", errors="ignore").encode("utf-8")
            else:
                # Head (outer frames) and tail (the raising frame and the message) are both kept.
                head = keep // 2
                # Each cut may split a multibyte UTF-8 sequence: drop the partial bytes so the sidecar stays UTF-8.
                first = data[:head].decode("utf-8", errors="ignore").encode("utf-8")
                last = (
                    data[len(data) - (keep - head) :]
                    .decode("utf-8", errors="ignore")
                    .encode("utf-8")
                )
                data = first + TRACEBACK_CUT_MARKER + last
        path.write_bytes(data)
        return f"traceback in {path.name}"
    except Exception as err:
        return f"traceback not written: {type(err).__name__}"


def agy_turn_evidence(
    name: str,
    worker: dict[str, Any],
    ax: dict[str, Any],
    tc: Any,
    state: dict[str, Any],
    resume: bool,
    rc: int,
) -> dict[str, Any]:
    """Every evidence check of a finished turn, each in its own guarded step (class 5): one failure never hides another."""
    backend = sibling("agy_backend")
    role, rt = ax["settings"], ax["config"]["runtime"]
    reasons: list[str] = []

    def guarded(label: str, step: Any) -> Any:
        try:
            return step()
        except Exception as exc:
            reasons.append(f"evidence check '{label}' failed: {type(exc).__name__}")
            return None

    early = worker.pop("_early_stop", None)
    if early:
        reasons.append("owned tree stopped early: " + tc.head_text(early, 80))

    def read_stream() -> str:
        with state["log"].open("rb") as stream:
            data: bytes = stream.read(rt["max_output_bytes"] + 1)
        if len(data) > rt["max_output_bytes"]:
            raise ValueError("stream exceeds the configured byte limit")
        return data.decode("utf-8", errors="strict")

    stream = guarded("stream read", read_stream) or ""
    diagnostics = (
        guarded("stderr", lambda: state["errors"].read_text("utf-8", errors="replace").casefold())
        or ""
    )
    for marker in ("background task", "auto-denied", "no output produced"):
        if marker in diagnostics:
            reasons.append("Agy reported incomplete or background execution")
    caps = {
        k: role[k]
        for k in (
            "max_denied_calls",
            "max_protected_denials",
            "max_tool_errors",
            "max_missing_reads",
        )
    }
    verdict = guarded(
        "turn binding",
        lambda: tc.verify_turn(
            stream,
            diagnostics,
            rc,
            state["policy_file"].with_suffix(".receipts"),
            state["policy_file"].stem,
            strict=role["deny_mode"] == "strict",
            caps=caps,
            allowed_tools=role["allowed_tools"],
            schemas=rt["tool_schemas"],
            stream_value=(rt["stream_value_limit"], rt["stream_truncation_marker"]),
            conversation=worker.get("conversation_id") if resume else None,
            # The executable identity preflight verified before the turn; absent means the strict path.
            build_sha256=state.get("build_sha256"),
            manage_task_label=backend.manage_task_label(rt, state.get("build_sha256")),
        ),
    ) or {"reasons": [], "result": None, "denies": [], "errors": [], "extra_protected": 0}
    # Ordering: the after-snapshot follows owned-tree exit and precedes the ACL reset and scratch cleanup.
    after = tc.take_snapshot(
        Path(ax["root"]),
        Path(ax["cwd"]),
        Path(ax["scratch"]),
        state["policy_file"],
        state["td"],
        access=role["access"],
        pins=state["extra_pins"],
    )
    readonly = frozenset(role["report_paths"]) if role["access"] == "readonly" else None
    reasons += (
        guarded(
            "tree diff", lambda: tc.diff_snapshots(state["before"], after, readonly_paths=readonly)
        )
        or []
    )
    links = list(after["links"])
    reasons += tc.module_problems(state["pins"])
    row_after = guarded("registry row", lambda: load().get(name))
    problem = tc.registry_row_problem(state["row_before"], row_after)
    if problem:
        reasons.append(problem)
    result = verdict["result"]
    parsed = (
        guarded(
            "result",
            lambda: backend.result_summary(
                result, worker.get("conversation_id") if resume else None
            ),
        )
        if isinstance(result, dict)
        else None
    ) or {}
    return {"verdict": verdict, "reasons": reasons, "links": links, "parsed": parsed}


# Protocol-bound: the refusal code of a worktree the pre-launch scan rejects, and the reasons a clean-exit turn
# can leave its lease retained (row schema, same class as `worktree_quarantined`).
NOT_PLAIN_CODE = "AGY_WORKTREE_NOT_PLAIN"
AGY_TASK_STOP_STATUS = "error manage_task_action"
AGY_TASK_STOP_EXIT = 6  # Protocol-bound CLI status for a manage_task stop.
LEASE_REASONS = ("links", "acl")
SETUP_DOC = "docs/note/R3-agy-parity.md"


def require_agy_resume_verdict(entry: object) -> None:
    """Only a clean, verified last turn permits reusing an agy conversation."""
    if not isinstance(entry, dict) or entry.get("backend") != "agy":
        return
    message = "agy turn unverified; retire this worker"
    if entry.get("status") == AGY_TASK_STOP_STATUS:
        print(sibling("agy_turn_check").MANAGE_TASK_STOP, file=sys.stderr)
        print(message, file=sys.stderr)
        raise SystemExit(AGY_TASK_STOP_EXIT)
    turn = entry.get("turns")
    verdict = entry.get("agy_verified_turn")
    if (
        entry.get("status") != "idle"
        or type(turn) is not int
        or type(verdict) is not int
        or turn <= 0
        or verdict != turn
    ):
        if entry.get("tree_unverified"):
            message += "; owned tree exit unverified, so the PM must inspect it before retirement"
        elif "tree_recovered" in entry:
            message += "; the owned tree was recovered, not verified"
        raise SystemExit(message)


def not_plain_message(tc: Any, findings: list[str]) -> str:
    """The pre-launch refusal: findings capped like every other head, plus the one documented fix."""
    cap = tc.head_caps()["items"]
    return (
        f"{NOT_PLAIN_CODE}: {len(findings)} finding(s): "
        + "; ".join(tc.item(x) for x in findings[:cap])
        + f"; set the worktree up with a sparse checkout excluding /.secrets/ ({SETUP_DOC})"
    )


def retained_marker(
    worker: dict[str, Any], ax: dict[str, Any], rt: dict[str, Any], reasons: list[str]
) -> dict[str, Any]:
    """Registry record of a lease kept after a turn whose owned tree exit WAS established (a link finding or
    ACL residue). The launcher pid and creation time bind the lease to this process for `recover-tree`."""
    try:
        lease = str(
            sibling("worktree_acl").lease_target(Path(ax["root"]), Path(ax["cwd"]), rt["acl"])
        )
    except (OSError, ValueError):
        lease = None  # recover-tree refuses a marker that names no lease
    return {
        "reasons": reasons,
        "lease": lease,
        "owner": os.getpid(),
        "owner_created": own_start(os.getpid()),
        "session": worker["session_id"],
        "platform": sys.platform,
        "at": now(),
    }


def run_agy_turn(
    name: str,
    worker: dict[str, Any],
    message: str,
    resume: bool,
    timeout_minutes: float,
    log_number: int,
) -> int:
    """One explicitly bound Agy turn; failures never become success-shaped results."""
    backend = sibling("agy_backend")
    ax = backend.require_worker(worker)
    rt, role = ax["config"]["runtime"], ax["settings"]
    job_dir = JOBS / name
    job_dir.mkdir(parents=True, exist_ok=True)
    log = job_dir / f"{log_number:03d}.jsonl"
    errors = job_dir / f"{log_number:03d}.stderr.txt"
    result_file = job_dir / f"{log_number:03d}.result.md"
    prompt_file = job_dir / f"{log_number:03d}.prompt.md"
    prompt_file.write_text(message, encoding="utf-8", newline="\n")
    turn = worker.get("turns", 0) + 1
    started, admitted, interrupted = time.monotonic(), False, None
    problems: list[str] = []
    parsed: dict[str, Any] = {}
    evidence: dict[str, Any] | None = None
    integrity_refused = False
    integrity_enabled = False
    hook_violation: bool | None = None
    state: dict[str, Any] = {"log": log, "errors": errors}
    tc: Any = None
    rc = -1
    worker["_owned_process_exit"] = True  # No spawn is possible before launch_turn.
    launched = False  # set just before the sandboxed turn; evidence from a turn that never ran is meaningless
    try:
        # The verifier is imported and hashed before the sandboxed turn: a turn that rewrites it cannot change
        # what judges it (class 14). The head caps are configured first, before anything that can raise, so the
        # cleanup below can always render a result.
        tc = sibling("agy_turn_check")
        check = rt["turn_check"]
        tc.configure_head(check["head_reason_chars"], check["head_item_chars"], check["head_items"])
        tc.review_guard()
        sibling("worktree_integrity").require_usable(Path(ax["root"]), Path(ax["cwd"]), rt["acl"])
        admitted_build = backend.preflight(worker)
        # The identity preflight admitted, not a second sample: an update between the two cannot swap it.
        state["build_sha256"] = (
            admitted_build.get("sha256") if isinstance(admitted_build, dict) else None
        )
        integrity_enabled = backend.integrity_enabled(rt, state["build_sha256"])
        if integrity_enabled:
            reason = sibling("worktree_integrity").check(Path(ax["root"]), Path(ax["cwd"]), rt)
            if reason is not None:
                raise ValueError(f"worktree integrity refused: {reason}")
        acl = sibling("worktree_acl")
        acl.check(Path(ax["root"]), Path(ax["cwd"]), rt["acl"])
        admitted = True
        # The worktree folder's ACEs before the turn: the post-turn step reports what the turn added.
        state["aces_before"] = acl.root_aces(Path(ax["root"]), Path(ax["cwd"]), rt["acl"])
        # The post-turn scan would keep the lease after every turn of a tree it already rejects (a tracked
        # `.secrets` folder, a link), so the same scan runs first: nothing was spawned, nothing needs verifying.
        plain = tc.link_scan(Path(ax["cwd"]), check["link_scan_max_entries"])
        if plain:
            admitted = False
            raise ValueError(not_plain_message(tc, plain))
        state["pins"] = tc.module_hashes()
        state["row_before"] = {k: (load().get(name) or {}).get(k) for k in tc.BINDING_KEYS}
        backend.prepare_scratch(worker)
        policy_file = sibling("agy_hooks").prepare(worker)
        state["policy_file"] = policy_file
        settings_file = sibling("agy_hooks").settings_path(policy_file)
        state["settings_file"] = settings_file
        cmd = backend.build_command(worker, prompt_file, resume, settings_file)
        bad = tc.argv_problems(cmd, role["model"], role["effort"])
        if bad:
            raise ValueError("; ".join(bad))
        env = backend.child_env(worker, os.environ)
        state["td"] = {
            **rt["turn_check"],
            "pinned_files": [*rt["turn_check"]["pinned_files"], rt["qualification_file"]],
        }
        state["extra_pins"] = (("brief", prompt_file), ("agy-settings", settings_file))
        state["before"] = tc.take_snapshot(
            Path(ax["root"]),
            Path(ax["cwd"]),
            Path(ax["scratch"]),
            policy_file,
            state["td"],
            access=role["access"],
            pins=state["extra_pins"],
        )
        # A baseline that cannot be hashed (limit, case collision, link) is refused here, before the paid turn.
        baseline = [*state["before"]["problems"], *state["before"]["links"]]
        if baseline:
            raise ValueError(
                "tree-diff baseline is not clean; no turn started: "
                + "; ".join(tc.item(b) for b in baseline[: tc.head_caps()["items"]])
            )
        worker["_watch"] = tc.ProtectedWatcher(
            policy_file.with_suffix(".receipts"),
            role["max_protected_denials"],
            role["max_denied_calls"],
            Path(ax["cwd"]) / ".agents" / "hooks.json",
        ).poll
        launched = True
        worker["_owned_process_exit"] = False
        rc = launch_turn(
            name,
            worker,
            cmd,
            env,
            log,
            timeout_minutes,
            stderr_file=errors,
            shutdown_timeout_seconds=rt["shutdown_timeout_seconds"],
        )
    except BaseException as exc:
        problems.append(
            type(exc).__name__
            + ": "
            + str(exc)
            + " ("
            + write_driver_traceback(
                job_dir / f"{log_number:03d}.error.txt",
                exc,
                rt["turn_check"]["max_driver_traceback_bytes"],
            )
            + ")"
        )
        if not isinstance(exc, (Exception, SystemExit)):
            interrupted = exc
    finally:
        worker.pop("_watch", None)
        worker.pop("_terminal", None)
        hook_stop = bool(worker.get("_early_stop"))
        exit_established = worker.get("_owned_process_exit") is True
        if not exit_established:
            problems.append(
                "owned tree exit is not established; ACL inspection and scratch cleanup refused"
            )
            admitted = False
        links: list[str] = []
        links_verified = not admitted  # a worktree that was never admitted has nothing to verify
        acl_verified = not admitted
        headed = tc is not None and bool(tc.HEAD)

        def shown(text: str) -> str:
            return tc.item(text) if headed else text

        if (
            launched
            and exit_established
            and tc is not None
            and "before" in state
            and "policy_file" in state
        ):
            try:
                evidence = agy_turn_evidence(name, worker, ax, tc, state, resume, rc)
                problems += evidence["verdict"]["reasons"] + evidence["reasons"]
                parsed, links = evidence["parsed"], evidence["links"]
            except BaseException as exc:
                note = write_driver_traceback(
                    job_dir / f"{log_number:03d}.evidence.error.txt",
                    exc,
                    rt["turn_check"]["max_driver_traceback_bytes"],
                )
                problems.append(f"evidence collection failed: {type(exc).__name__} ({note})")
                if not isinstance(exc, (Exception, SystemExit)) and interrupted is None:
                    interrupted = exc
        if admitted:
            # Fail closed: only a completed scan of the whole worktree (scratch included) that found nothing proves
            # the worktree plain, whether or not the turn launched; a finding, a limit overflow, a failure, an
            # interrupt or a missing verifier all keep the lease.
            try:
                if tc is None:
                    raise RuntimeError("verifier not loaded")
                scan = tc.link_scan(Path(ax["cwd"]), rt["turn_check"]["link_scan_max_entries"])
            except BaseException as exc:
                note = write_driver_traceback(
                    job_dir / f"{log_number:03d}.linkscan.error.txt",
                    exc,
                    rt["turn_check"]["max_driver_traceback_bytes"],
                )
                scan = [f"link scan failed: {type(exc).__name__} ({note})"]
            links = list(dict.fromkeys([*links, *scan]))
            links_verified = not links
        if not links_verified:
            cap = tc.head_caps()["items"] if headed else len(links)
            problems.append(
                "worktree not proven free of links and hard links: lease retained"
                + (": " + "; ".join(shown(x) for x in links[:cap]) if links else "")
            )
        if admitted and links_verified:
            # No ACL is written after a dev turn (no `/reset`, no `/T`): the step only reads the worktree folder's
            # DACL, reports the ACEs the turn added and saves the DACL to an owned file. Any residue, and any
            # failure to inspect it, keeps the lease for the PM.
            try:
                found = sibling("worktree_acl").residue(
                    Path(ax["root"]),
                    Path(ax["cwd"]),
                    rt["acl"],
                    state["aces_before"],
                    rt["turn_check"]["acl_save_dir"],
                )
                differences = [*found["added"], *found["removed"], *found["changed"]]
                acl_verified = not differences
                if differences:
                    problems.append(
                        f"the turn changed the worktree folder security: added {len(found['added'])} ACE(s) "
                        f"({len(found['capability'])} with a package or capability SID), removed "
                        f"{len(found['removed'])}, other changes: {'; '.join(found['changed']) or 'none'}; "
                        f"DACL saved to {found['saved']}; no ACL was reset; lease retained"
                    )
            except (OSError, ValueError, KeyError) as exc:
                problems.append("post-turn ACL inspection failed (lease retained): " + str(exc))
        if launched and integrity_enabled:
            integrity = sibling("worktree_integrity")
            hook_violation = (
                True  # Preserve an indeterminate verdict if verification is interrupted.
            )
            try:
                hook_violation = (
                    hook_stop or evidence is None or integrity.recorded_violation(evidence)
                )
                root, cwd = Path(ax["root"]), Path(ax["cwd"])
                reason = None
                if exit_established:
                    reason = integrity.check(root, cwd, rt, hook_violation=hook_violation)
                elif hook_violation:
                    reason = "agy hook evidence missing or violated with tree exit unproven"
                    integrity.refuse(root, cwd, rt["acl"], reason)
                if reason is not None:
                    integrity_refused = True
                    problems.append("worktree integrity refused: " + reason)
            except BaseException as exc:
                integrity_refused = True
                hook_violation = True
                acl_verified = (
                    False  # Preserve exclusion when durable refusal could not be established.
                )
                problems.append(
                    "worktree integrity refusal state unavailable (lease retained): " + str(exc)
                )
        if exit_established:
            try:
                backend.clean_scratch(worker)
            except (OSError, ValueError) as exc:
                problems.append("scratch cleanup: " + str(exc))
            if (
                "settings_file" in state
            ):  # kept while the turn ran; the post-turn pin is already read
                try:
                    sibling("agy_hooks").discard_settings(state["settings_file"])
                except OSError as exc:
                    problems.append("settings file cleanup: " + str(exc))
            if (
                "policy_file" in state
            ):  # the turn is over; the next launch writes the hooks file again
                try:
                    sibling("agy_hooks").discard_workspace_hooks(
                        Path(ax["cwd"]), state["policy_file"]
                    )
                except (OSError, ValueError) as exc:
                    problems.append("workspace hooks cleanup: " + str(exc))
    if not problems and not parsed:
        problems.append("no completed post-turn verdict")
    ok = not problems
    task_action_stop = tc is not None and tc.MANAGE_TASK_STOP in problems
    status = AGY_TASK_STOP_STATUS if task_action_stop else ("idle" if ok else "error incomplete")
    if integrity_refused:
        status = "error worktree_integrity"
    verdict = (
        evidence["verdict"]
        if evidence
        else {"reasons": [], "denies": [], "errors": [], "extra_protected": 0}
    )
    if headed:
        notes = [
            "metadata roots (size, mtime and link count only"
            + f"; content of startup files in {', '.join(rt['turn_check']['startup_roots'])}): "
            + ", ".join(rt["turn_check"]["metadata_roots"])
        ]
        try:
            head = tc.render_head(
                {**verdict, "reasons": problems}, [], notes, rt["turn_check"]["head_max_chars"]
            )
        except (
            ValueError,
            RuntimeError,
            KeyError,
        ) as exc:  # the result file and registry update must still happen
            head = "INCOMPLETE: " + "; ".join(problems) + f"; result head not rendered ({exc})"
    else:
        head = "INCOMPLETE: " + "; ".join(problems)
    body = (parsed.get("response") or "") if ok else ""
    result_file.write_text(
        head + ("\n---\n" + body if body else "") + "\n", encoding="utf-8", newline="\n"
    )
    # A turn with any problem adopts neither conversation nor usage (as before: its result was never parsed).
    adopt = parsed if ok else {}
    given = adopt.get("usage")
    gap = worker.get("agy_usage_gap", 0)
    tokens, basis, folded = sibling("codex_backend").attribute_usage(
        given, worker.get("agy_usage_total"), gap
    )
    conversation = adopt.get("conversation_id") or worker.get("conversation_id")
    with RegistryLock():
        data = load()
        current = data.get(name)
        if isinstance(current, dict) and current.get("session_id") == worker["session_id"]:
            backend.require_worker(current)
            for key in (*PROCESS_KEYS, "current_log") if exit_established else ("current_log",):
                current.pop(key, None)
            if exit_established:
                current.pop("tree_unverified", None)
                current.pop("tree_owner", None)
                reasons = [
                    reason
                    for reason, verified in (("links", links_verified), ("acl", acl_verified))
                    if not verified
                ]
                if reasons:
                    # The owned tree is gone, so recover-tree phase A has nothing to release; this marker is
                    # what lets `recover-tree` find the retained lease and re-prove each recorded reason.
                    current["lease_retained"] = retained_marker(worker, ax, rt, reasons)
                else:
                    current.pop("lease_retained", None)
            else:
                current["tree_unverified"] = True
                current.update({key: worker[key] for key in PROCESS_KEYS if key in worker})
                if worker.get("tree_owner"):
                    current["tree_owner"] = worker["tree_owner"]
            if hook_violation is not None:
                current["agy_hook_violation"] = hook_violation
            current.update(
                turns=turn,
                last_used=now(),
                status=status,
                conversation_id=conversation,
                context_tokens=None,
                minutes_last_turn=round((time.monotonic() - started) / 60, 1),
            )
            if integrity_refused and exit_established and links_verified and acl_verified:
                current["status"] = "retired"
                current["retired_status"] = status
            if ok:
                current["agy_verified_turn"] = turn
            else:
                current.pop("agy_verified_turn", None)
            if given is None:
                current["agy_usage_gap"] = gap + 1
            else:
                current["agy_usage_total"] = given
                current.pop("agy_usage_gap", None)
            save(data)
        else:
            problems.append("registry binding changed; result not attached to replacement worker")
            ok = False
    record_ledger(
        worker,
        name,
        turn,
        time.monotonic() - started,
        "ok" if ok else "error: " + "; ".join(problems),
        tokens,
        None,
        None,
        basis,
        folded,
    )
    print(
        f"worker {name} turn {turn} rc={rc} {'ok' if ok else 'ERROR'} conversation={conversation}"
    )
    print(f"result file: {result_file}")
    if task_action_stop:
        print(tc.MANAGE_TASK_STOP, file=sys.stderr)
    if not exit_established or not links_verified or not acl_verified:
        raise sibling("worktree_acl").TreeUnverifiedError(
            "owned tree exit unverified; worktree lease retained for PM"
            if not exit_established
            else "worktree not proven free of links; lease retained for PM"
            if not links_verified
            else "ACEs added by the turn or ACL inspection failed; no ACL reset, lease retained for PM",
            exit_code=AGY_TASK_STOP_EXIT if task_action_stop else 1,
        )
    if task_action_stop:
        return AGY_TASK_STOP_EXIT
    if interrupted is not None:
        raise interrupted
    return 0 if ok else 1


def run_turn(
    name: str,
    worker: dict[str, Any],
    message: str,
    resume: bool,
    timeout_minutes: float,
    log_number: int,
) -> int:
    backend = worker.get("backend")
    if backend == "codex":
        return run_codex_turn(name, worker, message, resume, timeout_minutes, log_number)
    if backend == "agy":
        return run_agy_turn(name, worker, message, resume, timeout_minutes, log_number)
    if backend != "claude":
        raise SystemExit("worker backend identity missing or invalid")
    job_dir = JOBS / name
    job_dir.mkdir(parents=True, exist_ok=True)
    turn = worker.get("turns", 0) + 1
    log = job_dir / f"{log_number:03d}.jsonl"
    result_file = job_dir / f"{log_number:03d}.result.md"
    try:
        problem = stored_claude_problem(worker)
        if problem:
            raise SystemExit(f"worker {name}: {problem}; retire and restart it")
        cmd = build_command(worker, message, resume)
        env = claude_env(
            worker["cli"], worker.get("cache_ttl", "1h"), worker.get("autocompact_window")
        )
        # The last check before the launch: the file is still the one every earlier check identified.
        verify = sibling("cli_binary")
        try:
            verify.verify_recorded(worker["binary"])
        except verify.BinaryError as exc:
            raise SystemExit(f"Claude binary refused at launch: {exc}") from exc
    except SystemExit:
        mark_error(
            name, "error refused", worker["session_id"]
        )  # the worker was marked busy: never leave it so
        raise
    started = time.monotonic()
    rc = launch_turn(name, worker, cmd, env, log, timeout_minutes)
    result, context, cost = None, None, None
    model_usage: dict[str, Any] = {}
    first_read = None
    for m in stream_events(log.read_text(encoding="utf-8", errors="replace")):
        usage = assistant_usage(m)
        if usage is not None:
            if first_read is None:
                first_read = usage.get("cache_read_input_tokens") or 0
            counted = context_of(usage)
            if counted is not None:
                context = counted
        if m.get("type") == "result":
            if isinstance(m.get("result"), str):
                result = m["result"]
            if isinstance(m.get("total_cost_usd"), (int, float)):
                cost = m["total_cost_usd"]
            model_usage = model_usage_summary(m)
    result_file.write_text(
        result or f"(no result event; exit code {rc}; see {log.name})", encoding="utf-8"
    )
    with RegistryLock():
        data = load()
        w = data.get(name)
        if not isinstance(w, dict) or w.get("session_id") != worker["session_id"]:
            # Retired (and maybe restarted under the same name) while this turn ran: the entry is not ours any more.
            print(f"worker {name}: registry entry changed during the turn; result not recorded")
            print(f"result file: {result_file}")
            return 0 if rc == 0 else 1
        if resume and w.get("context_tokens"):
            # Resume cache check: the first call should read about the previous context.
            w["last_resume_cache"] = f"read {first_read} of {w['context_tokens']}"
            print(f"resume cache: first call read {first_read} of previous {w['context_tokens']}")
        for key in PROCESS_KEYS:
            w.pop(key, None)
        w.pop("current_log", None)
        w.update(
            turns=turn,
            last_used=now(),
            status="idle" if rc == 0 else f"error rc={rc}",
            context_tokens=context,
            last_cost_usd=cost,
            last_model_usage=model_usage,
            minutes_last_turn=round((time.monotonic() - started) / 60, 1),
        )
        save(data)
    # Claude usage windows are a PM-written file, not collected per turn: before/after stay null (documented).
    record_ledger(
        worker,
        name,
        turn,
        time.monotonic() - started,
        "ok" if rc == 0 else f"error rc={rc}",
        claude_token_totals(model_usage),
        None,
        None,
        "turn",
    )
    print(f"worker {name} turn {turn} rc={rc} context={context} cost={cost}")
    print(f"result file: {result_file}")
    return 0 if rc == 0 else 1


def inbox_dir() -> Path:
    config = sibling("memory_hooks_config")
    state = Path(os.environ.get("AGENT_WORKFLOW_STATE_DIR") or ROOT / ".tmp" / "pm-state")
    try:
        return Path(config.load().mailbox_dir(state))
    except config.NotConfigured as exc:
        raise SystemExit(str(exc)) from None


def notify(name: str, message: str) -> int:
    """Queue a message in the inbox that hooks/ctx_nudge.py reads; a later message is appended to an undelivered
    one. Only a busy worker with the PostToolUse hook can receive it; an idle worker takes `send` instead."""
    if not message.strip():
        raise SystemExit("the message is empty")
    with RegistryLock():
        w = load().get(name)
        if not isinstance(w, dict) or w.get("status") == "retired":
            raise SystemExit(f"worker {name} is not registered")
        if w.get("status") != "busy":
            raise SystemExit(f"worker {name} is {w.get('status')}; use send for an idle worker")
        if w.get("backend") == "codex":
            raise SystemExit(
                f"worker {name} is a Codex worker: Codex has no PostToolUse hook, so nothing can deliver a message "
                "during a turn; wait for the turn to end and use send"
            )
        if w.get("backend") == "agy":
            raise SystemExit("Agy has no qualified mid-turn inbox; wait and use send")
        hooks = w.get("hooks") or {}
        if hooks.get("ctx_nudge", "off") == "off" and not hooks.get("loop_window"):
            raise SystemExit(
                f"worker {name} runs without the PostToolUse hook, so nothing can deliver it"
            )
        shared = sibling("shared_file")
        inbox = inbox_dir()
        shared.check_path(inbox)
        inbox.mkdir(parents=True, exist_ok=True)
        target = inbox / f"{re.sub(r'[^A-Za-z0-9_-]', '_', str(w['session_id']))[:80]}.md"
        # Publishers take the registry first. The hook takes only the mailbox mutex.
        with shared.locked(target):
            try:
                with os.fdopen(shared.open_file(target, os.O_RDONLY), encoding="utf-8") as handle:
                    earlier = handle.read()
            except FileNotFoundError:
                earlier = ""
            text = (
                f"{earlier.rstrip()}\n\n---\n\n{message.strip()}\n"
                if earlier.strip()
                else f"{message.strip()}\n"
            )
            shared.replace_bytes_locked(target, text.encode("utf-8"))
    print(f"queued for {name}; delivered at its next tool call: {target}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--name", required=True)
    s.add_argument(
        "--backend",
        choices=BACKENDS,
        default="claude",
        help="claude (default) or codex (decision 596: role from codex_profiles.json, README.md 'Codex workers')",
    )
    s.add_argument(
        "--codex-config",
        help="codex backend: a local copy of codex_profiles.json (default: the tracked file, whose placeholders are refused)",
    )
    s.add_argument("--agy-config", help="Agy backend: validated local agy_profiles.json copy")
    s.add_argument(
        "--profile",
        help=(
            "worker role from worker_profiles.json (normal path, decision 379): supplies the auto-compact window, "
            "context-nudge thresholds, cache TTL and optionally model and effort; any explicit flag overrides it. "
            "With --backend codex: a role of codex_profiles.json (model, effort, web search, timeout)"
        ),
    )
    # Required unless the profile supplies them (checked after parsing).
    s.add_argument("--model")
    s.add_argument("--effort", choices=EFFORTS)
    s.add_argument("--cwd", required=True)
    s.add_argument("--message-file", required=True)
    s.add_argument("--lint-waive", help=LINT_WAIVE_HELP)
    s.add_argument("--label", default="")
    s.add_argument(
        "--timeout-minutes",
        type=int,
        help="turn limit from the required role value or explicit flag",
    )
    # Required so every start is a conscious cost choice: 1h for multi-turn chains or turns
    # with long tool runs, 5m for short one-shot jobs with no follow-up.
    s.add_argument("--cache-ttl", choices=CACHE_TTLS)
    # WORKFLOW-GUARD hooks (see WORKFLOW_GUARD.md); they apply to this worker for its whole life.
    s.add_argument(
        "--process-guard",
        choices=["on", "off"],
        default="on",
        help="block process stops by name/pattern (footer rule 12); default on",
    )
    s.add_argument(
        "--tool-guard",
        choices=["on", "off"],
        default="on",
        help=(
            "shell guards (hooks/tool_guard.py: shell writes, git, inline code, pytest slot) plus tool_monitor and "
            "the Bash probe; off restores the prefix git denies; default on"
        ),
    )
    s.add_argument(
        "--git-guard",
        choices=GIT_GUARD_MODES,
        default="readonly",
        help="readonly: read-only git; merge: also `git merge --no-commit --no-ff` and `git add` in --cwd (a worktree "
        "under .tmp/worktrees/); default %(default)s",
    )
    s.add_argument(
        "--task-file",
        help="the worker's task file (.md inside the root): its PreCompact hook writes an AUTO PROGRESS block there",
    )
    s.add_argument(
        "--ctx-nudge",
        help=(
            "context-size nudge thresholds in tokens, comma separated, or 'off'; default: the --profile value, "
            "otherwise the flag is required"
        ),
    )
    s.add_argument(
        "--autocompact-window",
        help=(
            f"auto-compact window in tokens ({AUTOCOMPACT_MIN}-{AUTOCOMPACT_MAX}) for this worker only, or 'off' to keep "
            "Claude Code's own window; fixed for the worker's life (send never changes it); default: the --profile "
            "value, otherwise the flag is required"
        ),
    )
    s.add_argument(
        "--loop-warning",
        type=int,
        default=None,
        help="warn after N identical consecutive tool calls; 0 disables; profile value or required flag",
    )
    s.add_argument(
        "--mcp",
        choices=MCP_MODES,
        default="default",
        help="minimal: --strict-mcp-config with an empty server list (no MCP tools or instructions); default: unchanged",
    )
    s.add_argument(
        "--advisor",
        default=None,
        help="Claude Code advisor model or 'off'; profile value or required flag",
    )
    m = sub.add_parser("send")
    m.add_argument("--name", required=True)
    m.add_argument("--message-file", required=True)
    m.add_argument("--effort", choices=EFFORTS)
    m.add_argument("--label", default="")
    m.add_argument(
        "--timeout-minutes",
        type=int,
        help="turn limit from the required stored value or explicit flag",
    )
    m.add_argument("--lint-waive", help=LINT_WAIVE_HELP)
    n = sub.add_parser(
        "notify",
        help="queue a PM message for a busy worker; its PostToolUse hook delivers it at the next tool call",
    )
    n.add_argument("--name", required=True)
    n.add_argument("--message-file", required=True)
    st = sub.add_parser("status")
    st.add_argument(
        "--all", action="store_true", help="include retired workers (hidden by default)"
    )
    st.add_argument(
        "--json", action="store_true", help="machine-readable rows (used by pm-supervisor.ps1)"
    )
    r = sub.add_parser("retire")
    r.add_argument("--name", required=True)
    r.add_argument(
        "--force",
        action="store_true",
        help="retire a busy entry that recorded no PID or only a PID that cannot be matched to a process "
        "(cannot be judged); never overrides a process proven to be the worker's",
    )
    r.add_argument(
        "--purge-transcript",
        action="store_true",
        help="also delete the worker's own Claude transcript <session_id>.jsonl, its <session_id>/ directory and "
        "the emptied project folder (decision 501); turn logs stay",
    )
    rt = sub.add_parser(
        "recover-tree",
        help="release a row left tree_unverified, only when its recorded launcher and worker "
        "identities are gone and its tree-owner receipt binds them; then retire it. A Codex or Agy "
        "row also needs its retained worktree lease to name the recorded launcher, and its "
        "worktree is released only after the post-turn ACL check and the scratch cleanup pass",
    )
    rt.add_argument("--name", required=True)
    rt.add_argument(
        "--worktree-only",
        action="store_true",
        help="rerun only the worktree release (post-turn ACL check, scratch cleanup, lease "
        "unlink) of a native row this command already recovered and left quarantined; "
        "refused when the lease file is gone",
    )
    a = ap.parse_args()
    if a.cmd == "recover-tree":
        return recover_tree(a.name, a.worktree_only)
    if a.cmd in ("start", "send"):
        if (ROOT / ".git").is_file():
            ap.error(
                "run start and send from the canonical checkout launcher; use --cwd for the worktree"
            )
        if a.timeout_minutes is not None and a.timeout_minutes <= 0:
            ap.error("--timeout-minutes must be positive")
    codex_start: dict[str, Any] | None = None
    agy_start: dict[str, Any] | None = None
    if a.cmd == "start":
        if a.backend != "agy" and a.agy_config:
            ap.error("--agy-config applies to Agy workers only")
        if a.backend == "codex":
            codex_start = codex_start_fields(ap, a)
        elif a.backend == "agy":
            agy_start = agy_start_fields(ap, a)
        else:
            apply_profile(ap, a)

    return leased_worker_command(ap, a, codex_start, agy_start)


def leased_worker_command(
    ap: argparse.ArgumentParser,
    a: argparse.Namespace,
    codex_start: dict[str, Any] | None,
    agy_start: dict[str, Any] | None,
) -> int:
    native = codex_start is not None or agy_start is not None
    if a.cmd in {"send", "retire"}:
        selected = load().get(a.name)
        if a.cmd == "send":
            require_agy_resume_verdict(selected)
        if isinstance(selected, dict) and selected.get("tree_unverified"):
            raise SystemExit(
                "owned tree exit unverified; PM must inspect its ownership before resume or retirement"
            )
        native = isinstance(selected, dict) and selected.get("backend") in {"codex", "agy"}
        if (
            a.cmd == "send"
            and native
            and isinstance(selected, dict)
            and "tree_recovered" in selected
        ):
            # A recovered turn was never validated: the row is retired, never resumed.
            raise SystemExit(
                f"worker {a.name}: its owned tree was recovered, not verified; retire it, do not resume"
            )
        if a.cmd == "retire" and isinstance(selected, dict) and selected.get("backend") == "codex":
            # Invalid legacy rows cannot launch; retain their metadata-only
            # retirement path, which explicitly skips scratch/session cleanup.
            native = sibling("codex_backend").stored_codex_problem(selected.get("codex")) is None
    if not native:
        if a.cmd == "retire":
            return worker_command(ap, a, codex_start, agy_start, None, (copy.deepcopy(selected),))
        return worker_command(ap, a, codex_start, agy_start)
    acl = sibling("worktree_acl")
    try:
        return execute_leased_command(ap, a, codex_start, agy_start)
    except acl.TreeUnverifiedError as exc:
        print(str(exc), file=sys.stderr)
        return int(exc.exit_code)
    except ValueError as exc:
        if a.cmd == "retire":
            held = load().get(a.name)
            if isinstance(held, dict) and held.get("worktree_quarantined") is True:
                raise SystemExit(
                    f"{exc}; worktree quarantined: run `recover-tree --name {a.name} --worktree-only` first"
                ) from exc
            if isinstance(held, dict) and "lease_retained" in held:
                raise SystemExit(
                    f"{exc}; worktree lease retained: run `recover-tree --name {a.name}` first"
                ) from exc
            raise SystemExit(str(exc)) from exc
        raise


def execute_leased_command(
    ap: argparse.ArgumentParser,
    a: argparse.Namespace,
    codex_start: dict[str, Any] | None,
    agy_start: dict[str, Any] | None,
) -> int:
    with contextlib.ExitStack() as leases:
        lease_root = None
        agy_lease = agy_start is not None
        binding = None
        lease_session = None
        if codex_start is not None:
            lease_root = (Path(a.cwd), codex_start["codex"]["acl"])
        elif agy_start is not None:
            lease_root = (Path(a.cwd), agy_start["agy"]["config"]["runtime"]["acl"])
        elif a.cmd in {"send", "retire"}:
            lease_entry = load().get(a.name)
            if isinstance(lease_entry, dict) and lease_entry.get("backend") in {"codex", "agy"}:
                backend = sibling(lease_entry["backend"] + "_backend")
                if a.cmd == "send":
                    backend.require_worker(lease_entry)
                policy = (
                    lease_entry["codex"]["acl"]
                    if lease_entry["backend"] == "codex"
                    else lease_entry["agy"]["config"]["runtime"]["acl"]
                )
                lease_root = (Path(lease_entry["cwd"]), policy)
                agy_lease = lease_entry["backend"] == "agy"
                lease_session = lease_entry["session_id"]
                if not isinstance(lease_session, str) or not lease_session:
                    raise SystemExit(
                        "native worker stored session identity is missing; PM must inspect and restart"
                    )
        if lease_root is not None:
            leases.enter_context(sibling("worktree_acl").lease(ROOT, *lease_root))
            backend_name = "agy" if agy_lease else "codex"
            binding = sibling("worktree_acl").TurnBinding(
                backend_name,
                str(lease_root[0].resolve()),
                lease_session,
            )
        try:
            if lease_root is not None and sibling("owned_process_tree").pending_for(lease_root[0]):
                raise sibling("worktree_acl").TreeUnverifiedError(
                    "owned tree exit unverified; worktree lease retained for PM"
                )
            return worker_command(ap, a, codex_start, agy_start, binding)
        finally:
            if lease_root is not None and sibling("owned_process_tree").pending_for(lease_root[0]):
                raise sibling("worktree_acl").TreeUnverifiedError(
                    "owned tree exit unverified; worktree lease retained for PM"
                )


def worker_command(
    ap: argparse.ArgumentParser,
    a: argparse.Namespace,
    codex_start: dict[str, Any] | None,
    agy_start: dict[str, Any] | None,
    lease_binding: Any = None,
    retirement_snapshot: tuple[Any] | None = None,
) -> int:
    if a.cmd == "status":
        rows = status_rows(a.all)
        if a.json:
            print(json.dumps(rows))
            return 0
        for row in rows:
            print(format_row(row))
        hidden = 0 if a.all else sum(1 for w in load().values() if w.get("status") == "retired")
        if hidden:
            print(f"({hidden} retired workers hidden; --all lists them)")
        return 0
    if a.cmd == "retire":
        with RegistryLock():
            data = load()
            entry = data.get(a.name)
            if not isinstance(entry, dict):
                raise SystemExit(f"worker {a.name} is not registered")
            if lease_binding is None:
                if retirement_snapshot is None or entry != retirement_snapshot[0]:
                    raise SystemExit(
                        "worker binding changed before unleased retirement; cleanup refused"
                    )
                native_required = entry.get("backend") == "agy" or (
                    entry.get("backend") == "codex"
                    and sibling("codex_backend").stored_codex_problem(entry.get("codex")) is None
                )
                if native_required:
                    raise SystemExit("native retirement requires its matching worktree lease")
            if lease_binding is not None and not lease_binding.matches(entry):
                raise SystemExit("worker lease binding changed before retirement; cleanup refused")
            if entry.get("tree_unverified"):
                raise SystemExit(
                    "owned tree exit unverified; PM must inspect its ownership before retirement"
                )
            if a.purge_transcript and entry.get("backend") not in BACKENDS:
                raise SystemExit("transcript purge refused: stored backend identity unknown")
            running = live_processes(entry)
            if running:
                raise SystemExit(
                    f"worker {a.name} still runs ({', '.join(running)}); stop its process tree first"
                )
            if (
                entry.get("status") == "busy"
                and not as_pid(entry.get("launcher_pid"))
                and not a.force
            ):
                raise SystemExit(
                    f"worker {a.name} is busy and recorded no PID, so it cannot be judged; use --force once you "
                    "verified that nothing runs"
                )
            unverified = recorded_processes(entry, UNKNOWN)
            if unverified and not a.force:
                raise SystemExit(unverifiable_message(a.name, unverified))
            entry["status"] = "retired"
            for key in (*PROCESS_KEYS, "current_log"):
                entry.pop(key, None)
            save(data)
            failed: list[str] = []
            deferred: dict[str, Any] | None = None
            if entry.get("backend") == "agy":
                try:
                    sibling("agy_backend").clean_scratch(entry)
                except (OSError, ValueError) as exc:
                    print(f"Agy cleanup skipped: incompatible or unsafe binding: {exc}")
            if entry.get("backend") == "codex":
                # Host-side cleanup of the worker's own scratch directory (Codex cannot delete what it created there).
                problem = sibling("codex_backend").stored_codex_problem(entry.get("codex"))
                if problem:
                    print(
                        f"worker {a.name} retired; incompatible stored configuration ({problem}); cleanup skipped"
                    )
                else:
                    # The purge can run for minutes: it and the scratch cleanup run after the registry lock is
                    # released (the worktree lease still serializes this worktree).
                    deferred = copy.deepcopy(entry)
            if a.purge_transcript:
                if entry.get("backend") == "agy":
                    print(
                        "Agy auth/conversation stores are never inspected or purged by this launcher"
                    )
                elif entry.get("backend") == "codex":
                    thread = entry.get("thread_id")
                    deleted = (
                        sibling("codex_backend").purge_session(
                            Path(entry["codex"]["home"]), thread, failed
                        )
                        if thread and not problem
                        else []
                    )
                    print(
                        "Codex session purge skipped: incompatible stored configuration"
                        if problem
                        else "\n".join(f"deleted {p}" for p in deleted)
                        or "no Codex session file found"
                    )
                else:
                    stored_home = (entry.get("cli") or {}).get("home", "default")
                    # `default`: CLAUDE_PROJECTS (~/.claude/projects); an explicit home keeps its own projects folder.
                    deleted = purge_transcript(
                        str(entry.get("session_id", "")),
                        projects=None
                        if stored_home == sibling("cli_binary").DEFAULT_HOME
                        else claude_home_path(stored_home) / "projects",
                        failed=failed,
                    )
                    print("\n".join(f"deleted {p}" for p in deleted) or "no transcript found")
        if deferred is not None:
            backend = sibling("codex_backend")
            try:
                backend.purge_unreadable(deferred, ROOT)
            except backend.purge_module().PurgeRefusedError as exc:
                failed.append(f"unreadable scratch not purged: {exc}")
            failed += clean_scratch(deferred["codex"], str(deferred["cwd"]), drop_directory=True)
        if failed:
            print("\n".join(f"NOT removed {line}" for line in failed))
            print(f"worker {a.name} is retired; {len(failed)} path(s) could not be removed")
            return 1
        return 0

    if a.cmd == "notify":
        return notify(a.name, Path(a.message_file).read_text(encoding="utf-8-sig"))

    message = Path(a.message_file).read_text(encoding="utf-8-sig")
    lint_gate(a.cmd, a.name, message, a.lint_waive)
    # A start without a Codex or agy block is a Claude start: its CLI identity gate runs before any registry change.
    claude_start = (
        claude_start_gate(a)
        if a.cmd == "start" and codex_start is None and agy_start is None
        else None
    )
    agy_checked: str | None = None
    send_snapshot = load().get(a.name) if a.cmd == "send" else None
    if a.cmd == "send":
        require_agy_resume_verdict(send_snapshot)
        if lease_binding is not None and not lease_binding.matches(send_snapshot):
            raise SystemExit(
                "worker lease binding changed; retry the command against the current row"
            )
        if (
            isinstance(send_snapshot, dict)
            and send_snapshot.get("backend") in {"codex", "agy"}
            and lease_binding is None
        ):
            raise SystemExit("native worker turn requires its bound worktree lease")
    if agy_start is not None:
        ax = agy_start["agy"]
        sibling("agy_backend").preflight(
            {
                "agy": ax,
                "cwd": ax["cwd"],
                "model": ax["settings"]["model"],
                "effort": ax["settings"]["effort"],
            }
        )
        usage_settings = agy_start["agy"]["config"]["usage"]
    elif isinstance(send_snapshot, dict) and send_snapshot.get("backend") == "agy":
        agy_entry = send_snapshot
        if a.effort or a.timeout_minutes is not None:
            ap.error(
                "Agy send retains the qualified stored role; restart with an explicit start override"
            )
        sibling("agy_backend").preflight(agy_entry)
        agy_checked = agy_entry["session_id"]
        usage_settings = agy_entry["agy"]["config"]["usage"]
    else:
        usage_settings = turn_usage_settings(a, codex_start)
    with RegistryLock():
        data = load()
        if a.cmd == "send":
            require_agy_resume_verdict(data.get(a.name))
        require_admission(data, guard_config()["worker_runtime"]["project_busy_cap"])
        if a.cmd == "send":
            selected = data.get(a.name)
            if not isinstance(selected, dict) or selected.get("backend") not in BACKENDS:
                raise SystemExit("stored backend identity missing or invalid; restart explicitly")
            if selected.get("tree_unverified"):
                raise SystemExit("owned tree exit unverified; resume refused")
            if type(selected.get("timeout_minutes")) is not int or selected["timeout_minutes"] <= 0:
                raise SystemExit("stored timeout_minutes missing or invalid; restart explicitly")
        if (
            a.cmd == "send"
            and lease_binding is not None
            and not lease_binding.matches(data.get(a.name))
        ):
            raise SystemExit("worker lease binding changed after preflight; no turn started")
        if a.cmd == "start":
            old = data.get(a.name)
            if isinstance(old, dict):
                if old.get("tree_unverified"):
                    raise SystemExit("owned tree exit unverified; name reuse refused")
                if old.get("status") != "retired":
                    raise SystemExit(f"worker {a.name} exists; retire it first")
                running = live_processes(old)
                if running:
                    raise SystemExit(
                        f"a process of the retired worker {a.name} still runs ({', '.join(running)}): "
                        "the name cannot be reused until it ends"
                    )
                unverified = recorded_processes(old, UNKNOWN)
                if unverified:
                    raise SystemExit(unverifiable_message(a.name, unverified))
            cwd = Path(a.cwd).resolve()
            if a.backend in {"codex", "agy"} and (
                lease_binding is None
                or not lease_binding.matches({"backend": a.backend, "cwd": str(cwd)})
            ):
                raise SystemExit("native worker start requires its bound worktree lease")
            if not cwd.is_relative_to(ROOT):
                raise SystemExit("cwd must be inside the project root")
            worktrees = (ROOT / guard_config()["git_guard"]["worktrees_dir"]).resolve()
            task_file = validate_task_file(a.task_file, cwd, worktrees)
            if agy_start is not None and task_file:
                ax = agy_start["agy"]
                if ax["settings"]["access"] == "readonly" and Path(task_file) not in list(
                    map(Path, ax["reports"])
                ):
                    raise SystemExit(
                        "Agy task file must be an explicitly configured report path for this readonly role"
                    )
            if a.git_guard == "merge":
                if a.tool_guard != "on":
                    raise SystemExit("--git-guard merge needs --tool-guard on")
                if not cwd.is_relative_to(worktrees) or cwd == worktrees:
                    raise SystemExit(
                        f"--git-guard merge needs --cwd inside a worktree under {worktrees}"
                    )
            if agy_start is not None:
                ax = agy_start["agy"]
                data[a.name] = {
                    "backend": "agy",
                    "session_id": str(uuid.uuid4()),
                    "conversation_id": None,
                    "model": ax["settings"]["model"],
                    "effort": ax["settings"]["effort"],
                    "cwd": str(cwd),
                    "created": now(),
                    "turns": 0,
                    "profile": a.profile,
                    "timeout_minutes": ax["settings"]["timeout_minutes"],
                    "autocompact_window": None,
                    "hooks": {"task_file": task_file},
                    "agy": ax,
                }
            elif codex_start is not None:
                # A fresh binding: new registry id, no thread id until the first turn reports one (a retired name
                # restarted never resumes its predecessor's thread).
                data[a.name] = {
                    "backend": "codex",
                    "session_id": str(uuid.uuid4()),
                    "thread_id": None,
                    "model": codex_start["model"],
                    "effort": codex_start["effort"],
                    "cwd": str(cwd),
                    "created": now(),
                    "turns": 0,
                    "profile": a.profile,
                    "timeout_minutes": codex_start["codex"]["timeout_minutes"],
                    "autocompact_window": None,
                    "hooks": {"ctx_nudge": "off", "loop_window": 0, "task_file": task_file},
                    "codex": codex_start["codex"],
                }
            else:
                assert claude_start is not None  # a start without a Codex block is a Claude start
                data[a.name] = claude_entry(a, cwd, task_file, *claude_start)
        else:
            w = data.get(a.name)
            if not w or w["status"] == "retired":
                raise SystemExit(f"worker {a.name} is not available")
            if w["backend"] == "claude":
                model_id(w.get("model"), "model")
                if w.get("advisor") is not None:
                    model_id(w["advisor"], "advisor")
            if w.get("backend") == "codex":
                sibling("codex_backend").require_worker(w)
            if w.get("backend") == "agy":
                if w.get("session_id") != agy_checked:
                    raise SystemExit("Agy worker changed after preflight; send refused")
                sibling("agy_backend").require_worker(w)
                if not w.get("conversation_id"):
                    raise SystemExit("Agy worker has no recorded conversation; retire and restart")
            running = live_processes(w)
            if running:
                raise SystemExit(
                    f"worker {a.name} is not available: {', '.join(running)} still runs"
                )
            unverified = recorded_processes(w, UNKNOWN)
            if unverified:
                raise SystemExit(unverifiable_message(a.name, unverified))
            if w["status"] == "busy":
                pid = as_pid(w.get("launcher_pid"))
                if not pid:
                    raise SystemExit(f"worker {a.name} is not available")
                # Claude and Codex can resume after launcher loss. The agy verdict gate has already run.
                print(f"WARNING: {a.name} was busy but its launcher (pid {pid}) is gone; resuming")
            if a.effort:
                w["effort"] = (
                    sibling("codex_backend").validate_effort("--effort", a.effort)
                    if w.get("backend") == "codex"
                    else a.effort
                )
            ttl_minutes = 60 if w.get("cache_ttl", "1h") == "1h" else 5
            if w.get("last_used") and w["backend"] == "claude":
                idle_minutes = (
                    dt.datetime.now() - dt.datetime.fromisoformat(w["last_used"])
                ).total_seconds() / 60
                if idle_minutes > ttl_minutes:
                    # The cache expired: resuming rewrites the whole context at the write
                    # price. A fresh worker with a short handoff is usually cheaper.
                    print(
                        f"WARNING: {a.name} idle {idle_minutes:.0f} min > TTL {ttl_minutes} min; "
                        f"resume rewrites about {w.get('context_tokens')} tokens"
                    )
        w = data[a.name]
        log_number = next_log_number(JOBS / a.name, w.get("turns", 0))
        if w.get("backend") == "agy":
            w.pop("agy_verified_turn", None)
        for key in (
            PROCESS_KEYS
        ):  # none of the previous turn's processes runs (checked above): drop stale identities
            w.pop(key, None)
        w.update(
            status="busy",
            label=a.label or w.get("label", ""),
            last_used=now(),
            launcher_pid=os.getpid(),
            current_log=f"{log_number:03d}.jsonl",
        )
        launcher_created = own_start(os.getpid())
        if launcher_created is None:
            raise SystemExit("launcher process identity unknown; admission refused")
        w["launcher_created"] = launcher_created
        save(data)
    timeout = a.timeout_minutes if a.timeout_minutes is not None else w["timeout_minutes"]
    return run_turn(
        a.name,
        {**w, "_usage": usage_settings},
        message,
        resume=a.cmd == "send",
        timeout_minutes=timeout,
        log_number=log_number,
    )


def claude_start_gate(a: argparse.Namespace) -> tuple[dict[str, Any], dict[str, str]]:
    """The `claude` block of cli_runtime.json and the identity of the installed Claude Code, before any registry
    change or process; a refusal exits (run before the registry lock: the version check spawns a process)."""
    guard_config()
    cli = claude_runtime()
    return cli, claude_identify(cli, Path(a.cwd).resolve())


def claude_entry(
    a: argparse.Namespace,
    cwd: Path,
    task_file: str | None,
    cli: dict[str, Any],
    binary: dict[str, str],
) -> dict[str, Any]:
    """Registry entry of a new Claude worker (validates the window and nudge, and that the hook interpreter exists).
    `cli` and `binary` are the runtime settings and the identity the start gate recorded; every later turn is checked
    against them."""
    if type(a.loop_warning) is not int or a.loop_warning < 0:
        raise SystemExit("loop_warning must be a nonnegative integer")
    if type(a.timeout_minutes) is not int or a.timeout_minutes <= 0:
        raise SystemExit("timeout_minutes must be a positive integer")
    advisor = model_id(a.advisor, "advisor")
    entry: dict[str, Any] = {
        "backend": "claude",
        "timeout_minutes": a.timeout_minutes,
        "cli": cli,
        "binary": binary,
        "session_id": str(uuid.uuid4()),
        "model": model_id(a.model, "model"),
        "effort": a.effort,
        "cwd": str(cwd),
        "created": now(),
        "turns": 0,
        "cache_ttl": a.cache_ttl,
        "profile": a.profile,
        "mcp": a.mcp,
        "advisor": None if advisor == "off" else advisor,
        "hooks": {
            "process_guard": a.process_guard == "on",
            "ctx_nudge": validate_ctx_nudge(a.ctx_nudge),
            "loop_window": a.loop_warning,
            "tool_guard": a.tool_guard == "on",
            "git_guard": a.git_guard,
            "task_file": task_file,
        },
    }
    window = validate_autocompact_window(a.autocompact_window)
    problem = nudge_window_error(entry["hooks"]["ctx_nudge"], window)
    if problem:
        raise SystemExit(problem)
    entry["autocompact_window"] = window
    venv_python()  # fail at start, not at the first turn, when the interpreter for the hooks is missing
    return entry


# Start flags that only mean something to a Claude worker (value: the argparse default); a Codex worker refuses them.
CLAUDE_ONLY_FLAGS = (
    ("cache_ttl", None),
    ("ctx_nudge", None),
    ("autocompact_window", None),
    ("mcp", "default"),
    ("advisor", None),
    ("git_guard", "readonly"),
)


def agy_start_fields(ap: argparse.ArgumentParser, a: argparse.Namespace) -> dict[str, Any]:
    backend = sibling("agy_backend")
    for attr, default in CLAUDE_ONLY_FLAGS:
        if getattr(a, attr) != default:
            ap.error(f"--{attr.replace('_', '-')} applies to Claude only")
    if not a.profile:
        ap.error("--backend agy needs an explicit --profile")
    if a.codex_config:
        ap.error("--codex-config applies to Codex only")
    config_path = Path(a.agy_config).resolve() if a.agy_config else backend.CONFIG
    cfg = backend.load_config(config_path, root=ROOT)
    given = {"model": a.model, "effort": a.effort, "timeout_minutes": a.timeout_minutes}
    ax = backend.resolve_worker(
        cfg,
        a.profile,
        ROOT,
        Path(a.cwd),
        a.name,
        config_path,
        {key: value for key, value in given.items() if value is not None},
    )
    return {"agy": ax}


def codex_start_fields(ap: argparse.ArgumentParser, a: argparse.Namespace) -> dict[str, Any]:
    """Validated settings of a new Codex worker (`start --backend codex`): the role of codex_profiles.json, explicit
    --model/--effort/--timeout-minutes flags on top, resolved to absolute paths. Refuses what a Codex worker cannot honour."""
    backend = sibling("codex_backend")
    for attr, default in CLAUDE_ONLY_FLAGS:
        if getattr(a, attr) != default:
            ap.error(
                f"--{attr.replace('_', '-')} applies to claude workers only (Codex has no such mechanism)"
            )
    if not a.profile:
        ap.error("--backend codex needs --profile <role of codex_profiles.json>")
    config_path = Path(a.codex_config).resolve() if a.codex_config else None
    cfg = backend.load_codex_config(config_path)
    cwd = Path(a.cwd).resolve()
    if not cwd.is_relative_to(ROOT):
        raise SystemExit("cwd must be inside the project root")
    given = {"model": a.model, "effort": a.effort, "timeout_minutes": a.timeout_minutes}
    overrides = {key: value for key, value in given.items() if value is not None}
    cx, model, effort = backend.resolve_worker(
        cfg, a.profile, ROOT, cwd, a.name, config_path, os.environ, overrides
    )
    return {"codex": cx, "model": model, "effort": effort, "usage": cfg["usage"], "cwd": cwd}


def codex_gates(worker: dict[str, Any], name: str | None = None) -> None:
    """Refusals before any registry change or process: files exist, the installed codex is identified and has a
    passing hook-probe record, the secrets deny is proven (fail closed). On `send` (`name` given) an identity the
    row's `binary_change=reverify` policy accepted (every check passed on the new binary) is stored back before the turn."""
    backend = sibling("codex_backend")
    backend.require_worker(worker)
    if name is not None:
        backend.require_resolved(worker["codex"])  # a stored worker was identified at start
    backend.preflight(worker["codex"], ROOT)
    env = backend.child_env(worker, os.environ, ROOT)
    changed = backend.binary_gate(worker["codex"], env, Path(worker["cwd"]), os.environ.get("PATH"))
    backend.startup_check(worker, ROOT, env)
    if changed and name is not None and "session_id" in worker:
        update_entry(name, worker["session_id"], {"codex": worker["codex"]})


def turn_usage_settings(
    a: argparse.Namespace, codex_start: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Ledger settings of this turn, and the Codex gates (run before the registry lock: the check spawns a process).

    A Codex worker's settings come from its own config file and a refusal stops the turn. A Claude worker uses the
    tracked file's `usage` block; if that is unreadable the ledger is skipped with a warning (Claude turns still run)."""
    backend = sibling("codex_backend")
    if a.cmd == "start" and codex_start is not None:
        codex_gates(
            {
                "cwd": str(codex_start["cwd"]),
                "codex": codex_start["codex"],
                "model": codex_start["model"],
                "effort": codex_start["effort"],
            }
        )
        return dict(codex_start["usage"])
    entry = load().get(a.name) if a.cmd == "send" else None
    if (
        isinstance(entry, dict)
        and entry.get("backend") == "codex"
        and entry.get("status") != "retired"
    ):
        backend.require_worker(entry)
        if a.effort:
            entry = {**entry, "effort": backend.validate_effort("--effort", a.effort)}
        backend.require_thread(entry)
        codex_gates(entry, a.name)
        return dict(backend.load_usage_settings(Path(entry["codex"]["config_path"])))
    if isinstance(entry, dict) and entry.get("status") != "retired":
        claude_send_gate(
            a.name, entry
        )  # a Claude worker: stale rows and a changed binary are refused here
    try:
        return dict(backend.load_usage_settings(None))
    except SystemExit as exc:
        print(f"WARNING: no ledger for this turn ({exc})", file=sys.stderr)
        return None


if __name__ == "__main__":
    sys.exit(main())
