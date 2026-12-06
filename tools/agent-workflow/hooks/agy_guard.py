"""Agy worker hook adapter (PreToolUse and PostToolUse). Unexpected state denies; no user-selected imports.

Decision 722: the parsed shell-command check is gone from this path. The sandbox is the command boundary and the host
tree diff (agy_turn_check.py) is the detector; this hook decides file-tool targets, value rules and the closed key set.
One command rule remains (R-226, live R2): the shared shell parser applies the bound nested-agent policy
to `run_command` and reports a protected denial when a listed program remains visible.
Every refusal is typed. The receipt records its code. The model's wait refusal also includes the role's required wait.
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
import nested_agent  # noqa: E402 - guarded host dependency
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
# protocol-bound: agy runs CommandLine in PowerShell (measured, A67-MEAS H2; agy_probe_run.a1_env_command). Nested
# `bash -c`, `cmd /c` and `pwsh -c` texts are read in their own shell by the walker.
COMMAND_SHELL = "PowerShell"
# safety-bound: cap quadratic shell-parser work before walking the command.
MAX_COMMAND_CHARS: int = tc.review_guard().MAX_INSPECTED_COMMAND_CHARS
MAX_COMMAND_OPERATORS = 256


class InspectionDenial(Denial):
    """Keep the inspector's classification through the Agy denial adapter."""

    def __init__(self, exc: nested_agent.InspectionError) -> None:
        super().__init__(exc.code, str(exc))
        self.stage = exc.stage


def nested_agent_check(command: str, runtime: dict[str, Any]) -> None:
    launchers = runtime["nested_agent_launchers"]
    test_slot = HOST / "test_slot.py"
    try:
        nested_agent.check(
            command,
            runtime,
            shells=(COMMAND_SHELL,),
            launchers=launchers,
            max_chars=MAX_COMMAND_CHARS,
            max_operators=MAX_COMMAND_OPERATORS,
            project_python=sys.executable if sys.prefix != sys.base_prefix else None,
            project_test_slot=str(test_slot) if test_slot.name in launchers else None,
        )
    except nested_agent.InspectionError as exc:
        raise InspectionDenial(exc) from (exc.__cause__ or exc)
    except nested_agent.DataMentionError as exc:
        raise tc.DataMentionDenial() from exc
    except nested_agent.DenialError as exc:
        raise Denial(exc.code, str(exc)) from exc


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


def norm_parts(text: str) -> list[str]:
    """The nonempty path parts of `text` in comparison form (NFKC + casefold, either separator)."""
    return [backend.normal_part(p) for p in re.split(r"[\\/]", text) if p]


# safety-bound: the only case folding the ALLOW side uses. Full Unicode folding (casefold, NFKC) maps look-alikes such
# as U+017F, U+212A or full-width letters onto ASCII, yet NTFS keeps them as other folders; the deny side stays wide.
ASCII_FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def ascii_parts(text: str) -> list[str]:
    """The nonempty path parts of `text` with ASCII-only case folding (either separator)."""
    return [p.translate(ASCII_FOLD) for p in re.split(r"[\\/]", text) if p]


def exempt_span(parts: list[str], cwds: list[list[str]], prefixes: list[list[str]]) -> range:
    """Lexical gate of the read exception, on `ascii_parts` forms: a profile prefix (`protected_read_allow`) directly
    below one of the turn's own worktree spellings, with at least one more part below it. Empty when nothing matches.
    The grant itself is decided on the resolved target (`resolved_exempt`)."""
    for cwd in cwds:
        if parts[: len(cwd)] != cwd:
            continue
        for prefix in prefixes:
            end = len(cwd) + len(prefix)
            if len(parts) > end and parts[len(cwd) : end] == prefix:
                return range(len(cwd), end)
    return range(0)


def read_bases(ax: dict[str, Any]) -> list[tuple[tuple[str, ...], int]]:
    """(on-disk parts of `<cwd>/<prefix>`, prefix part count) for each profile prefix whose real folder sits where the
    profile says (same depth, names equal up to ASCII case): a link or junction that redirects it grants nothing."""
    cwd = Path(ax["cwd"]).resolve()
    found: list[tuple[tuple[str, ...], int]] = []
    for prefix in ax["config"]["runtime"]["protected_read_allow"]:
        names = prefix.split("/")
        base = cwd.joinpath(*names).resolve().parts
        tail = base[len(cwd.parts) :]
        if base[: len(cwd.parts)] == cwd.parts and [t.translate(ASCII_FOLD) for t in tail] == [
            n.translate(ASCII_FOLD) for n in names
        ]:
            found.append((base, len(names)))
    return found


def resolved_exempt(target: tuple[str, ...], bases: list[tuple[tuple[str, ...], int]]) -> range:
    """The indices of the prefix parts of the resolved `target` when it lies strictly below a real prefix folder, by
    EXACT part equality (no NFKC, no case folding: a look-alike name is another folder). Empty otherwise."""
    for base, count in bases:
        if len(target) > len(base) and target[: len(base)] == base:
            return range(len(base) - count, len(base))
    return range(0)


def protected_hit(parts: list[str], skip: range) -> bool:
    return any(p in backend.PROTECTED for i, p in enumerate(parts) if i not in skip)


def path_target(
    raw: object,
    ax: dict[str, Any],
    write: bool,
    must_exist: bool = False,
    allow_protected_read: bool = False,
) -> Path:
    """`allow_protected_read` (set for `read_file` only) honours the profile's `protected_read_allow` prefixes inside
    the turn's own worktree; every other protected part, and every write, still denies."""
    text = path_text(raw)
    spellings = (text, unicodedata.normalize("NFKC", text))
    exempt = allow_protected_read and not write
    cwds: list[list[str]] = []
    prefixes: list[list[str]] = []
    if exempt:
        cwds = [ascii_parts(str(ax["cwd"])), ascii_parts(str(Path(ax["cwd"]).resolve()))]
        prefixes = [ascii_parts(p) for p in ax["config"]["runtime"]["protected_read_allow"]]
    # Refuse both UNC spellings, including compatibility characters, before any
    # filesystem call. Network path inspection is itself an unwanted side effect.
    if any(is_unc(value) for value in spellings):
        raise Denial("unc_device", "UNC/device path refused")
    for value in spellings:
        parts = re.split(r"[\\/]", value)
        if protected_hit(norm_parts(value), exempt_span(ascii_parts(value), cwds, prefixes)):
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
    skip = resolved_exempt(target.parts, read_bases(ax)) if exempt else range(0)
    if protected_hit([backend.normal_part(p) for p in target.parts], skip):
        raise Denial("protected_name", "resolved protected target")
    root, cwd = Path(ax["root"]), Path(ax["cwd"])
    if target.exists() and target.is_file() and target.stat().st_nlink != 1:
        raise Denial("hard_link", "hard-linked file refused")
    for denied in ax["config"]["runtime"]["extra_deny_paths"]:
        if any(target.is_relative_to(base / denied) for base in (root, cwd)):
            raise Denial("profile_deny", "profile denies target")
    # A read-only path is read like any other target; a write is a protected deny (not an ordinary slip).
    if write and any(
        target.is_relative_to(base / kept)
        for kept in ax["config"]["runtime"]["read_only_paths"]
        for base in (root, cwd)
    ):
        raise Denial("profile_read_only", "profile denies writes to a read-only target")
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
        # A run_command working directory is a read scope; only a read_file target may use the read exception.
        path_target(value, ax, tool in WRITE_TOOLS, allow_protected_read=tool == "read_file")
    elif kind == "positive_int":
        if type(value) is not int or value <= 0:
            raise Denial("malformed_call", "positive integer required")
    elif kind in ("bounded_int", backend.EDIT_LIST_KIND):
        # An unsigned or malformed bound cannot open a bounded argument.
        bounds = ax["config"]["runtime"]["tool_schemas"][tool].get("bounds")
        bound = bounds.get(field) if isinstance(bounds, dict) else None
        if type(bound) is not int or bound <= 0:
            raise Denial("value_rule", f"{field}: no bound")
        if kind == "bounded_int":
            if type(value) is not int or not 1 <= value <= bound:
                raise Denial("malformed_call", f"{field}: integer in 1..{bound} required")
            return
        if type(value) is not list or not 1 <= len(value) <= bound:
            raise Denial("malformed_call", f"{field}: list with 1..{bound} edits required")
        malformed = False
        for edit in value:
            if type(edit) is not dict:
                malformed = True
                continue
            keys = edit.keys()
            if keys - backend.EDIT_FIELDS:
                raise Denial("unmeasured_key", "unqualified edit argument key")
            if keys != backend.EDIT_FIELDS:
                malformed = True
            for key, text in edit.items():
                try:
                    check_value(key, text, "text", tool, ax)
                except Denial as exc:
                    if exc.code != "malformed_call":
                        raise
                    malformed = True
        if malformed:
            raise Denial("malformed_call", "each edit requires Target and Replacement text")
    elif kind == "bool":
        if type(value) is not bool:
            raise Denial("malformed_call", "boolean argument required")
    else:
        raise Denial("value_rule", f"{field}: no value rule")


def decide(payload: object, ax: dict[str, Any], *, hook_stop_probe: bool = False) -> dict[str, str]:
    backend.require_supported_platform()
    if hook_stop_probe:
        backend.validate_binding(ax, hook_stop_probe=True)
    else:
        backend.validate_binding(ax)
    if not isinstance(payload, dict) or not isinstance(payload.get("toolCall"), dict):
        raise Denial("envelope", "missing measured toolCall envelope")
    call = payload["toolCall"]
    name, args = call.get("name"), call.get("args")
    if not isinstance(name, str) or name not in ax["settings"]["allowed_tools"]:
        raise Denial("tool_not_allowed", "tool name not on exact qualified allowlist")
    if name == backend.MANAGE_TASK:
        if args != tc.MANAGE_TASK_LIST:
            raise Denial("manage_task_action", tc.MANAGE_TASK_STOP)
        return {"decision": "allow"}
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
    backend.check_command_wait_schema(name, schema)
    ordinary = None
    for field, value in args.items():
        kind = schema["types"][field]
        if field in backend.BOUNDED_ARGUMENTS.get(name, ()) and kind != "bounded_int":
            raise Denial("value_rule", f"{field}: must be bounded_int (type drift refused)")
        if kind == backend.COMMAND_WAIT_KIND:
            continue
        try:
            check_value(field, value, kind, name, ax)
        except Denial as exc:
            if tc.classify(exc)[0] != "ordinary":
                raise
            ordinary = ordinary or exc
    if name == "run_command":
        command = args.get(schema["command_key"])
        if isinstance(command, str) and command.strip():
            if spoofed(command, COMMAND_WHITESPACE):
                raise Denial("text_spoof", "command carries control or format characters")
            try:
                nested_agent_check(command, ax["config"]["runtime"])
            except tc.DataMentionDenial as exc:
                ordinary = ordinary or exc
        else:
            ordinary = ordinary or Denial("malformed_call", "command must be nonempty text")
    elif schema["path_key"] in args:
        path_target(
            args[schema["path_key"]],
            ax,
            name != "read_file",
            name == "edit_file",
            allow_protected_read=name == "read_file",
        )
    if not required <= set(args):
        raise Denial("malformed_call", "required tool argument missing")
    if name == "edit_file" and backend.EDIT_LIST_KEY in optional:
        present = backend.EDIT_FIELDS.intersection(args)
        batch = backend.EDIT_LIST_KEY in args
        if (batch and present) or (not batch and present != backend.EDIT_FIELDS):
            raise Denial("malformed_call", "use either Edits or Target and Replacement")
    if ordinary is not None:
        raise ordinary
    if name == "run_command" and not backend.command_wait_admitted(
        args.get(backend.COMMAND_WAIT_KEY), ax["settings"]
    ):
        raise Denial(tc.WAIT_DENIAL_CODE, "invalid foreground command wait")
    return {"decision": "allow"}


def load_policy(args: argparse.Namespace) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    backend.positive(args.deny_exit, "deny exit code")
    path = Path(args.policy)
    backend.module("worktree_acl").no_links(path)
    # Bootstrap bounds are parser-bound; policy supplies operational bounds.
    policy = backend.read_json(path, backend.CONFIG_BYTES, backend.CONFIG_DEPTH)
    policy = backend.shape(
        policy,
        {"schema", "launch", "binding", "guard_sha256", "workspace_hooks_sha256", "stop_probe"},
        "hook policy",
    )
    if type(policy["stop_probe"]) is not bool:
        raise ValueError("hook stop probe marker must be boolean")
    ax = backend.validate_binding(policy["binding"], hook_stop_probe=policy["stop_probe"])
    if Path(ax["root"]) != HOST.parents[1]:
        raise ValueError("policy belongs to another canonical root")
    if (
        path.parent
        != backend.contained(Path(ax["root"]), ax["config"]["runtime"]["hooks"]["policy_dir"])
        or path.stem != policy["launch"]
        or policy["schema"] != "agy-hook-policy/2"
        or policy["guard_sha256"] != backend.guard_digest(ax["config"], Path(ax["root"]))
    ):
        raise ValueError("host policy binding changed")
    if args.deny_exit != ax["config"]["runtime"]["hooks"]["deny_exit_code"]:
        raise ValueError("denial exit code differs from host profile")
    backend.module("agy_hooks").verify_declaration(ax, policy)
    return path, policy, ax


def receipts_dir(path: Path) -> Path:
    return path.with_suffix(".receipts")


# Protocol vocabulary is shared with the receipt validator. Exact types prevent custom exception names
# and messages from entering evidence.
EXCEPTION_CLASSES = {
    ValueError: "ValueError",
    UnicodeDecodeError: "UnicodeDecodeError",
    OSError: "OSError",
    PermissionError: "PermissionError",
    FileNotFoundError: "FileNotFoundError",
    TypeError: "TypeError",
    LookupError: "LookupError",
    KeyError: "KeyError",
    IndexError: "IndexError",
    RuntimeError: "RuntimeError",
    RecursionError: "RecursionError",
}


def inspection_diagnostic(exc: BaseException, stage: str, fields: dict[str, Any]) -> dict[str, str]:
    source = exc
    if isinstance(exc, InspectionDenial):
        stage = exc.stage
        source = exc.__cause__ or exc
    kind = (
        "InvalidEncodedCommandError"
        if isinstance(exc, InspectionDenial) and exc.code == "invalid_encoded_command"
        else EXCEPTION_CLASSES.get(type(source), "OtherError")
    )
    note: dict[str, str] = {"stage": stage, "exception_class": kind}
    digest = tc.review_guard().inspection_command_digest(fields)
    if digest is not None:
        note["command_sha256"] = digest
    return note


def run_pre(args: argparse.Namespace) -> tuple[dict[str, str], int]:
    rg = tc.review_guard()
    code, exit_code = "hook_error", args.deny_exit if args.deny_exit > 0 else 2
    fields = rg.envelope_fields(None)
    try:
        path, policy, ax = load_policy(args)
    except BaseException:
        return {"decision": "deny", "reason": "agy-guard: hook_error"}, exit_code
    decision, klass = "deny", "protected"
    stage, diagnostic = "input_read", None
    try:
        hooks = ax["config"]["runtime"]["hooks"]
        data = sys.stdin.buffer.read(hooks["max_input_bytes"] + 1)
        stage = "input_decode"
        payload = backend.strict_json(data, hooks["max_input_bytes"], hooks["max_depth"])
        stage = "envelope"
        fields = rg.envelope_fields(payload)
        problem = rg.envelope_problem(payload, PRE, {"workspace": ax["cwd"]})
        if problem is not None:
            diagnostic = rg.envelope_diagnostic(payload, problem)
            raise Denial("envelope", problem)
        stage = "arguments"
        if policy.get("stop_probe") is True:
            decide(payload, ax, hook_stop_probe=True)
        else:
            decide(payload, ax)
        decision, klass, code = "allow", "", ""
    except BaseException as exc:
        klass, code = tc.classify(exc)
        if isinstance(exc, InspectionDenial) or klass == "guard_error":
            diagnostic = inspection_diagnostic(exc, stage, fields)
    try:
        rg.write_receipt(
            receipts_dir(path),
            {
                "event": PRE,
                "install_id": policy["launch"],
                **fields,
                "decision": decision,
                "reason": tc.reason_text(klass, code) if decision == "deny" else "",
                **({"diagnostic": diagnostic} if diagnostic is not None else {}),
            },
        )
    except BaseException:
        decision, code = "deny", "no_receipt"
    if decision == "allow":
        return {"decision": "allow"}, 0
    reason = "agy-guard: " + code
    if code == tc.WAIT_DENIAL_CODE:
        reason += ". " + backend.command_wait_instruction(ax["settings"])
    elif klass == "ordinary" and code == tc.DATA_MENTION_CODE:
        reason += ". Command refused for mentioning an agent CLI in data."
    return {"decision": "deny", "reason": reason}, exit_code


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
        check = "ok" if problem is None else f"not verified: envelope:{problem}"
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
