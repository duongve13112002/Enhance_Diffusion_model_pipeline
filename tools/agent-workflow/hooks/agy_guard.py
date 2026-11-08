"""Agy 1.5.3 PreToolUse adapter. Unexpected state denies; no user-selected imports."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import unicodedata
import uuid
from pathlib import Path, PureWindowsPath
from typing import Any

HOST = Path(__file__).resolve().parents[1]
# Imports resolve only against the host-owned tools directory, never cwd/stdin.
sys.path.insert(0, str(HOST))
sys.path.insert(0, str(HOST / "hooks"))
from guard_config import is_unc  # noqa: E402 - explicit host-only bootstrap

import agy_backend as backend  # noqa: E402 - host-only import path established above


def path_target(raw: object, ax: dict[str, Any], write: bool) -> Path:
    text = backend.plain(raw, "file path")
    spellings = (text, unicodedata.normalize("NFKC", text))
    # Refuse both UNC spellings, including compatibility characters, before any
    # filesystem call. Network path inspection is itself an unwanted side effect.
    if is_unc(text):
        raise ValueError("UNC/device path refused")
    for value in spellings:
        parts = re.split(r"[\\/]", value)
        if any(
            unicodedata.normalize("NFKC", part).casefold() in backend.PROTECTED for part in parts
        ):
            raise ValueError("protected target")
        if any(
            part in {".", ".."} or part.rstrip(" .") != part or "~" in part
            for part in parts
            if part
        ):
            raise ValueError("ambiguous file path")
    if not Path(text).is_absolute() or any(c in text for c in "*?[]\0%$"):
        raise ValueError("absolute literal file path required")
    if text.startswith("\\\\") or ":" in text[2:]:
        raise ValueError("UNC/device/alternate-stream path refused")
    if os.name == "nt" and any(
        PureWindowsPath(p).is_reserved() for p in re.split(r"[\\/]", text) if p
    ):
        raise ValueError("reserved Windows device path")
    # Windows aliases and traversal must be rejected before resolving.
    parts = re.split(r"[\\/]", text)
    if any(p in {".", ".."} or p.rstrip(" .") != p or "~" in p for p in parts if p):
        raise ValueError("ambiguous file path")
    if any(p.casefold() in backend.PROTECTED for p in parts):
        raise ValueError("protected target")
    if any(
        Path(text).is_relative_to(Path(p)) for p in ax["config"]["runtime"]["external_deny_paths"]
    ):
        raise ValueError("private boundary")
    backend.module("worktree_acl").no_links(Path(text))
    target = Path(text).resolve()
    if any(
        unicodedata.normalize("NFKC", part).casefold() in backend.PROTECTED for part in target.parts
    ):
        raise ValueError("resolved protected target")
    root, cwd = Path(ax["root"]), Path(ax["cwd"])
    if target.exists() and target.is_file() and target.stat().st_nlink != 1:
        raise ValueError("hard-linked file refused")
    if write and target.is_dir():
        raise ValueError("file tool cannot write a directory")
    for denied in ax["config"]["runtime"]["extra_deny_paths"]:
        if any(target.is_relative_to(base / denied) for base in (root, cwd)):
            raise ValueError("profile denies target")
    if not write:
        if not (target.is_relative_to(root) or target.is_relative_to(cwd)):
            raise ValueError("read outside project")
        return target
    # Decision 612: a worktree tooling copy is reviewed source. Only root code
    # executes and contributes to policy digests; that copy remains protected.
    if target.is_relative_to(root / "tools/agent-workflow"):
        raise ValueError("worker cannot edit root guard code")
    grants = [Path(ax["scratch"]), *map(Path, ax["shared"])]
    if ax["settings"]["access"] == "write":
        grants.append(cwd)
    if target not in list(map(Path, ax["reports"])) and not any(
        target.is_relative_to(p) for p in grants
    ):
        raise ValueError("write outside configured role grants")
    return target


def command_check(line: str, ax: dict[str, Any]) -> None:
    backend.require_supported_platform()
    config_path = backend.contained(
        Path(ax["root"]), ax["config"]["runtime"]["hooks"]["guard_config"]
    )
    spec = importlib.util.spec_from_file_location("guard_config", HOST / "hooks/guard_config.py")
    if spec is None or spec.loader is None:
        raise ValueError("missing host guard loader")
    gc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gc)
    cfg = gc.load(config_path)
    if len(line) > cfg["max_command_chars"] or any(
        unicodedata.category(c) == "Cf" or c == "\0" for c in line
    ):
        raise ValueError("uninspectable command")
    import process_guard as pg
    import tool_guard as tg

    tool = "PowerShell" if os.name == "nt" else "Bash"
    pg.CLASSIFY_CACHE.cache_clear()
    reason = pg._classify(line, "ps" if os.name == "nt" else "bash", 0)
    if reason:
        raise ValueError(reason)
    ctx = tg.Context(
        {"tool_name": tool, "tool_input": {"command": line}, "cwd": ax["cwd"]},
        cfg,
        argparse.Namespace(git_mode="worker", worktree=None),
        Path(ax["root"]),
    )
    for section, check, _ in tg.checks(ctx):
        findings = check(ctx)
        if findings and cfg[section]["mode"] == "block":
            raise ValueError("; ".join(findings))
    import shell_targets as st

    walked = ctx.walk()
    if walked.too_deep or ctx.opaque():
        raise ValueError("command cannot be inspected completely")
    writes = ctx.writes()
    if writes.problems:
        raise ValueError("command write targets are ambiguous")
    if ax["settings"]["access"] == "readonly":
        bases = ctx.bases()
        if bases is None:
            raise ValueError("readonly write cwd is ambiguous")
        for target in writes.targets:
            for base in bases:
                path_target(str(base / target.word), ax, True)
    policy = ax["config"]["runtime"]["command_policy"]
    forbidden = set(policy["forbidden_stems"])
    for cmd in walked.cmds:
        resolved = st.resolved_cmds(cmd, walked)
        if resolved is None:
            raise ValueError("computed command head refused")
        for actual in resolved:
            if Path(actual.name).stem.casefold() in forbidden:
                raise ValueError("nested agent or detached process refused")
            if Path(actual.name).stem.casefold() in policy["interpreter_stems"]:
                arguments = [str(arg) for arg in actual.args]
                index = st._python_script_index(arguments)
                if index is not None and Path(arguments[index]).stem.casefold() in forbidden:
                    raise ValueError("nested script launcher refused")
                if "-m" in arguments:
                    position = arguments.index("-m") + 1
                    if position >= len(arguments) or arguments[position].casefold() in forbidden:
                        raise ValueError("nested module launcher refused")


def decide(payload: object, ax: dict[str, Any]) -> dict[str, str]:
    backend.require_supported_platform()
    backend.validate_binding(ax)
    if not isinstance(payload, dict) or not isinstance(payload.get("toolCall"), dict):
        raise ValueError("missing measured toolCall envelope")
    call = payload["toolCall"]
    name, args = call.get("name"), call.get("args")
    if not isinstance(name, str) or name not in ax["settings"]["allowed_tools"]:
        raise ValueError("tool name not on exact qualified allowlist")
    if not isinstance(args, dict):
        raise ValueError("tool arguments must be an object")
    # PM-specified wire flag: a profile cannot qualify bypassing the sandbox.
    # Explicit false is still subject to the closed, measured argument schema.
    if "BypassSandbox" in args and args["BypassSandbox"] is not False:
        raise ValueError("sandbox bypass request refused")
    # Adapter identity is wire-bound; the admitted classes are profile choices.
    tool_class = {
        "run_command": "command",
        "read_file": "read",
        "write_file": "write",
        "edit_file": "write",
    }.get(name)
    if tool_class not in ax["config"]["runtime"]["command_policy"]["allowed_tool_classes"]:
        raise ValueError("tool class is disabled by profile")
    schema = ax["config"]["runtime"]["tool_schemas"][name]
    required, optional = set(schema["required"]), set(schema["optional"])
    if not required <= set(args) or set(args) - required - optional:
        raise ValueError("unqualified tool argument shape")
    for field, value in args.items():
        kind = schema["types"][field]
        if kind == "text" and not isinstance(value, str):
            raise ValueError("text argument required")
        if kind == "positive_int":
            backend.positive(value, field)
        if kind == "bool" and type(value) is not bool:
            raise ValueError("boolean argument required")
    if name == "run_command":
        command_check(backend.plain(args[schema["command_key"]], "CommandLine"), ax)
    elif name in {"read_file", "write_file", "edit_file"}:
        path_target(args[schema["path_key"]], ax, name != "read_file")
    else:
        raise ValueError("no measured adapter for tool")
    return {"decision": "allow"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--deny-exit", required=True, type=int)
    args = None
    try:
        try:
            args = parser.parse_args(argv)
        except SystemExit as exc:
            if exc.code == 0:
                return 0  # Only argparse's explicit help path may exit successfully.
            raise
        backend.positive(args.deny_exit, "deny exit code")
        path = Path(args.policy)
        backend.module("worktree_acl").no_links(path)
        # Bootstrap bounds are parser-bound; policy supplies operational bounds.
        policy = backend.read_json(path, backend.CONFIG_BYTES, backend.CONFIG_DEPTH)
        policy = backend.shape(
            policy,
            {"schema", "launch", "binding", "guard_sha256", "workspace_hooks_sha256"},
            "hook policy",
        )
        ax = backend.validate_binding(policy["binding"])
        if Path(ax["root"]) != HOST.parents[1]:
            raise ValueError("policy belongs to another canonical root")
        if (
            path.parent
            != backend.contained(Path(ax["root"]), ax["config"]["runtime"]["hooks"]["policy_dir"])
            or path.stem != policy["launch"]
            or policy["schema"] != "agy-hook-policy/1"
            or policy["guard_sha256"] != backend.guard_digest(ax["config"], Path(ax["root"]))
        ):
            raise ValueError("host policy binding changed")
        hooks = ax["config"]["runtime"]["hooks"]
        if args.deny_exit != hooks["deny_exit_code"]:
            raise ValueError("denial exit code differs from host profile")
        backend.module("agy_hooks").verify_declaration(ax, policy)
        data = sys.stdin.buffer.read(hooks["max_input_bytes"] + 1)
        payload = backend.strict_json(data, hooks["max_input_bytes"], hooks["max_depth"])
        output = decide(payload, ax)
        receipt_dir = path.with_suffix(".receipts")
        backend.module("worktree_acl").no_links(receipt_dir)
        receipt_dir.mkdir(exist_ok=True)
        receipt = {
            "launch": policy["launch"],
            "tool": payload["toolCall"]["name"],
            "decision": output["decision"],
            "input_sha256": hashlib.sha256(data).hexdigest(),
        }
        (receipt_dir / (uuid.uuid4().hex + ".json")).write_text(
            json.dumps(receipt), encoding="utf8", newline="\n"
        )
        code = 0
    except BaseException as exc:
        output = {"decision": "deny", "reason": "host guard refused: " + type(exc).__name__}
        # Invalid invocation uses argparse's protocol error code. Valid host
        # invocations carry the required measured blocking exit in argv.
        code = args.deny_exit if args is not None and args.deny_exit > 0 else 2
    print(json.dumps(output))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
