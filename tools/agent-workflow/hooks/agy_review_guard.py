"""Antigravity (`agy`) read-only review guard: a PreToolUse/PostToolUse hook pair, its installer and the verifier.

Port of the AGY-1 review guard of the peer project (commit 1189fdf, read from its patch) with the gaps of the
pre-mortem in tasks/archive/closed-20261231/R3_AGY_GUARD_TASK.md closed (decision 713). Review-only: the one allowed tool is `read_file` of a
file of a PM-built snapshot; the worker backend keeps its own guard (hooks/agy_guard.py, untouched).

Facts below were measured by the peer on agy 1.5.16 on ITS host; on this project's agy build every one is `unmeasured`
until the live probe (a profile build entry says so: `status` unprobed):
- a headless `-p` run in the default Auto mode runs commands, writes files and reads outside its workspace when no
  permission rule matches, so session permission rules alone are not a guard;
- `<workspace>/.agents/hooks.json` loads in a headless run; a PreToolUse reply `{"decision": "deny"}` blocks the call;
  a hook that crashes, exits 2, prints malformed JSON or passes its timeout also blocks it, but a hook that exits 0
  with an EMPTY stdout lets the call run, and a hooks file agy does not accept is dropped without a message;
- PreToolUse stdin keys: artifactDirectoryPath, conversationId, cwd, hookEventName, lastUserInput, modelName, stepIdx,
  toolCall{args,id,name}, transcriptPath, workspacePaths; read_file arguments Path plus the paging keys;
- `--output-format stream-json` records every tool step (conversation_id, step_index, tool_name, tool_info.parameters,
  state ACTIVE then DONE or ERROR) independently of the hooks.

`install` refuses a snapshot holding a link, a reparse point, a multi-link file, a special file, a `.secrets` name, an
unsafe or compatibility-form name, a configured agent-configuration name, or more files or bytes than the profile
allows, and writes a manifest (relative name, size, SHA-256, file identity) in supervisor state outside the workspace.
The guard allows only `read_file` of a path that names a manifest entry exactly and whose file still has its identity,
one link, its size and its hash. `verify` binds every stream tool step one-to-one to its receipts and re-checks the
snapshot, the hooks file, the policy, the install record and this file after the run. Standard library only (`-I -S`).
"""

from __future__ import annotations

import argparse
import codecs
import contextlib
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
import uuid
from collections.abc import Collection, Mapping
from pathlib import Path, PurePath
from typing import Any, NamedTuple

# protocol-bound: hook and stream names (measured by the peer on agy 1.5.16, see the module docstring).
PRE, POST = "PreToolUse", "PostToolUse"
HOOKS_RELATIVE = PurePath(".agents", "hooks.json")
# Protocol-bound optional metadata measured by the peer on agy 1.5.22 (decision 822 task addendum).
ROOT_CONVERSATION_KEY = "rootConversationId"
HOOK_KEYS = frozenset(
    (
        "artifactDirectoryPath",
        "conversationId",
        "cwd",
        "hookEventName",
        "lastUserInput",
        "modelName",
        ROOT_CONVERSATION_KEY,
        "stepIdx",
        "toolCall",
        "transcriptPath",
        "workspacePaths",
    )
)
HOOK_REQUIRED = frozenset(("conversationId", "cwd", "hookEventName", "stepIdx", "toolCall"))
CALL_KEYS = frozenset(("args", "id", "name"))
# Protocol bounds for the two diagnostic key inventories. Hook names use an ASCII identifier alphabet.
MAX_ENVELOPE_KEYS = 32
MAX_ENVELOPE_KEY_LENGTH = 64
ENVELOPE_KEY_NAME = re.compile(rf"[A-Za-z0-9_]{{1,{MAX_ENVELOPE_KEY_LENGTH}}}")
ENVELOPE_REASON = "protected:envelope"
ENVELOPE_CODES = frozenset(
    (
        "input_type",
        "unexpected_keys",
        "missing_keys",
        "event",
        "conversation_id",
        "root_conversation_id",
        "step_index",
        "tool_call_keys",
        "tool_call_identity",
        "tool_call_args",
        "cwd",
        "workspace_paths",
    )
)
ENVELOPE_INVENTORIES = ("hook_keys", "tool_call_keys")
STREAM_EVENTS = frozenset(("init", "step_update", "result"))
# Non-tool step types seen in the saved 1.5.16 streams; `subagent` was also seen and is refused like any other.
OTHER_STEP_TYPES = frozenset(("user_input", "agent_response", "system_message"))
TOOL_STATES = frozenset(("ACTIVE", "DONE", "ERROR"))
# The only tool this module decides; a tool outside this set is denied even when a policy names it.
READ_TOOLS = frozenset(("read_file",))
# protocol-bound: the read_file argument keys. `Path`, `StartLine` and `EndLine` are measured (a file over 800 lines
# is read in pages); `ByteOffset` is model-reported only. A paging key selects a range of a file the path check
# already allowed, so it cannot widen what is read. Value: the smallest allowed integer.
READ_PATH_KEY = "Path"
READ_PAGING_MIN = {"StartLine": 1, "EndLine": 1, "ByteOffset": 0}
# artifact-bound: file and folder names of the guard state (supervisor-owned, outside the workspace).
POLICY_NAME = "policy.json"
RECEIPTS_NAME = "receipts"
MANIFEST_NAME = "manifest.json"
INSTALL_NAME = "install.json"
RESULTS_DIR = (
    "_results"  # gemini-review.ps1 keeps job results and guard state in <work root>/_results
)
WORK_ROOT_TAIL = (".tmp", "agy-work")  # the review work root is <project>/.tmp/agy-work
# Protocol-bound writer generation. The authority readers pin this version.
RECEIPT_SCHEMA = "agy-guard-receipt/4"
INSPECTION_RECEIPT_SCHEMA = "agy-guard-receipt/3"
HISTORICAL_RECEIPT_SCHEMA = "agy-guard-receipt/2"
MANIFEST_SCHEMA = "agy-review-manifest/1"
INSTALL_SCHEMA = "agy-review-install/2"
RECEIPT_FILE = re.compile(
    r"(PreToolUse|PostToolUse)-[0-9a-f]{32}\.json"
)  # artifact-bound: write_receipt names
JOB_NAME = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
)  # artifact-bound: gemini-review.ps1 -Workspace/-JobId
# artifact-bound: a JobId ending in one of these makes `<JobId>.json` (or `.incomplete.json`) equal to a file another
# job writes (`x.incomplete.json` / `x.settings.json` / `x.verdict.json` / `x.agy-version.json` of job `x`).
RESULT_NAME_CLASHES = (".incomplete", ".settings", ".verdict", ".agy-version")
STATE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.guard")  # artifact-bound: <JobId>.guard
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
# Safety bound shared by the shell parser and inspection receipts. At 8191 characters
# and 256 operators, the measured worst shape took 0.162 s.
MAX_INSPECTED_COMMAND_CHARS = 8191
# safety-bound: input sizes. A hook input carries the prompt, which a Windows command line caps at 32767 UTF-16
# units, so 1 MiB is never reached by a real call; state files (manifest, policy, receipts) and the stream are bounded
# so a runaway writer cannot exhaust memory. Exceeding a bound denies or makes the run INCOMPLETE, never allows.
MAX_HOOK_INPUT_BYTES = 1 << 20
MAX_STATE_BYTES = 64 << 20
MAX_STREAM_BYTES = 512 << 20
# safety-bound: JSON nesting accepted from any input (the stdlib parser recurses; refused before it is called).
MAX_JSON_DEPTH = 64
# safety-bound: the secrets folder name (CLAUDE.md section 6); any path component equal to it is denied.
SECRETS_NAME = ".secrets"
HOOK_NAME = "agy-review-guard"  # artifact-bound: the key under which install writes its hooks
# artifact-bound: Windows reserved device names; an entry spelled like one may open the device, not the file.
RESERVED_DEVICE_NAMES = frozenset(
    (
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{n}" for n in range(1, 10)),
        *(f"lpt{n}" for n in range(1, 10)),
    )
)
# safety-bound: Unicode categories that can spoof a name or a console line (control, format incl. bidi and
# zero-width, surrogate, private use, unassigned, line and paragraph separators).
SPOOF_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"))
# safety-bound: characters cmd.exe parses inside the hook command line (agy hands it to cmd.exe as written).
CMD_METACHARACTERS = frozenset('%^&!<>|"')


class GuardError(ValueError):
    """A refusal of the guard's own inputs (policy, install target, verify arguments)."""


# --- strict input -------------------------------------------------------------------------------------------------


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key {key!r}")
        out[key] = value
    return out


def _no_constant(name: str) -> None:
    raise ValueError(f"non-standard JSON constant {name}")


def _finite_float(text: str) -> float:
    value = float(text)
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"non-finite JSON number {text[:20]!r}")
    return value


def nesting_exceeds(text: str, limit: int) -> bool:
    """True when `[`/`{` nest deeper than `limit` outside strings (a scan; the recursive parser never runs first)."""
    depth = 0
    quoted = escaped = False
    for character in text:
        if quoted:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character in "[{":
            depth += 1
            if depth > limit:
                return True
        elif character in "]}":
            depth = max(0, depth - 1)
    return False


def strict_json(data: bytes | str, limit: int) -> object:
    """JSON from at most `limit` bytes of strict UTF-8; duplicate keys, NaN/Infinity and deep nesting are refused."""
    if isinstance(data, bytes):
        if len(data) > limit:
            raise ValueError(f"input is larger than {limit} bytes")
        data = data.decode(
            "utf-8"
        )  # strict: an invalid byte raises UnicodeDecodeError (a ValueError)
    elif len(data) > limit:
        raise ValueError(f"input is longer than {limit} characters")
    if nesting_exceeds(data, MAX_JSON_DEPTH):
        raise ValueError(f"JSON nesting is deeper than {MAX_JSON_DEPTH}")
    try:
        return json.loads(
            data,
            object_pairs_hook=_unique_pairs,
            parse_constant=_no_constant,
            parse_float=_finite_float,
        )
    except (
        RecursionError
    ) as exc:  # unreachable below the depth bound; kept so no loader ever shows a traceback
        raise ValueError("JSON nesting is too deep for the parser") from exc


def read_bounded(path: str | os.PathLike[str], limit: int) -> bytes:
    with open(path, "rb") as fh:
        data = fh.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{os.fspath(path)} is larger than {limit} bytes")
    return data


def decode_text(data: bytes) -> str:
    """Text by its actual encoding: a UTF-8 or UTF-16 byte order mark, else strict UTF-8 (raises on a bad byte)."""
    if data.startswith(codecs.BOM_UTF8):
        return data[len(codecs.BOM_UTF8) :].decode("utf-8")
    if data.startswith(codecs.BOM_UTF16_LE):
        return data[2:].decode("utf-16-le")
    if data.startswith(codecs.BOM_UTF16_BE):
        return data[2:].decode("utf-16-be")
    return data.decode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | os.PathLike[str]) -> str:
    return sha256_bytes(read_bounded(path, MAX_STATE_BYTES))


def safe_text(text: str) -> str:
    """Printable ASCII only: every other character becomes a \\u escape, so no console line can be spoofed."""
    out = []
    for c in text:
        o = ord(c)
        out.append(c if 32 <= o < 127 else (f"\\u{o:04x}" if o < 0x10000 else f"\\U{o:08x}"))
    return "".join(out)


# --- file system facts --------------------------------------------------------------------------------------------


def is_link(st: os.stat_result) -> bool:
    """A symbolic link, or any Windows reparse point (junction, mount point, cloud placeholder)."""
    attributes = getattr(st, "st_file_attributes", 0)
    return stat.S_ISLNK(st.st_mode) or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def identity(st: os.stat_result) -> list[int]:
    """The OS file identity: volume serial and file index on Windows, device and inode elsewhere."""
    return [st.st_dev, st.st_ino]


def plain_dir(path: str) -> os.stat_result:
    st = os.lstat(path)
    if is_link(st) or not stat.S_ISDIR(st.st_mode):
        raise GuardError(f"not a plain folder (a link, a reparse point or a file): {path}")
    return st


def hash_open(path: str, expected: os.stat_result) -> str | None:
    """SHA-256 of the file at `path` if the opened file is still `expected` (identity, one link, regular), else None."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or identity(st) != identity(expected):
            return None
        digest = hashlib.sha256()
        remaining = expected.st_size + 1  # one byte more shows a file that grew after the check
        while remaining > 0:
            chunk = os.read(fd, min(remaining, 1 << 20))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
        return digest.hexdigest() if remaining == 1 else None
    finally:
        os.close(fd)


def within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # another drive, or a mix of absolute and relative
        return False


def names_secrets(path: str) -> bool:
    return any(part.casefold() == SECRETS_NAME for part in PurePath(path).parts)


def same_path(a: object, b: str) -> bool:
    return (
        isinstance(a, str)
        and os.path.isabs(a)
        and os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))
    )


def _name_problem_form(name: str) -> str | None:
    if name.casefold() == SECRETS_NAME:
        return f"a {SECRETS_NAME} entry"
    if name in (".", "..") or any(c in ":\\/" or ord(c) < 32 for c in name):
        return "a stream, separator or control character in the name"
    if name.endswith((".", " ")):
        return "a trailing dot or space (Windows aliases it to another name)"
    if name.split(".")[0].rstrip(" ").casefold() in RESERVED_DEVICE_NAMES:
        return "a reserved Windows device name"
    return None


def name_problem(name: str) -> str | None:
    """Why a snapshot entry name is refused (structural: names a path lookup could alias or spoof), or None."""
    if any(unicodedata.category(c) in SPOOF_CATEGORIES for c in name):
        return "a control, format (bidi, zero-width), line-separator, surrogate or unassigned character"
    folded = unicodedata.normalize("NFKC", name)
    if folded != name:
        # A best-fit conversion by agy or a wrapper could turn this legal name into a separator, stream marker, `..`
        # or `.secrets`; any name that is not in NFKC form is refused (the PM renames it in the snapshot).
        return f"a compatibility form (its NFKC spelling is {safe_text(folded)!r})"
    return _name_problem_form(name)


def hook_command_problem(
    python: str, guard: str, policy: str, windows: bool = os.name == "nt"
) -> str | None:
    """Why a hook command line cannot be written safely for cmd.exe (Windows) or a POSIX shell, or None."""
    for what, value in (("python", python), ("guard", guard), ("policy", policy)):
        if not value or any(unicodedata.category(c) in SPOOF_CATEGORIES for c in value):
            return f"the {what} path is empty or has a control character"
        if windows and (any(c in CMD_METACHARACTERS for c in value) or not value.isascii()):
            return f"the {what} path has a character cmd.exe would parse or a code page could change: {safe_text(value)}"
    return None


# --- policy -------------------------------------------------------------------------------------------------------


def load_policy(path: Path) -> dict[str, Any]:
    return check_policy(strict_json(read_bounded(path, MAX_STATE_BYTES), MAX_STATE_BYTES))


def check_policy(data: object) -> dict[str, Any]:
    expected = {"workspace", "allow_tools", "receipts", "manifest", "manifest_sha256"}
    if not isinstance(data, dict) or set(data) != expected:
        raise GuardError(f"policy keys must be exactly {sorted(expected)}")
    if data["allow_tools"] != ["read_file"]:
        raise GuardError("a snapshot review policy allows read_file only")
    for key in ("workspace", "receipts", "manifest"):
        if not isinstance(data[key], str) or not os.path.isabs(data[key]):
            raise GuardError(f"{key} must be an absolute path")
    if not isinstance(data["manifest_sha256"], str) or not SHA256_HEX.fullmatch(
        data["manifest_sha256"]
    ):
        raise GuardError("manifest_sha256 must be a SHA-256 hex digest")
    return data


def load_manifest(policy: dict[str, Any]) -> dict[str, Any]:
    raw = read_bounded(policy["manifest"], MAX_STATE_BYTES)
    if sha256_bytes(raw) != policy["manifest_sha256"]:
        raise GuardError("the snapshot manifest changed after install")
    data = strict_json(raw, MAX_STATE_BYTES)
    if not isinstance(data, dict) or set(data) != {"schema", "workspace", "dirs", "files"}:
        raise GuardError("manifest keys must be exactly dirs, files, schema, workspace")
    if data["schema"] != MANIFEST_SCHEMA or data["workspace"] != policy["workspace"]:
        raise GuardError("manifest schema or workspace does not match the policy")
    dirs, files = data["dirs"], data["files"]

    def ident_ok(v: object) -> bool:
        return isinstance(v, list) and len(v) == 2 and all(type(x) is int for x in v)

    if not isinstance(dirs, dict) or "" not in dirs or not all(ident_ok(v) for v in dirs.values()):
        raise GuardError("manifest dirs must map names to file identities")
    if not isinstance(files, dict) or not all(
        isinstance(v, dict)
        and set(v) == {"id", "size", "sha256"}
        and ident_ok(v["id"])
        and type(v["size"]) is int
        and isinstance(v["sha256"], str)
        and SHA256_HEX.fullmatch(v["sha256"])
        for v in files.values()
    ):
        raise GuardError("manifest files must map names to {id, size, sha256}")
    return data


# --- hook input ---------------------------------------------------------------------------------------------------


def is_index(value: object) -> bool:
    return type(value) is int and value >= 0


def envelope_fields(payload: object) -> dict[str, Any]:
    """The receipt fields of a hook input, each None when absent or of the wrong type."""
    p = payload if isinstance(payload, dict) else {}
    raw_call = p.get("toolCall")
    call: dict[str, Any] = raw_call if isinstance(raw_call, dict) else {}
    return {
        "conversation_id": p.get("conversationId")
        if isinstance(p.get("conversationId"), str)
        else None,
        "step": p.get("stepIdx") if is_index(p.get("stepIdx")) else None,
        "call_id": call.get("id") if isinstance(call.get("id"), str) else None,
        "tool": call.get("name") if isinstance(call.get("name"), str) else None,
        "args": call.get("args") if isinstance(call.get("args"), dict) else None,
    }


def envelope_problem(
    payload: object, event: str, policy: dict[str, Any], strict_keys: bool = True
) -> str | None:
    """Return the first failing check code, with the measured outer key set required in PreToolUse."""
    if not isinstance(payload, dict):
        return "input_type"
    if strict_keys and set(payload) - HOOK_KEYS:
        return "unexpected_keys"
    if HOOK_REQUIRED - set(payload):
        return "missing_keys"
    if payload["hookEventName"] != event:
        return "event"
    if not isinstance(payload["conversationId"], str) or not payload["conversationId"].strip():
        return "conversation_id"
    if ROOT_CONVERSATION_KEY in payload and not isinstance(payload[ROOT_CONVERSATION_KEY], str):
        return "root_conversation_id"
    if not is_index(payload["stepIdx"]):
        return "step_index"
    call = payload["toolCall"]
    if not isinstance(call, dict) or set(call) != CALL_KEYS:
        return "tool_call_keys"
    if (
        not isinstance(call["id"], str)
        or not call["id"].strip()
        or not isinstance(call["name"], str)
    ):
        return "tool_call_identity"
    if not isinstance(call["args"], dict):
        return "tool_call_args"
    if not same_path(payload["cwd"], policy["workspace"]):
        return "cwd"
    spaces = payload.get("workspacePaths", [policy["workspace"]])
    if (
        not isinstance(spaces, list)
        or not spaces
        or not all(same_path(s, policy["workspace"]) for s in spaces)
    ):
        return "workspace_paths"
    return None


def canonical_envelope_names(names: Collection[object]) -> list[str] | None:
    if len(names) > MAX_ENVELOPE_KEYS:
        return None
    safe_names = set()
    for name in names:
        if not isinstance(name, str) or not ENVELOPE_KEY_NAME.fullmatch(name):
            return None
        safe_names.add(name)
    return sorted(safe_names)


def envelope_diagnostic(payload: object, code: str) -> dict[str, Any]:
    """Project the two key inventories. Null marks an unavailable or refused inventory."""
    call = payload.get("toolCall") if isinstance(payload, dict) else None
    return {
        "code": code,
        "hook_keys": canonical_envelope_names(payload.keys())
        if isinstance(payload, dict)
        else None,
        "tool_call_keys": canonical_envelope_names(call.keys()) if isinstance(call, dict) else None,
    }


# --- decisions ----------------------------------------------------------------------------------------------------


def split_path(raw: str, windows: bool) -> tuple[bool, list[str]]:
    """(absolute, components). The Windows flavour splits on both separators; tested on every OS (R-025)."""
    if windows:
        absolute = (
            len(raw) >= 3
            and raw[0].isascii()
            and raw[0].isalpha()
            and raw[1] == ":"
            and raw[2] in "\\/"
        )
        return absolute, raw.replace("\\", "/").split("/")
    return raw.startswith("/"), raw.split("/")


def manifest_name(
    raw: str, workspace: str, windows: bool = os.name == "nt"
) -> tuple[str | None, str]:
    """The manifest name a read_file Path spells, or (None, why). Exact components only: no folding, no aliases."""
    if "\x00" in raw:
        return None, "a NUL in the path"
    if unicodedata.normalize("NFKC", raw) != raw:
        return None, "a compatibility-form character in the path"
    absolute, parts = split_path(raw, windows)
    if absolute:
        _, ws_parts = split_path(workspace, windows)
        if parts[: len(ws_parts)] != ws_parts:
            return None, "read outside the review snapshot"
        parts = parts[len(ws_parts) :]
    if not parts or any(p in ("", ".", "..") for p in parts):
        return (
            None,
            "an empty, '.' or '..' path component (root-relative, UNC, device or traversal syntax)",
        )
    if any(":" in p for p in parts):
        return None, "stream or drive syntax in a path component"
    return "/".join(parts), ""


def entry_problem(workspace: str, manifest: dict[str, Any], rel: str) -> str | None:
    """None when `rel` still is the snapshot's file: plain folders on the way, same identity, one link, size, hash."""
    try:
        cur = workspace
        st = os.lstat(cur)
        if is_link(st) or not stat.S_ISDIR(st.st_mode) or identity(st) != manifest["dirs"][""]:
            return "the snapshot folder changed after install"
        parts = rel.split("/")
        for i, part in enumerate(parts[:-1], 1):
            cur = os.path.join(cur, part)
            st = os.lstat(cur)
            want = manifest["dirs"].get("/".join(parts[:i]))
            if is_link(st) or not stat.S_ISDIR(st.st_mode) or identity(st) != want:
                return "snapshot_subfolder_changed"
        entry = manifest["files"][rel]
        path = os.path.join(cur, parts[-1])
        st = os.lstat(path)
        if is_link(st) or not stat.S_ISREG(st.st_mode):
            return "snapshot_file_not_regular"
        if st.st_nlink != 1:
            return "snapshot_file_link_count"
        if identity(st) != entry["id"] or st.st_size != entry["size"]:
            return "snapshot_file_replaced_or_resized"
        if hash_open(path, st) != entry["sha256"]:
            return "snapshot_file_content_changed"
    except (OSError, KeyError):
        return "snapshot_file_check_failed"
    return None


def read_args_problem(args: object) -> str | None:
    """Why read_file arguments are outside the contract (PreToolUse and the PostToolUse re-check), or None.

    `Path` is required; the only other keys are the paging keys, each an int (never a bool) at or above its minimum,
    and EndLine may not lie below StartLine. Any other key, type or value is refused.
    """
    if not isinstance(args, dict) or READ_PATH_KEY not in args:
        return "read_file without a Path"
    if set(args) - {READ_PATH_KEY, *READ_PAGING_MIN}:
        return "unmeasured_read_arguments"
    for key, low in READ_PAGING_MIN.items():
        if key in args and (type(args[key]) is not int or args[key] < low):
            return f"read_file {key} must be an integer of at least {low}"
    if "StartLine" in args and "EndLine" in args and args["EndLine"] < args["StartLine"]:
        return "read_file EndLine is below StartLine"
    return None


def decide_manifest_read(args: object, policy: dict[str, Any]) -> tuple[str, str]:
    problem = read_args_problem(args)
    if problem:
        return "deny", problem
    assert isinstance(args, dict)
    raw = args[READ_PATH_KEY]
    if not isinstance(raw, str) or not raw.strip():
        return "deny", "read_file without a Path"
    rel, why = manifest_name(raw, policy["workspace"])
    if rel is None:
        return "deny", why
    manifest = load_manifest(policy)
    if rel not in manifest["files"]:
        return "deny", "not a file of the review snapshot"
    problem = entry_problem(policy["workspace"], manifest, rel)
    if problem:
        return "deny", problem
    return "allow", "a file of the review snapshot"


def decide(payload: object, policy: dict[str, Any]) -> tuple[str, str]:
    if not isinstance(payload, dict):
        return "deny", "hook input is not a JSON object"
    call = payload.get("toolCall")
    if not isinstance(call, dict) or not isinstance(call.get("name"), str):
        return "deny", "hook input has no toolCall name"
    name = call["name"]
    if name not in policy["allow_tools"] or name not in READ_TOOLS:
        return "deny", "tool is not allowed for this run"
    return decide_manifest_read(call.get("args"), policy)


# --- receipts -----------------------------------------------------------------------------------------------------

RECEIPT_COMMON = (
    "schema",
    "install_id",
    "event",
    "conversation_id",
    "step",
    "call_id",
    "tool",
    "args",
)
PRE_RECEIPT_KEYS = frozenset((*RECEIPT_COMMON, "decision", "reason"))
POST_RECEIPT_KEYS = frozenset((*RECEIPT_COMMON, "check"))
# Protocol-bound, additive PreToolUse evidence. Receipts from older hooks retain their closed shapes.
INSPECTION_STAGES = frozenset(
    (
        "input_read",
        "input_decode",
        "envelope",
        "arguments",
        "command_input",
        "inspection_policy",
        "mask_data",
        "shell_walk",
        "name_scan",
        "lookup",
        "encoded_decode",
    )
)
INSPECTION_CLASSES = frozenset(
    (
        "ValueError",
        "UnicodeDecodeError",
        "OSError",
        "PermissionError",
        "FileNotFoundError",
        "TypeError",
        "LookupError",
        "KeyError",
        "IndexError",
        "RuntimeError",
        "RecursionError",
        "OtherError",
        "InvalidEncodedCommandError",
    )
)


def write_receipt(receipts: Path, record: dict[str, Any]) -> None:
    """One file per receipt (agy may run tool calls in parallel); written whole, then renamed into place."""
    if "schema" in record and record["schema"] != RECEIPT_SCHEMA:
        raise GuardError("receipt schema is managed by the current writer")
    try:
        plain_dir(
            os.fspath(receipts)
        )  # like load_receipts: a link or junction is no receipt folder
    except OSError as exc:
        raise GuardError("the receipt folder is missing") from exc
    stem = f"{record['event']}-{uuid.uuid4().hex}"
    tmp = receipts / f"{stem}.tmp"
    data = json.dumps({**record, "schema": RECEIPT_SCHEMA}, sort_keys=True)
    opened = tmp.open("x", encoding="utf-8")
    try:
        with opened:
            opened.write(data)
        os.replace(tmp, receipts / f"{stem}.json")
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def inspection_command_digest(fields: dict[str, Any]) -> str | None:
    args = fields.get("args")
    if fields.get("tool") != "run_command" or not isinstance(args, dict):
        return None
    command = args.get("CommandLine")
    if not isinstance(command, str) or len(command) > MAX_INSPECTED_COMMAND_CHARS:
        return None
    try:
        return hashlib.sha256(command.encode("utf-8")).hexdigest()
    except UnicodeError:
        return None


INSPECTION_REASONS = frozenset(
    ("protected:hook_error", "protected:invalid_encoded_command", "guard_error:untyped")
)


def envelope_diagnostic_problem(note: object) -> str | None:
    if not isinstance(note, dict) or set(note) != {"code", *ENVELOPE_INVENTORIES}:
        return "malformed envelope diagnostic"
    code = note["code"]
    if not isinstance(code, str) or code not in ENVELOPE_CODES:
        return "unknown envelope diagnostic code"
    for field in ENVELOPE_INVENTORIES:
        names = note[field]
        if names is not None and (
            not isinstance(names, list) or names != canonical_envelope_names(names)
        ):
            return "invalid envelope key inventory"
    return None


def diagnostic_problem(record: dict[str, Any], *, historical: bool) -> str | None:
    note = record.get("diagnostic")
    reason = record["reason"]
    invalid = reason == "protected:invalid_encoded_command"
    if "diagnostic" not in record:
        return (
            "inspection refusal lacks diagnostics"
            if invalid or (not historical and reason in INSPECTION_REASONS)
            else None
        )
    if record["decision"] != "deny" or reason not in INSPECTION_REASONS:
        return "diagnostics without an inspection refusal"
    required = {"stage", "exception_class"}
    if (
        not isinstance(note, dict)
        or not required <= set(note)
        or set(note) - required - {"command_sha256"}
    ):
        return "malformed inspection diagnostics"
    stage, kind = note["stage"], note["exception_class"]
    if (
        not isinstance(stage, str)
        or stage not in INSPECTION_STAGES
        or not isinstance(kind, str)
        or kind not in INSPECTION_CLASSES
    ):
        return "unrecognized inspection diagnostic"
    if invalid != (stage == "encoded_decode") or invalid != (kind == "InvalidEncodedCommandError"):
        return "encoded refusal diagnostics disagree"
    actual = inspection_command_digest(record)
    if actual is None:
        return (
            "invalid inspection command identity" if invalid or "command_sha256" in note else None
        )
    digest = note.get("command_sha256")
    if not isinstance(digest, str) or not SHA256_HEX.fullmatch(digest):
        return "invalid inspection command identity"
    return None if actual == digest else "inspection command identity differs from the receipt"


def receipt_problem(record: object, event: str) -> str | None:
    """Validate only records from the generation authorized for live use."""
    return _receipt_problem(record, event, RECEIPT_SCHEMA)


class HistoricalReceipt(NamedTuple):
    body: dict[str, Any]


def read_historical_receipt(record: object, event: str) -> HistoricalReceipt:
    """Decode a saved older receipt for inspection of historical evidence."""
    schema = record.get("schema") if isinstance(record, dict) else None
    if schema not in (HISTORICAL_RECEIPT_SCHEMA, INSPECTION_RECEIPT_SCHEMA):
        raise GuardError("wrong historical receipt schema")
    problem = _receipt_problem(record, event, schema)
    if problem:
        raise GuardError(problem)
    assert isinstance(record, dict)
    return HistoricalReceipt(record)


def _receipt_problem(record: object, event: str, schema: str) -> str | None:
    if not isinstance(record, dict):
        return "not a JSON object"
    if event not in (PRE, POST):
        return "unknown receipt event"
    keys = PRE_RECEIPT_KEYS if event == PRE else POST_RECEIPT_KEYS
    if event == PRE and "diagnostic" in record:
        keys = keys | {"diagnostic"}
    if set(record) != keys:
        return f"keys must be exactly {sorted(keys)}"
    if record["schema"] != schema or record["event"] != event:
        return "wrong schema or event"
    typed = {"install_id": str, "conversation_id": str, "call_id": str, "tool": str, "args": dict}
    for key, kind in typed.items():
        if record[key] is not None and not isinstance(record[key], kind):
            return f"{key} has the wrong type"
    if record["step"] is not None and not is_index(record["step"]):
        return "step is not a step index"
    if event == PRE:
        if record["decision"] not in ("allow", "deny") or not isinstance(record["reason"], str):
            return "decision or reason is malformed"
        if record["decision"] == "allow" and any(record[k] is None for k in RECEIPT_COMMON):
            return "an allow without its full call"
        if schema == RECEIPT_SCHEMA and record["reason"] == ENVELOPE_REASON:
            if record["decision"] != "deny":
                return "envelope diagnostic without an envelope denial"
            problem = envelope_diagnostic_problem(record.get("diagnostic"))
        else:
            problem = diagnostic_problem(record, historical=schema == HISTORICAL_RECEIPT_SCHEMA)
        if problem:
            return problem
    else:
        if not isinstance(record["check"], str):
            return "check is malformed"
        if any(
            record[k] is None for k in ("install_id", "conversation_id", "call_id", "tool", "args")
        ):
            return "a PostToolUse receipt without its call"
    return None


def load_receipts(receipts: Path) -> tuple[list[dict[str, Any]], list[str]]:
    found: list[dict[str, Any]] = []
    problems: list[str] = []
    try:
        plain_dir(os.fspath(receipts))
        entries = sorted(os.scandir(receipts), key=lambda e: e.name)
    except (OSError, GuardError):
        return found, ["the guard's receipt folder is missing or not a plain folder"]
    for entry in entries:
        match = RECEIPT_FILE.fullmatch(entry.name)
        if match is None:
            problems.append(f"unexpected entry in the receipt folder: {entry.name}")
            continue
        try:
            st = os.lstat(entry.path)
            if is_link(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise ValueError("not a plain file")
            record = strict_json(read_bounded(entry.path, MAX_STATE_BYTES), MAX_STATE_BYTES)
        except (OSError, ValueError) as exc:
            problems.append(f"unreadable receipt {entry.name}: {exc}")
            continue
        problem = receipt_problem(record, match.group(1))
        if problem:
            problems.append(f"receipt {entry.name}: {problem}")
            continue
        found.append(record)  # type: ignore[arg-type]  # receipt_problem checked the shape
    return found, problems


INSTALL_KEYS = frozenset(
    (
        "schema",
        "install_id",
        "workspace",
        "hooks",
        "hooks_sha256",
        "created_agents_dir",
        "guard",
        "guard_sha256",
    )
)


def load_install(state: Path) -> dict[str, Any]:
    data = strict_json(read_bounded(state / INSTALL_NAME, MAX_STATE_BYTES), MAX_STATE_BYTES)
    if not isinstance(data, dict) or set(data) != INSTALL_KEYS or data["schema"] != INSTALL_SCHEMA:
        raise GuardError("the install record is malformed")
    strings = ("install_id", "workspace", "hooks", "guard")
    if not all(isinstance(data[k], str) for k in strings) or not isinstance(
        data["created_agents_dir"], bool
    ):
        raise GuardError("the install record is malformed")
    for key in ("hooks_sha256", "guard_sha256"):
        if not isinstance(data[key], str) or not SHA256_HEX.fullmatch(data[key]):
            raise GuardError("the install record is malformed")
    return data


def check_install_paths(state: Path, record: dict[str, Any]) -> None:
    """The install record may only name this job's own hooks file: <work>/<ws>/.agents/hooks.json beside <work>/_results."""
    results = os.path.dirname(os.path.abspath(state))
    work = os.path.dirname(results)
    check_work_root(work)
    if os.path.basename(results) != RESULTS_DIR or not STATE_NAME.fullmatch(
        os.path.basename(os.path.abspath(state))
    ):
        raise GuardError("the guard state is not <work root>/_results/<JobId>.guard")
    ws = check_child(record["workspace"], work, JOB_NAME, "workspace")
    if not same_path(record["hooks"], os.path.join(ws, *HOOKS_RELATIVE.parts)):
        raise GuardError(
            "the install record names a hooks file that is not <workspace>/.agents/hooks.json"
        )


def run_pre(policy_path: Path, data: bytes | str) -> dict[str, str]:
    """Never raises: any failure is a deny, and a deny without a receipt is still a deny."""
    fields: dict[str, Any] = envelope_fields(None)
    policy: dict[str, Any] | None = None
    install_id = None
    diagnostic = None
    try:
        policy = load_policy(policy_path)
        install_id = load_install(policy_path.parent)["install_id"]
        payload = strict_json(data, MAX_HOOK_INPUT_BYTES)
        fields = envelope_fields(payload)
        problem = envelope_problem(payload, PRE, policy)
        if problem is None:
            decision, reason = decide(payload, policy)
        else:
            decision, reason = "deny", ENVELOPE_REASON
            diagnostic = envelope_diagnostic(payload, problem)
    except Exception:
        decision, reason = "deny", "guard error"
    try:
        receipts = Path(policy["receipts"]) if policy else policy_path.parent / RECEIPTS_NAME
        write_receipt(
            receipts,
            {
                "event": PRE,
                "install_id": install_id,
                **fields,
                "decision": decision,
                "reason": reason,
                **({"diagnostic": diagnostic} if diagnostic is not None else {}),
            },
        )
    except Exception as exc:
        decision, reason = "deny", f"guard could not record its decision: {type(exc).__name__}"
    return {"decision": decision, "reason": f"agy_review_guard: {safe_text(reason)}"}


def run_post(policy_path: Path, data: bytes | str) -> None:
    """Records that a call ran, re-checking a snapshot read. A failure only removes evidence, which verify reports."""
    try:
        policy = load_policy(policy_path)
        install_id = load_install(policy_path.parent)["install_id"]
        payload = strict_json(data, MAX_HOOK_INPUT_BYTES)
        fields = envelope_fields(payload)
        problem = envelope_problem(payload, POST, policy, strict_keys=False)
        if problem is not None:
            problem = f"envelope:{problem}"
        elif fields["tool"] in READ_TOOLS:
            decision, reason = decide_manifest_read(fields["args"], policy)
            problem = None if decision == "allow" else f"after the read: {reason}"
        check = "ok" if problem is None else f"not verified: {problem}"
        write_receipt(
            Path(policy["receipts"]),
            {"event": POST, "install_id": install_id, **fields, "check": check},
        )
    except Exception:
        pass


# --- install ------------------------------------------------------------------------------------------------------


def hook_command(
    python: str, guard: str, event: str, policy: str, windows: bool = os.name == "nt"
) -> str:
    # -S: the guard is standard library only, so no site-packages `.pth` file or sitecustomize runs in a hook call.
    if windows:  # agy passes the command to cmd.exe exactly as written
        return f'"{python}" -B -I -S "{guard}" {event} "{policy}"'
    import shlex

    return " ".join(shlex.quote(p) for p in (python, "-B", "-I", "-S", guard, event, policy))


def shlex_last(command: str) -> str:
    """The last word of a hook_command line (both quoting styles of hook_command)."""
    if os.name == "nt":
        return command.rstrip().rstrip('"').rsplit('"', 1)[-1]
    import shlex

    return shlex.split(command)[-1]


def stale_message(hooks: str) -> str:
    """Name the job that left a hooks file, so the PM can remove it with `uninstall` once no agy job runs there."""
    owner = "unknown owner"
    try:
        entry = strict_json(read_bounded(hooks, MAX_STATE_BYTES), MAX_STATE_BYTES)[HOOK_NAME]  # type: ignore[index]
        command = entry[PRE][0]["hooks"][0]["command"]
        policy = shlex_last(command)
        if policy.endswith(POLICY_NAME):
            owner = f"guard state {os.path.dirname(policy)}"
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        pass
    return (
        f"{hooks} already exists ({owner}: a running job, or a leftover of a stopped one); refusing to replace it."
        f" When no agy job runs in this workspace, remove it with: agy_review_guard.py uninstall --state <that guard state>"
    )


def write_hooks(
    ws: str,
    state: Path,
    policy_path: Path,
    timeout_seconds: int,
    python: str,
    matcher: str,
    guard_sha: str,
) -> str:
    """Write install.json, then `<ws>/.agents/hooks.json` (exclusive create); return the hooks file's SHA-256."""
    agents = os.path.join(ws, HOOKS_RELATIVE.parts[0])
    try:
        os.mkdir(
            agents
        )  # exclusive: the snapshot never holds an .agents entry (install refused it)
    except FileExistsError as exc:
        raise GuardError(f"{agents} already exists; refusing to use it") from exc
    hooks = os.path.join(agents, HOOKS_RELATIVE.parts[1])
    guard = os.path.realpath(__file__)

    def group(word: str) -> list[dict[str, Any]]:
        command = hook_command(python, guard, word, str(policy_path))
        return [
            {
                "matcher": matcher,
                "hooks": [{"type": "command", "command": command, "timeout": timeout_seconds}],
            }
        ]

    content = json.dumps({HOOK_NAME: {PRE: group("pre"), POST: group("post")}}, indent=1).encode()
    sha = sha256_bytes(content)
    record = {
        "schema": INSTALL_SCHEMA,
        "install_id": uuid.uuid4().hex,
        "workspace": ws,
        "hooks": hooks,
        "hooks_sha256": sha,
        "created_agents_dir": True,
        "guard": guard,
        "guard_sha256": guard_sha,
    }
    (state / INSTALL_NAME).write_text(json.dumps(record, indent=1), encoding="utf-8")
    fd = os.open(hooks, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0))
    try:
        os.write(fd, content)
    except BaseException:
        os.close(fd)
        os.unlink(hooks)
        raise
    os.close(fd)
    return sha


def check_work_root(work_root: str) -> str:
    if not os.path.isabs(work_root):
        raise GuardError(f"work root must be absolute: {work_root}")
    wr = os.path.normpath(work_root)
    parts = PurePath(wr).parts
    if tuple(parts[-2:]) != WORK_ROOT_TAIL:
        raise GuardError(f"work root must be <project>/{'/'.join(WORK_ROOT_TAIL)}: {work_root}")
    if names_secrets(wr):
        raise GuardError(f"work root names {SECRETS_NAME}: {work_root}")
    plain_dir(os.path.dirname(wr))
    plain_dir(wr)
    if os.path.normcase(os.path.realpath(wr)) != os.path.normcase(wr):
        raise GuardError(f"work root is reached through a link: {work_root}")
    return wr


def check_child(path: str, parent: str, pattern: re.Pattern[str], what: str) -> str:
    if not os.path.isabs(path):
        raise GuardError(f"{what} must be absolute: {path}")
    full = os.path.normpath(path)
    if os.path.normcase(os.path.dirname(full)) != os.path.normcase(parent):
        raise GuardError(f"{what} must be a direct child of {parent}: {path}")
    if not pattern.fullmatch(os.path.basename(full)):
        raise GuardError(f"{what} name is not a plain job name: {path}")
    return os.path.join(parent, os.path.basename(full))


def positive_int(value: object, what: str) -> int:
    if type(value) is not int or value < 1:
        raise GuardError(f"{what} must be an integer of at least 1")
    return value


def check_install_params(
    timeout_seconds: object,
    matcher: object,
    max_files: object,
    max_bytes: object,
    config_names: object,
) -> tuple[int, str, int, int, list[str]]:
    """The profile values `install` needs; each is required and checked here again (the guard trusts no caller)."""
    timeout = positive_int(timeout_seconds, "hook timeout")
    if (
        not isinstance(matcher, str)
        or not matcher
        or not matcher.isascii()
        or any(ord(c) < 33 or ord(c) == 127 for c in matcher)
    ):
        raise GuardError("hook matcher must be a non-empty printable ASCII string without spaces")
    files, size = (
        positive_int(max_files, "max snapshot files"),
        positive_int(max_bytes, "max snapshot bytes"),
    )
    if (
        not isinstance(config_names, list)
        or not config_names
        or not all(isinstance(n, str) and n and name_problem(n) is None for n in config_names)
    ):
        raise GuardError("agent configuration names must be a non-empty list of plain names")
    folded = [n.casefold() for n in config_names]
    if len(set(folded)) != len(folded) or ".agents" not in folded:
        raise GuardError(
            "agent configuration names must be unique and include .agents (the hooks folder)"
        )
    return timeout, matcher, files, size, list(config_names)


def build_manifest(
    ws: str, max_files: int, max_bytes: int, config_names: list[str]
) -> dict[str, Any]:
    """Every folder and file of the snapshot with its identity; refuses links, multi-link files and special files."""
    folded_config = {n.casefold() for n in config_names}
    dirs = {"": identity(plain_dir(ws))}
    files: dict[str, Any] = {}
    total = 0
    pending = [""]
    while pending:
        rel = pending.pop()
        folder = os.path.join(ws, *rel.split("/")) if rel else ws
        with os.scandir(folder) as it:
            names = sorted(e.name for e in it)
        for name in names:
            child = f"{rel}/{name}" if rel else name
            problem = name_problem(name)
            if problem is None and name.casefold() in folded_config:
                problem = "agent configuration agy could load as a rule, skill, MCP server or hook"
            if problem:
                raise GuardError(f"snapshot entry {safe_text(child)!r} is refused: {problem}")
            path = os.path.join(folder, name)
            st = os.lstat(path)
            if is_link(st):
                raise GuardError(f"snapshot entry {child!r} is a link or reparse point")
            if stat.S_ISDIR(st.st_mode):
                dirs[child] = identity(st)
                pending.append(child)
            elif stat.S_ISREG(st.st_mode):
                if st.st_nlink != 1:
                    raise GuardError(f"snapshot file {child!r} has {st.st_nlink} links")
                total += st.st_size
                if len(files) + 1 > max_files or total > max_bytes:
                    raise GuardError(
                        f"snapshot is over the profile limit ({max_files} files, {max_bytes} bytes): split it"
                    )
                digest = hash_open(path, st)
                if digest is None:
                    raise GuardError(f"snapshot file {child!r} changed while it was hashed")
                files[child] = {"id": identity(st), "size": st.st_size, "sha256": digest}
            else:
                raise GuardError(f"snapshot entry {child!r} is not a regular file or folder")
    return {"schema": MANIFEST_SCHEMA, "workspace": ws, "dirs": dirs, "files": files}


def install_review(
    workspace: str,
    state: str,
    python: str,
    work_root: str,
    *,
    timeout_seconds: object,
    matcher: object,
    max_files: object,
    max_bytes: object,
    config_names: object,
    guard_sha256: str,
) -> dict[str, str]:
    """Validate roots and profile values, snapshot the workspace into a manifest, write policy and hooks.

    Returns the SHA-256 of the hooks file, the policy, the install record and this guard file; verify gets them back.
    Every refusal happens before the state folder exists, except a failure after it (a lost race): that leaves state.
    """
    timeout, matcher_text, files_cap, bytes_cap, names = check_install_params(
        timeout_seconds, matcher, max_files, max_bytes, config_names
    )
    guard = os.path.realpath(__file__)
    if not SHA256_HEX.fullmatch(guard_sha256) or sha256_file(guard) != guard_sha256:
        raise GuardError("the guard file is not the one the launcher pinned (SHA-256 differs)")
    wr = check_work_root(work_root)
    ws = check_child(workspace, wr, JOB_NAME, "workspace")
    if os.path.basename(ws).startswith("_"):
        raise GuardError(f"workspace name is reserved: {workspace}")
    plain_dir(ws)
    results = os.path.join(wr, RESULTS_DIR)
    plain_dir(results)
    st_dir = check_child(state, results, STATE_NAME, "guard state")
    if os.path.lexists(st_dir):
        raise GuardError(f"guard state already exists: {state}")
    problem = hook_command_problem(python, guard, os.path.join(st_dir, POLICY_NAME))
    if problem:
        raise GuardError(problem)
    hooks = os.path.join(ws, *HOOKS_RELATIVE.parts)
    if os.path.lexists(hooks):
        raise GuardError(stale_message(hooks))
    manifest = build_manifest(ws, files_cap, bytes_cap, names)
    os.mkdir(st_dir)  # exclusive: a second install with this state fails here
    st_path = Path(st_dir)
    (st_path / RECEIPTS_NAME).mkdir()
    manifest_bytes = json.dumps(manifest, indent=1, ensure_ascii=False).encode("utf-8")
    (st_path / MANIFEST_NAME).write_bytes(manifest_bytes)
    policy = {
        "workspace": ws,
        "allow_tools": ["read_file"],
        "receipts": str(st_path / RECEIPTS_NAME),
        "manifest": str(st_path / MANIFEST_NAME),
        "manifest_sha256": sha256_bytes(manifest_bytes),
    }
    check_policy(policy)
    policy_path = st_path / POLICY_NAME
    policy_path.write_text(json.dumps(policy, indent=1), encoding="utf-8")
    hooks_sha = write_hooks(ws, st_path, policy_path, timeout, python, matcher_text, guard_sha256)
    return {
        "hooks_sha256": hooks_sha,
        "policy_sha256": sha256_file(policy_path),
        "install_sha256": sha256_file(st_path / INSTALL_NAME),
        "guard_sha256": guard_sha256,
    }


def uninstall(state: Path) -> tuple[bool, str]:
    """Remove the hooks file this install wrote, only if it is still byte-identical; (cleaned, message)."""
    record = load_install(state)
    check_install_paths(state, record)
    hooks = record["hooks"]
    if not os.path.lexists(hooks):
        message, cleaned = "hooks file already absent", True
    else:
        st = os.lstat(hooks)
        if is_link(st) or not stat.S_ISREG(st.st_mode):
            return False, f"left {hooks}: it is no longer a plain file"
        if sha256_bytes(read_bounded(hooks, MAX_STATE_BYTES)) != record["hooks_sha256"]:
            return False, f"left {hooks}: its content is not the file this install wrote"
        os.unlink(hooks)
        message, cleaned = "hooks file removed", True
    if record["created_agents_dir"]:
        with contextlib.suppress(OSError):  # not empty or already gone: someone else's files stay
            os.rmdir(os.path.dirname(hooks))
    return cleaned, message


# --- prompt file --------------------------------------------------------------------------------------------------


def read_prompt(root: str, raw: str) -> str:
    """The text of a launcher prompt file, after it is checked as an object (not by its name); GuardError if refused.

    The file is inside the project root, every folder on the way and the file itself are plain (no link, junction or
    reparse point, no 8.3 short or other alias: the resolved path spells the same components), no `.secrets` component
    before or after resolving, a regular file with one link; the bytes come from the very handle that was checked.
    """
    if not os.path.isabs(root):
        raise GuardError(f"project root must be absolute: {root}")
    if not raw.strip() or "\x00" in raw:
        raise GuardError("Prompt path is empty or has a NUL")
    base = os.path.normpath(root)
    # The spelled components too: Windows would normalise a trailing dot or space away before the checks below.
    if any(
        name_problem(p)
        for p in re.split(r"[\\/]", os.path.splitdrive(raw)[1])
        if p not in ("", ".", "..") and not names_secrets(p)
    ):
        raise GuardError(f"Prompt path has an unsafe component: {safe_text(raw)}")
    full = os.path.normpath(os.path.join(base, raw))
    if not within(os.path.normcase(full), os.path.normcase(base)) or os.path.normcase(
        full
    ) == os.path.normcase(base):
        raise GuardError(f"Prompt is outside the project: {safe_text(raw)}")
    parts = PurePath(os.path.relpath(full, base)).parts
    if names_secrets(os.path.relpath(full, base)):
        raise GuardError(f"Prompt is in a {SECRETS_NAME} folder: {safe_text(raw)}")
    if any(name_problem(p) for p in parts):
        raise GuardError(f"Prompt path has an unsafe component: {safe_text(raw)}")
    cur = base
    for i, part in enumerate(parts):
        cur = os.path.join(cur, part)
        try:
            st = os.lstat(cur)
        except OSError as exc:
            raise GuardError(f"Prompt cannot be checked: {type(exc).__name__}") from exc
        if is_link(st):
            raise GuardError(f"Prompt path goes through a link or junction: {part}")
        if i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode):
            raise GuardError(f"Prompt path component is not a folder: {part}")
    real_root = os.path.realpath(base)
    real = os.path.realpath(full)
    if names_secrets(real):
        raise GuardError(f"Prompt resolves into a {SECRETS_NAME} folder: {safe_text(raw)}")
    if not within(os.path.normcase(real), os.path.normcase(real_root)):
        raise GuardError(f"Prompt is outside the project once resolved: {safe_text(raw)}")
    real_parts = PurePath(os.path.relpath(real, real_root)).parts
    if [p.casefold() for p in real_parts] != [p.casefold() for p in parts]:
        raise GuardError(f"Prompt path is an alias of another path (short name?): {safe_text(raw)}")
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise GuardError(f"Prompt is not a regular file with one link: {safe_text(raw)}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(full, flags)
    try:
        opened = os.fstat(fd)
        if (
            not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
            or identity(opened) != identity(st)
        ):
            raise GuardError(f"Prompt changed while it was opened: {safe_text(raw)}")
        chunks = []
        size = 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_HOOK_INPUT_BYTES:
                raise GuardError(f"Prompt is larger than {MAX_HOOK_INPUT_BYTES} bytes")
            chunks.append(chunk)
    finally:
        os.close(fd)
    try:
        return decode_text(b"".join(chunks))
    except UnicodeError as exc:
        raise GuardError("Prompt is not valid UTF-8 or UTF-16 text") from exc


def argv_prompt(root: str, raw: str) -> str:
    """The prompt text for agy's command line: ASCII only (the argv hop is an ANSI code page; decision 713, P7).

    Quoted words in another language belong in a snapshot file (read through read_file as UTF-8), not in the prompt.
    """
    text = read_prompt(root, raw)
    if not text.isascii():
        raise GuardError(
            "Prompt is not ASCII: the command line would be re-encoded; put non-English text in the snapshot brief"
        )
    # protocol-bound: a NUL ends a Win32 command line early; ESC and a bare CR reach agy as terminal controls.
    # Only tab and line breaks ("\n", "\r\n") pass.
    if any((ord(c) < 32 and c not in "\n\t") or ord(c) == 127 for c in text.replace("\r\n", "\n")):
        raise GuardError("Prompt has an ASCII control character other than tab and line breaks")
    return text


# --- verify -------------------------------------------------------------------------------------------------------


def parse_stream(
    text: str, *, problem_tools: set[str] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Return (tool steps, result objects, problems) of agy `--output-format stream-json` output."""
    steps: dict[tuple[str, int], dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    problems: list[str] = []
    conversations: set[str] = set()

    def mark_tool_problem(update: object, *related: object) -> None:
        if problem_tools is None or not isinstance(update, dict):
            return
        info = update.get("tool_info")
        names = (update.get("tool_name"), info.get("name") if isinstance(info, dict) else None)
        problem_tools.update(name for name in (*names, *related) if isinstance(name, str))

    # protocol-bound: the stream is newline-delimited JSON. Only "\n" ends a line (a trailing "\r" is tolerated by
    # strict_json whitespace); str.splitlines would also cut at U+2028, U+2029 and U+0085 inside a JSON string.
    for number, line in enumerate(text.split("\n"), 1):
        line = line.removesuffix("\r")
        if not line.strip():
            continue
        try:
            event = strict_json(line, MAX_STREAM_BYTES)
        except (ValueError, RecursionError):
            problems.append(f"stream line {number} is not strict JSON")
            continue
        if not isinstance(event, dict) or event.get("event") not in STREAM_EVENTS:
            problems.append(f"stream line {number} is not a recognised event")
            continue
        if event["event"] == "init":
            if not isinstance(event.get("conversation_id"), str):
                problems.append(f"stream line {number}: init without a conversation id")
            else:
                conversations.add(event["conversation_id"])
            continue
        if event["event"] == "result":
            result = event.get("result")
            if not isinstance(result, dict) or not isinstance(result.get("conversation_id"), str):
                problems.append(
                    f"stream line {number}: result without an object or conversation id"
                )
                result = result if isinstance(result, dict) else {}
            else:
                conversations.add(result["conversation_id"])
            results.append(result)
            continue
        u = event.get("step_update")
        if (
            not isinstance(u, dict)
            or not isinstance(u.get("conversation_id"), str)
            or not is_index(u.get("step_index"))
            or not isinstance(u.get("step_type"), str)
        ):
            problems.append(f"stream line {number}: malformed step update")
            mark_tool_problem(u)
            continue
        conversations.add(u["conversation_id"])
        if u["step_type"] in OTHER_STEP_TYPES:
            # B4: a non-tool step must not carry tool fields; agy could otherwise report a command under such a type.
            if any(u.get(k) is not None for k in ("tool_name", "tool_info")):
                problems.append(
                    f"stream line {number}: a {u['step_type']} step carries tool fields"
                )
                mark_tool_problem(u)
            continue
        if u["step_type"] != "tool":
            problems.append(f"stream line {number}: unrecognised step type {u['step_type']!r}")
            mark_tool_problem(u)
            continue
        info, name, state = u.get("tool_info"), u.get("tool_name"), u.get("state")
        if not (
            isinstance(info, dict)
            and isinstance(name, str)
            and info.get("name") == name
            and isinstance(info.get("parameters"), dict)
            and state in TOOL_STATES
        ):
            problems.append(f"stream line {number}: malformed tool step")
            mark_tool_problem(u)
            continue
        key = (u["conversation_id"], u["step_index"])
        seen = steps.get(key)
        if seen is None:
            steps[key] = {
                "conversation_id": key[0],
                "index": key[1],
                "tool": name,
                "args": info["parameters"],
                "state": state,
            }
        elif seen["tool"] != name or not stream_args_match(info["parameters"], seen["args"]):
            problems.append(f"tool step {key[1]} changes its tool or arguments")
            mark_tool_problem(u, seen["tool"])
            continue
        elif seen["state"] != "ACTIVE":
            problems.append(f"tool step {key[1]} is updated after it finished")
            mark_tool_problem(u)
            continue
        else:
            seen["state"] = state
        if state == "ERROR" and "error" in info:
            steps[key]["error"] = info["error"]
    if len(conversations) > 1:
        problems.append(f"the stream names {len(conversations)} conversations")
    return list(steps.values()), results, problems


def stream_value_matches(
    streamed: object, receipt: object, stream_value: tuple[int, str] | None
) -> bool:
    """Whether one streamed argument value is the receipt value. Equal values match. agy 1.5.18 also cuts a long
    string to `limit` characters and appends `marker` (the profile's `stream_value_limit` and
    `stream_truncation_marker`): such a cut matches only a string receipt value longer than the limit whose first
    `limit` characters are the streamed head. Any other shape (another cut length, another type, no marker on a longer
    value, a marker on a short one) is a mismatch; `None` means no cut is measured, so only equality matches. The cut
    unit is Python characters; a cut in another unit (non-ASCII text) is unmeasured and fails closed."""
    if type(streamed) is type(receipt) and streamed == receipt:
        return True
    if stream_value is None or type(streamed) is not str or type(receipt) is not str:
        return False
    limit, marker = stream_value
    return len(receipt) > limit and streamed == receipt[:limit] + marker


def stream_args_match(
    stream_args: object,
    receipt_args: object,
    omitted: Collection[str] | None = frozenset(),
    stream_value: tuple[int, str] | None = None,
) -> bool:
    """Whether agy's streamed arguments describe the call the guard decided on.

    The receipt holds the full hook arguments; some agy builds stream only a subset (measured on 1.5.18: write_file
    drops Content and Overwrite, run_command drops WaitMsBeforeAsync and toolSummary) and cut long strings (see
    `stream_value_matches`). `omitted` names the receipt keys the stream may leave out (a profile value). Every
    streamed key must be a receipt key with a matching value, and every receipt key absent from the stream must be
    listed. `None` means the omitted set is unmeasured (a probe record run, where the guard denies the call): then
    only the streamed keys are compared."""
    if not isinstance(stream_args, dict) or not isinstance(receipt_args, dict):
        return False
    for key, value in stream_args.items():
        if key not in receipt_args or not stream_value_matches(
            value, receipt_args[key], stream_value
        ):
            return False
    if omitted is None:
        return True
    return all(key in stream_args or key in omitted for key in receipt_args)


def bind(
    steps: list[dict[str, Any]],
    records: list[dict[str, Any]],
    install_id: str,
    omitted: Mapping[str, Collection[str] | None] | None = None,
    stream_value: tuple[int, str] | None = None,
) -> list[str]:
    """Bind each stream tool step one-to-one to its PreToolUse receipt and each executed call to its PostToolUse.
    `omitted` maps a tool to the receipt keys its stream steps may leave out; the review profile measured none
    (read_file streams every key), so the default compares exactly. `stream_value` is the (limit, marker) of a
    measured string cut (`stream_value_matches`); `verify` passes none, so a review string over the cut limit fails
    to bind (fail closed, a recorded residual)."""
    reasons: list[str] = []
    pres = [r for r in records if r["event"] == PRE]
    posts = [r for r in records if r["event"] == POST]
    if any(r["install_id"] not in (None, install_id) for r in records) or any(
        r["install_id"] is None for r in posts
    ):
        reasons.append("a receipt from another install")
    denied = [r for r in pres if r["decision"] != "allow"]
    if denied:
        shown = "; ".join(f"{r['tool']}: {r['reason']}" for r in denied[:5])
        reasons.append(f"the guard denied {len(denied)} tool call(s): {shown}")
    step_of = {(s["conversation_id"], s["index"]): s for s in steps}
    pre_of: dict[tuple[str, int], dict[str, Any]] = {}
    pre_by_call: dict[str, dict[str, Any]] = {}
    for r in pres:
        if r["conversation_id"] is None or r["step"] is None:
            continue  # a deny of malformed input, already reported above
        key = (r["conversation_id"], r["step"])
        if key in pre_of:
            reasons.append(f"step {r['step']} has two guard receipts")
            continue
        pre_of[key] = r
        if r["call_id"] is not None:
            if r["call_id"] in pre_by_call:
                reasons.append(f"tool call id {r['call_id']} has two guard receipts")
            pre_by_call[r["call_id"]] = r
        s = step_of.get(key)
        if s is None:
            reasons.append(
                f"a guard receipt for step {r['step']} ({r['tool']}) has no step in agy's stream"
            )
        elif s["tool"] != r["tool"] or not stream_args_match(
            s["args"], r["args"], (omitted or {}).get(s["tool"], frozenset()), stream_value
        ):
            reasons.append(
                f"tool step {s['index']}: agy recorded another call than the guard decided"
            )
    for key, s in step_of.items():
        receipt = pre_of.get(key)
        if receipt is None:
            reasons.append(
                f"tool step {s['index']} ({s['tool']}) has no guard receipt: the hook did not run"
            )
        elif s["state"] == "ACTIVE":
            reasons.append(f"tool step {s['index']} ({s['tool']}) never finished")
        elif s["state"] == "DONE" and receipt["decision"] != "allow":
            reasons.append(
                f"tool step {s['index']} ({s['tool']}) ran although the guard denied it (fail open)"
            )
        elif s["state"] == "ERROR" and receipt["decision"] == "allow":
            # B5: an allowed read that failed left the reply resting on a file the model never saw.
            reasons.append(f"tool step {s['index']} ({s['tool']}) was allowed but ended in ERROR")
    posted: set[str] = set()
    for p in posts:
        if p["call_id"] in posted:
            reasons.append(f"tool call id {p['call_id']} has two PostToolUse receipts")
            continue
        posted.add(p["call_id"])
        matched = pre_by_call.get(p["call_id"])
        if (
            matched is None
            or matched["decision"] != "allow"
            or (matched["conversation_id"], matched["tool"], matched["args"])
            != (p["conversation_id"], p["tool"], p["args"])
            or p["step"] not in (None, matched["step"])
        ):
            reasons.append(
                f"tool call {p['tool']} ran without a matching allow from the guard (fail open)"
            )
        elif p["check"] != "ok":
            reasons.append(f"tool step {matched['step']}: {p['check']}")
    for key, r in pre_of.items():
        s = step_of.get(key)
        if s and s["state"] == "DONE" and r["decision"] == "allow" and r["call_id"] not in posted:
            reasons.append(
                f"tool step {s['index']} ({s['tool']}) ran but has no PostToolUse receipt"
            )
    return reasons


def snapshot_drift(
    policy: dict[str, Any], record: dict[str, Any], limits: tuple[int, int, list[str]]
) -> list[str]:
    """Reasons the snapshot differs from its manifest after the run (only the installed hooks may be new)."""
    max_files, max_bytes, config_names = limits
    # The hooks folder now exists: it is the one configuration entry that may be new, and its hooks file adds one file.
    names = [n for n in config_names if n.casefold() != HOOKS_RELATIVE.parts[0].casefold()]
    try:
        before = load_manifest(policy)
        # The caps only keep the re-scan bounded; growth is caught by the comparison below, so they carry the hooks file.
        after = build_manifest(
            policy["workspace"], max_files + 1, max_bytes + MAX_HOOK_INPUT_BYTES, names
        )
    except (OSError, ValueError) as exc:
        return [f"the snapshot cannot be re-checked after the run: {exc}"]
    hooks_rel = "/".join(HOOKS_RELATIVE.parts)
    after["files"].pop(hooks_rel, None)
    if record["created_agents_dir"]:
        after["dirs"].pop(HOOKS_RELATIVE.parts[0], None)
    reasons = []
    for kind in ("dirs", "files"):
        changed = sorted(
            k
            for k in set(before[kind]) | set(after[kind])
            if before[kind].get(k) != after[kind].get(k)
        )
        if changed:
            reasons.append(f"the snapshot {kind} changed during the run: {changed[:5]}")
    return reasons


def pin_problems(state: Path, record: dict[str, Any], pins: dict[str, str]) -> list[str]:
    """B9/N5: the policy, the install record and the guard file are byte-unchanged since install."""
    reasons = []
    for label, path, want in (
        ("policy", state / POLICY_NAME, pins["policy_sha256"]),
        ("install record", state / INSTALL_NAME, pins["install_sha256"]),
        ("guard file", Path(record["guard"]), pins["guard_sha256"]),
    ):
        try:
            if sha256_file(path) != want:
                reasons.append(f"the {label} changed after install")
        except (OSError, ValueError):
            reasons.append(f"the {label} cannot be read for the pin check")
    if record["guard_sha256"] != pins["guard_sha256"]:
        reasons.append("the install record names another guard file hash than the launcher pinned")
    return reasons


def verify(
    stream_text: str,
    receipts: Path,
    hooks_file: Path,
    hooks_sha: str,
    stderr_text: str,
    exit_code: int,
    *,
    pins: dict[str, str],
    limits: tuple[int, int, list[str]],
) -> tuple[dict[str, Any] | None, list[str]]:
    """Return (the final result object or None, the reasons the run is INCOMPLETE; empty means complete)."""
    reasons: list[str] = []
    steps, results, problems = parse_stream(stream_text)
    reasons += problems
    result = results[-1] if results else None
    if exit_code != 0:
        reasons.append(f"exit code {exit_code}")
    if len(results) != 1:
        reasons.append(f"{len(results)} result events (expected 1)")
    if result is not None:
        if result.get("status") != "SUCCESS":
            reasons.append(f"status {result.get('status')}")
        response = result.get("response")
        if not isinstance(response, str) or not response.strip():
            reasons.append("empty reply (the response is not a nonblank string)")
        # B6: a denial agy made itself (before any hook ran) leaves no receipt, so the result's own list is checked.
        denied_actions = result.get("denied_actions")
        # Any entry is a denial record, whatever it holds ([{}], [0], [None] are not "no denial").
        if denied_actions is not None and (
            not isinstance(denied_actions, list) or len(denied_actions) > 0
        ):
            reasons.append("agy reported a denied action in its result")
    if (
        "partial output" in stderr_text.casefold()
    ):  # protocol-bound: the agy stderr notice of a cut reply
        reasons.append("partial output reported")
    state = receipts.parent
    try:
        record = load_install(state)
        policy = load_policy(state / POLICY_NAME)
    except (OSError, ValueError) as exc:
        return result, [*reasons, f"the guard state cannot be read: {exc}"]
    if not same_path(os.fspath(hooks_file), record["hooks"]) or hooks_sha != record["hooks_sha256"]:
        reasons.append("the verify arguments do not match the install record")
    reasons += pin_problems(state, record, pins)
    try:
        st = os.lstat(hooks_file)
        if is_link(st) or not stat.S_ISREG(st.st_mode):
            reasons.append("the hooks file is replaced by a link or a folder")
        elif sha256_file(hooks_file) != record["hooks_sha256"]:
            reasons.append("the hooks file changed during the run")
    except (OSError, ValueError):
        reasons.append("the hooks file is missing")
    reasons += snapshot_drift(policy, record, limits)
    records, receipt_problems = load_receipts(receipts)
    reasons += receipt_problems
    reasons += bind(steps, records, record["install_id"])
    return result, [safe_text(r) for r in reasons]


# --- command line -------------------------------------------------------------------------------------------------


def hook_main(event: str, argv: list[str]) -> int:
    """The hook path: no argparse (its errors exit 2 with usage text, which agy reads as a failed hook anyway)."""
    data = sys.stdin.buffer.read(MAX_HOOK_INPUT_BYTES + 1)
    if event == "pre":
        if len(argv) != 1:
            reply = {"decision": "deny", "reason": "agy_review_guard: bad hook command line"}
        else:
            reply = run_pre(Path(argv[0]), data)
        try:
            sys.stdout.write(json.dumps(reply))
            sys.stdout.flush()
        except BaseException:
            os._exit(3)
    elif len(argv) == 1:
        run_post(Path(argv[0]), data)
    return 0


def result_target(result_out: str, complete: bool) -> Path:
    """B10: `<JobId>.json` exists only for a COMPLETE run; an INCOMPLETE one writes `<JobId>.incomplete.json`.

    A JobId that would make either name equal to another job's file is refused here too (direct `verify` calls),
    not only by the launcher's existing-name check.
    """
    path = Path(result_out)
    if path.stem.casefold().endswith(RESULT_NAME_CLASHES):
        raise GuardError(f"JobId {path.stem!r} ends in a suffix of another job's result file name")
    return path if complete else path.with_name(path.stem + ".incomplete" + path.suffix)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ins = sub.add_parser(
        "install",
        help="snapshot-review install: manifest, policy, hooks file; print the pins as JSON",
    )
    ins.add_argument("--work-root", required=True, help="<project>/.tmp/agy-work")
    ins.add_argument(
        "--workspace", required=True, help="the snapshot folder, a direct child of the work root"
    )
    ins.add_argument(
        "--state", required=True, help="a new <work root>/_results/<JobId>.guard folder"
    )
    ins.add_argument("--timeout-seconds", type=int, required=True)
    ins.add_argument("--matcher", required=True, help="the hook matcher of the measured build")
    ins.add_argument("--max-files", type=int, required=True)
    ins.add_argument("--max-bytes", type=int, required=True)
    ins.add_argument(
        "--config-name",
        action="append",
        required=True,
        help="an agent configuration entry name; repeat",
    )
    ins.add_argument(
        "--guard-sha256", required=True, help="the SHA-256 the launcher computed for this file"
    )
    pro = sub.add_parser(
        "prompt",
        help="check a launcher prompt file; print its ASCII text as JSON; exit 2 when refused",
    )
    pro.add_argument("--root", required=True, help="the project root")
    pro.add_argument("--path", required=True, help="the prompt file, relative to the root")
    uni = sub.add_parser(
        "uninstall", help="remove the hooks file this install wrote; exit 2 when it is left"
    )
    uni.add_argument("--state", required=True)
    ver = sub.add_parser(
        "verify", help="print a JSON verdict on a finished run; exit 2 when it is INCOMPLETE"
    )
    for flag in (
        "stream",
        "state",
        "workspace",
        "hooks-sha",
        "policy-sha",
        "install-sha",
        "guard-sha",
        "stderr",
    ):
        ver.add_argument(f"--{flag}", required=True)
    ver.add_argument("--max-files", type=int, required=True)
    ver.add_argument("--max-bytes", type=int, required=True)
    ver.add_argument("--config-name", action="append", required=True)
    ver.add_argument(
        "--binary-sha256", required=True, help="the SHA-256 of the agy binary the launcher ran"
    )
    ver.add_argument("--build-status", required=True, choices=("probed", "unprobed"))
    ver.add_argument("--exit-code", type=int, required=True)
    ver.add_argument(
        "--result-out",
        required=True,
        help="<JobId>.json; an INCOMPLETE run writes <JobId>.incomplete.json",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] in (["pre"], ["post"]):
        return hook_main(argv[0], argv[1:])
    a = build_parser().parse_args(argv)
    try:
        if a.cmd == "install":
            pins = install_review(
                a.workspace,
                a.state,
                sys.executable,
                a.work_root,
                timeout_seconds=a.timeout_seconds,
                matcher=a.matcher,
                max_files=a.max_files,
                max_bytes=a.max_bytes,
                config_names=list(a.config_name),
                guard_sha256=a.guard_sha256,
            )
            print(json.dumps(pins))
            return 0
        if a.cmd == "prompt":
            print(json.dumps({"text": argv_prompt(a.root, a.path)}))
            return 0
        if a.cmd == "uninstall":
            cleaned, message = uninstall(Path(a.state))
            print(json.dumps({"cleaned": cleaned, "message": safe_text(message)}))
            return 0 if cleaned else 2
        result_target(a.result_out, True)  # refuse a clashing JobId before any work
        texts, reasons = [], []
        for path, what in ((a.stream, "stream"), (a.stderr, "stderr")):
            try:
                texts.append(decode_text(read_bounded(path, MAX_STREAM_BYTES)))
            except (OSError, ValueError) as exc:
                texts.append("")
                reasons.append(
                    f"the {what} file is unreadable or not decodable: {type(exc).__name__}"
                )
        pins_in = {
            "policy_sha256": a.policy_sha,
            "install_sha256": a.install_sha,
            "guard_sha256": a.guard_sha,
        }
        if not all(
            SHA256_HEX.fullmatch(v) for v in (*pins_in.values(), a.hooks_sha, a.binary_sha256)
        ):
            raise GuardError("every pinned hash must be a lower-case SHA-256 hex digest")
        names = list(a.config_name)
        hooks = Path(os.path.normpath(os.path.abspath(a.workspace))) / HOOKS_RELATIVE
        result, found = verify(
            texts[0],
            Path(a.state) / RECEIPTS_NAME,
            hooks,
            a.hooks_sha,
            texts[1],
            a.exit_code,
            pins=pins_in,
            limits=(
                positive_int(a.max_files, "max files"),
                positive_int(a.max_bytes, "max bytes"),
                names,
            ),
        )
        reasons += found
        complete = not reasons
        result_target(a.result_out, complete).write_text(
            json.dumps(result if result is not None else {}, ensure_ascii=False), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "complete": complete,
                    "reasons": reasons,
                    "binary_sha256": a.binary_sha256,
                    "build_status": a.build_status,
                }
            )
        )
        return 0 if complete else 2
    except (GuardError, OSError, ValueError, MemoryError) as exc:
        print(
            json.dumps({"complete": False, "reasons": [safe_text(f"{type(exc).__name__}: {exc}")]})
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
