"""PreToolUse/PostToolUse guard of interactive Antigravity (agy) workers (task cliint, decisions 905, 908, 912, 915).

All interactive agy workers share the one folder the user trusted (`.tmp/cli-workers`, decision 905), so their
workspace hooks file is one static file written by interactive_worker.py. It cannot name a worker; the worker policy
is chosen by the environment variable AGENT_WORKFLOW_AGY_POLICY that the launcher sets on that agy process only
(Step 0 Q3; whether agy passes its environment to hook processes is PM live probe P3). No variable, a policy outside
`--policy-dir`, a linked or malformed policy, or any exception denies the call.

Admission (no sandbox, decision 908): the role's exact tool allowlist; for command tools the nested-agent rule,
process_guard and the tool_guard checks with the deny-path policy (as for Codex Bash); for every other string value
the key-agnostic deny scan (decision 913). Each decision is appended to the policy's receipt file, which the launcher
counts against the role's denial limits; PostToolUse only records that a call ran and its conversation id.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

HOOKS = Path(__file__).resolve().parent
ROOT = HOOKS.parents[2]
sys.path.insert(0, str(HOOKS.parent))
sys.path.insert(0, str(HOOKS))
try:
    import agent_names
    import deny_paths
    import guard_config as gc

    import shared_file
except BaseException:
    # A traceback exits 1, which is not the measured agy denial: a broken import must still deny the call.
    if __name__ == "__main__":
        print(
            json.dumps(
                {"decision": "deny", "reason": "agy-interactive-guard: host hook import failed"}
            )
        )
        raise SystemExit(2) from None
    raise

POLICY_ENV = "AGENT_WORKFLOW_AGY_POLICY"  # artifact-bound: the name interactive_worker.py sets
POLICY_SCHEMA = "agy-interactive-policy/1"  # artifact-bound
POLICY_KEYS = frozenset(
    (
        "schema",
        "launch",
        "worker",
        "cwd",
        "allowed_tools",
        "command_tools",
        "deny",
        "nested_agent",
        "max_input_bytes",
        "receipts",
    )
)
# protocol-bound: agy runs a command tool's text in PowerShell on Windows (measured, agy_guard COMMAND_SHELL). Its
# POSIX shell is not measured, so there the text is judged under both grammars and refused if either refuses.
COMMAND_SHELL = "PowerShell"


def command_shells(platform: str | None = None) -> tuple[str, ...]:
    """The tool grammars an agy command is judged under on `platform` (default: this host)."""
    return (COMMAND_SHELL,) if (platform or sys.platform) == "win32" else ("Bash", "PowerShell")


# protocol-bound: the measured hook envelope (agy_review_guard.envelope_fields).
CALL_KEY, NAME_KEY, ARGS_KEY, CONVERSATION_KEY = "toolCall", "name", "args", "conversationId"


class RefusalError(ValueError):
    """An expected admission refusal (reason shown to the model)."""


def load_policy(policy_dir: Path) -> tuple[Path, dict[str, Any]]:
    raw = os.environ.get(POLICY_ENV)
    if not raw:
        raise RefusalError(
            f"no {POLICY_ENV}: this agy process was not started by interactive_worker.py. The folder holding "
            "this hooks file is reserved for launcher workers (fail closed: an unset variable must never "
            "unguard a worker); run manual agy sessions from another folder"
        )
    path = Path(raw)
    if not path.is_absolute() or not re.fullmatch(r"[0-9a-f]{32}\.json", path.name):
        raise RefusalError("the worker policy path is malformed")
    if path.parent.resolve() != policy_dir.resolve() or not policy_dir.resolve().is_relative_to(
        ROOT.resolve()
    ):
        raise RefusalError("the worker policy is outside the host policy directory")
    shared_file.check_path(path)
    policy = gc.parse_json(path.read_text(encoding="utf-8"))
    if (
        not isinstance(policy, dict)
        or set(policy) != POLICY_KEYS
        or policy["schema"] != POLICY_SCHEMA
    ):
        raise RefusalError("the worker policy has another schema")
    if policy["launch"] != path.stem:
        raise RefusalError("the worker policy launch id does not match its file")
    for key in ("cwd", "receipts"):
        if not isinstance(policy[key], str) or not Path(policy[key]).is_absolute():
            raise RefusalError(f"policy {key} must be absolute")
    if Path(policy["receipts"]).parent.resolve() != policy_dir.resolve():
        raise RefusalError("policy receipts outside the host policy directory")
    if not isinstance(policy["allowed_tools"], list) or not all(
        isinstance(t, str) for t in policy["allowed_tools"]
    ):
        raise RefusalError("policy allowed_tools must be a list of names")
    commands = policy["command_tools"]
    if not isinstance(commands, dict) or not all(isinstance(v, str) for v in commands.values()):
        raise RefusalError("policy command_tools must map tool names to argument keys")
    deny = policy["deny"]
    if not isinstance(deny, list) or any(
        not isinstance(p, str) or not Path(p).is_absolute() for p in deny
    ):
        raise RefusalError("policy deny must hold absolute paths")
    policy["nested_agent"] = agent_names.policy(policy["nested_agent"])
    if type(policy["max_input_bytes"]) is not int or policy["max_input_bytes"] <= 0:
        raise RefusalError("policy max_input_bytes must be a positive integer")
    return path, policy


def text_ok(value: str) -> None:
    if any(
        unicodedata.category(c) in deny_paths.SPOOF_CATEGORIES and c not in "\t\r\n" for c in value
    ):
        raise RefusalError("the call holds control or format characters")


def admit_command(
    command: str,
    cwd: Path,
    policy: dict[str, Any],
    cfg: dict[str, Any],
    pol: Any,
    platform: str | None = None,
) -> None:
    import nested_agent
    import process_guard as pg
    import tool_guard as tg

    if not command.strip() or "\0" in command or len(command) > cfg["max_command_chars"]:
        raise RefusalError("empty, binary or oversized command")
    text_ok(command)
    nested_agent.check_worker_shell(command, policy["nested_agent"], cfg)
    for tool in command_shells(platform):
        pg.CLASSIFY_CACHE.cache_clear()
        reason = pg._classify(command, "ps" if tool == "PowerShell" else "bash", 0)
        if reason:
            raise RefusalError(reason)
        event = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)}
        ctx = tg.Context(
            event, cfg, argparse.Namespace(git_mode="worker", worktree=None), ROOT, deny=pol
        )
        for section, check, _trigger in tg.checks(ctx):
            if cfg[section]["mode"] == "block":
                found = check(ctx)
                if found:
                    raise RefusalError("; ".join(found[:3]))


def bases(payload: dict[str, Any], policy: dict[str, Any]) -> list[Path]:
    """Directories a relative path in the call may resolve against: the worker's worktree (policy `cwd`) and agy's
    own process cwd from the hook input (`cwd`; the trusted shared folder, not the `--add-dir`, measured by the PM
    2026-12-09). A `cwd` that is present but not an absolute path refuses."""
    found = [Path(policy["cwd"])]
    if "cwd" in payload:
        raw = payload["cwd"]
        if not isinstance(raw, str) or not Path(raw).is_absolute():
            raise RefusalError("hook input cwd is not an absolute path")
        found.append(Path(raw))
    return list(dict.fromkeys(found))


def decide(payload: object, policy: dict[str, Any]) -> tuple[str, str]:
    """(tool, conversation id) of an admitted call; raises RefusalError otherwise."""
    if not isinstance(payload, dict):
        raise RefusalError("hook input is not an object")
    call = payload.get(CALL_KEY)
    if not isinstance(call, dict) or not isinstance(call.get(NAME_KEY), str):
        raise RefusalError("hook input has no tool call")
    tool, args = call[NAME_KEY], call.get(ARGS_KEY)
    if not isinstance(args, dict):
        raise RefusalError("tool arguments are not an object")
    if tool not in policy["allowed_tools"]:
        raise RefusalError(f"tool `{tool[:40]}` is not on the role allowlist")
    cfg = gc.load()
    command_key = policy["command_tools"].get(tool)
    rest = dict(args)
    command = rest.pop(command_key, None) if command_key is not None else None
    if command_key is not None and not isinstance(command, str):
        raise RefusalError(f"command tool `{tool}` has no `{command_key}` text")
    for cwd in bases(payload, policy):
        pol = deny_paths.policy(
            cfg["deny_guard"],
            root=ROOT,
            cwd=cwd,
            home=Path.home(),
            extra=policy["deny"],
            launchers=cfg["pytest_slot"]["launchers"],
        )
        if command is not None:
            admit_command(command, cwd, policy, cfg, pol)
        reasons = deny_paths.check_tool_input(tool, rest, cwd, pol)
        if reasons:
            raise RefusalError("; ".join(reasons[:3]))
    conversation = payload.get(CONVERSATION_KEY)
    return tool, conversation if isinstance(conversation, str) else ""


def receipt(policy: dict[str, Any], record: dict[str, Any]) -> None:
    record = {"at": dt.datetime.now().isoformat(timespec="seconds"), **record}
    shared_file.append_bytes(
        Path(policy["receipts"]),
        (json.dumps(record, ensure_ascii=True) + "\n").encode("utf-8"),
        deadline=time.monotonic() + 10,
    )


def run(argv: list[str] | None, data: bytes) -> tuple[dict[str, str], int]:
    ap = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    ap.add_argument("--policy-dir", required=True, type=Path)
    ap.add_argument("--deny-exit", required=True, type=int)
    ap.add_argument("--event", required=True, choices=("pre", "post"))
    a = ap.parse_args(argv)
    deny_exit = a.deny_exit if a.deny_exit > 0 else 2
    policy: dict[str, Any] | None = None
    try:
        _path, policy = load_policy(a.policy_dir)
        if len(data) > policy["max_input_bytes"]:
            raise RefusalError("hook input exceeds the byte limit")
        payload = gc.parse_json(data.decode("utf-8-sig"))
        if a.event == "post":
            p: dict[str, Any] = payload if isinstance(payload, dict) else {}
            raw_call = p.get(CALL_KEY)
            call: dict[str, Any] = raw_call if isinstance(raw_call, dict) else {}
            receipt(
                policy,
                {
                    "event": "post",
                    "tool": call.get(NAME_KEY) if isinstance(call.get(NAME_KEY), str) else None,
                    "conversation_id": p.get(CONVERSATION_KEY)
                    if isinstance(p.get(CONVERSATION_KEY), str)
                    else None,
                },
            )
            return {}, 0
        tool, conversation = decide(payload, policy)
        receipt(
            policy,
            {"event": "pre", "decision": "allow", "tool": tool, "conversation_id": conversation},
        )
        return {"decision": "allow"}, 0
    except BaseException as exc:
        if a.event == "post":
            return {}, 0
        reason = (
            str(exc) if isinstance(exc, RefusalError) else f"guard error ({type(exc).__name__})"
        )
        if policy is not None:
            with contextlib.suppress(BaseException):
                receipt(policy, {"event": "pre", "decision": "deny", "reason": reason[:300]})
        return {"decision": "deny", "reason": "agy-interactive-guard: " + reason[:500]}, deny_exit


def main(argv: list[str] | None = None) -> int:
    data = sys.stdin.buffer.read(
        64 * 1024 * 1024 + 1
    )  # safety-bound: hard read cap before the policy limit
    try:
        output, code = run(sys.argv[1:] if argv is None else argv, data)
    except BaseException:
        output, code = (
            {"decision": "deny", "reason": "agy-interactive-guard: invalid hook arguments"},
            2,
        )
    if output:
        print(json.dumps(output))
    return code


if __name__ == "__main__":
    sys.exit(main())
