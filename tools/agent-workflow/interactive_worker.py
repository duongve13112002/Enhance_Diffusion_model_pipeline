"""Interactive CLI workers: Claude Code, Codex and Antigravity (agy) in their own console windows (task cliint).

Decisions 904-915: workers are interactive sessions the user can watch and type into; every print-mode setting carries
over except the OS sandbox (908), whose role the hooks take over (911-913: deny paths on every tool, fail closed on
paths built at run time). Codex starts only with a per-task user go (905).

    start   --backend claude|codex|agy --name N --role R --cwd ABS --brief ABS --result ABS [--model M] [--effort E]
    status  [--name N]          state, liveness by creation time, idle/result, chat route
    chat    --name N --message T [--interrupt]
    stop    --name N            kill the console tree (recorded PID + creation time), keep the row
    retire  --name N            stop and close the row
    watch   --name N            detached: marks exit, closes an idle console after `<backend>.idle_close_minutes`
    wait    --name N [--poll-seconds S] [--idle-minutes M]   background: 0 result, 3 dead, 4 timeout, 5 unknown,
                                6 idle at prompt (no result, no progress for the role's `wait_idle_minutes`, n7idle)

Chat (Step 0 Q4): a busy Claude worker gets the mailbox (PostToolUse ctx_nudge and the Stop hook worker_chat.py
deliver it); a busy Codex worker gets `codex queue --thread <id> --message <text>` (PM-measured grammar; delivery
to a running TUI is live probe P2 and reported as unmeasured) or the mailbox its Stop hook claims; agy has no
qualified mid-turn route, so a busy agy worker needs `--interrupt`. An idle or closed worker is resumed in a new
console with the message. Configuration: interactive_workers.json (every field required).
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, NoReturn

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "hooks"))
import pm_invariants  # noqa: E402

import cli_binary  # noqa: E402
import cli_worker as cw  # noqa: E402
import shared_file  # noqa: E402
import tool_marks  # noqa: E402
import wait_idle  # noqa: E402

CONFIG = TOOLS / "interactive_workers.json"
BACKENDS = ("claude", "codex", "agy")
CHAT_MODES = {"claude": ("mailbox",), "codex": ("queue", "mailbox"), "agy": ("resume",)}
# artifact-bound: Claude Code's documented permission modes; bypass forms are refused (no `--dangerously-*`, 908).
CLAUDE_PERMISSION_MODES = ("acceptEdits", "auto", "default", "dontAsk", "plan")
CODEX_SANDBOXES = ("read-only", "workspace-write", "danger-full-access")
CODEX_APPROVALS = ("untrusted", "on-request", "never")
STATES = ("running", "idle", "closed", "retired")
LIVE_STATES = ("running", "idle")  # protocol-bound: registry states that own a console
IDENTITY_KEYS = (
    "console_pid",
    "console_created",
)  # protocol-bound: one console of a row (compare-and-set)
UNMANAGED = "the row has no console_pid (written by an earlier launcher) and is not managed here"
NAME = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}"
)  # protocol-bound: registry key, file and window-title safe
TITLE = re.compile(r"[A-Za-z0-9 _.:-]{1,40}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
THREAD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{7,127}")
POSIX_SCRIPT_TOKEN = "{script}"  # protocol-bound: console.posix template placeholder
AGY_POLICY_ENV = (
    "AGENT_WORKFLOW_AGY_POLICY"  # artifact-bound: read by hooks/agy_interactive_guard.py
)
AGY_POLICY_SCHEMA = "agy-interactive-policy/1"  # artifact-bound
AGY_POLICIES = "agy-policies"  # artifact-bound: folder under jobs_dir
# artifact-bound: agy.log line that names the conversation (peer-measured, prompt-enhancer probe 4).
AGY_LOG_CONVERSATION = re.compile(r"user message to conversation ([0-9a-fA-F-]{36})")
CREATE_NEW_CONSOLE = 0x00000010  # protocol-bound: Win32 process creation flag
CREATE_NO_WINDOW = 0x08000000  # protocol-bound: Win32 process creation flag
GIB = 1 << 30
QUEUE_TIMEOUT_SECONDS = 60  # safety-bound: one `codex queue` call never blocks the launcher longer
# PowerShell needs these to start in a reduced agy environment (not credentials).
AGY_SHELL_ENV = ("SYSTEMDRIVE", "PROGRAMDATA", "PROGRAMFILES", "TEMP", "TMP", "PSMODULEPATH")


class Refused(SystemExit):
    """A launch or chat refusal with a reason for the PM."""


def refuse(message: str) -> NoReturn:
    raise Refused(f"interactive_worker: {message}")


def now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def stamp(value: dt.datetime | None = None) -> str:
    return (value or now()).isoformat(timespec="seconds")


# --- configuration ------------------------------------------------------------------------------------------------


def _relative(field: str, value: object, *, under_tmp: bool = False) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or "\\" in value
        or value.startswith(("/", "~"))
    ):
        refuse(f"{field}: expected a root-relative path with forward slashes")
    parts = value.split("/")
    if any(p in ("", ".", "..") for p in parts) or re.match(r"^[A-Za-z]:", value):
        refuse(f"{field}: {value!r} must stay inside the project root")
    if under_tmp and parts[0] != ".tmp":
        refuse(f"{field}: {value!r} must lie under .tmp/")
    return value


def _positive(field: str, value: object, kind: type = int) -> Any:
    ok = type(value) is int or (kind is float and type(value) is float)
    if not ok or value <= 0:  # type: ignore[operator]
        refuse(f"{field}: expected a positive {'number' if kind is float else 'integer'}")
    return value


def _exact(field: str, value: object, keys: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        have = sorted(value) if isinstance(value, dict) else type(value).__name__
        refuse(f"{field}: expected exactly {sorted(keys)}, got {have}")
    return value


def _models(field: str, value: object) -> list[str] | None:
    if value is None:
        return None
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(m, str) or not MODEL.fullmatch(m) for m in value)
    ):
        refuse(f"{field}: expected null or a non-empty list of model ids")
    if len(set(value)) != len(value):
        refuse(f"{field}: duplicate model id")
    return list(value)


def _choice(field: str, value: object, allowed: Sequence[str]) -> str:
    if value not in allowed:
        refuse(f"{field}: {value!r} is not one of {', '.join(allowed)}")
    return str(value)


def load_config(path: Path = CONFIG) -> dict[str, Any]:
    """Validate interactive_workers.json; a missing, unknown or invalid field refuses."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        refuse(f"{path.name}: unreadable or not JSON ({type(exc).__name__})")
    top = {
        "_comment", "registry", "jobs_dir", "window_title_prefix", "max_busy", "min_free_ram_gib",
        "min_free_commit_gib", "watch_poll_seconds", "protected_paths", "console", "claude", "codex", "agy",
    }  # fmt: skip
    cfg = _exact("interactive_workers.json", raw, top)
    _relative("registry", cfg["registry"], under_tmp=True)
    _relative("jobs_dir", cfg["jobs_dir"], under_tmp=True)
    if not isinstance(cfg["window_title_prefix"], str) or not TITLE.fullmatch(
        cfg["window_title_prefix"]
    ):
        refuse("window_title_prefix: 1-40 letters, digits, spaces or _.:-")
    _positive("max_busy", cfg["max_busy"])
    _positive("min_free_ram_gib", cfg["min_free_ram_gib"], float)
    _positive("min_free_commit_gib", cfg["min_free_commit_gib"], float)
    _positive("watch_poll_seconds", cfg["watch_poll_seconds"])
    protected = cfg["protected_paths"]
    if not isinstance(protected, list) or not protected:
        refuse("protected_paths: expected a non-empty list")
    for item in protected:
        _relative("protected_paths", item)
    console = _exact("console", cfg["console"], {"windows", "posix"})
    if not isinstance(console["windows"], str) or not re.fullmatch(
        r"[A-Za-z0-9_.-]+\.exe", console["windows"]
    ):
        refuse("console.windows: expected a bare executable name such as powershell.exe")
    posix = console["posix"]
    if posix is not None and (
        not isinstance(posix, list)
        or not posix
        or any(not isinstance(p, str) or not p for p in posix)
        or posix.count(POSIX_SCRIPT_TOKEN) != 1
    ):
        refuse("console.posix: expected null or an argv list with exactly one {script} token")
    common = {"allowed_models", "chat", "idle_close_minutes"}
    claude = _exact(
        "claude",
        cfg["claude"],
        common | {"permission_mode", "safety_denied_tools", "permission_prompt_slack_seconds"},
    )
    _choice("claude.permission_mode", claude["permission_mode"], CLAUDE_PERMISSION_MODES)
    _positive("claude.permission_prompt_slack_seconds", claude["permission_prompt_slack_seconds"])
    denied = claude["safety_denied_tools"]
    if (
        not isinstance(denied, list)
        or not denied
        or any(not isinstance(t, str) or not t.isidentifier() for t in denied)
    ):
        refuse("claude.safety_denied_tools: expected a non-empty list of tool names")
    if len(set(denied)) != len(denied):
        refuse("claude.safety_denied_tools: duplicate tool name")
    codex = _exact("codex", cfg["codex"], common | {"sandbox", "approval"})
    _choice("codex.sandbox", codex["sandbox"], CODEX_SANDBOXES)
    _choice("codex.approval", codex["approval"], CODEX_APPROVALS)
    agy = _exact(
        "agy",
        cfg["agy"],
        common | {"mode", "trusted_cwd", "git_context_max_bytes", "git_context_timeout_seconds"},
    )
    if not isinstance(agy["mode"], str) or not re.fullmatch(r"[a-z][a-z-]{0,31}", agy["mode"]):
        refuse("agy.mode: expected a mode name")
    _relative("agy.trusted_cwd", agy["trusted_cwd"])
    _positive("agy.git_context_max_bytes", agy["git_context_max_bytes"])
    _positive("agy.git_context_timeout_seconds", agy["git_context_timeout_seconds"], float)
    for backend in BACKENDS:
        block = cfg[backend]
        block["allowed_models"] = _models(f"{backend}.allowed_models", block["allowed_models"])
        _choice(f"{backend}.chat", block["chat"], CHAT_MODES[backend])
        _positive(f"{backend}.idle_close_minutes", block["idle_close_minutes"])
    return cfg


def role_idle_minutes(owner: str, role: Mapping[str, Any]) -> float:
    """The role's `wait_idle_minutes` (n7idle, wait_idle.py); a missing or invalid value refuses the start."""
    if wait_idle.KEY not in role:
        refuse(f"{owner}: missing field {wait_idle.KEY!r}")
    try:
        return wait_idle.minutes(role[wait_idle.KEY])
    except ValueError as exc:
        refuse(f"{owner}, field {wait_idle.KEY!r}: {exc}")


def under_root(relative: str) -> Path:
    return ROOT / Path(*relative.split("/"))


def registry_path(cfg: Mapping[str, Any]) -> Path:
    return under_root(cfg["registry"])


def jobs_dir(cfg: Mapping[str, Any]) -> Path:
    return under_root(cfg["jobs_dir"])


def protected_paths(cfg: Mapping[str, Any]) -> list[str]:
    """Absolute paths every interactive worker is denied on top of the deny_guard section: launcher state, hook
    policies and mailboxes (without the sandbox a worker could otherwise rewrite its own policy, decision 911)."""
    return [str(under_root(p)) for p in cfg["protected_paths"]]


# --- registry -----------------------------------------------------------------------------------------------------


def read_registry(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        refuse(f"registry unavailable: {type(exc).__name__}")
    try:
        data = json.loads(raw)
    except ValueError:
        refuse(f"registry {path.name} is not JSON; the PM must repair it")
    if not isinstance(data, dict) or any(not isinstance(v, dict) for v in data.values()):
        refuse(f"registry {path.name}: expected an object of rows")
    return data


def write_registry(path: Path, data: Mapping[str, Any]) -> None:
    shared_file.check_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    for attempt in range(cw.REPLACE_ATTEMPTS):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == cw.REPLACE_ATTEMPTS - 1:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(cw.REPLACE_WAIT_SECONDS)


def managed(row: Mapping[str, Any]) -> bool:
    """Rows this launcher writes always carry `console_pid`; draft rows of the earlier prototype launcher do not and
    are ignored (never counted, watched, stopped or treated as dead; review F3)."""
    return "console_pid" in row


def update_row(
    cfg: Mapping[str, Any],
    name: str,
    change: Mapping[str, Any],
    *,
    expect: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Apply `change` under the registry lock. With `expect`, only while the row still describes the same console
    (compare-and-set on IDENTITY_KEYS); None when a resume replaced it meanwhile (review F5)."""
    path = registry_path(cfg)
    with shared_file.locked(path):
        data = read_registry(path)
        if name not in data:
            refuse(f"worker {name} is not registered")
        if expect is not None and any(data[name].get(k) != expect.get(k) for k in IDENTITY_KEYS):
            return None
        data[name].update(change)
        write_registry(path, data)
        return dict(data[name])


def console_state(row: Mapping[str, Any]) -> str:
    """ALIVE / GONE / UNKNOWN of the recorded console (PID plus creation time, never the PID alone)."""
    pid = cw.as_pid(row.get("console_pid"))
    if pid is None:
        return cw.UNKNOWN
    return cw.process_state(pid, cw.as_time(row.get("console_created")))


def interactive_slots(data: Mapping[str, Any]) -> int:
    """Live interactive consoles of one registry snapshot. Identity that cannot be established refuses admission (as
    in cli_worker.require_admission); the refusal names the recovery (review F9)."""
    count = 0
    for name, row in data.items():
        if managed(row) and row.get("state") in LIVE_STATES:
            state = console_state(row)
            if state == cw.UNKNOWN:
                refuse(
                    f"worker {name}: console identity unknown; admission refused. Recovery: close its window "
                    f"by hand, then `interactive_worker.py retire --name {name} --force-unknown`"
                )
            count += state == cw.ALIVE
    return count


def registry_slots(config: Path | None = None) -> int:
    """Live interactive consoles for print-mode admission (cli_worker.require_admission; the cap is shared both
    ways, review F7). A missing registry holds no consoles."""
    cfg = load_config(config or CONFIG)
    return interactive_slots(read_registry(registry_path(cfg)))


def require_deny_block() -> None:
    """Every interactive worker runs with the deny check blocking (review F6): `deny_guard.mode` warn/off refuses."""
    mode = cw.guard_config().get("deny_guard", {}).get("mode")
    if mode != "block":
        refuse(f"guard_config deny_guard.mode is {mode!r}; interactive workers require 'block'")


def unknown_verdict(row: Mapping[str, Any]) -> str | None:
    """Why a row whose console identity is UNKNOWN may not be cleared by `retire --force-unknown`, or None when the
    recorded console provably is not running as ours: no valid PID recorded, no process with that PID, or a process
    created after this row's console start (it cannot be the console; review F9)."""
    pid = cw.as_pid(row.get("console_pid"))
    if pid is None:
        return None
    try:
        created = cw.process_start(pid)
    except cw.IdentityUnavailable:
        return f"PID {pid} runs and its identity cannot be read; close the window {row.get('title')!r} by hand"
    if created is None:
        return None
    try:
        console_start = dt.datetime.fromisoformat(str(row["started"])).timestamp()
    except (KeyError, ValueError, OverflowError, OSError):
        return f"PID {pid} runs and the row has no readable start time"
    if created > console_start + cw.PROCESS_TIME_TOLERANCE_SECONDS:
        return None
    return f"PID {pid} runs and may be this worker's console; close the window {row.get('title')!r} by hand"


def occupied(cfg: Mapping[str, Any], data: Mapping[str, Any]) -> int:
    """Slots taken across both registries (Q5): live interactive consoles plus live print-mode workers."""
    count = interactive_slots(data)
    for name, entry in cw.load().items():
        if not isinstance(entry, dict) or entry.get("status") == "retired":
            continue
        states = [cw.entry_process_state(entry, role)[1] for role in ("launcher", "worker")]
        if cw.UNKNOWN in states or entry.get("tree_unverified"):
            refuse(f"print-mode worker {name}: process identity unknown; admission refused")
        count += cw.ALIVE in states
    return count


# --- host resources -----------------------------------------------------------------------------------------------


def free_memory_gib() -> tuple[float, float]:
    """(available RAM, available commit) in GiB: GlobalMemoryStatusEx on Windows, /proc/meminfo elsewhere."""
    if sys.platform == "win32":

        class Status(ctypes.Structure):
            _fields_ = [  # protocol-bound: MEMORYSTATUSEX layout
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = Status()
        status.dwLength = ctypes.sizeof(Status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined, unused-ignore]
            refuse("free memory unreadable (GlobalMemoryStatusEx failed)")
        return status.ullAvailPhys / GIB, status.ullAvailPageFile / GIB
    try:
        lines = [
            line.split() for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines()
        ]
        fields = {words[0].rstrip(":"): int(words[1]) * 1024 for words in lines if len(words) >= 2}
        commit = fields["CommitLimit"] - fields["Committed_AS"]
        return fields["MemAvailable"] / GIB, commit / GIB
    except (OSError, KeyError, ValueError) as exc:
        refuse(f"free memory unreadable ({type(exc).__name__}); admission refused")
        raise


# --- binaries -----------------------------------------------------------------------------------------------------


def native_binary(
    command: str, install_dirs: Sequence[str], protected: Sequence[Path], globs: Sequence[str] = ()
) -> dict[str, str]:
    """A native executable found only inside `install_dirs` (decision 647), never a shim; no `--version` run (913).
    `globs` are artifact-bound install layouts (npm keeps the native codex.exe under node_modules)."""
    try:
        try:
            path = Path(cli_binary.resolve_command([command], os.pathsep.join(install_dirs))[0])
        except cli_binary.BinaryError:
            hits = sorted(
                p for base in install_dirs for pattern in globs for p in Path(base).glob(pattern)
            )
            if not hits:
                raise
            path = hits[0]
        cli_binary.refuse_link_components(path)
        cli_binary.refuse_shim(path)
        cli_binary.refuse_outside_install_dirs(path, list(install_dirs))
        cli_binary.refuse_protected_location(path, list(protected))
        if sys.platform == "win32" and path.suffix.lower() != ".exe":
            raise cli_binary.BinaryError(
                f"{path} is not a native .exe (a shim re-parses arguments)"
            )
        digest, _signature = cli_binary.stable_sha256(path)
    except cli_binary.BinaryError as exc:
        refuse(f"binary refused: {exc}")
        raise
    return {"path": str(path), "sha256": digest}


def venv_python() -> str:
    return cw.venv_python()


# --- plans --------------------------------------------------------------------------------------------------------


# safety-bound: canonical files every worker's hooks run from (the hook code, its config, the interpreter). Workers
# may read and run them (test_slot), so they are no deny roots; their file tools may not write them (PM addendum 1
# item 6: a worker must never rewrite its own guard). Job files and policies are deny roots (`protected_paths`).
GUARD_WRITE_PROTECTED = ("tools/agent-workflow", ".venv")
CLAUDE_WRITE_TOOLS = (
    "Edit",
    "Write",
    "NotebookEdit",
)  # artifact-bound: Claude Code file-writing tools


def guard_write_denies() -> list[str]:
    """Claude permission deny rules for writes to the canonical guard files (shell writes there are refused by
    tool_guard's write guard, which admits only `.tmp/` and `runs/`)."""
    return [
        f"{tool}({cw.permission_path(ROOT / rel)}/**)"
        for rel in GUARD_WRITE_PROTECTED
        for tool in CLAUDE_WRITE_TOOLS
    ]


def delete_command() -> str:
    """The one way a worker deletes scratch (fix round 4): `rm -rf` / `Remove-Item -Recurse` on a working folder
    stops an interactive Claude Code console at a built-in prompt nobody answers."""
    return f"{Path(venv_python()).as_posix()} -B {(TOOLS / 'delete_scratch.py').as_posix()} <absolute folder>"


# Measured by the PM 2026-12-10 (fix round 4, addendum 3): agy's shell runs in an AppContainer that may only traverse
# the main `.git`, so a worktree's gitdir is unreadable there ("not a git repository"). ACLs are never changed: agy
# workers get no git, deliver through files and leave git to the PM. A known agy limit, never a launch failure.
AGY_NO_GIT = (
    "Git does not work in your shell here (agy's sandbox cannot read the worktree's git data): do not run git, "
    "deliver everything as files, and leave every git step to the PM. The launcher wrote the worktree's git state "
    "(status, last commits, bounded diff) to {context}; read it there. "
)


def git_context_path(cwd: Path, name: str) -> Path:
    """`<worktree>/.tmp/git-context-<name>.md`: the PM's addendum named `<job>/`, but the jobs dir is a deny root
    for every access (reads too), so the worker could not open it there; `.tmp/` is git-ignored, so the snapshot
    never shows in the status it reports, and the name keeps two workers on one worktree apart."""
    return cwd / ".tmp" / f"git-context-{name}.md"


# safety-bound: `.secrets*` paths never enter the snapshot, even when tracked or untracked-but-not-ignored (git's
# own output already leaves out ignored files).
GIT_EXCLUDES = (":(exclude,glob)**/.secrets*", ":(exclude,glob)**/.secrets*/**")
GIT_SECTIONS = (  # protocol-bound: read-only git queries of the snapshot
    ("git status --short", ("status", "--short", "--", ".", *GIT_EXCLUDES)),
    ("git log --oneline -5", ("log", "--oneline", "-5")),
    ("git diff", ("diff", "--", ".", *GIT_EXCLUDES)),
)


def write_git_context(
    cwd: Path, name: str, agy: Mapping[str, Any], run: Any = subprocess.run
) -> Path:
    """Write `git_context_path` for an agy worker, from outside its sandbox (addendum 4). Read-only: optional
    locks are off, so `git status` never rewrites the index. Each section is cut at `agy.git_context_max_bytes`; a
    failing git call is reported in the file, never hidden (the launch goes on: no git is a known agy limit)."""
    cap, parts = agy["git_context_max_bytes"], [f"# Git state of {cwd.as_posix()} ({stamp()})\n"]
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    for title, args in GIT_SECTIONS:
        try:
            done = run(["git", "-C", str(cwd), "--no-pager", *args], capture_output=True, env=env,
                       timeout=agy["git_context_timeout_seconds"], check=False)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as exc:
            parts.append(f"\n## {title}\n\n(git could not run: {type(exc).__name__})\n")
            continue
        if done.returncode != 0:
            parts.append(f"\n## {title}\n\n(git failed: exit {done.returncode})\n")
            continue
        body = done.stdout
        text = body[:cap].decode("utf-8", errors="replace")
        if len(body) > cap:
            text += f"\n[cut at {cap} of {len(body)} bytes: agy.git_context_max_bytes]\n"
        parts.append(f"\n## {title}\n\n```\n{text or '(empty)'}\n```\n")
    target = git_context_path(cwd, name)
    try:
        target.parent.mkdir(exist_ok=True)
        shared_file.check_path(target)  # a planted link must never redirect the launcher's write
        target.write_text("".join(parts), encoding="utf-8")
    except OSError as exc:
        refuse(f"cannot write the git context {target}: {exc}")
    return target


def codex_shell_rule(platform: str = sys.platform) -> str:
    """What codex_guard admits, told before the first command: a refusal shows the worker one fixed text without the
    reason. No double quotes here: Windows PowerShell breaks them in a native argument."""
    if platform == "win32":
        read = "`Get-Content -LiteralPath README.md -TotalCount 40`, `Select-String -LiteralPath README.md -Pattern '^#'`"
        never = (
            "variables (`$x`, `$_`, `$env:X`), `$(...)`, `@(...)`, script blocks `{...}`, file text piped into "
            "another command, or text piped into `Set-Content`"
        )
    else:
        read = "`head -n 40 README.md`, `grep -n '^#' README.md`"
        never = "variables (`$x`), `$(...)`, or file text piped into another command"
    return (
        "Your shell guard refuses a command it cannot read literally (`tool input refused by host policy`). Read "
        f"files with plain shell commands, you have no other read tool: {read}, `git log -1 --format=%h`. Never use "
        f"{never}. "
    )


def codex_write_rule(allowed_tools: Sequence[str], platform: str = sys.platform) -> str:
    """How this role writes files, from the tool list codex_guard admits by. Same quoting limit as above."""
    if "apply_patch" in allowed_tools:
        how = "Write files with the apply_patch tool."
    else:
        if platform == "win32":
            first = "`Set-Content -LiteralPath '<absolute path>' -Value 'line 1','line 2'`"
            more = "`Add-Content -LiteralPath '<absolute path>' -Value 'line 3','line 4'`"
        else:
            first = "`printf '%s\\n' 'line 1' 'line 2' > '<absolute path>'`"
            more = "`printf '%s\\n' 'line 3' 'line 4' >> '<absolute path>'`"
        how = (
            f"You have no patch tool: apply_patch is refused for your role. Write files only with {first}, one "
            "single-quoted item per line, with no `$` or apostrophe in the text. Write a few lines at a time: that "
            f"command first, then {more} for each next part. A refusal of either form usually comes from a word or "
            "sign in the text, so use plain words: for example no `*`, `~` or backtick, no agent program name (codex, "
            "claude, agy, gemini), no `.secrets` and no single letter before a colon. Reword the refused part and try "
            "again."
        )
    return (
        f"{how} Do not write files with inline interpreter code (`python -c`, `node -e`) or a here-document. The "
        "guard refuses a program that has several lines, is long, or reaches the interpreter through a pipe or "
        "here-document."
    )


def brief_prompt(
    brief: Path, cwd: Path, result: Path, backend: str, git_context: Path | None = None
) -> str:
    if backend == "agy" and git_context is None:
        raise ValueError("an agy prompt needs its git-context file")
    writing = (
        "Use absolute paths for every file you write. " + codex_shell_rule()
        if backend == "codex"
        else "Use absolute paths for every file you write, and write files with the file tool or a command that "
        "names the literal path (never a path held in a shell variable: the guard refuses it). "
    )
    return (
        f"Read the complete task message at {brief.as_posix()} and do that task. Work in {cwd.as_posix()}. "
        + (AGY_NO_GIT.format(context=git_context.as_posix()) if git_context is not None else "")
        + writing
        + "Keep commands in "
        f"the foreground. Delete scratch folders only with `{delete_command()}`, never with `rm -rf` or "
        f"`Remove-Item -Recurse`. As your very last step write your report to {result.as_posix()}."
    )


def check_model(cfg: Mapping[str, Any], backend: str, model: str) -> str:
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        refuse(f"invalid model id {model!r}")
    allowed = cfg[backend]["allowed_models"]
    if allowed is not None and model not in allowed:
        refuse(f"{backend} model {model!r} is not allowed (allowed_models: {', '.join(allowed)})")
    return model


def mailbox_dir() -> Path:
    return cw.inbox_dir()


def mailbox_file(session: str) -> Path:
    return mailbox_dir() / f"{re.sub(r'[^A-Za-z0-9_-]', '_', session)[:80]}.md"


def claude_plan(
    cfg: Mapping[str, Any], a: argparse.Namespace, job: Path, cwd: Path
) -> dict[str, Any]:
    """`claude` interactive: the print-mode hooks (cli_worker.hook_settings with the tool and process guards), the
    deny-path guards, the Stop/UserPromptSubmit chat hook, the safety denies (909) and the print-mode environment."""
    profile = cw.resolve_profile(a.role)
    model = check_model(
        cfg, "claude", a.model or profile.get("model") or refuse("Claude needs --model")
    )
    effort = a.effort or profile.get("effort") or refuse("Claude needs --effort")
    if effort not in cw.EFFORTS:
        refuse(f"invalid effort {effort!r}")
    window = profile["autocompact_window"]
    extra = protected_paths(cfg)
    hooks_cfg = {
        "process_guard": True,
        "tool_guard": True,
        "git_guard": a.git_guard,
        "task_file": a.task_file,
        "ctx_nudge": profile["ctx_nudge"],
        "loop_window": profile["loop_warning"],
        "autocompact_window": window,
        "cwd": str(cwd),
    }
    hooks = json.loads(json.dumps(cw.hook_settings(hooks_cfg)["hooks"]))
    deny_args = [arg for path in extra for arg in ("--deny-extra", path)]
    for group in hooks["PreToolUse"]:
        for hook in group["hooks"]:
            if any(str(x).endswith("/tool_guard.py") for x in hook["args"]):
                hook["args"] += ["--deny-guard", *deny_args]
    py = venv_python()
    hooks["PreToolUse"].append(
        {"matcher": "*", "hooks": [cw._hook(py, "deny_guard.py", *deny_args)]}
    )
    post = hooks.setdefault("PostToolUse", [])
    if not any("ctx_nudge.py" in " ".join(map(str, h["args"])) for g in post for h in g["hooks"]):
        # Mid-turn chat delivery needs the inbox hook even when the role has no context nudge.
        post.insert(
            0, {"matcher": "*", "hooks": [cw._hook(py, "ctx_nudge.py", "--thresholds", "off")]}
        )
    # n7idle: the PostToolUse nudge hook also stamps progress and ends its call's marker; PreToolUse starts the marker,
    # PostToolUseFailure ends it and Stop drops every marker (a call a guard refused never reaches PostToolUse).
    for group in post:
        for hook in group["hooks"]:
            if "ctx_nudge.py" in " ".join(map(str, hook["args"])):
                hook["args"] += ["--job-dir", str(job)]
    marker = ["--job-dir", str(job), "--tool-mark"]
    hooks["PreToolUse"].append(
        {"matcher": "*", "hooks": [cw._hook(py, "ctx_nudge.py", *marker, "start")]}
    )
    hooks.setdefault("PostToolUseFailure", []).append(
        {"matcher": "*", "hooks": [cw._hook(py, "ctx_nudge.py", *marker, "end")]}
    )
    state_file = job / "state.json"
    chat_args = ["--inbox-dir", str(mailbox_dir()), "--state-file", str(state_file)]
    hooks["Stop"] = [
        {
            "hooks": [
                cw._hook(py, "ctx_nudge.py", *marker, "clear"),
                cw._hook(py, "worker_chat.py", "--event", "Stop", *chat_args),
            ]
        }
    ]
    hooks["UserPromptSubmit"] = [
        {"hooks": [cw._hook(py, "worker_chat.py", "--event", "UserPromptSubmit", *chat_args)]}
    ]
    hooks["Notification"] = [
        {
            "matcher": "permission_prompt",
            "hooks": [cw._hook(py, "worker_chat.py", "--event", "Notification", *chat_args)],
        }
    ]
    settings = {
        "permissions": {
            "deny": [
                *cw.SETTINGS["permissions"]["deny"],
                *cw.LEGACY_GIT_DENIES,
                *guard_write_denies(),
            ]
        },
        "hooks": hooks,
    }
    settings_file = job / "settings.json"
    settings_file.write_text(json.dumps(settings, indent=1), encoding="utf-8")
    cli = cw.claude_runtime()
    binary = native_binary(
        cli["command"], cli["install_dirs"], [cwd, ROOT, ROOT / ".venv", jobs_dir(cfg)]
    )
    env = cw.claude_env(cli, profile["cache_ttl"], window)
    session = str(uuid.uuid4())
    argv = [
        binary["path"],
        "--model", model,
        "--effort", effort,
        "--permission-mode", cfg["claude"]["permission_mode"],
        "--settings", str(settings_file),
        "--disallowedTools", ",".join(cfg["claude"]["safety_denied_tools"]),
        "--add-dir", str(ROOT),
        "--exclude-dynamic-system-prompt-sections",
    ]  # fmt: skip
    if a.mcp == "minimal":
        mcp_file = job / "mcp-minimal.json"
        mcp_file.write_text(cw.MINIMAL_MCP_CONFIG, encoding="utf-8")
        argv += ["--strict-mcp-config", "--mcp-config", str(mcp_file)]
    # Profile "off" means no advisor (as in cli_worker.claude_entry); the CLI would read "off" as a model id.
    if profile.get("advisor") not in (None, "off"):
        argv += ["--advisor", profile["advisor"]]
    return {
        "argv": argv,
        "env": env,
        "launch_cwd": cwd,
        "model": model,
        "effort": effort,
        "timeout_minutes": profile["timeout_minutes"],
        "wait_idle_minutes": profile["wait_idle_minutes"],
        "row": {
            "session": session,
            "state_file": str(state_file),
            "binary": binary,
            "cache_ttl": profile["cache_ttl"],
        },
    }


def claude_turn(plan_argv: Sequence[str], session: str, resume: bool, prompt: str) -> list[str]:
    return [
        *plan_argv,
        *(["--resume", session] if resume else ["--session-id", session]),
        "--",
        prompt,
    ]


CODEX_NATIVE_GLOBS = (
    # artifact-bound: npm layout of the native binary (measured 2026-12-08; the `codex` shim breaks -c quoting).
    "node_modules/@openai/codex/node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe",
    "node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe",
)


def codex_plan(
    cfg: Mapping[str, Any], a: argparse.Namespace, job: Path, cwd: Path
) -> dict[str, Any]:
    """`codex` interactive (only with a user go, 905): the print-mode role, hooks, features and pins, with the deny
    table enforced by codex_guard instead of the sandbox (`-s danger-full-access -a never`, 908)."""
    if not a.codex_go or not a.codex_go.strip():
        refuse(
            "Codex runs only with a per-task user go (decision 905): pass --codex-go '<the user's words>'"
        )
    if not a.codex_config:
        refuse("Codex needs --codex-config <absolute profile path>")
    cb = cw.sibling("codex_backend")
    hooks = cb.hook_module()
    config_path = absolute("codex-config", a.codex_config)
    profiles = cb.load_codex_config(config_path)
    overrides = {k: v for k, v in (("model", a.model), ("effort", a.effort)) if v}
    cx, model, effort = cb.resolve_worker(
        profiles, a.role, ROOT, cwd, a.name, config_path, os.environ, overrides
    )[:3]
    check_model(cfg, "codex", model)
    cx["deny"] = list(dict.fromkeys([*cx["deny"], *protected_paths(cfg)]))
    mailbox = str(mailbox_file(f"iw-codex-{a.name}")) if cfg["codex"]["chat"] == "mailbox" else None
    worker = {
        "codex": cx,
        "cwd": str(cwd),
        "hooks": {"task_file": a.task_file},
        "thread_id": None,
        "interactive": {"mailbox": mailbox},
    }
    policy = hooks.prepare(worker)
    table = hooks.declaration(cx, cwd, cb.venv_layout(Path(cx["venv_dir"]))[1])
    env = cb.child_env(worker, os.environ, ROOT)
    binary = native_binary(
        cx["command"][0],
        cx["install_dirs"],
        [cwd, ROOT, ROOT / ".venv", jobs_dir(cfg)],
        CODEX_NATIVE_GLOBS,
    )
    items = [
        f"model_reasoning_effort={cb.toml_string(effort)}",
        f"web_search={cb.toml_string(cx['web_search'])}",
        cb.SERVICE_TIER_PIN,
        cb.FAST_MODE_PIN,
        *(f"features.{f}=false" for f in cx["disabled_features"]),
        "features.hooks=true",
        "hooks=" + hooks.toml(table),
    ]
    argv = [
        binary["path"],
        "-m",
        model,
        "-s",
        cfg["codex"]["sandbox"],
        "-a",
        cfg["codex"]["approval"],
    ]
    for item in items:
        argv += ["-c", item]
    body = json.loads(policy.read_text(encoding="utf-8"))
    return {
        "argv": argv,
        "env": env,
        "launch_cwd": cwd,
        "model": model,
        "effort": effort,
        "timeout_minutes": cx["timeout_minutes"],
        "wait_idle_minutes": role_idle_minutes(f"codex role {a.role!r}", profiles["roles"][a.role]),
        "row": {
            "codex_go": a.codex_go,
            "binary": binary,
            "policy": str(policy),
            "receipts": str(policy.parent / (body["launch_id"] + ".jsonl")),
            "mailbox": mailbox,
            "thread": None,
            "codex": cx,
            "task_file": a.task_file,
        },
    }


def codex_resume(row: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    """A Codex resume console: a fresh host policy bound to the captured thread (new launch id, so receipts and Stop
    counters start clean) and the environment rebuilt from the stored binding."""
    cb = cw.sibling("codex_backend")
    worker = {
        "codex": row["codex"],
        "cwd": row["cwd"],
        "hooks": {"task_file": row.get("task_file")},
        "thread_id": row["thread"],
        "interactive": {"mailbox": row["mailbox"]},
    }
    policy = cb.hook_module().prepare(worker)
    body = json.loads(policy.read_text(encoding="utf-8"))
    env = cb.child_env(worker, os.environ, ROOT)
    return env, {
        "policy": str(policy),
        "receipts": str(policy.parent / (body["launch_id"] + ".jsonl")),
    }


def codex_turn(plan_argv: Sequence[str], cwd: Path, thread: str | None, prompt: str) -> list[str]:
    """`codex [opts] -C <cwd> <prompt>` or `codex resume [opts] <thread> <prompt>` (a resumed thread keeps its dir)."""
    exe, opts = plan_argv[0], list(plan_argv[1:])
    if thread is None:
        return [exe, *opts, "-C", str(cwd), prompt]
    return [exe, "resume", *opts, thread, prompt]


def agy_runtime(config_path: Path) -> dict[str, Any]:
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8-sig"))
        cfg["runtime"]["hooks"]["hook_name"]  # shape check
    except (OSError, ValueError, KeyError, TypeError) as exc:
        refuse(f"agy profile {config_path.name}: unreadable or incomplete ({type(exc).__name__})")
    return dict(cfg)


def agy_settings(
    rt: Mapping[str, Any], cwd: Path, writes: Sequence[Path], extra: Sequence[str]
) -> dict[str, Any]:
    """The agy_hooks.settings deny construction (secrets, CLI homes, sibling worktrees, guard files) without the
    sandbox keys (908), with read access to the root for the rule files, plus the launcher's protected paths."""
    container = ROOT / rt["acl"]["worktrees_dir"]
    siblings = (
        [e for e in container.iterdir() if e.is_dir() and e.resolve() != cwd]
        if container.is_dir()
        else []
    )
    allow = [f"read_file({p.as_posix()})" for p in (ROOT, cwd)]
    allow += [f"write_file({p.as_posix()})" for p in writes]
    deny = [f"write_file({p.as_posix()})" for p in siblings]
    for path in [*rt["external_deny_paths"], *extra]:
        deny += [f"{act}({Path(path).as_posix()})" for act in ("read_file", "write_file")]
    for base in (ROOT, cwd, *siblings):
        for rel in sorted(
            {".secrets", ".claude", ".codex", ".gemini"} | set(rt["extra_deny_paths"])
        ):
            deny += [f"{act}({(base / rel).as_posix()})" for act in ("read_file", "write_file")]
        deny += [f"write_file({(base / rel).as_posix()})" for rel in rt["read_only_paths"]]
        deny += [f"write_file({(base / rel).as_posix()})" for rel in (".git", ".agents")]
    for rel in (
        "tools/agent-workflow",
        rt["venv_dir"],
        ".venv",
        rt["qualification_file"],
        rt["hooks"]["policy_dir"],
        rt["acl"]["lease_dir"],
        rt["hooks"]["guard_config"],
    ):
        deny.append(f"write_file({(ROOT / rel).as_posix()})")
    return {
        "enableTerminalSandbox": False,
        "permissions": {"allow": allow, "ask": [], "deny": list(dict.fromkeys(deny))},
    }


def agy_hooks_text(cfg: Mapping[str, Any], rt: Mapping[str, Any]) -> str:
    """The one static workspace hooks file of the shared trusted folder (Q3): it names no worker; the policy comes
    from AGENT_WORKFLOW_AGY_POLICY on each agy process."""
    hooks = rt["hooks"]
    guard = TOOLS / "hooks" / "agy_interactive_guard.py"
    policy_dir = jobs_dir(cfg) / AGY_POLICIES

    def command(event: str) -> str:
        argv = [venv_python(), "-B", "-I", guard.as_posix(), "--policy-dir", policy_dir.as_posix(),
                "--deny-exit", str(hooks["deny_exit_code"]), "--event", event]  # fmt: skip
        if os.name == "nt" and any(any(c in part for c in ' \t"&|<>^%') for part in argv):
            refuse(
                "unmeasured Windows hook command quoting refused (a path holds a space or shell character)"
            )
        return " ".join(argv) if os.name == "nt" else shlex.join(argv)

    def entry(event: str) -> list[dict[str, Any]]:
        return [{"matcher": "*", "hooks": [{"type": "command", "command": command(event),
                                             "timeout": hooks["timeout_seconds"]}]}]  # fmt: skip

    return json.dumps(
        {hooks["hook_name"]: {"PreToolUse": entry("pre"), "PostToolUse": entry("post")}}
    )


def install_agy_hooks(cfg: Mapping[str, Any], rt: Mapping[str, Any], trusted: Path) -> Path:
    """Write the shared hooks file once; an existing file must hold exactly these bytes (else the PM reconciles)."""
    target = trusted / ".agents" / "hooks.json"
    text = agy_hooks_text(cfg, rt)
    cw.sibling("worktree_acl").no_links(target)
    if target.exists():
        if target.stat().st_nlink != 1 or target.read_text(encoding="utf-8") != text:
            refuse(f"{target} differs from the interactive agy hooks; the PM must reconcile it")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return target


def agy_plan(cfg: Mapping[str, Any], a: argparse.Namespace, job: Path, cwd: Path) -> dict[str, Any]:
    if not a.agy_config:
        refuse("agy needs --agy-config <absolute profile path>")
    profile = agy_runtime(absolute("agy-config", a.agy_config))
    rt = profile["runtime"]
    if a.role not in profile["roles"]:
        refuse(f"unknown agy role {a.role!r}; known: {', '.join(sorted(profile['roles']))}")
    role = profile["roles"][a.role]
    model = check_model(cfg, "agy", a.model or role["model"])
    effort = a.effort or role["effort"]
    trusted = under_root(cfg["agy"]["trusted_cwd"])
    if not trusted.is_dir():
        refuse(
            f"agy.trusted_cwd {trusted} does not exist (the user trusts that folder in agy, decision 905)"
        )
    extra = [*protected_paths(cfg), *[str(under_root(p)) for p in rt["extra_deny_paths"]]]
    for path in rt["external_deny_paths"]:
        if not Path(path).is_absolute():
            refuse(
                f"agy runtime.external_deny_paths: {path!r} is not absolute (fill the local profile copy)"
            )
        extra.append(path)
    result_dir = Path(a.result).parent
    writes = [cwd, result_dir] if role["access"] == "write" else [result_dir]
    settings_file = job / "agy-settings.json"
    settings_file.write_text(
        json.dumps(agy_settings(rt, cwd, writes, protected_paths(cfg))), encoding="utf-8"
    )
    install_agy_hooks(cfg, rt, trusted)
    policy_dir = jobs_dir(cfg) / AGY_POLICIES
    policy_dir.mkdir(parents=True, exist_ok=True)
    launch = uuid.uuid4().hex
    policy_file = policy_dir / f"{launch}.json"
    schemas = rt.get("tool_schemas")
    if not isinstance(schemas, dict):
        refuse("agy runtime.tool_schemas is missing; the command tools cannot be identified")
    policy = {
        "schema": AGY_POLICY_SCHEMA,
        "launch": launch,
        "worker": a.name,
        "cwd": str(cwd),
        "allowed_tools": list(role["allowed_tools"]),
        "command_tools": {
            n: s["command_key"]
            for n, s in schemas.items()
            if isinstance(s, dict) and s.get("command_key")
        },
        "deny": list(dict.fromkeys(extra)),
        "nested_agent": {
            k: rt[k] for k in ("nested_agent_programs", "match_scope", "nested_agent_exemptions")
        },
        "max_input_bytes": rt["hooks"]["max_input_bytes"],
        "receipts": str(policy_dir / f"{launch}.receipts.jsonl"),
    }
    with open(policy_file, "x", encoding="utf-8") as handle:
        json.dump(policy, handle)
    env = agy_env(rt["env_allow"], str(policy_file))
    binary = native_binary(
        rt["agy_command"], [str(Path(rt["agy_command"]).parent)], [cwd, ROOT, jobs_dir(cfg)]
    )
    argv = [binary["path"], "--mode", cfg["agy"]["mode"], "--model", model, "--effort", effort,
            "--settings", str(settings_file), "--add-dir", str(cwd), "--log-file", str(job / "agy.log")]  # fmt: skip
    return {
        "argv": argv,
        "env": env,
        "launch_cwd": trusted,
        "model": model,
        "effort": effort,
        "timeout_minutes": role["timeout_minutes"],
        "wait_idle_minutes": role_idle_minutes(f"agy role {a.role!r}", role),
        "row": {
            "binary": binary,
            "policy": str(policy_file),
            "receipts": policy["receipts"],
            "conversation": None,
            "env_allow": list(rt["env_allow"]),
            "hooks_status": "unmeasured (P3: agy passes its environment to hook processes)",
        },
    }


def agy_env(env_allow: Sequence[str], policy_file: str) -> dict[str, str]:
    """The agy profile's allowlisted environment plus the shell basics and the worker policy selector."""
    allow = {n.upper() for n in env_allow}
    env = {k: v for k, v in os.environ.items() if k.upper() in allow}
    env.update({k: os.environ[k] for k in AGY_SHELL_ENV if k in os.environ})
    env["PYTHONNOUSERSITE"], env["PYTHONDONTWRITEBYTECODE"] = "1", "1"
    env[AGY_POLICY_ENV] = policy_file
    return env


def agy_turn(plan_argv: Sequence[str], conversation: str | None, prompt: str) -> list[str]:
    exe, opts = plan_argv[0], list(plan_argv[1:])
    return [exe, "-i", prompt, *opts, *(["--conversation", conversation] if conversation else [])]


PLANS: dict[str, Callable[[Mapping[str, Any], argparse.Namespace, Path, Path], dict[str, Any]]] = {
    "claude": claude_plan,
    "codex": codex_plan,
    "agy": agy_plan,
}


# --- consoles -----------------------------------------------------------------------------------------------------


def ps_quote(text: str) -> str:
    """A PowerShell single-quoted literal (no expansion)."""
    return "'" + text.replace("'", "''") + "'"


def windows_shell(name: str) -> Path:
    """`console.windows` resolved under %SystemRoot% only (never PATH)."""
    system_root = os.environ.get("SYSTEMROOT")
    if not system_root:
        refuse("SystemRoot is not set; the console shell cannot be located")
    for folder in ("System32", "System32/WindowsPowerShell/v1.0"):
        candidate = Path(system_root) / folder / name
        if candidate.is_file():
            return candidate
    refuse(f"console shell {name} not found under {system_root}")
    raise AssertionError


def windows_script(
    title: str, argv: Sequence[str], cwd: Path, deadline_ms: int, exit_file: Path
) -> str:
    """start.ps1: own window title, the exact Windows command line (PowerShell 5.1 re-splits quoted native
    arguments, so list2cmdline goes to ProcessStartInfo.Arguments verbatim), the hard deadline enforced while the
    script holds the child handle (no PID reuse while a handle is open), and an exit receipt."""
    taskkill = "$env:SystemRoot + '\\System32\\taskkill.exe'"
    return "\n".join(
        [
            f"$Host.UI.RawUI.WindowTitle = {ps_quote(title)}",
            "$psi = New-Object System.Diagnostics.ProcessStartInfo",
            f"$psi.FileName = {ps_quote(argv[0])}",
            f"$psi.Arguments = {ps_quote(subprocess.list2cmdline(list(argv[1:])))}",
            "$psi.UseShellExecute = $false",
            f"$psi.WorkingDirectory = {ps_quote(str(cwd))}",
            "$p = [System.Diagnostics.Process]::Start($psi)",
            "$reason = 'exited'",
            f"if (-not $p.WaitForExit({deadline_ms})) {{",
            "  $reason = 'deadline'",
            f"  & ({taskkill}) /T /F /PID $p.Id | Out-Null",
            "  $p.WaitForExit()",
            "}",
            "$receipt = @{ reason = $reason; exit_code = $p.ExitCode; at = (Get-Date).ToString('o') } | ConvertTo-Json",
            f"[System.IO.File]::WriteAllText({ps_quote(str(exit_file))}, $receipt)",
            "exit $p.ExitCode",
            "",
        ]
    )


def posix_script(argv: Sequence[str], cwd: Path, deadline_s: int, exit_file: Path) -> str:
    """start.sh: the same contract with coreutils `timeout` (TERM, then KILL after the grace period)."""
    receipt = '{"reason": "%s", "exit_code": %s}'
    return "\n".join(
        [
            "#!/bin/sh",
            f"cd {shlex.quote(str(cwd))} || exit 1",
            f"timeout --kill-after=30 {deadline_s} {shlex.join(list(argv))}",
            "rc=$?",
            'if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then reason=deadline; else reason=exited; fi',
            f'printf \'{receipt}\' "$reason" "$rc" > {shlex.quote(str(exit_file))}',
            'exit "$rc"',
            "",
        ]
    )


def console_command(cfg: Mapping[str, Any], job: Path, title: str, argv: Sequence[str], cwd: Path,
                    timeout_minutes: float) -> tuple[list[str], int]:  # fmt: skip
    """(launcher argv, creation flags) of a new console that runs `argv`; POSIX needs `console.posix`."""
    if not timeout_minutes > 0:
        refuse("the console deadline has already passed")
    exit_file = job / "exit.json"
    exit_file.unlink(missing_ok=True)
    # A failed render must never leave an older script to launch (peer finding: an unguarded start ran ~9 s).
    for stale in (job / "start.ps1", job / "start.sh"):
        stale.unlink(missing_ok=True)
    if sys.platform == "win32":
        script = job / "start.ps1"
        script.write_text(
            windows_script(title, argv, cwd, max(1, int(timeout_minutes * 60_000)), exit_file),
            encoding="utf-8-sig",
        )
        shell = windows_shell(cfg["console"]["windows"])
        return [
            str(shell),
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
        ], CREATE_NEW_CONSOLE
    template = cfg["console"]["posix"]
    if template is None:
        refuse(
            "console.posix is null: interactive consoles on POSIX are unsupported until a terminal is configured"
        )
    script = job / "start.sh"
    script.write_text(
        posix_script(argv, cwd, max(1, int(timeout_minutes * 60)), exit_file), encoding="utf-8"
    )
    script.chmod(0o700)
    return [str(script) if part == POSIX_SCRIPT_TOKEN else part for part in template], 0


def spawn(
    command: Sequence[str], cwd: Path, env: Mapping[str, str], flags: int
) -> tuple[int, float | None]:
    """Start the console; returns (PID, creation time). Separate so tests replace it with a labelled double."""
    if sys.platform == "win32":
        proc = subprocess.Popen(list(command), cwd=str(cwd), env=dict(env), creationflags=flags)
    else:
        proc = subprocess.Popen(list(command), cwd=str(cwd), env=dict(env), start_new_session=True)
    return proc.pid, cw.own_start(proc.pid)


def spawn_watcher(name: str) -> int:
    """The detached watcher (no window: DETACHED_PROCESS made the venv redirector open a visible console)."""
    command = [venv_python(), "-B", str(Path(__file__).resolve()), "watch", "--name", name]
    if sys.platform == "win32":
        return subprocess.Popen(command, cwd=str(ROOT), creationflags=CREATE_NO_WINDOW).pid
    return subprocess.Popen(command, cwd=str(ROOT), start_new_session=True).pid


# --- commands -----------------------------------------------------------------------------------------------------


def absolute(label: str, value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        refuse(f"--{label} must be an absolute path: {value}")
    return path.resolve()


def launch(cfg: Mapping[str, Any], name: str, row: Mapping[str, Any], argv: Sequence[str], env: Mapping[str, str],
           launch_cwd: Path, timeout_minutes: int) -> dict[str, Any]:  # fmt: skip
    command, flags, title = render_launch(cfg, name, row, argv, launch_cwd, timeout_minutes)
    deadline = now() + dt.timedelta(minutes=timeout_minutes)
    return spawn_launch(command, flags, env, launch_cwd, title, deadline)


def render_launch(cfg: Mapping[str, Any], name: str, row: Mapping[str, Any], argv: Sequence[str],
                  launch_cwd: Path, timeout_minutes: float) -> tuple[list[str], int, str]:  # fmt: skip
    """Everything before the spawn that can refuse (script render, console template); no process is touched."""
    title = f"{cfg['window_title_prefix']}:{name}"
    command, flags = console_command(
        cfg, Path(row["job"]), title, argv, launch_cwd, timeout_minutes
    )
    return command, flags, title


def spawn_launch(command: Sequence[str], flags: int, env: Mapping[str, str], launch_cwd: Path, title: str,
                 deadline: dt.datetime) -> dict[str, Any]:  # fmt: skip
    pid, created = spawn(command, launch_cwd, env, flags)
    return {
        "console_pid": pid,
        "console_created": created,
        "title": title,
        "state": "running",
        "started": stamp(),
        "deadline": stamp(deadline),
    }


def start(cfg: dict[str, Any], a: argparse.Namespace) -> int:
    if not NAME.fullmatch(a.name):
        refuse("--name: 1-48 letters, digits, _ or -, starting with a letter or digit")
    cwd, brief, result = (absolute(k, getattr(a, k)) for k in ("cwd", "brief", "result"))
    if not cwd.is_dir() or not cwd.is_relative_to(ROOT.resolve()):
        refuse(f"--cwd must be an existing directory inside {ROOT}")
    if not brief.is_file():
        refuse(f"brief not found: {brief}")
    if result.exists():
        refuse(f"result file already exists (stale?): {result}")
    if a.task_file is not None:
        a.task_file = str(absolute("task-file", a.task_file))
    cw.lint_gate("start", a.name, brief.read_text(encoding="utf-8-sig"), a.lint_waive)
    require_deny_block()
    path = registry_path(cfg)
    with shared_file.locked(path):
        data = read_registry(path)
        if a.name in data and not managed(data[a.name]):
            refuse(f"worker {a.name}: {UNMANAGED}; pick another name or remove that row by hand")
        if a.name in data and data[a.name].get("state") != "retired":
            refuse(f"worker {a.name} is registered ({data[a.name].get('state')}); retire it first")
        taken = occupied(cfg, data)
        if taken >= cfg["max_busy"]:
            refuse(
                f"project worker capacity reached ({taken}/{cfg['max_busy']}); admission refused"
            )
        ram, commit = free_memory_gib()
        if ram < cfg["min_free_ram_gib"] or commit < cfg["min_free_commit_gib"]:
            refuse(
                f"free RAM {ram:.1f} GiB / commit {commit:.1f} GiB below "
                f"{cfg['min_free_ram_gib']} / {cfg['min_free_commit_gib']} GiB"
            )
        job = jobs_dir(cfg) / a.name
        shared_file.check_path(job)
        job.mkdir(parents=True, exist_ok=True)
        plan = PLANS[a.backend](cfg, a, job, cwd)
        context = write_git_context(cwd, a.name, cfg["agy"]) if a.backend == "agy" else None
        prompt = brief_prompt(brief, cwd, result, a.backend, context)
        row: dict[str, Any] = {
            **plan["row"],
            "backend": a.backend,
            "role": a.role,
            "model": plan["model"],
            "effort": plan["effort"],
            "cwd": str(cwd),
            "launch_cwd": str(plan["launch_cwd"]),
            "brief": str(brief),
            "result": str(result),
            "job": str(job),
            "argv": plan["argv"],
            "timeout_minutes": plan["timeout_minutes"],
            "wait_idle_minutes": plan[
                "wait_idle_minutes"
            ],  # stored: a profile edit never changes a running worker
            "chat": cfg[a.backend]["chat"],
            "idle_close_minutes": cfg[a.backend]["idle_close_minutes"],
        }
        argv = turn_argv(row, prompt, resume=False)
        tool_marks.clear_tools(
            job
        )  # a marker of an earlier worker of this name would hide an idle one
        for stale in mailbox_targets(row):
            stale.unlink(
                missing_ok=True
            )  # an earlier worker of this name never feeds this one (F5)
        row.update(
            launch(cfg, a.name, row, argv, plan["env"], plan["launch_cwd"], plan["timeout_minutes"])
        )
        row["job_deadline"] = row["deadline"]  # every resume console ends by this time too (F5)
        (job / "env.json").write_text(
            json.dumps(sorted(plan["env"])), encoding="utf-8"
        )  # names only, no values
        data[a.name] = row
        write_registry(path, data)
    watcher = spawn_watcher(a.name)
    update_row(cfg, a.name, {"watcher_pid": watcher, "watcher_created": cw.own_start(watcher)})
    print(
        f"started {a.name}: backend={a.backend} model={row['model']} effort={row['effort']} "
        f"console PID={row['console_pid']} watcher PID={watcher} timeout={row['timeout_minutes']} min "
        f"window={row['title']!r}"
    )
    return 0


def turn_argv(row: Mapping[str, Any], prompt: str, *, resume: bool) -> list[str]:
    backend, argv = row["backend"], row["argv"]
    if backend == "claude":
        return claude_turn(argv, row["session"], resume, prompt)
    if backend == "codex":
        thread = row.get("thread") if resume else None
        if resume and not thread:
            refuse(
                "no Codex thread id has been captured yet (no hook receipt); the worker cannot be resumed"
            )
        if not resume:  # the role's part joins here: this row holds its tools, and start()'s body is frozen (C25)
            prompt = f"{prompt} {codex_write_rule(row['codex']['hook_allowed_tools'])}"
        return codex_turn(argv, Path(row["cwd"]), thread, prompt)
    conversation = row.get("conversation") if resume else None
    if resume and not conversation:
        refuse(
            "no agy conversation id has been captured yet (no hook receipt, P3); the worker cannot be resumed"
        )
    return agy_turn(argv, conversation, prompt)


def receipt_lines(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return list(cw.stream_events(text))


def capture_identity(row: Mapping[str, Any]) -> dict[str, Any]:
    """The thread (Codex) or conversation (agy) id from the hook receipts, once seen."""
    change: dict[str, Any] = {}
    if row["backend"] == "codex" and not row.get("thread"):
        for record in receipt_lines(Path(row["receipts"])):
            value = record.get("thread_id") or record.get("session_id")
            if isinstance(value, str) and THREAD.fullmatch(value):
                change["thread"] = value
                break
    if row["backend"] == "agy" and not row.get("conversation"):
        for record in receipt_lines(Path(row["receipts"])):
            value = record.get("conversation_id")
            if isinstance(value, str) and THREAD.fullmatch(value):
                change["conversation"] = value
                break
        if "conversation" not in change:
            # Second source (peer-measured): agy.log records `user message to conversation <uuid>`.
            try:
                log = (Path(row["job"]) / "agy.log").read_text(encoding="utf-8", errors="replace")
            except OSError:
                log = ""
            found = AGY_LOG_CONVERSATION.search(log)
            if found:
                change["conversation"] = found.group(1)
    return change


def mtime(path: Path) -> dt.datetime | None:
    try:
        return dt.datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    except OSError:
        return None


def idle_since(row: Mapping[str, Any]) -> dt.datetime | None:
    """When the worker became idle, or None while it works. Claude: its Stop hook state; Codex: an `idle` receipt
    that is the last receipt; agy (no Stop hook): the result file with no later hook activity."""
    result = mtime(Path(row["result"]))
    if row["backend"] == "claude":
        try:
            state = json.loads(Path(row["state_file"]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = None
        if isinstance(state, dict) and state.get("state") == "idle":
            try:
                return dt.datetime.fromisoformat(str(state["at"])).astimezone()
            except (KeyError, ValueError):
                return mtime(Path(row["state_file"]))
        return None
    receipts = Path(row["receipts"])
    if row["backend"] == "codex":
        records = receipt_lines(receipts)
        return mtime(receipts) if records and records[-1].get("type") == "idle" else None
    activity = mtime(receipts)
    if result is not None and (activity is None or activity <= result):
        return result
    return None


def usage(row: Mapping[str, Any]) -> dict[str, Any]:
    """Usage visible without a print-mode stream (research R4): Claude context from its transcript, Codex context
    from the latest PostModelRequest receipt, agy hook decisions (per-job tokens are unmeasured for agy)."""
    if row.get("backend") == "claude":
        import ctx_nudge

        try:
            transcript = (
                cw.claude_projects() / cw.project_slug(Path(row["cwd"])) / f"{row['session']}.jsonl"
            )
        except SystemExit:
            return {"context_tokens": None}
        return {
            "context_tokens": ctx_nudge.context_tokens(transcript) if transcript.is_file() else None
        }
    records = receipt_lines(Path(row["receipts"])) if row.get("receipts") else []
    if row.get("backend") == "codex":
        contexts = [r.get("input_tokens") for r in records if r.get("type") == "context"]
        return {
            "context_tokens": contexts[-1] if contexts else None,
            "model_requests": len(contexts),
        }
    decisions = [r.get("decision") for r in records if r.get("event") == "pre"]
    return {
        "allowed_calls": decisions.count("allow"),
        "denied_calls": decisions.count("deny"),
        "tokens": "unmeasured",
    }


def permission_prompt(
    row: Mapping[str, Any], slack_seconds: int, alive: str, since: dt.datetime | None
) -> dict[str, Any] | None:
    """The last permission prompt of a Claude worker (its Notification hook, `permission.json`), or None.
    `waiting`: the console is alive, the turn is not idle and the session transcript has not been written later than
    `slack_seconds` after the prompt (an answered or auto-denied prompt writes the tool result). None when the hook
    gave no transcript path. Codex (`-a never`) has no prompts; agy has no Notification hook: no signal there."""
    if row.get("backend") != "claude" or not row.get("state_file"):
        return None
    try:
        record = json.loads(
            Path(row["state_file"]).with_name("permission.json").read_text(encoding="utf-8")
        )
        at = dt.datetime.fromisoformat(str(record["at"])).astimezone()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    waiting: bool | None = None
    if record.get("transcript"):
        written = mtime(Path(record["transcript"]))
        quiet = written is None or written <= at + dt.timedelta(seconds=slack_seconds)
        waiting = alive == cw.ALIVE and since is None and quiet
    return {"at": stamp(at), "message": record.get("message"), "waiting": waiting}


def progress_epoch(row: Mapping[str, Any]) -> float | None:
    """The newest progress signal of the worker (epoch seconds), all written by the worker side: the launch of the
    current console, the job's progress stamp (ctx_nudge hooks, Claude), the Claude state file, the Codex or agy hook
    receipts and the agy log. Never read from a CLI home."""
    candidates: list[float] = []
    with contextlib.suppress(ValueError, TypeError):
        candidates.append(dt.datetime.fromisoformat(str(row["started"])).timestamp())
    job = Path(row["job"])
    paths = [job / tool_marks.PROGRESS_NAME, job / "agy.log"]
    paths += [Path(row[key]) for key in ("state_file", "receipts") if row.get(key)]
    for path in paths:
        with contextlib.suppress(OSError):
            candidates.append(path.stat().st_mtime)
    return max(candidates) if candidates else None


def progress_fields(row: Mapping[str, Any], at: float) -> dict[str, Any]:
    signal = progress_epoch(row)
    return {
        "wait_idle_minutes": row.get(wait_idle.KEY),
        "progress_idle_minutes": round((at - signal) / 60, 1) if signal is not None else None,
        "tool_running": bool(tool_marks.running_tools(Path(row["job"]))),
    }


def describe(name: str, row: Mapping[str, Any], cfg: Mapping[str, Any]) -> dict[str, Any]:
    if not managed(row):
        return {"name": name, "state": row.get("state"), "managed": False, "note": UNMANAGED}
    alive = console_state(row) if row.get("state") in LIVE_STATES else "-"
    since = idle_since(row) if alive == cw.ALIVE else None
    slack = cfg["claude"]["permission_prompt_slack_seconds"]
    return {
        **(progress_fields(row, time.time()) if alive == cw.ALIVE else {}),
        "name": name,
        "backend": row.get("backend"),
        "model": row.get("model"),
        "state": row.get("state"),
        "console": alive,
        "idle_since": stamp(since) if since else None,
        "permission_prompt": permission_prompt(row, slack, alive, since),
        "result": Path(row["result"]).is_file() if row.get("result") else False,
        "chat": row.get("chat"),
        "deadline": row.get("deadline"),
        "title": row.get("title"),
        "thread": row.get("thread") or row.get("conversation") or row.get("session"),
        "usage": usage(row),
    }


def status(cfg: dict[str, Any], a: argparse.Namespace) -> int:
    data = read_registry(registry_path(cfg))
    if a.name and a.name not in data:
        refuse(f"worker {a.name} is not registered")
    rows = {a.name: data[a.name]} if a.name else data
    for name, row in rows.items():
        print(json.dumps(describe(name, row, cfg)))
    return 0


WAIT_EXIT = {
    "finished": 0,
    "dead": 3,
    "timeout": 4,
    "unknown": 5,
    "idle_at_prompt": 6,
}  # protocol-bound: exit codes


def idle_limit_minutes(name: str, row: Mapping[str, Any], override: float | None) -> float:
    """The minutes without a progress signal after which `wait` reports the worker idle at its prompt: `--idle-minutes`,
    else the row's `wait_idle_minutes`, which `start` copied from the worker's role. A row started before the key
    existed stores none and is refused (pass --idle-minutes or restart the worker)."""
    try:
        if override is not None:
            return wait_idle.minutes(override)
        if row.get(wait_idle.KEY) is None:
            refuse(
                f"worker {name} (backend {row.get('backend')}, role {row.get('role')}): no idle threshold was stored "
                f"at start (it started before {wait_idle.KEY!r} existed): pass --idle-minutes <minutes> or restart it"
            )
        return wait_idle.minutes(row[wait_idle.KEY])
    except ValueError as exc:
        where = (
            "--idle-minutes" if override is not None else f"worker {name}: stored {wait_idle.KEY}"
        )
        refuse(f"{where}: {exc}")


def wait_verdict(
    name: str, row: Mapping[str, Any], limit_minutes: float, at: float
) -> tuple[int, str] | None:
    """The `wait` outcome of one registry snapshot, or None to keep polling. A non-empty result file ends it first
    (0). Then: the row or its console gone without a result (3), the console identity cannot be judged (5), the job
    deadline passed (4), or no progress signal for the idle threshold while no tool call of the worker runs (6: it
    likely waits for the PM at its prompt; the console is left running). A running tool call is progress, however
    long (Claude only: Codex and agy write no marker)."""
    result = Path(row["result"])
    with contextlib.suppress(OSError):
        if result.stat().st_size > 0:
            return WAIT_EXIT["finished"], f"{name}: finished; result file: {result}"
    if row.get("state") not in LIVE_STATES:
        return WAIT_EXIT[
            "dead"
        ], f"{name}: ended without a result (state={row.get('state')}); result file: {result}"
    alive = console_state(row)
    if alive == cw.GONE:
        return WAIT_EXIT["dead"], f"{name}: console gone without a result; result file: {result}"
    if alive == cw.UNKNOWN:
        return WAIT_EXIT[
            "unknown"
        ], f"{name}: console identity unknown; close its window by hand, then retire it"
    try:
        deadline = dt.datetime.fromisoformat(str(row["deadline"])).timestamp()
    except (KeyError, ValueError):
        return WAIT_EXIT["unknown"], f"{name}: the row has no readable deadline"
    if at >= deadline:
        return WAIT_EXIT[
            "timeout"
        ], f"{name}: deadline {row['deadline']} passed; stop it (console PID {row['console_pid']})"
    job = Path(row["job"])
    # Markers first, the stamp second: the hook stamps progress before it removes a marker.
    tools_running = bool(tool_marks.running_tools(job))
    signal = progress_epoch(row)
    if not tools_running and signal is not None and at - signal > limit_minutes * 60:
        return WAIT_EXIT["idle_at_prompt"], (
            f"{name}: idle at prompt for {round((at - signal) / 60, 1)} min without a result (likely waiting for the PM: "
            f"read its window, then chat or answer there); job folder: {job}; console PID {row['console_pid']} left running"
        )
    return None


def wait(cfg: dict[str, Any], a: argparse.Namespace) -> int:
    """Poll the registry row until `wait_verdict` ends it; exit codes in WAIT_EXIT. Run it in the background."""
    poll = cfg["watch_poll_seconds"] if a.poll_seconds is None else a.poll_seconds
    if not poll > 0:
        refuse("--poll-seconds must be positive")
    path = registry_path(cfg)

    def current() -> dict[str, Any]:
        row = read_registry(path).get(a.name) or refuse(f"worker {a.name} is not registered")
        if not managed(row):
            refuse(f"worker {a.name}: {UNMANAGED}")
        return row

    limit = idle_limit_minutes(a.name, current(), a.idle_minutes)
    while True:
        verdict = wait_verdict(a.name, current(), limit, time.time())
        if verdict is not None:
            print(verdict[1])
            return verdict[0]
        time.sleep(poll)


def kill_console(row: Mapping[str, Any]) -> bool:
    pid = cw.as_pid(row.get("console_pid"))
    return pid is not None and cw.kill_tree(pid, cw.as_time(row.get("console_created")))


def mailbox_targets(row: Mapping[str, Any]) -> list[Path]:
    """The mailbox files keyed to this worker: Claude `<session>.md`, Codex `iw-codex-<name>.md`."""
    targets = []
    if row.get("backend") == "claude" and row.get("session"):
        targets.append(mailbox_file(row["session"]))
    if row.get("backend") == "codex" and row.get("mailbox"):
        targets.append(Path(row["mailbox"]))
    return targets


def transcript_target(row: Mapping[str, Any]) -> Path | None:
    """Bind to the same Claude session as usage(). Never search for a matching filename."""
    if row.get("backend") != "claude" or not row.get("session"):
        return None
    session = row["session"]
    try:
        canonical = str(uuid.UUID(session)) if isinstance(session, str) else None
    except ValueError:
        canonical = None
    if not canonical or session != canonical:
        refuse("invalid Claude session ID")
    raw = row.get("cwd")
    if not isinstance(raw, str) or "\0" in raw:
        refuse("invalid transcript cwd")
    cwd = Path(raw)
    if str(cwd) != raw:
        refuse("non-canonical transcript cwd")
    if not cwd.is_relative_to(ROOT) or ".." in cwd.parts or row.get("launch_cwd", raw) != raw:
        refuse("transcript cwd is outside this project or differs from the launch directory")
    # Check the configured spelling before resolve() can hide a junction.
    projects = Path(cw.guard_config()["worker_runtime"]["claude_projects"]).expanduser()
    if not projects.is_absolute() or ".." in projects.parts:
        refuse("invalid Claude projects directory")
    target = projects / cw.project_slug(cwd) / f"{session}.jsonl"
    if "transcript" in row and row["transcript"] != str(target):
        refuse("recorded transcript differs from the worker session")
    return target


def require_session_exit(session: str) -> None:
    """A dead console can leave Claude running. Both launch and resume carry the session UUID."""
    try:
        timeout = pm_invariants.load_config()["process_list_timeout_seconds"]
        commands = pm_invariants.process_command_lines(timeout, strict=True)
    except (OSError, subprocess.SubprocessError, pm_invariants.ConfigError):
        commands = None
    if commands is None:
        refuse("purge requires an available process list")
    if any(session in command.casefold() for command in commands):
        refuse("Claude session is still in use; close it before purging")


def purge_session(target: Path) -> None:
    """Validate the whole session before deletion. Never glob or follow a redirected path."""
    folder = target.parent
    session_dir = target.with_suffix("")
    try:
        shared_file.check_path(folder)
        shared_file.check_path(target)
        shared_file.check_path(session_dir)
        if target.exists() and (not target.is_file() or target.lstat().st_nlink != 1):
            refuse("transcript must be a single regular file")
        if session_dir.exists() and not session_dir.is_dir():
            refuse("invalid session directory")
        pending = [session_dir] if session_dir.is_dir() else []
        entries = []
        while pending:
            directory = pending.pop()
            shared_file.check_path(directory)
            entries.append(directory)
            for child in directory.iterdir():
                shared_file.check_path(child)
                if child.is_dir():
                    pending.append(child)
                elif child.is_file() and child.lstat().st_nlink == 1:
                    entries.append(child)
                else:
                    refuse("invalid session artifact")
        if target.is_file():
            entries.append(target)
        if not entries:
            print("nothing to purge")
            return
        for entry in reversed(entries):
            shared_file.check_path(entry)
            if entry.is_dir():
                entry.rmdir()
            else:
                entry.unlink()
            print(f"deleted {entry}")
        if folder.name.lower() not in cw.protected_project_slugs():
            shared_file.check_path(folder)
            if not any(folder.iterdir()):
                folder.rmdir()
                print(f"deleted {folder}")
    except OSError as exc:
        refuse(f"transcript purge refused: {exc}")


def purge_retired(
    cfg: Mapping[str, Any], name: str, retired: Mapping[str, Any], target: Path
) -> None:
    path = registry_path(cfg)
    with shared_file.locked(path):
        rows = read_registry(path)
        if rows.get(name) != retired or retired["state"] != "retired":
            refuse("worker changed after retirement")
        if any(
            other != name and entry.get("session") == retired["session"]
            for other, entry in rows.items()
        ):
            refuse("session belongs to more than one worker")
        purge_session(target)


def stop(cfg: dict[str, Any], a: argparse.Namespace, *, final: str = "closed") -> int:
    data = read_registry(registry_path(cfg))
    row = data.get(a.name) or refuse(f"worker {a.name} is not registered")
    if not managed(row):
        refuse(f"worker {a.name}: {UNMANAGED}")
    purge = final == "retired" and getattr(a, "purge_transcript", False)
    state = console_state(row) if purge or row.get("state") in LIVE_STATES else cw.GONE
    if purge and (state != cw.GONE or row.get("state") not in STATES):
        refuse("purge requires a verified stopped console and a known worker state")
    transcript = transcript_target(row) if purge else None
    if transcript is not None:
        require_session_exit(row["session"])
    if transcript is not None and any(
        name != a.name and entry.get("session") == row["session"] for name, entry in data.items()
    ):
        refuse("session belongs to more than one worker")
    reason = None
    if state == cw.UNKNOWN:
        if not (final == "retired" and getattr(a, "force_unknown", False)):
            refuse(
                f"worker {a.name}: console identity unknown; nothing was killed. Recovery: close its window "
                f"by hand, then `retire --name {a.name} --force-unknown`"
            )
        verdict = unknown_verdict(row)
        if verdict is not None:
            refuse(f"worker {a.name}: --force-unknown refused: {verdict}")
        reason = "forced: identity unknown, console verified not running as ours"
    killed = state == cw.ALIVE and kill_console(row)
    if state == cw.ALIVE and not killed:
        refuse(f"worker {a.name}: the console tree could not be stopped; the row stays open")
    change = {
        "state": final,
        "closed": stamp(),
        "close_reason": reason or ("stop" if killed else "gone"),
    }
    updated = update_row(cfg, a.name, change, expect=row)
    if updated is None:
        refuse(f"worker {a.name} changed while stopping (a resume?); check status and retry")
    if final == "retired":
        # Nothing of a retired worker admits calls or feeds a later worker of the same name (review F5, F8).
        if row.get("backend") == "agy" and row.get("policy"):
            Path(row["policy"]).unlink(missing_ok=True)
        for target in mailbox_targets(row):
            target.unlink(missing_ok=True)
    how = reason or ("console stopped" if killed else "console already gone")
    print(f"{a.name}: {final} ({how})")
    if purge:
        if transcript is None:
            print("nothing to purge")
        elif updated != {**row, **change}:
            refuse("worker session changed while retiring")
        else:
            purge_retired(cfg, a.name, updated, transcript)
    return 0


def retire(cfg: dict[str, Any], a: argparse.Namespace) -> int:
    return stop(cfg, a, final="retired")


def publish(target: Path, message: str) -> None:
    """Append to an undelivered message (`---` separator), under the mailbox mutex the hooks also take."""
    shared_file.check_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with shared_file.locked(target):
        try:
            with os.fdopen(shared_file.open_file(target, os.O_RDONLY), encoding="utf-8") as handle:
                earlier = handle.read()
        except FileNotFoundError:
            earlier = ""
        text = (
            f"{earlier.rstrip()}\n\n---\n\n{message.strip()}\n"
            if earlier.strip()
            else f"{message.strip()}\n"
        )
        shared_file.replace_bytes_locked(target, text.encode("utf-8"))


def codex_queue(row: Mapping[str, Any], message: str) -> subprocess.CompletedProcess[str]:
    """`codex queue --thread <id> --message <text>` (PM-measured grammar, Codex 0.174.0); `-c` is deprecated there."""
    return subprocess.run(
        [row["binary"]["path"], "queue", "--thread", row["thread"], "--message", message],
        cwd=row["cwd"],
        capture_output=True,
        text=True,
        timeout=QUEUE_TIMEOUT_SECONDS,
        check=False,
        creationflags=CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )


def resume_env(row: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    """(environment, row change) of a resume console, rebuilt from the stored binding (never copied from disk)."""
    if row["backend"] == "claude":
        profile = cw.resolve_profile(row["role"])
        return cw.claude_env(
            cw.claude_runtime(), row["cache_ttl"], profile["autocompact_window"]
        ), {}
    if row["backend"] == "codex":
        return codex_resume(row)
    if not Path(row["policy"]).is_file():
        refuse("the agy worker policy is gone (retired?); start a new worker")
    return agy_env(row["env_allow"], row["policy"]), {}


def peek_mail(targets: Sequence[Path]) -> list[tuple[Path, str]]:
    """Undelivered mailbox text (not claimed yet), so a refused resume loses nothing."""
    found = []
    for target in targets:
        with contextlib.suppress(FileNotFoundError):
            with os.fdopen(shared_file.open_file(target, os.O_RDONLY), encoding="utf-8") as handle:
                text = handle.read()
            if text.strip():
                found.append((target, text))
    return found


def consume_mail(found: Sequence[tuple[Path, str]]) -> None:
    """Drop exactly the text folded into a resume message; anything appended since stays for the hooks."""
    for target, text in found:
        with shared_file.locked(target):
            try:
                with os.fdopen(shared_file.open_file(target, os.O_RDONLY), encoding="utf-8") as h:
                    current = h.read()
            except FileNotFoundError:
                continue
            rest = current[len(text) :] if current.startswith(text) else current
            rest = re.sub(
                r"\A\s*---\s*", "", rest
            )  # the separator `publish` put before a later message
            if rest.strip():
                shared_file.replace_bytes_locked(target, rest.encode("utf-8"))
            else:
                target.unlink(missing_ok=True)


def resume_minutes(row: Mapping[str, Any]) -> float:
    """Minutes left before the job deadline set at start: a resume console never extends the job (review F5).
    Rows without `job_deadline` keep their last console deadline as the job deadline."""
    raw = row.get("job_deadline") or row.get("deadline")
    try:
        deadline = dt.datetime.fromisoformat(str(raw))
    except ValueError:
        refuse("the row has no readable job deadline; start a new worker")
    left = (deadline - now()).total_seconds() / 60
    if left <= 0:
        refuse(f"the job deadline {raw} has passed; start a new worker for more work")
    return left


def resume(cfg: Mapping[str, Any], a: argparse.Namespace, row: dict[str, Any], captured: Mapping[str, Any],
           alive: str) -> dict[str, Any]:  # fmt: skip
    """A new console resumes the session with the message (review F4): under the registry lock, re-check the row is
    the one judged, build and validate everything that can refuse, and only then stop the old console and spawn."""
    path = registry_path(cfg)
    require_deny_block()
    with shared_file.locked(path):
        current = read_registry(path).get(a.name)
        if current is None or any(current.get(k) != row.get(k) for k in (*IDENTITY_KEYS, "state")):
            refuse(f"worker {a.name} changed while chat ran (another chat or the watcher); retry")
        mail = peek_mail(mailbox_targets(row))
        message = "\n\n---\n\n".join([*(t.strip() for _p, t in mail), a.message.strip()])
        if (
            row["backend"] == "agy"
        ):  # refreshed before every resume: agy has no git of its own (addendum 4)
            context = write_git_context(Path(row["cwd"]), a.name, cfg["agy"])
            message += f"\n\n(Git state refreshed in {context.as_posix()}; git does not work in your shell.)"
        argv = turn_argv(row, message, resume=True)
        env, rebound = resume_env(row)
        launch_cwd = Path(row["launch_cwd"])
        minutes = resume_minutes(row)
        command, flags, title = render_launch(cfg, a.name, row, argv, launch_cwd, minutes)
        if alive == cw.ALIVE and not kill_console(row):
            refuse(f"worker {a.name}: the console could not be stopped; chat refused")
        tool_marks.clear_tools(Path(row["job"]))  # the old console's running calls ended with it
        if row["backend"] == "claude":
            Path(row["state_file"]).unlink(
                missing_ok=True
            )  # the new console reports its own idle state
        deadline = now() + dt.timedelta(minutes=minutes)
        try:
            spawned = spawn_launch(command, flags, env, launch_cwd, title, deadline)
        except OSError as exc:
            # The old console is already stopped: record that truthfully instead of leaving a `running` row.
            data = read_registry(path)
            data[a.name].update(
                {"state": "closed", "closed": stamp(), "close_reason": "resume spawn failed"}
            )
            write_registry(path, data)
            refuse(f"worker {a.name}: the resume console could not start ({type(exc).__name__})")
        change = {
            **captured,
            **rebound,
            **spawned,
            "job_deadline": row.get("job_deadline") or row.get("deadline"),
        }
        data = read_registry(path)
        data[a.name].update(change)
        write_registry(path, data)
    consume_mail(mail)
    return change


def chat(cfg: dict[str, Any], a: argparse.Namespace) -> int:
    if not a.message.strip():
        refuse("the message is empty")
    data = read_registry(registry_path(cfg))
    row = data.get(a.name) or refuse(f"worker {a.name} is not registered")
    if not managed(row):
        refuse(f"worker {a.name}: {UNMANAGED}")
    if row.get("state") == "retired":
        refuse(f"worker {a.name} is retired")
    captured = capture_identity(row)
    row = {**row, **captured}
    alive = console_state(row) if row.get("state") in LIVE_STATES else cw.GONE
    if alive == cw.UNKNOWN:
        refuse(
            f"worker {a.name}: console identity unknown; chat refused. Recovery: close its window by hand, "
            f"then `retire --name {a.name} --force-unknown`"
        )
    busy = alive == cw.ALIVE and idle_since(row) is None
    if busy and not a.interrupt:
        if row["backend"] == "claude":
            target = mailbox_file(row["session"])
            publish(target, a.message)
            print(
                f"queued for {a.name}: delivered at its next tool call or when it would stop ({target})"
            )
            return 0
        if row["backend"] == "codex" and row["chat"] == "mailbox":
            publish(Path(row["mailbox"]), a.message)
            print(f"queued for {a.name}: delivered when its turn would stop ({row['mailbox']})")
            return 0
        if row["backend"] == "codex":
            if not row.get("thread"):
                refuse(
                    "no Codex thread id captured yet (no hook receipt); try again after its first tool call"
                )
            proc = codex_queue(row, a.message)
            update_row(cfg, a.name, captured)
            if proc.returncode != 0:
                refuse(
                    f"codex queue failed rc={proc.returncode}: {(proc.stderr or proc.stdout).strip()[:300]}"
                )
            print(
                f"queued for {a.name} with codex queue (delivery to a running session is unmeasured, P2)"
            )
            return 0
        refuse(
            f"worker {a.name} (agy) is busy and has no mid-turn route; pass --interrupt to stop and resume it"
        )
    change = resume(cfg, a, row, captured, alive)
    watcher = spawn_watcher(a.name)
    update_row(cfg, a.name, {"watcher_pid": watcher, "watcher_created": cw.own_start(watcher)})
    print(f"{a.name}: resumed in a new console (PID {change['console_pid']}) with the message")
    return 0


def watch_once(cfg: Mapping[str, Any], name: str, expect: Mapping[str, Any] | None = None) -> bool:
    """One watcher pass; False once the watcher can stop (console gone, row closed or replaced). Every write is a
    compare-and-set on the console the pass judged, so a stale watcher never closes a resumed console (review F5)."""
    data = read_registry(registry_path(cfg))
    row = data.get(name)
    if row is None or not managed(row) or row.get("state") not in LIVE_STATES:
        return False
    if expect is not None and any(row.get(k) != expect.get(k) for k in IDENTITY_KEYS):
        return False  # a resume console has its own watcher
    change = capture_identity(row)
    state = console_state(row)
    if state == cw.GONE:
        exit_info: Any = None
        with contextlib.suppress(OSError, ValueError):
            exit_info = json.loads((Path(row["job"]) / "exit.json").read_text(encoding="utf-8-sig"))
        close = {"state": "closed", "closed": stamp(), "close_reason": "exit", "exit": exit_info}
        update_row(cfg, name, {**change, **close}, expect=row)
        return False
    if state == cw.UNKNOWN:
        return not change or update_row(cfg, name, change, expect=row) is not None
    since = idle_since(row)
    if since is not None:
        change["state"] = "idle"
        if now() - since >= dt.timedelta(minutes=row["idle_close_minutes"]) and kill_console(row):
            close = {"state": "closed", "closed": stamp(), "close_reason": "idle"}
            update_row(cfg, name, {**change, **close}, expect=row)
            return False
    elif row.get("state") == "idle":
        change["state"] = "running"
    return not change or update_row(cfg, name, change, expect=row) is not None


def watch(cfg: dict[str, Any], a: argparse.Namespace) -> int:
    row = read_registry(registry_path(cfg)).get(a.name, {})
    expect = {k: row.get(k) for k in IDENTITY_KEYS}
    while watch_once(cfg, a.name, expect):
        time.sleep(cfg["watch_poll_seconds"])
    return 0


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--config", default=str(CONFIG), help="interactive_workers.json (absolute)")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("start")
    s.add_argument("--backend", choices=BACKENDS, required=True)
    s.add_argument("--name", required=True)
    s.add_argument("--role", required=True)
    s.add_argument("--cwd", required=True)
    s.add_argument("--brief", required=True)
    s.add_argument("--result", required=True)
    s.add_argument("--model")
    s.add_argument("--effort")
    s.add_argument("--task-file")
    s.add_argument("--git-guard", choices=("readonly", "merge"), default="readonly")
    s.add_argument("--mcp", choices=("default", "minimal"), default="default")
    s.add_argument("--codex-config")
    s.add_argument("--codex-go")
    s.add_argument("--agy-config")
    s.add_argument("--lint-waive", help=cw.LINT_WAIVE_HELP)
    for verb in ("stop", "watch"):
        sub.add_parser(verb).add_argument("--name", required=True)
    r = sub.add_parser("retire")
    r.add_argument("--name", required=True)
    r.add_argument(
        "--purge-transcript",
        action="store_true",
        help="after verified console exit and retirement, purge this Claude session only",
    )
    r.add_argument(
        "--force-unknown",
        action="store_true",
        help="clear a row whose console identity is unknown, only after verifying that console is not running "
        "as ours (no valid PID, no such process, or a process created after the console started)",
    )
    w = sub.add_parser(
        "wait",
        help="run in the background; exit codes: 0 result, 3 dead, 4 timeout, 5 unknown, 6 idle",
    )
    w.add_argument("--name", required=True)
    w.add_argument(
        "--poll-seconds", type=float, default=None, help="default: watch_poll_seconds of the config"
    )
    w.add_argument(
        "--idle-minutes",
        type=float,
        default=None,
        help="minutes without progress before exit 6; overrides the row's wait_idle_minutes (the role's value at start)",
    )
    st = sub.add_parser("status")
    st.add_argument("--name")
    c = sub.add_parser("chat")
    c.add_argument("--name", required=True)
    c.add_argument("--message", required=True)
    c.add_argument(
        "--interrupt", action="store_true", help="stop a busy worker and resume it with the message"
    )
    return ap.parse_args(argv)


COMMANDS: dict[str, Callable[[dict[str, Any], argparse.Namespace], int]] = {
    "start": start,
    "status": status,
    "chat": chat,
    "stop": stop,
    "retire": retire,
    "watch": watch,
    "wait": wait,
}


GATED_COMMANDS = (
    "start",
    "chat",
)  # protocol-bound: the commands that dispatch work; status/stop/retire stay open


def require_supervisor(config: Path | None = None, state: Path | None = None) -> None:
    """Decision 939: no worker starts or gets a message while this project's PM supervisor is not alive. Reuses
    pm_invariants.supervisor_alive (heartbeat record, creation-time identity); only a proved-alive supervisor passes
    (False, uncertain and an unreadable hook config all refuse). State dir and file name come from configuration."""
    try:
        hook_cfg = pm_invariants.load_config(config or pm_invariants.DEFAULT_CONFIG)
    except pm_invariants.ConfigError as exc:
        refuse(f"supervisor gate: hook configuration error ({exc}); dispatch refused")
    folder = state or Path(os.environ.get("AGENT_WORKFLOW_STATE_DIR") or ROOT / ".tmp" / "pm-state")
    if pm_invariants.supervisor_alive(folder, hook_cfg["supervisor_heartbeat_file"]) is not True:
        refuse(
            "the PM supervisor is not running (decision 939): start "
            "`.tmp/pm-scripts/pm-supervisor.ps1 -MaxMinutes 45` as a PM background task, then retry"
        )


def main(argv: Sequence[str] | None = None) -> int:
    a = parse_args(argv)
    if a.command in GATED_COMMANDS:
        require_supervisor()
    cfg = load_config(absolute("config", a.config))
    return COMMANDS[a.command](cfg, a)


if __name__ == "__main__":
    sys.exit(main())
