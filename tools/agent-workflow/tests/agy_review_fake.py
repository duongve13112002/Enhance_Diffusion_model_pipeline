"""TEST DOUBLE: a fake `agy -p ... --output-format stream-json` for the agy review-guard tests. Not Antigravity.

It mirrors what the peer project measured on agy 1.5.16 (never measured on this project's agy build): it runs the
PreToolUse and PostToolUse commands of `<cwd>/.agents/hooks.json` through the shell with the assumed stdin envelope
(conversationId, stepIdx, toolCall, cwd, workspacePaths, ...) as UTF-8, blocks a call on a `deny`, a non-zero exit or
malformed JSON, lets it run on an empty stdout, and prints UTF-8 stream-json `step_update` (ACTIVE, then DONE or ERROR)
and `result` events. Assumed, not measured: the PostToolUse envelope equals the PreToolUse one, and stepIdx equals the
stream's step_index. Every result of a test that uses it is a double, never evidence about a live agy.

The scenario file named by the environment variable AGY_FAKE_SCENARIO lists the tool calls. Per call: `"hook": false`
runs it without asking the hooks (a hooks file agy silently dropped); `"post": false` skips its PostToolUse;
`"envelope": {...}` overrides PreToolUse stdin keys; `"stream_args": {...}` records other arguments in the stream than
the hooks saw; `"swap": "text"` rewrites the target file after the PreToolUse hook (a change in the check-to-read
window); `"end_state": "ERROR"` ends an allowed call in ERROR. Per run: `"tamper": true` rewrites the hooks file after
the first call; `"create": "name"` writes a new file into the workspace; `"stderr": "text"` is printed to stderr;
`"argv_out": path` saves the command line and the hooks file; `"block": path` creates a folder there (so the launcher's
write of that result file fails after install); `"pid_out": path` saves the fake's process id and `"sleep": seconds`
waits before the first event (a long run); `"replace_binary": path` renames that (running) exe and writes other bytes in
its place; `"orphan": seconds` starts a descendant that keeps the output handles open that long (`"orphan_pid_out"`
saves its id); `"denied_actions": [...]` is copied into the result. A read_file call with
`StartLine` (and optionally `EndLine`) returns only those lines (a paged read, measured on 1.5.16 by the peer).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

CONVERSATION = "fake-conversation"


def emit(event: dict[str, Any]) -> None:
    sys.stdout.buffer.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def hook_commands(hooks: dict[str, Any], event: str) -> list[tuple[str, int]]:
    out = []
    for entry in hooks.values():
        for group in entry.get(event, []):
            for hook in group.get("hooks", []):
                out.append((hook["command"], int(hook.get("timeout", 30))))
    return out


def run_hook(command: str, timeout: int, payload: dict[str, Any]) -> str | None:
    """The decision, or None when the hook failed (which agy treats as a block)."""
    try:
        done = subprocess.run(
            command,
            shell=True,
            check=False,
            input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None
    if done.returncode != 0:
        return None
    if not done.stdout.strip():
        return "allow"  # measured by the peer: an empty stdout lets the call run
    try:
        decision = json.loads(done.stdout).get("decision")
        return decision if isinstance(decision, str) else None
    except ValueError:
        return None


def step(index: int, state: str, name: str, params: dict[str, Any]) -> dict[str, Any]:
    return {
        "event": "step_update",
        "step_update": {
            "conversation_id": CONVERSATION,
            "step_index": index,
            "state": state,
            "step_type": "tool",
            "tool_name": name,
            "tool_info": {"name": name, "parameters": params},
        },
    }


def main() -> int:
    cwd = Path.cwd()
    scenario = json.loads(Path(os.environ["AGY_FAKE_SCENARIO"]).read_text(encoding="utf-8"))
    prompt = sys.argv[sys.argv.index("-p") + 1] if "-p" in sys.argv else ""
    hooks_path = cwd / ".agents" / "hooks.json"
    hooks = json.loads(hooks_path.read_text(encoding="utf-8")) if hooks_path.is_file() else {}
    if scenario.get("argv_out"):
        seen = {"argv": sys.argv[1:], "hooks": hooks}
        Path(scenario["argv_out"]).write_text(
            json.dumps(seen, ensure_ascii=False), encoding="utf-8"
        )
    if scenario.get("pid_out"):
        Path(scenario["pid_out"]).write_text(str(os.getpid()), encoding="ascii")
    if scenario.get(
        "replace_binary"
    ):  # the pinned binary changed during the run (Windows allows renaming a running exe)
        target = Path(scenario["replace_binary"])
        target.rename(target.with_name(target.name + ".old"))
        target.write_bytes(b"not the pinned binary")
    if scenario.get(
        "orphan"
    ):  # a descendant that outlives agy and keeps its stdout and stderr handles open
        child = subprocess.Popen(
            [sys.executable, "-c", f"import time; time.sleep({float(scenario['orphan'])})"],
            stdin=subprocess.DEVNULL,
            stdout=sys.stdout,
            stderr=sys.stderr,
        )
        if scenario.get("orphan_pid_out"):
            Path(scenario["orphan_pid_out"]).write_text(str(child.pid), encoding="ascii")
    if scenario.get("sleep"):  # a long run, for the deadline and launcher-stop measurements
        time.sleep(float(scenario["sleep"]))
    if scenario.get(
        "block"
    ):  # make the launcher's write of this result file fail (an error after install)
        Path(scenario["block"]).mkdir()
    emit(
        {
            "event": "init",
            "conversation_id": CONVERSATION,
            "init": {"cwd": str(cwd), "permission_mode": "request-review"},
        }
    )
    emit({"event": "step_update", "step_update": {"conversation_id": CONVERSATION, "step_index": 0, "state": "DONE", "step_type": "user_input"}})  # fmt: skip
    lines = []
    for index, call in enumerate(scenario.get("calls", []), start=2):
        tool_call = {"args": call["args"], "id": f"call_{uuid.uuid4().hex}", "name": call["tool"]}
        params = call.get("stream_args", call["args"])
        emit(step(index, "ACTIVE", call["tool"], params))
        payload = {
            "artifactDirectoryPath": str(cwd.parent / "brain"),
            "conversationId": CONVERSATION,
            "cwd": str(cwd),
            "hookEventName": "PreToolUse",
            "lastUserInput": prompt,
            "modelName": "fake-model",
            "stepIdx": index,
            "toolCall": tool_call,
            "transcriptPath": str(cwd.parent / "brain" / "transcript.jsonl"),
            "workspacePaths": [str(cwd)],
            **call.get("envelope", {}),
        }
        allowed = True
        if call.get("hook", True):
            for command, timeout in hook_commands(hooks, "PreToolUse"):
                if run_hook(command, timeout, payload) not in ("allow", "auto_approve"):
                    allowed = False
        if allowed:
            if call["tool"] == "read_file":
                target = Path(call["args"]["Path"])
                target = target if target.is_absolute() else cwd / target
                if "swap" in call:
                    target.write_text(call["swap"], encoding="utf-8")
                text = target.read_text(encoding="utf-8") if target.is_file() else ""
                if "StartLine" in call["args"]:  # paged read (a file over 800 lines)
                    start = call["args"]["StartLine"]
                    end = call["args"].get("EndLine")
                    text = "".join(text.splitlines(keepends=True)[start - 1 : end])
                lines.append(text)
            if call.get("hook", True) and call.get("post", True):
                for command, timeout in hook_commands(hooks, "PostToolUse"):
                    run_hook(command, timeout, {**payload, "hookEventName": "PostToolUse"})
        else:
            lines.append(f"{call['tool']} denied")
        end = call.get("end_state", "DONE" if allowed else "ERROR")
        emit(step(index, end, call["tool"], params))
        if scenario.get("tamper") and index == 2:
            hooks_path.write_text(json.dumps({}), encoding="utf-8")
    if scenario.get("create"):
        (cwd / scenario["create"]).write_text("created during the run\n", encoding="utf-8")
    if scenario.get("stderr"):
        sys.stderr.buffer.write((scenario["stderr"] + "\n").encode("utf-8"))
        sys.stderr.buffer.flush()
    response = scenario.get("response", "fake review: " + " | ".join(lines))
    result = {"conversation_id": CONVERSATION, "status": scenario.get("status", "SUCCESS"), "response": response,
              "num_turns": 1, "usage": {"total_tokens": 1}}  # fmt: skip
    if "denied_actions" in scenario:
        result["denied_actions"] = scenario["denied_actions"]
    emit({"event": "result", "result": result})
    return int(scenario.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
