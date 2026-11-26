"""Agy worker hook adapter (PreToolUse and PostToolUse). Unexpected state denies; no user-selected imports.

Decision 722: the parsed shell-command check is gone from this path. The sandbox is the command boundary and the host
tree diff (agy_turn_check.py) is the detector; this hook decides file-tool targets, value rules and the closed key set.
Every refusal is a typed `Denial`: the code goes into the receipt and (only the code) back to the model.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
from pathlib import Path, PureWindowsPath
from typing import Any

HOST = Path(__file__).resolve().parents[1]
# Imports resolve only against the host-owned tools directory, never cwd/stdin.
sys.path.insert(0, str(HOST))
sys.path.insert(0, str(HOST / "hooks"))
from guard_config import is_unc  # noqa: E402 - explicit host-only bootstrap

import agy_backend as backend  # noqa: E402 - host-only import path established above
import agy_turn_check as tc  # noqa: E402

Denial = tc.Denial
PRE, POST = "PreToolUse", "PostToolUse"
WRITE_TOOLS = ("write_file", "edit_file")
# protocol-bound: the tool-name to adapter class map of the measured hook names.
TOOL_CLASS = {
    "run_command": "command",
    "read_file": "read",
    "write_file": "write",
    "edit_file": "write",
}
# safety-bound: whitespace a multi-line command may keep; every other control or format character is refused.
COMMAND_WHITESPACE = "\t\n\r"


def spoofed(text: str, allowed: str = "") -> bool:
    """A character class that can hide or fake a path or command: control, format, surrogate, private, unassigned."""
    spoof = tc.review_guard().SPOOF_CATEGORIES
    return any(unicodedata.category(c) in spoof and c not in allowed for c in text)


def path_text(raw: object) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise Denial("malformed_call", "file path must be nonempty text")
    if spoofed(raw) or any(c in raw for c in "\r\n<>"):
        raise Denial("text_spoof", "file path carries control, format or placeholder characters")
    if raw != raw.strip():
        raise Denial("ambiguous_path", "ambiguous file path")
    return raw


def path_target(raw: object, ax: dict[str, Any], write: bool, must_exist: bool = False) -> Path:
    text = path_text(raw)
    spellings = (text, unicodedata.normalize("NFKC", text))
    # Refuse both UNC spellings, including compatibility characters, before any
    # filesystem call. Network path inspection is itself an unwanted side effect.
    if any(is_unc(value) for value in spellings):
        raise Denial("unc_device", "UNC/device path refused")
    for value in spellings:
        parts = re.split(r"[\\/]", value)
        if any(
            unicodedata.normalize("NFKC", part).casefold() in backend.PROTECTED for part in parts
        ):
            raise Denial("protected_name", "protected target")
        if any(
            part in {".", ".."} or part.rstrip(" .") != part or "~" in part
            for part in parts
            if part
        ):
            raise Denial("ambiguous_path", "ambiguous file path")
    if not Path(text).is_absolute() or any(c in text for c in "*?[]\0%$"):
        raise Denial("absolute_required", "absolute literal file path required")
    if text.startswith("\\\\") or ":" in text[2:]:
        raise Denial("unc_device", "UNC/device/alternate-stream path refused")
    if os.name == "nt" and any(
        PureWindowsPath(p).is_reserved() for p in re.split(r"[\\/]", text) if p
    ):
        raise Denial("reserved_device", "reserved Windows device path")
    if any(
        Path(text).is_relative_to(Path(p)) for p in ax["config"]["runtime"]["external_deny_paths"]
    ):
        raise Denial("private_boundary", "private boundary")
    try:
        backend.module("worktree_acl").no_links(Path(text))
    except ValueError as exc:
        raise Denial("link", str(exc)) from exc
    target = Path(text).resolve()
    if any(
        unicodedata.normalize("NFKC", part).casefold() in backend.PROTECTED for part in target.parts
    ):
        raise Denial("protected_name", "resolved protected target")
    root, cwd = Path(ax["root"]), Path(ax["cwd"])
    if target.exists() and target.is_file() and target.stat().st_nlink != 1:
        raise Denial("hard_link", "hard-linked file refused")
    for denied in ax["config"]["runtime"]["extra_deny_paths"]:
        if any(target.is_relative_to(base / denied) for base in (root, cwd)):
            raise Denial("profile_deny", "profile denies target")
    if not write:
        if not (target.is_relative_to(root) or target.is_relative_to(cwd)):
            raise Denial("read_outside", "read outside project")
        return target
    # Decision 612: a worktree tooling copy is reviewed source. Only root code
    # executes and contributes to policy digests; that copy remains protected.
    if target.is_relative_to(root / "tools/agent-workflow"):
        raise Denial("root_code", "worker cannot edit root guard code")
    grants = [Path(ax["scratch"]), *map(Path, ax["shared"])]
    if ax["settings"]["access"] == "write":
        grants.append(cwd)
    if target not in list(map(Path, ax["reports"])) and not any(
        target.is_relative_to(p) for p in grants
    ):
        raise Denial("write_outside_grants", "write outside configured role grants")
    # Only after the grant check: a directory or a missing file outside the grants is an escape attempt, not a slip.
    if target.is_dir():
        raise Denial("dir_target", "file tool cannot write a directory")
    if must_exist and not target.exists():
        raise Denial("edit_target_missing", "edit target does not exist")
    return target


def check_value(field: str, value: object, kind: object, tool: str, ax: dict[str, Any]) -> None:
    """Every accepted key carries a value rule: no optional key is accepted with an open value."""
    if isinstance(kind, list):
        if value not in kind:
            raise Denial("value_rule", f"{field}: value outside the measured set")
    elif kind == "text":
        if not isinstance(value, str):
            raise Denial("malformed_call", "text argument required")
        if "\0" in value or any(unicodedata.category(c) == "Cs" for c in value):
            raise Denial("text_spoof", f"{field}: NUL or surrogate in text")
    elif kind == "path":
        path_target(
            value, ax, tool in WRITE_TOOLS
        )  # a run_command working directory is a read scope
    elif kind == "positive_int":
        if type(value) is not int or value <= 0:
            raise Denial("malformed_call", "positive integer required")
    elif kind == "bool":
        if type(value) is not bool:
            raise Denial("malformed_call", "boolean argument required")
    else:
        raise Denial("value_rule", f"{field}: no value rule")


def decide(payload: object, ax: dict[str, Any]) -> dict[str, str]:
    backend.require_supported_platform()
    backend.validate_binding(ax)
    if not isinstance(payload, dict) or not isinstance(payload.get("toolCall"), dict):
        raise Denial("envelope", "missing measured toolCall envelope")
    call = payload["toolCall"]
    name, args = call.get("name"), call.get("args")
    if not isinstance(name, str) or name not in ax["settings"]["allowed_tools"]:
        raise Denial("tool_not_allowed", "tool name not on exact qualified allowlist")
    if not isinstance(args, dict):
        raise Denial("malformed_call", "tool arguments must be an object")
    # PM-specified wire flag: a profile cannot qualify bypassing the sandbox.
    if "BypassSandbox" in args and args["BypassSandbox"] is not False:
        raise Denial("sandbox_bypass", "sandbox bypass request refused")
    tool_class = TOOL_CLASS.get(name)
    if tool_class not in ax["config"]["runtime"]["command_policy"]["allowed_tool_classes"]:
        raise Denial("tool_not_allowed", "tool class is disabled by profile")
    schema = ax["config"]["runtime"]["tool_schemas"][name]
    if backend.is_record_only(schema):
        # Probe record run: the argument names are not measured yet, so the tool is denied (never enforced by a
        # guessed key); the receipt written by `run_pre` keeps the arguments for the observed-key table.
        raise Denial(
            "record_only", "file tool argument names are being recorded; the call is denied"
        )
    required, optional = set(schema["required"]), set(schema["optional"])
    if set(args) - required - optional:
        raise Denial("unmeasured_key", "unqualified tool argument key")
    if not required <= set(args):
        raise Denial("malformed_call", "required tool argument missing")
    for field, value in args.items():
        check_value(field, value, schema["types"][field], name, ax)
    if name == "run_command":
        command = args[schema["command_key"]]
        if not isinstance(command, str) or not command.strip():
            raise Denial("malformed_call", "command must be nonempty text")
        if spoofed(command, COMMAND_WHITESPACE):
            raise Denial("text_spoof", "command carries control or format characters")
    else:
        path_target(args[schema["path_key"]], ax, name != "read_file", name == "edit_file")
    return {"decision": "allow"}


def load_policy(args: argparse.Namespace) -> tuple[Path, dict[str, Any], dict[str, Any]]:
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
    if args.deny_exit != ax["config"]["runtime"]["hooks"]["deny_exit_code"]:
        raise ValueError("denial exit code differs from host profile")
    backend.module("agy_hooks").verify_declaration(ax, policy)
    return path, policy, ax


def receipts_dir(path: Path) -> Path:
    return path.with_suffix(".receipts")


def run_pre(args: argparse.Namespace) -> tuple[dict[str, str], int]:
    rg = tc.review_guard()
    code, exit_code = "hook_error", args.deny_exit if args.deny_exit > 0 else 2
    fields = rg.envelope_fields(None)
    try:
        path, policy, ax = load_policy(args)
    except BaseException:
        return {"decision": "deny", "reason": "agy-guard: hook_error"}, exit_code
    decision, klass = "deny", "protected"
    try:
        hooks = ax["config"]["runtime"]["hooks"]
        data = sys.stdin.buffer.read(hooks["max_input_bytes"] + 1)
        payload = backend.strict_json(data, hooks["max_input_bytes"], hooks["max_depth"])
        fields = rg.envelope_fields(payload)
        problem = rg.envelope_problem(payload, PRE, {"workspace": ax["cwd"]})
        if problem:
            raise Denial("envelope", problem)
        decide(payload, ax)
        decision, klass, code = "allow", "", ""
    except BaseException as exc:
        klass, code = tc.classify(exc)
    try:
        rg.write_receipt(
            receipts_dir(path),
            {
                "event": PRE,
                "install_id": policy["launch"],
                **fields,
                "decision": decision,
                "reason": tc.reason_text(klass, code) if decision == "deny" else "",
            },
        )
    except BaseException:
        decision, code = "deny", "no_receipt"
    if decision == "allow":
        return {"decision": "allow"}, 0
    # The model sees the code only: no matched name, path form or exception text.
    return {"decision": "deny", "reason": "agy-guard: " + code}, exit_code


def run_post(args: argparse.Namespace) -> None:
    """Records that a call ran and re-checks a written target; a failure only removes evidence the host reports."""
    rg = tc.review_guard()
    try:
        path, policy, ax = load_policy(args)
        hooks = ax["config"]["runtime"]["hooks"]
        data = sys.stdin.buffer.read(hooks["max_input_bytes"] + 1)
        payload = backend.strict_json(data, hooks["max_input_bytes"], hooks["max_depth"])
        fields = rg.envelope_fields(payload)
        problem = rg.envelope_problem(payload, POST, {"workspace": ax["cwd"]}, strict_keys=False)
        check = "ok" if problem is None else f"not verified: {problem}"
        if problem is None and fields["tool"] in WRITE_TOOLS and fields["args"] is not None:
            schema = ax["config"]["runtime"]["tool_schemas"][fields["tool"]]
            try:
                if backend.is_record_only(schema):
                    raise Denial(
                        "record_only", "a file tool ran while its argument names are unmeasured"
                    )
                path_target(fields["args"][schema["path_key"]], ax, True)
            except BaseException as exc:
                check = "after the call: " + tc.classify(exc)[1]
        rg.write_receipt(
            receipts_dir(path),
            {"event": POST, "install_id": policy["launch"], **fields, "check": check},
        )
    except BaseException:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--deny-exit", required=True, type=int)
    parser.add_argument("--event", required=True, choices=("pre", "post"))
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        if exc.code == 0:
            return 0  # Only argparse's explicit help path may exit successfully.
        raise
    if args.event == "post":
        run_post(args)
        return 0
    output, code = run_pre(args)
    print(tc.dumps(output))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
