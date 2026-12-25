"""Bounded host hook adapter. Any admission error emits a typed deny with exit zero.

Only this trusted file selects imports. Codex worker content arrives on stdin.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import traceback
import unicodedata
from pathlib import Path, PureWindowsPath
from types import CodeType, FunctionType
from typing import Any, BinaryIO

PATH_METACHARACTERS = frozenset('<>"|?*$%`')
# Parser limits of one refusal log line: which names may appear, how many, and the message length.
LOG_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
MAX_LOG_NAMES = 32
MAX_LOG_MESSAGE = 400
# Three words in a row: a phrase, never a program or path name that a command could share with a guard table.
LOG_PHRASE = re.compile(r"\S+ \S+ \S+")


class AdmissionRefusalError(ValueError):
    """An expected role refusal, distinguishable from a broken adapter."""


class ToolNotAllowedError(AdmissionRefusalError):
    """The supplied tool is outside the role's exact allowlist."""


TOOL_NOT_ALLOWED = "tool name not on the exact role allowlist"
TOOL_INPUT_REFUSED = "tool input refused by host policy"
INVALID_STATE = "host guard refused unexpected/invalid state"


def deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def strict_json(data: bytes) -> Any:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in items:
            if key in out:
                raise ValueError("duplicate JSON key")
            out[key] = value
        return out

    def invalid(_value: str) -> Any:
        raise ValueError("non-finite JSON constant")

    return json.loads(
        data.decode("utf-8-sig", errors="strict"), object_pairs_hook=pairs, parse_constant=invalid
    )


def text(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in value)
    ):
        raise ValueError("expected nonempty plain text")
    return value


def prompt_text(value: object) -> str:
    """Free text for the image model, never a name or path. Safety-bound: LF is the only character admitted beyond
    ``text``; CR, tab and every other control or invisible character stay refused, and so does a prompt of only LF."""
    if not isinstance(value, str):
        return text(value)
    text(value.replace("\n", ""))
    return value


def target(raw: str, cwd: Path, root: Path) -> Path:
    text(raw)
    # Safety-bound: wildcard or expansion spellings of a path are never needed here.
    if any(c in PATH_METACHARACTERS for c in raw):
        raise ValueError("metacharacter in path")
    # A short 8.3 alias names a folder without its long name, so word checks miss it.
    if re.search(r"~\d", raw):
        raise ValueError("short-name path component")
    # Check both spellings: normalizing only one can authorize a different file
    # on filesystems that preserve decomposed Unicode names.
    for spelling in dict.fromkeys((raw, unicodedata.normalize("NFKC", raw))):
        parts = spelling.replace("\\", "/").split("/")
        if any(p.casefold() in (".secrets", ".git", ".agents", ".claude") for p in parts):
            raise ValueError("protected target")
        if any(PureWindowsPath(p).is_reserved() for p in parts):
            raise ValueError("reserved device target")
        # Absolute native paths are checked component by component below.
        if (
            any(p in ("..", "") or p.rstrip(" .") != p or ":" in p for p in parts)
            and not Path(spelling).is_absolute()
        ):
            raise ValueError("ambiguous patch/image path")
        path = Path(spelling)
        if any(p == ".." or ":" in p or p.rstrip(" .") != p for p in path.parts[1:]):
            raise ValueError("ambiguous path component")
        if "\\" in spelling and sys.platform != "win32":
            raise ValueError("foreign path separator")
        if spelling.startswith(("\\\\", "//")):
            raise ValueError("device/UNC path refused")
        resolved = (cwd / path).resolve()
        if resolved == cwd.resolve() or not resolved.is_relative_to(cwd.resolve()):
            raise ValueError("target outside worker cwd")
        for candidate in (cwd / path, resolved):
            folded = [unicodedata.normalize("NFKC", p).casefold() for p in candidate.parts]
            if any(p in (".secrets", ".git", ".agents", ".claude") for p in folded):
                raise ValueError("protected target")
            # Same rights as Claude workers (decisions 612, 634): the worktree copy of
            # tools/agent-workflow is ordinary reviewed code. Hooks, helpers and
            # guard config always run and are hashed from the root, so a worker
            # copy cannot change the policy that guards it; the root stays denied
            # and the PM reviews the copy before merge.
            if candidate == root or candidate.is_relative_to(root / "tools" / "agent-workflow"):
                raise ValueError("host hook path is protected")
        if resolved.exists() and resolved.is_file() and resolved.stat().st_nlink > 1:
            raise ValueError("hard-linked write/read target refused")
    return (cwd / raw).resolve()


def patch_targets(patch: str, limit_bytes: int, limit_targets: int) -> list[str]:
    if len(patch.encode("utf-8")) > limit_bytes:
        raise ValueError("patch exceeds configured byte limit")
    if "\r" in patch.replace("\r\n", "") or "\0" in patch:
        raise ValueError("invalid patch line ending")
    lines = patch.replace("\r\n", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    if len(lines) < 3 or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise ValueError("invalid patch envelope or zero targets")
    targets: list[str] = []
    index = 1
    while index < len(lines) - 1:
        header = lines[index]
        kind, sep, path = header.partition(": ")
        if not sep or kind not in ("*** Add File", "*** Update File", "*** Delete File"):
            raise ValueError("unrecognized patch header")
        targets.append(text(path))
        index += 1
        if kind == "*** Update File" and lines[index].startswith("*** Move to: "):
            targets.append(text(lines[index][len("*** Move to: ") :]))
            index += 1
        if len(targets) > limit_targets:
            raise ValueError("patch exceeds configured target limit")
        body_start = index
        in_chunk = False
        changes = 0
        while index < len(lines) - 1 and not lines[index].startswith("*** "):
            line = lines[index]
            if kind == "*** Add File":
                if not line.startswith("+"):
                    raise ValueError("invalid add-file body")
            elif kind == "*** Update File":
                if line == "@@" or line.startswith("@@ "):
                    in_chunk = True
                elif not in_chunk or not line or line[0] not in " +-":
                    raise ValueError("invalid update chunk")
                elif line[0] in "+-":
                    changes += 1
            else:
                raise ValueError("delete-file must have no body")
            index += 1
        if (
            kind == "*** Update File"
            and index < len(lines) - 1
            and lines[index] == "*** End of File"
        ):
            index += 1
        if kind != "*** Delete File" and index == body_start:
            raise ValueError("empty patch operation")
        if kind == "*** Update File" and (not in_chunk or not changes):
            raise ValueError("update has no changes")
    if not targets or len(targets) != len(set(targets)):
        raise ValueError("zero or duplicate patch targets")
    return targets


def shape(value: object, required: set[str], optional: set[str] | None = None) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or not required <= value.keys()
        or value.keys() - required - (optional or set())
    ):
        raise ValueError("unexpected argument/input shape")
    return value


def validate_model_request(event: dict[str, Any]) -> None:
    import codex_hooks as host

    if event["kind"] not in host.MODEL_REQUEST_KINDS:
        raise ValueError("unknown model request kind")
    if event["status"] not in ("completed", "failed", "cancelled"):
        raise ValueError("unknown model request status")
    if not text(event["thread_id"]).strip():
        raise ValueError("blank thread identity")
    if event["thread_id"] != event["session_id"]:
        raise ValueError("model request thread differs from session")
    usage = event["token_usage"]
    # Only a completed request's input count is ever recorded (see ``observe``).
    if usage is not None and event["status"] == "completed":
        count = usage.get("input_tokens") if isinstance(usage, dict) else None
        if type(count) is not int or count < 0:
            raise ValueError("invalid model request token count")


def identity(event: dict[str, Any], policy: dict[str, Any], kind: str) -> None:
    """Require and check only what this adapter reads. Every other field is ignored, so a Codex release that adds,
    drops or renames unread fields does not stop the guard. ``tool_input`` is judged by ``check_tool``, whose exact
    shapes stay: an unread key there could change what the tool does."""
    import codex_hooks as host

    if not isinstance(event, dict):
        raise ValueError("hook input is not an object")
    # Codex marks a sub-agent's hook input with these fields; their presence is the refusal.
    if "agent_id" in event or "agent_type" in event:
        raise ValueError("sub-agent hook input")
    # What this adapter reads besides the session, the cwd and the event name.
    read = {
        "PreToolUse": ("tool_name", "tool_input"),
        "PostToolUse": ("tool_name",),
        "Stop": ("turn_id", "stop_hook_active"),
        "PostModelRequest": ("turn_id", "thread_id", "kind", "status", "token_usage"),
    }[kind]
    required = {"session_id", "cwd", "hook_event_name", *read}
    # An image tool call is also tied to its receipt.
    if event.get("tool_name") == host.IMAGE_TOOL:
        if kind == "PreToolUse":
            required |= {"turn_id", "tool_use_id"}
        elif kind == "PostToolUse":
            required |= {"turn_id", "tool_use_id", "tool_response"}
    if not required <= event.keys():
        raise ValueError("hook input lacks a field the guard reads")
    for key in ("session_id", "cwd", "turn_id", "tool_use_id"):
        if key in required:
            text(event[key])
    if event["hook_event_name"] != kind:
        raise ValueError("unexpected event type")
    cwd = Path(event["cwd"]).resolve()
    if not Path(event["cwd"]).is_absolute():
        raise ValueError("event cwd must be absolute")
    # Shell tools may expose a per-call subdirectory; other tools remain bound to
    # the admitted workspace. Never select host configuration using event.cwd.
    if not cwd.is_relative_to(Path(policy["cwd"]).resolve()):
        raise ValueError("event cwd escaped worker")
    if policy["thread_id"] is not None and event["session_id"] != policy["thread_id"]:
        raise ValueError("unexpected session")
    if kind in ("PreToolUse", "PostToolUse"):
        # Read when present: the deny table and write roots judge local paths from the event cwd, so a remote target
        # or a second working directory would make that judgement about other files.
        if event.get("tool_target_is_remote", False) is not False:
            raise ValueError("remote tool target")
        if "workspace_cwd" in event:
            other = Path(text(event["workspace_cwd"]))
            if not other.is_absolute() or other.resolve() != cwd:
                raise ValueError("workspace_cwd differs from the event cwd")
    if kind == "PostToolUse":
        text(event["tool_name"])
    if kind == "PostModelRequest":
        validate_model_request(event)


def deny_policy(policy: dict[str, Any], cwd: Path) -> Any:
    """The deny-path policy of an interactive worker (decision 911: the stored deny table, enforced here because no
    sandbox runs), or None for a print-mode worker."""
    if not policy.get("deny_guard"):
        return None
    import deny_paths
    import guard_config as gc

    root = Path(policy["root"])
    cfg = gc.load(root / policy["options"]["guard_config"])
    return deny_paths.policy(
        cfg["deny_guard"],
        root=root,
        cwd=cwd,
        home=Path.home(),
        extra=policy["deny"],
        launchers=cfg["pytest_slot"]["launchers"],
    )


def deny_target(raw: str, cwd: Path, policy: dict[str, Any]) -> None:
    pol = deny_policy(policy, cwd)
    if pol is None:
        return
    import deny_paths

    if deny_paths.check_path(raw, pol, [cwd]):
        raise ValueError("denied path")


def admit(event: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    try:
        return check_tool(event, policy)
    except AdmissionRefusalError:
        raise
    except ValueError as exc:
        raise AdmissionRefusalError(TOOL_INPUT_REFUSED) from exc


def check_tool(event: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    name, args = event["tool_name"], event["tool_input"]
    if type(name) is not str or name not in policy["allowed_tools"]:
        raise ToolNotAllowedError(TOOL_NOT_ALLOWED)
    import codex_hooks as host

    if name == host.WEB_TOOL:
        # No local side effect; what a role may reach is its web_search setting.
        return {}
    cwd, root, opts = Path(event["cwd"]), Path(policy["root"]), policy["options"]
    if name == "Bash":
        shape(args, {"command"})
        command = args["command"]
        if not isinstance(command, str) or not command.strip() or "\0" in command:
            raise ValueError("invalid shell command")
        import guard_config as gc
        import nested_agent
        import process_guard as pg
        import tool_guard as tg

        cfg = gc.load(root / opts["guard_config"])
        nested_agent.check_worker_shell(command, policy["nested_agent"], cfg)
        if len(command) > cfg["max_command_chars"] or any(
            unicodedata.category(c) == "Cf" for c in command
        ):
            raise ValueError("oversized or invisible shell command")
        native_tool = "PowerShell" if sys.platform == "win32" else "Bash"
        # Use the pure classifier under our exception boundary; its public wrapper
        # intentionally swallows errors for Claude's narrower trigger semantics.
        pg.CLASSIFY_CACHE.cache_clear()
        reason = pg._classify(command, "ps" if native_tool == "PowerShell" else "bash", 0)
        if reason:
            raise ValueError(reason)
        ctx = tg.Context(
            {**event, "tool_name": native_tool},
            cfg,
            argparse.Namespace(git_mode="worker", worktree=None),
            root,
            deny=deny_policy(policy, cwd),
            file_tools=False,
        )
        warnings: list[str] = []
        for section, check, _trigger in tg.checks(ctx):
            mode = cfg[section]["mode"]
            if mode != "off":
                found = check(ctx)  # exception always denies, regardless of trigger/mode
                if found and mode == "block":
                    raise ValueError("; ".join(found))
                warnings.extend(found)
        return (
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "additionalContext": "\n".join(warnings),
                }
            }
            if warnings
            else {}
        )
    if name == "apply_patch":
        shape(args, {"command"})
        if not isinstance(args["command"], str):
            raise ValueError("patch must be text")
        for path in patch_targets(
            args["command"], opts["max_patch_bytes"], opts["max_patch_targets"]
        ):
            target(path, cwd, root)
            deny_target(path, cwd, policy)
    elif name == "view_image":
        shape(args, {"path"}, {"detail"})
        if "detail" in args and args["detail"] not in ("high", "original"):
            raise ValueError("invalid image detail")
        target(args["path"], cwd, root)
        deny_target(args["path"], cwd, policy)
    else:
        shape(
            args,
            {"prompt"},
            {"transparent_background", "referenced_image_paths", "num_last_images_to_include"},
        )
        prompt_text(args["prompt"])
        if "transparent_background" in args and type(args["transparent_background"]) is not bool:
            raise ValueError("invalid transparent_background")
        refs, count = args.get("referenced_image_paths"), args.get("num_last_images_to_include")
        if refs is not None:
            if not isinstance(refs, list) or not 1 <= len(refs) <= 5 or count is not None:
                raise ValueError("invalid image references")
            for path in refs:
                target(path, cwd, root)
                deny_target(path, cwd, policy)
        if count is not None and (type(count) is not int or not 1 <= count <= 5):
            raise ValueError("invalid image history count")
    return {}


def chat_message(policy: dict[str, Any]) -> str:
    """Claim a queued PM chat message for an interactive worker (same claim-by-rename protocol as ctx_nudge)."""
    mailbox = policy.get("mailbox")
    if not policy.get("interactive") or mailbox is None:
        return ""
    import ctx_nudge

    import shared_file

    cfg = ctx_nudge.settings()
    text = ctx_nudge.claim_message(Path(mailbox), shared_file.lock_timing(cfg))
    limit = cfg.int_("worker_inbox_max_chars")
    return text[:limit] + " [truncated by the hook]" if len(text) > limit else text


def stop(
    event: dict[str, Any],
    policy: dict[str, Any],
    directory: Path,
    *,
    deadline: float | None = None,
) -> dict[str, Any]:
    if type(event["stop_hook_active"]) is not bool:
        raise ValueError("invalid stop flag")
    message = chat_message(policy)
    if message:
        # A PM chat message turns the stop into a continuation (Codex Stop `decision: block`, measured).
        return {
            "decision": "block",
            "reason": "[pm-message] The PM sent this message; it replaces your brief where the two conflict. "
            "Apply it now, then continue:\n" + message,
        }
    output = _stop_checks(event, policy, directory)
    if not output and policy.get("interactive"):
        import codex_hooks as host

        host.append_receipt(
            directory / (policy["launch_id"] + ".jsonl"),
            {"type": "idle", "session_id": event["session_id"], "turn_id": event["turn_id"]},
            deadline=deadline,
        )
    return output


def _stop_checks(event: dict[str, Any], policy: dict[str, Any], directory: Path) -> dict[str, Any]:
    if event["stop_hook_active"]:
        return {}
    opts, complete = policy["options"], False
    if policy["task_file"]:
        path = target(policy["task_file"], Path(policy["cwd"]), Path(policy["root"]))
        try:
            with path.open("rb") as stream:
                data = stream.read(opts["max_task_bytes"] + 1)
        except FileNotFoundError:
            data = b""
        if len(data) > opts["max_task_bytes"]:
            raise ValueError("task file too large")
        lines = data.decode("utf-8-sig").splitlines()
        if lines.count(opts["stop_section"]) == 1:
            section = lines[lines.index(opts["stop_section"]) + 1 :]
            end = next(
                (i for i, line in enumerate(section) if line.startswith("## ")), len(section)
            )
            complete = all(
                any(
                    line.startswith("- [x] " + label + ":") and line.split(":", 1)[1].strip()
                    for line in section[:end]
                )
                for label in opts["stop_labels"]
            )
    if complete:
        return {}
    return request_continuation(
        policy,
        directory,
        "Fill "
        + opts["stop_section"]
        + " with checked, nonempty labels: "
        + ", ".join(opts["stop_labels"]),
    )


def request_continuation(policy: dict[str, Any], directory: Path, reason: str) -> dict[str, Any]:
    # Launch-scoped atomic claim: even a forged/reset active flag or changed turn
    # id cannot cause a second continuation within this host-launched turn.
    marker = directory / (policy["launch_id"] + ".stop")
    try:
        with marker.open("xb") as stream:
            stream.write(b"continued")
    except FileExistsError:
        return {}
    return {"decision": "block", "reason": reason}


def observe(
    event: dict[str, Any],
    policy: dict[str, Any],
    directory: Path,
    kind: str,
    *,
    deadline: float | None = None,
) -> None:
    import codex_hooks as host

    receipt: dict[str, Any] | None = None
    if kind == "PostModelRequest":
        if event["kind"] != "sampling":
            return
        usage = event["token_usage"]
        receipt = {
            "type": "context",
            "kind": event["kind"],
            "thread_id": event["thread_id"],
            "input_tokens": usage["input_tokens"]
            if event["status"] == "completed" and usage is not None
            else None,
        }
    elif event["tool_name"] == host.IMAGE_TOOL:
        if host.IMAGE_TOOL not in policy["allowed_tools"]:
            raise ValueError("image response outside role admission")
        call = text(event["tool_use_id"])
        path = host.image_path(Path(policy["home"]), event["session_id"], call)
        response = event["tool_response"]
        first_line = f"Generated images are saved to {path.parent} as {path} by default."
        if not isinstance(response, list) or not any(
            isinstance(item, dict)
            and item.get("type") == "input_text"
            and isinstance(item.get("text"), str)
            and item["text"].split("\n", 1)[0] == first_line
            for item in response
        ):
            raise ValueError("image output has no exact generated-path receipt")
        receipt = {"type": "image", "call_id": call, "path": str(path)}
    if receipt is not None:
        receipt.update(session_id=event["session_id"], turn_id=event["turn_id"])
        path = directory / (policy["launch_id"] + ".jsonl")
        host.append_receipt(path, receipt, deadline=deadline)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(exit_on_error=False)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument(
        "--event", required=True, choices=("PreToolUse", "Stop", "PostToolUse", "PostModelRequest")
    )
    return parser.parse_args(argv)


def load_policy(
    args: argparse.Namespace, *, check_digest: bool = True
) -> tuple[Path, dict[str, Any]]:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import codex_hooks as host

    path = Path(args.policy)
    host.no_links(path)
    policy = strict_json(path.read_bytes())
    root = Path(__file__).resolve().parents[3]
    if root != Path(policy["root"]).resolve():
        raise ValueError("policy is not from the canonical launcher root")
    opts = host.options(policy["options"])
    nested = host.nested_agent_policy(policy["nested_agent"])
    if path.parent.resolve() != (root / opts["policy_dir"]).resolve():
        raise ValueError("policy outside root-owned state directory")
    if check_digest and (
        policy["digest"] != args.digest or host.fingerprint(root, opts, nested) != args.digest
    ):
        raise ValueError("host definitions changed after launch")
    host.names(policy["allowed_tools"], host.TOOLS, "hook_allowed_tools")
    launch_id = text(policy["launch_id"])
    if len(launch_id) != 32 or any(c not in "0123456789abcdef" for c in launch_id):
        raise ValueError("invalid host launch identity")
    interactive_policy(policy, root)
    return path, policy


INTERACTIVE_KEYS = frozenset(("interactive", "deny_guard", "deny", "mailbox"))


def interactive_policy(policy: dict[str, Any], root: Path) -> None:
    """Interactive fields are all present or all absent; a partial or malformed set refuses (fail closed)."""
    present = INTERACTIVE_KEYS & policy.keys()
    if not present:
        return
    if (
        present != INTERACTIVE_KEYS
        or policy["interactive"] is not True
        or policy["deny_guard"] is not True
    ):
        raise ValueError("partial interactive host policy")
    deny = policy["deny"]
    if (
        not isinstance(deny, list)
        or not deny
        or any(not isinstance(p, str) or not Path(p).is_absolute() for p in deny)
    ):
        raise ValueError("interactive deny list must hold absolute paths")
    mailbox = policy["mailbox"]
    if mailbox is not None:
        if not isinstance(mailbox, str) or not Path(mailbox).is_absolute():
            raise ValueError("interactive mailbox must be absolute")
        resolved = Path(mailbox).resolve()
        if resolved == root.resolve() or not resolved.is_relative_to(root.resolve()):
            raise ValueError("interactive mailbox outside the project root")


def run(
    argv: list[str],
    stream: BinaryIO,
    context: dict[str, Any] | None = None,
    *,
    started: float | None = None,
) -> dict[str, Any]:
    # Worker input is read only after the root-owned policy is validated.
    if started is None:
        started = time.monotonic()
    args = parse_args(argv)
    path, policy = load_policy(args)
    opts = policy["options"]
    deadline = started + opts["timeout_seconds"]
    import codex_hooks as host

    data = stream.read(opts["max_input_bytes"] + 1)
    if len(data) > opts["max_input_bytes"]:
        raise ValueError("hook stdin exceeds configured byte limit")
    event = strict_json(data)
    if context is not None:
        context["event"] = event
    identity(event, policy, args.event)
    if args.event == "PreToolUse":
        output = admit(event, policy)
        if event["tool_name"] == host.IMAGE_TOOL:
            receipt = path.parent / (policy["launch_id"] + ".jsonl")
            host.append_receipt(
                receipt,
                {
                    "type": "image_expected",
                    "call_id": event["tool_use_id"],
                    "session_id": event["session_id"],
                    "turn_id": event["turn_id"],
                },
                deadline=deadline,
            )
        return output
    if args.event == "Stop":
        return stop(event, policy, path.parent, deadline=deadline)
    observe(event, policy, path.parent, args.event, deadline=deadline)
    return {}


def source_texts(host: Any) -> set[str]:
    """Every string constant in the functions of the loaded guard modules: text that no worker can have supplied."""
    trusted = {Path(name).name for name in host.TRUST_FILES}
    pending: list[CodeType] = []
    for module in list(sys.modules.values()):
        members = getattr(module, "__dict__", {})
        if Path(str(members.get("__file__"))).name not in trusted:
            continue
        for value in list(members.values()):
            owned = vars(value).values() if isinstance(value, type) else (value,)
            pending += [item.__code__ for item in owned if isinstance(item, FunctionType)]
    found = {TOOL_NOT_ALLOWED}
    while pending:
        for constant in pending.pop().co_consts:
            if isinstance(constant, CodeType):
                pending.append(constant)
            elif isinstance(constant, str):
                found.add(constant)
    return found


def fixed_message(exc: BaseException, host: Any) -> str:
    """The guard's own words in an exception text. Shell rules put paths and command words into their reasons, so a
    text that is not itself a source constant is reduced to the source phrases it contains."""
    message, texts = str(exc), source_texts(host)
    if message in texts:
        return message[:MAX_LOG_MESSAGE]
    parts = [t for t in texts if t in message and LOG_PHRASE.search(t)]
    parts = [t for t in parts if not any(t != other and t in other for other in parts)]
    phrases = [t.strip(" `;:,") for t in sorted(parts, key=message.index)]
    return " | ".join(phrases)[:MAX_LOG_MESSAGE]


def logged_names(value: object) -> list[str] | None:
    """Key names only; a name that is not a plain identifier could carry a path or command text."""
    if not isinstance(value, dict):
        return None
    return sorted({k if LOG_NAME.fullmatch(k) else "<other>" for k in value})[:MAX_LOG_NAMES]


def refusal_record(exc: BaseException, event: object, host: Any) -> dict[str, Any]:
    """What refused, without any event value except the tool name."""
    # ``admit`` hides the check behind one fixed text; its cause is the check.
    if isinstance(exc, AdmissionRefusalError) and exc.__cause__ is not None:
        exc = exc.__cause__
    trusted = {Path(name).name for name in host.TRUST_FILES}
    site = None
    for frame, line in traceback.walk_tb(exc.__traceback__):
        source = Path(frame.f_code.co_filename)
        if source.name in trusted:
            site = f"{source.stem}.{frame.f_code.co_name}:{line}"
    fields = event if isinstance(event, dict) else {}
    tool = fields.get("tool_name")
    return {
        "type": "refusal",
        "event": "PreToolUse",
        "tool": tool if isinstance(tool, str) and LOG_NAME.fullmatch(tool) else None,
        "error": type(exc).__name__,
        "cause": type(exc.__cause__).__name__ if exc.__cause__ is not None else None,
        "site": site,
        "message": fixed_message(exc, host),
        "event_keys": logged_names(event),
        "input_keys": logged_names(fields.get("tool_input")),
    }


def log_refusal(
    args: argparse.Namespace, exc: BaseException, event: object, started: float
) -> None:
    """Best effort, for the host only. The caller has already decided to deny; nothing here can change that."""
    try:
        path, policy = load_policy(args, check_digest=False)
        import codex_hooks as host

        now = time.monotonic()
        # Codex kills a hook at the configured timeout and then has no reply to obey, so waiting for the log lock
        # may use only a quarter of the time that is left.
        left = started + policy["options"]["timeout_seconds"] - now
        host.append_receipt(
            path.parent / (policy["launch_id"] + ".jsonl"),
            refusal_record(exc, event, host),
            deadline=now + left / 4,
        )
    except BaseException:
        # Silent on purpose: stderr could reach the worker, whose reply stays the fixed text.
        return


def failure_reply(
    argv: list[str], exc: BaseException, event: Any = None, *, started: float | None = None
) -> tuple[dict[str, Any], int]:
    if started is None:
        started = time.monotonic()
    reason = INVALID_STATE
    try:
        args = parse_args(argv)
    except BaseException:
        return deny(reason), 0
    if args.event == "PreToolUse":
        if isinstance(exc, ToolNotAllowedError):
            reason = TOOL_NOT_ALLOWED
        elif isinstance(exc, AdmissionRefusalError):
            reason = TOOL_INPUT_REFUSED
        log_refusal(args, exc, event, started)
        return deny(reason), 0
    try:
        # Definitions may have changed, causing the original failure. The policy
        # must still pass root/path/schema/launch checks; never read worker config.
        path, policy = load_policy(args, check_digest=False)
        import codex_hooks as host

        receipt = path.parent / (policy["launch_id"] + ".jsonl")
        host.append_receipt(
            receipt,
            {"type": "hook_failure", "event": args.event, "reason": reason},
            deadline=started + policy["options"]["timeout_seconds"],
        )
        if args.event == "Stop":
            if isinstance(event, dict) and event.get("stop_hook_active") is True:
                return {}, 0
            return request_continuation(policy, path.parent, reason), 0
    except BaseException:
        # No safe marker means no continuation: valid Stop termination cannot
        # loop. Observer reporting failure is loud on stderr and nonzero too.
        sys.stderr.write("host guard failure reporting unavailable\n")
        if args.event == "Stop":
            return {"continue": False, "stopReason": reason}, 0
        if args.event == "PostToolUse":
            return {"decision": "block", "reason": reason}, 1
        return {"systemMessage": reason}, 1
    if args.event == "PostToolUse":
        return {"decision": "block", "reason": reason}, 0
    # PostModelRequest treats stdout as diagnostics, not control output.
    # A nonzero status plus stderr marks the native observer failed too.
    sys.stderr.write(reason + "\n")
    return {"systemMessage": reason}, 1


def main(argv: list[str] | None = None, stream: BinaryIO | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    code = 0
    context: dict[str, Any] = {}
    started = time.monotonic()
    try:
        output = run(
            arguments, sys.stdin.buffer if stream is None else stream, context, started=started
        )
    except BaseException as exc:
        output, code = failure_reply(arguments, exc, context.get("event"), started=started)
    print(json.dumps(output, ensure_ascii=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
