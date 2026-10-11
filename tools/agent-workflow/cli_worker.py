"""PM launcher for Claude Code CLI worker sessions (decision 232). Documentation: tools/agent-workflow/README.md.

Each worker is one persistent CLI conversation. The PM starts it with a brief and keeps
talking to it with `send` (same session id), so the 1-hour prompt cache is reused.
Workers get an explicit tool allowlist without Agent/Task/Workflow (no subagents), no MCP
servers, and permission rules passed through --settings. Only the PM commits or pushes.

Usage (run through the PowerShell tool with run_in_background):
  python -B cli_worker.py start --name w1 --model sonnet --effort high --cwd <worktree> --message-file <brief> --cache-ttl 1h
  python -B cli_worker.py send  --name w1 --message-file <msg> [--effort xhigh] [--timeout-minutes 240]
  python -B cli_worker.py status
  python -B cli_worker.py retire --name w1
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / ".tmp" / "pm-state" / "cli-workers.json"
LOCK = REGISTRY.with_suffix(".lock")
JOBS = ROOT / ".tmp" / "cli-jobs"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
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
            "Bash(git commit:*)",
            "Bash(git push:*)",
            "PowerShell(git commit*)",
            "PowerShell(git push*)",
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


HOOKS = Path(__file__).resolve().parent / "hooks"
MCP_MODES = ("default", "minimal")
# Advisor aliases accepted by `claude --advisor`; the CLI itself rejects a pairing the main model does not allow.
ADVISORS = ("off", "opus", "fable", "sonnet")
# `--mcp minimal` with --strict-mcp-config: the worker sees no MCP server (no tool schemas or server instructions).
MINIMAL_MCP_CONFIG = json.dumps({"mcpServers": {}})
DEFAULT_CTX_NUDGE = "170000"
DEFAULT_LOOP_WINDOW = 5
# Per-worker auto-compact window (user decision 2026-10-10: workers compact near 200K, a nudge at 170K asks for a
# checkpoint first). Claude Code compacts below the configured window: with a 400K window the 13 measured
# auto-compactions fired at 366-384K (mean 371K, offset 16-34K, mean 29K; .tmp/context-policy/data-report.md section 4).
# ASSUMPTION until a live run confirms it: the offset is constant, so 200K + 30K = 230K compacts near 200K.
DEFAULT_AUTOCOMPACT_WINDOW = "230000"
# Documented range of the window (claude --help: "100k-1M tokens"; env-vars and settings docs: 100000-1000000).
AUTOCOMPACT_MIN, AUTOCOMPACT_MAX = 100_000, 1_000_000
AUTOCOMPACT_ENV = "CLAUDE_CODE_AUTO_COMPACT_WINDOW"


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


def hook_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """Optional hooks block for workers started with guards (absent for workers started before the guards existed)."""
    wants_nudge = cfg.get("ctx_nudge", "off") != "off" or cfg.get("loop_window", 0) > 0
    if not cfg.get("process_guard") and not wants_nudge:
        return SETTINGS
    py = venv_python()
    hooks: dict[str, Any] = {}
    if cfg.get("process_guard"):
        hooks["PreToolUse"] = [
            {
                "matcher": "Bash|PowerShell",
                "hooks": [
                    {
                        "type": "command",
                        "command": py,
                        "args": ["-B", "-I", (HOOKS / "process_guard.py").as_posix()],
                        "timeout": 30,
                    }
                ],
            }
        ]
    if wants_nudge:
        hooks["PostToolUse"] = [
            {
                "matcher": "*",
                "hooks": [
                    {
                        "type": "command",
                        "command": py,
                        "timeout": 30,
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
            }
        ]
    return {**SETTINGS, "hooks": hooks} if hooks else SETTINGS


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class RegistryLock:
    def __enter__(self) -> RegistryLock:
        LOCK.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(600):
            try:
                self.fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                time.sleep(0.1)
        raise SystemExit("registry lock busy")

    def __exit__(self, *exc: object) -> None:
        os.close(self.fd)
        LOCK.unlink(missing_ok=True)


def load() -> dict[str, Any]:
    if REGISTRY.exists():
        data: dict[str, Any] = json.loads(REGISTRY.read_text(encoding="utf-8-sig"))
        return data
    return {}


def save(data: dict[str, Any]) -> None:
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_text(json.dumps(data, indent=1), encoding="utf-8")


def child_env(ttl: str, autocompact_window: int | None = None) -> dict[str, str]:
    # The desktop host sets ANTHROPIC_BASE_URL for its own session; the CLI must use its own login.
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC")}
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


def build_command(worker: dict[str, Any], message: str, resume: bool) -> list[str]:
    """The `claude -p` command line of one worker turn (the message is the last argument)."""
    cmd = [
        "claude",
        "-p",
        "--model",
        worker["model"],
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
    if worker.get("advisor"):
        # Claude Code advisor tool (decision 266 pilot): the main model consults this model when it decides to.
        cmd += ["--advisor", worker["advisor"]]
    cmd += ["--resume", worker["session_id"]] if resume else ["--session-id", worker["session_id"]]
    return [*cmd, message]


def run_turn(
    name: str, worker: dict[str, Any], message: str, resume: bool, timeout_minutes: int
) -> int:
    job_dir = JOBS / name
    job_dir.mkdir(parents=True, exist_ok=True)
    turn = worker.get("turns", 0) + 1
    log = job_dir / f"{turn:03d}.jsonl"
    result_file = job_dir / f"{turn:03d}.result.md"
    cmd = build_command(worker, message, resume)
    started = time.monotonic()
    with log.open("w", encoding="utf-8") as out:
        proc = subprocess.Popen(
            cmd,
            cwd=worker["cwd"],
            env=child_env(worker.get("cache_ttl", "1h"), worker.get("autocompact_window")),
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
        )
        try:
            rc = proc.wait(timeout=timeout_minutes * 60)
        except subprocess.TimeoutExpired:
            # Kill only this worker's own process tree (by the PID this launcher started).
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
            else:
                os.killpg(proc.pid, signal.SIGKILL)
            rc = -9
    result, context, cost = None, None, None
    model_usage: dict[str, Any] = {}
    first_read = None
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("type") == "assistant":
            u = m["message"].get("usage") or {}
            if first_read is None:
                first_read = u.get("cache_read_input_tokens") or 0
            context = (
                (u.get("input_tokens") or 0)
                + (u.get("cache_read_input_tokens") or 0)
                + (u.get("cache_creation_input_tokens") or 0)
            )
        if m.get("type") == "result":
            result = m.get("result")
            cost = m.get("total_cost_usd")
            model_usage = model_usage_summary(m)
    result_file.write_text(
        result or f"(no result event; exit code {rc}; see {log.name})", encoding="utf-8"
    )
    with RegistryLock():
        data = load()
        w = data[name]
        if resume and w.get("context_tokens"):
            # Resume cache check: the first call should read about the previous context.
            w["last_resume_cache"] = f"read {first_read} of {w['context_tokens']}"
            print(f"resume cache: first call read {first_read} of previous {w['context_tokens']}")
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
    print(f"worker {name} turn {turn} rc={rc} context={context} cost={cost}")
    print(f"result file: {result_file}")
    return 0 if rc == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--name", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--effort", required=True, choices=EFFORTS)
    s.add_argument("--cwd", required=True)
    s.add_argument("--message-file", required=True)
    s.add_argument("--label", default="")
    s.add_argument("--timeout-minutes", type=int, default=300)
    # Required so every start is a conscious cost choice: 1h for multi-turn chains or turns
    # with long tool runs, 5m for short one-shot jobs with no follow-up.
    s.add_argument("--cache-ttl", required=True, choices=["5m", "1h"])
    # WORKFLOW-GUARD hooks (see WORKFLOW_GUARD.md); they apply to this worker for its whole life.
    s.add_argument(
        "--process-guard",
        choices=["on", "off"],
        default="on",
        help="block process stops by name/pattern (footer rule 12); default on",
    )
    s.add_argument(
        "--ctx-nudge",
        default=DEFAULT_CTX_NUDGE,
        help="context-size nudge thresholds in tokens, comma separated, or 'off'; default %(default)s",
    )
    s.add_argument(
        "--autocompact-window",
        default=DEFAULT_AUTOCOMPACT_WINDOW,
        help=(
            f"auto-compact window in tokens ({AUTOCOMPACT_MIN}-{AUTOCOMPACT_MAX}) for this worker only, or 'off' to keep "
            "Claude Code's own window; fixed for the worker's life (send never changes it); default %(default)s"
        ),
    )
    s.add_argument(
        "--loop-warning",
        type=int,
        default=DEFAULT_LOOP_WINDOW,
        help="warn after N identical consecutive tool calls; 0 disables; default %(default)s",
    )
    s.add_argument(
        "--mcp",
        choices=MCP_MODES,
        default="default",
        help="minimal: --strict-mcp-config with an empty server list (no MCP tools or instructions); default: unchanged",
    )
    s.add_argument(
        "--advisor",
        choices=ADVISORS,
        default="off",
        help="Claude Code advisor model consulted by the worker (decision 266 pilot); default off",
    )
    m = sub.add_parser("send")
    m.add_argument("--name", required=True)
    m.add_argument("--message-file", required=True)
    m.add_argument("--effort", choices=EFFORTS)
    m.add_argument("--label", default="")
    m.add_argument("--timeout-minutes", type=int, default=300)
    sub.add_parser("status")
    r = sub.add_parser("retire")
    r.add_argument("--name", required=True)
    a = ap.parse_args()

    if a.cmd == "status":
        for name, w in load().items():
            idle = ""
            if w.get("last_used") and w.get("status") == "idle":
                idle = f"idle {int((dt.datetime.now() - dt.datetime.fromisoformat(w['last_used'])).total_seconds() // 60)} min"
            window = w.get(
                "autocompact_window", "unset"
            )  # unset: registered before the flag; off: stored as null
            print(
                f"{name}: {w['model']}/{w['effort']}{'+advisor:' + w['advisor'] if w.get('advisor') else ''} {w['status']} {idle} ctx={w.get('context_tokens')} window={'off' if window is None else window} turns={w.get('turns', 0)} task={w.get('label')}"
            )
        return 0
    if a.cmd == "retire":
        with RegistryLock():
            data = load()
            data[a.name]["status"] = "retired"
            save(data)
        return 0

    message = Path(a.message_file).read_text(encoding="utf-8-sig")
    with RegistryLock():
        data = load()
        if a.cmd == "start":
            if a.name in data and data[a.name]["status"] != "retired":
                raise SystemExit(f"worker {a.name} exists; retire it first")
            cwd = Path(a.cwd).resolve()
            if not cwd.is_relative_to(ROOT):
                raise SystemExit("cwd must be inside the project root")
            data[a.name] = {
                "session_id": str(uuid.uuid4()),
                "model": a.model,
                "effort": a.effort,
                "cwd": str(cwd),
                "created": now(),
                "turns": 0,
                "cache_ttl": a.cache_ttl,
                "mcp": a.mcp,
                "advisor": None if a.advisor == "off" else a.advisor,
                "hooks": {
                    "process_guard": a.process_guard == "on",
                    "ctx_nudge": validate_ctx_nudge(a.ctx_nudge),
                    "loop_window": max(0, a.loop_warning),
                },
            }
            window = validate_autocompact_window(a.autocompact_window)
            nudge = data[a.name]["hooks"]["ctx_nudge"]
            if window is not None and nudge != "off" and int(nudge.split(",")[-1]) >= window:
                raise SystemExit(
                    f"--ctx-nudge {nudge} must stay below --autocompact-window {window}: "
                    "the nudge would fire only after compaction"
                )
            data[a.name]["autocompact_window"] = window
            venv_python()  # fail at start, not at the first turn, when the interpreter for the hooks is missing
        else:
            w = data.get(a.name)
            if not w or w["status"] in ("busy", "retired"):
                raise SystemExit(f"worker {a.name} is not available")
            if a.effort:
                w["effort"] = a.effort
            ttl_minutes = 60 if w.get("cache_ttl", "1h") == "1h" else 5
            if w.get("last_used"):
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
        w.update(status="busy", label=a.label or w.get("label", ""), last_used=now())
        save(data)
    return run_turn(
        a.name, dict(w), message, resume=a.cmd == "send", timeout_minutes=a.timeout_minutes
    )


if __name__ == "__main__":
    sys.exit(main())
