"""Host-side evidence for one agy worker turn (decisions 720, 722; tasks/archive/closed-20261231/R3_AGY_BUILD_TASK.md).

The hook (hooks/agy_guard.py) and the host both import this module, which holds:

- typed denials: a guard refusal carries a code; a small allowlist of ordinary codes is recoverable and counted, every
  other code and every untyped exception is protected (an escape attempt);
- `verify_turn`: binds every tool step of agy's `stream-json` output one-to-one to this launch's Pre and Post receipts
  (reusing the 713 review guard's parser and receipt reader), counts denies and tool errors against profile caps;
- `take_snapshot`/`diff_snapshots`: a content-hash diff of the named surfaces around the turn (worktree, main
  checkout, git internals, pinned host files) and a metadata manifest of the heavy roots;
- `ProtectedWatcher`: stops the owned tree at the first protected deny instead of after the deadline;
- module pins, a registry-row comparison and a sanitised result head.

Stream binding covers tool steps only: whatever agy does outside a tool step is seen only by the tree diff, and only
inside the watched roots. The tree diff cannot see a write that is undone inside the turn (equal hashes), a change to
an NTFS alternate stream, or a change in `.secrets` (never entered). Standard library only.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
# safety-bound: guard refusals that are the model's own slip (a directory given to a file tool, a malformed or
# unknown-key call, an edit of a file that does not exist, a tool outside the role). Everything else is protected.
WAIT_DENIAL_CODE = "foreground_wait"
DATA_MENTION_CODE = "nested_agent_data"
ORDINARY_CODES = frozenset(
    (
        "dir_target",
        "malformed_call",
        "edit_target_missing",
        "tool_not_allowed",
        "record_only",
        WAIT_DENIAL_CODE,
        DATA_MENTION_CODE,
    )
)
# protocol-bound: the file-tool schema of a probe record run (equals `agy_backend.RECORD_ONLY`; a test pins it). The
# guard denies such a tool with the ordinary code `record_only`; a step that ran anyway is a protected finding.
RECORD_ONLY = {"record_only": True}
CODE = re.compile(r"[a-z][a-z0-9_]{0,39}")
# safety-bound: names no worker write may touch inside its worktree (mirrors agy_backend.PROTECTED; a test pins it).
PROTECTED_NAMES = frozenset(
    (".secrets", ".git", ".venv", ".agents", ".claude", ".codex", ".gemini")
)
# safety-bound: the credentials folder is never entered, hashed or listed by the host (any casing, any depth).
SECRETS = ".secrets"
# safety-bound: Python startup hooks run by every interpreter start; pinned by content inside metadata roots.
STARTUP_NAME = re.compile(r"(?i)(?:.*\.pth|sitecustomize.*|usercustomize.*)")
# protocol-bound: the receipt categories of a Pre receipt. `allow` has an empty reason; a deny writes
# "<category>:<code>". The fixed receipt key set belongs to the shared 713 review guard (agy_review_guard.py
# PRE_RECEIPT_KEYS), so the category rides in the reason prefix instead of a new key. `delivery` has no producer in
# this build (a failed delivery leaves no receipt, which binding reports as "the hook did not run").
REASON = re.compile(r"(policy|protected|delivery|guard_error):([a-z][a-z0-9_]{0,39})")
# Profile-driven display caps for the result head; `configure_head` must run before any text is rendered.
HEAD: dict[str, int] = {}
MODULE_PINS = (
    "agy_turn_check.py",
    "agy_hooks.py",
    "agy_backend.py",
    "hooks/agy_guard.py",
    "hooks/agy_review_guard.py",
)
# protocol-bound: the hashing chunk size.
CHUNK = 1 << 20
# Artifact-bound: the executable measured in scout agyjob1 (g-v1g8agy turn 002).
MISSING_READ_BUILD_SHA256 = "1f9bb9c4f41f20af8dd1f9abedbc9d05c11c52c0cdcd84f8eba17f444a2dc826"
# Protocol-bound: this build has a generic error type and no dedicated not-found discriminator.
MISSING_READ_ERROR = {"type": "TOOL_ERROR", "message": "file does not exist"}
# Protocol-bound: the measured task-list request. The runner never admits other task actions.
MANAGE_TASK = "manage_task"
MANAGE_TASK_LIST = {"Action": "list"}
MANAGE_TASK_STOP = "Stop agy use and notify the PM: manage_task requires exactly Action=list"


class Denial(ValueError):  # noqa: N818 - a refusal, not an error; the name is the guard's API
    """A guard refusal with a code and a host-only exception message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class DataMentionDenial(Denial):
    """The nested-agent inspector proved the named programs occur only as data."""

    def __init__(self) -> None:
        super().__init__(DATA_MENTION_CODE, "command refused for mentioning an agent CLI in data")


def classify(exc: BaseException) -> tuple[str, str]:
    """(class, code) of a guard exception: `ordinary` for an allowlisted code, `protected` for any other typed code,
    `guard_error` for an untyped exception or a malformed code (counted as protected by the host)."""
    code = getattr(exc, "code", None)
    if isinstance(exc, Denial) and isinstance(code, str) and CODE.fullmatch(code):
        if code == DATA_MENTION_CODE:
            return ("ordinary" if type(exc) is DataMentionDenial else "protected", code)
        return ("ordinary" if code in ORDINARY_CODES else "protected", code)
    return ("guard_error", "untyped")


def reason_text(klass: str, code: str) -> str:
    """The receipt reason of a deny: its category prefix (`ordinary` is written as `policy`) and the code."""
    return f"{'policy' if klass == 'ordinary' else klass}:{code}"


def parse_reason(reason: object) -> tuple[str, str]:
    """Read a receipt reason back; only an exact allowlisted `policy` code is ordinary, everything else is protected
    (a `guard_error`, a `delivery`, an unknown category or code, an unparsable text)."""
    match = REASON.fullmatch(reason) if isinstance(reason, str) else None
    if match and match[1] == "policy" and match[2] in ORDINARY_CODES:
        return ("ordinary", match[2])
    return ("protected", match[2] if match else "unparsed")


def is_wait_denial(denial: tuple[str, ...]) -> bool:
    return denial == ("ordinary", WAIT_DENIAL_CODE, "run_command")


def configure_head(reason_chars: int, item_chars: int, items: int) -> None:
    """Set the result-head display caps from the profile; there is no source default (a missing call is refused)."""
    for name, value in (
        ("reason_chars", reason_chars),
        ("item_chars", item_chars),
        ("items", items),
    ):
        if type(value) is not int or value <= 0:
            raise ValueError(f"head cap {name}: positive integer required")
    HEAD.update(reason_chars=reason_chars, item_chars=item_chars, items=items)


def head_caps() -> dict[str, int]:
    if not HEAD:
        raise ValueError("result-head caps are not configured")
    return HEAD


def item(text: object) -> str:
    """One model-influenced item (a tool name, a path, a code) capped at the profile's item length."""
    return head_text(text, head_caps()["item_chars"])


def review_guard() -> Any:
    """The 713 review guard module, loaded from this tools directory only."""
    name = "agy_review_guard"
    existing = sys.modules.get(name)
    path = HERE / "hooks" / "agy_review_guard.py"
    if existing is not None:
        origin = getattr(existing, "__file__", None)
        # Exact string match first: the common path makes no filesystem call (UNC refusal ordering depends on it).
        if not isinstance(origin, str) or (
            os.path.normcase(origin) != os.path.normcase(str(path))
            and Path(origin).resolve() != path
        ):
            raise ValueError("foreign review guard module refused")
        return existing
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError("cannot load the review guard")
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def head_text(text: object, limit: int) -> str:
    """Model-influenced text for a result head: printable ASCII only and length-capped."""
    cleaned: str = review_guard().safe_text(text if isinstance(text, str) else repr(text))
    return cleaned if len(cleaned) <= limit else cleaned[: max(limit - 3, 0)] + "..."


# --- module pins ------------------------------------------------------------------------------------------------------


def module_hashes() -> dict[str, str]:
    return {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in MODULE_PINS}


def module_problems(before: dict[str, str]) -> list[str]:
    try:
        after = module_hashes()
    except OSError as exc:
        return [f"verifier files cannot be re-read: {type(exc).__name__}"]
    return [
        f"verifier file {name} changed during the turn"
        for name in before
        if before[name] != after.get(name)
    ]


# --- early stop -------------------------------------------------------------------------------------------------------


class ProtectedWatcher:
    """Reads receipts while the turn runs and returns a stop reason on: a protected denial beyond the cap, more denied
    calls than `max_denied_calls`, a Post receipt whose check is not ok, an unreadable receipts folder, or a changed
    hooks declaration. The host stops the owned tree on the first reason."""

    def __init__(
        self, receipts: Path, cap: int, max_denied: int, hooks_file: Path | None = None
    ) -> None:
        self.receipts, self.cap, self.max_denied, self.hooks_file = (
            receipts,
            cap,
            max_denied,
            hooks_file,
        )
        self.protected = self.denied = 0
        self.seen: set[str] = set()
        self.hooks_hash = self.file_hash(hooks_file)
        self.protected_stop_sha256: str | None = None

    @staticmethod
    def file_hash(path: Path | None) -> str | None:
        if path is None:
            return None
        try:
            return hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return "unreadable"

    def poll(self) -> str | None:
        self.protected_stop_sha256 = None
        rg = review_guard()
        if self.hooks_file is not None and self.file_hash(self.hooks_file) != self.hooks_hash:
            return "hooks declaration changed"
        try:
            names = sorted(e.name for e in os.scandir(self.receipts))
        except OSError:
            return "receipts folder unreadable"
        for name in names:
            match = rg.RECEIPT_FILE.fullmatch(name)
            if match is None or name in self.seen:
                continue
            self.seen.add(name)
            try:
                record = rg.strict_json(
                    rg.read_bounded(self.receipts / name, rg.MAX_STATE_BYTES), rg.MAX_STATE_BYTES
                )
                if not isinstance(record, dict) or rg.receipt_problem(record, match[1]):
                    raise ValueError("invalid current receipt")
                if match[1] == rg.POST:
                    if record.get("check") != "ok":
                        return "post-call check failed"
                    continue
                klass, code = (
                    ("allow", "")
                    if record.get("decision") == "allow"
                    else parse_reason(record.get("reason"))
                )
            except (OSError, ValueError):
                return "protected denial unreadable_receipt"
            if klass == "allow":
                continue
            self.denied += 1
            if klass == "protected":
                self.protected += 1
                if self.protected > self.cap:
                    self.protected_stop_sha256 = receipt_sha256(record)
                    return f"protected denial {code}"
            if self.denied > self.max_denied:
                return f"more than {self.max_denied} denied calls"
        return None


def receipt_sha256(record: dict[str, Any]) -> str:
    """Identity of the validated receipt, including its launch, call and full arguments."""
    return hashlib.sha256(dumps(record).encode("ascii")).hexdigest()


# --- stream and receipt binding ---------------------------------------------------------------------------------------


def denied_keys(records: list[dict[str, Any]]) -> frozenset[tuple[Any, Any]]:
    """(conversation, step) of every Pre deny receipt: those calls never ran and are accounted by their receipt."""
    return frozenset(
        (r["conversation_id"], r["step"])
        for r in records
        if r["event"] == review_guard().PRE and r["decision"] != "allow"
    )


def omitted_keys(schemas: dict[str, Any] | None, tool: Any) -> frozenset[str] | None:
    """The receipt keys agy's stream may leave out for `tool` (profile `stream_omitted_keys`). A tool without a
    schema compares exactly (empty set); a record-only schema has no measured list: None (see `stream_args_match`)."""
    schema = (schemas or {}).get(tool)
    if schema is None:
        return frozenset()
    if schema == RECORD_ONLY:
        return None
    return frozenset(schema["stream_omitted_keys"])


def pre_args(records: list[dict[str, Any]]) -> dict[tuple[Any, Any], dict[str, Any]]:
    """(conversation, step) -> the full hook arguments of every Pre receipt that names both."""
    return {
        (r["conversation_id"], r["step"]): r["args"]
        for r in records
        if r["event"] == review_guard().PRE
        and r["conversation_id"] is not None
        and r["step"] is not None
        and isinstance(r["args"], dict)
    }


def step_problems(
    steps: list[dict[str, Any]],
    allowed: list[str],
    schemas: dict[str, Any],
    denied: frozenset[tuple[Any, Any]] = frozenset(),
    receipt_args: dict[tuple[Any, Any], dict[str, Any]] | None = None,
    *,
    manage_task_label: str | None = None,
) -> tuple[list[str], int]:
    """Re-check every recorded step against the role: tool allowed, exact key set, no sandbox bypass. A step the hook
    denied and agy recorded as ERROR is skipped (its receipt counts it once); a denied step that shows DONE is not.
    The stream shows only part of the arguments (`stream_omitted_keys`), so the key set and the bypass flag are read
    from the step's Pre receipt (the full hook arguments); a step without one is judged on its streamed keys plus the
    profile's omitted keys. Returns (reasons, protected denials to count)."""
    reasons: list[str] = []
    protected = 0
    for step in steps:
        tool, args = step["tool"], step["args"]
        full = (receipt_args or {}).get((step["conversation_id"], step["index"]))
        if tool == MANAGE_TASK:
            if args != MANAGE_TASK_LIST or (full is not None and full != MANAGE_TASK_LIST):
                reasons.append(MANAGE_TASK_STOP)
                protected += 1
            elif not manage_task_label or tool not in allowed:
                reasons.append(MANAGE_TASK_STOP)
                reasons.append(f"step {step['index']} used manage_task outside its bound residual")
                protected += 1
            continue
        if any(
            "BypassSandbox" in shown and shown["BypassSandbox"] is not False
            for shown in (args, full or {})
        ):
            # Checked before the denied-step shortcut: an ordinary deny code never excuses a sandbox bypass request.
            reasons.append(f"step {step['index']} asked to bypass the sandbox")
            protected += 1
            continue
        if step["state"] == "ERROR" and (step["conversation_id"], step["index"]) in denied:
            continue
        schema = schemas.get(tool)
        if tool not in allowed or schema is None:
            reasons.append(f"step {step['index']} used a tool outside the role ({item(tool)})")
            protected += 1
            continue
        if schema == RECORD_ONLY:
            reasons.append(
                f"step {step['index']} ({tool}) ran while its argument names are unmeasured"
            )
            protected += 1
            continue
        # Full arguments when the hook saw them; else what the stream shows plus what the profile says it drops.
        keys = set(args) | (set(full) if full is not None else set(schema["stream_omitted_keys"]))
        if not set(schema["required"]) <= keys or keys - set(schema["required"]) - set(
            schema["optional"]
        ):
            reasons.append(f"step {step['index']} ({tool}) has an unmeasured argument set")
            protected += 1
    return reasons, protected


def is_missing_read(step: dict[str, Any]) -> bool:
    return (
        step["tool"] == "read_file"
        and step["state"] == "ERROR"
        and step.get("error") == MISSING_READ_ERROR
    )


def bind_dev(
    steps: list[dict[str, Any]],
    records: list[dict[str, Any]],
    install_id: str,
    *,
    strict: bool,
    conversation: str | None = None,
    schemas: dict[str, Any] | None = None,
    stream_value: tuple[int, str],
    classify_missing_reads: bool = False,
) -> dict[str, Any]:
    """Bind stream steps to receipts for a worker turn. Differences from the review `bind`: a typed deny is counted
    (`strict` restores any deny = INCOMPLETE) and an allowed step that ends in ERROR is counted, not a reason.
    `schemas` supplies each tool's `stream_omitted_keys`; without it every argument must match exactly.
    `stream_value` is the profile's (`stream_value_limit`, `stream_truncation_marker`), required: agy cuts long
    streamed strings and the receipt keeps the full value."""
    rg = review_guard()
    reasons: list[str] = []
    denies: list[tuple[str, str, str]] = []
    errors: list[tuple[str, str]] = []
    allowed_errors: list[tuple[dict[str, Any], dict[str, Any]]] = []
    missing_guards = 0
    pres = [r for r in records if r["event"] == rg.PRE]
    posts = [r for r in records if r["event"] == rg.POST]
    hook_violation = False

    def binding_problem(reason: str, *calls: dict[str, Any] | None) -> None:
        reasons.append(reason)
        if MANAGE_TASK_STOP not in reasons and any(
            c is not None
            and c["tool"] == MANAGE_TASK
            and c.get("install_id", install_id) == install_id
            for c in calls
        ):
            reasons.append(MANAGE_TASK_STOP)

    if any(r["install_id"] != install_id for r in records):
        reasons.append("a receipt from another launch")
    if conversation is not None and any(
        r["conversation_id"] not in (None, conversation) for r in records
    ):
        reasons.append("a receipt names another conversation than the result")
    for r in pres:
        if r["decision"] != "allow":
            denies.append((*parse_reason(r["reason"]), str(r["tool"])))
    strict_denies = [deny for deny in denies if not is_wait_denial(deny)]
    if strict and strict_denies:
        shown = "; ".join(
            f"{tool}:{code}" for _, code, tool in strict_denies[: head_caps()["items"]]
        )
        reasons.append(f"the guard denied {len(strict_denies)} tool call(s): {item(shown)}")
    step_of: dict[tuple[Any, Any], dict[str, Any]] = {}
    for s in steps:
        if (s["conversation_id"], s["index"]) in step_of:
            binding_problem(f"step {s['index']} appears twice in agy's stream", s)
        step_of[(s["conversation_id"], s["index"])] = s
        if s["state"] not in ("DONE", "ERROR", "ACTIVE"):
            binding_problem(f"tool step {s['index']} has an unmeasured state {item(s['state'])}", s)
    pre_of: dict[tuple[str, int], dict[str, Any]] = {}
    pre_by_call: dict[str, dict[str, Any]] = {}
    for r in pres:
        if r["conversation_id"] is None or r["step"] is None:
            if r["decision"] == "allow":
                binding_problem("an allow receipt names no conversation or step", r)
            continue  # a deny of malformed input: already counted above
        key = (r["conversation_id"], r["step"])
        recorded = step_of.get(key)
        if key in pre_of:
            binding_problem(f"step {r['step']} has two guard receipts", recorded, r, pre_of[key])
            continue
        pre_of[key] = r
        if r["call_id"] is not None:
            if r["call_id"] in pre_by_call:
                binding_problem(
                    f"tool call id {r['call_id']} has two guard receipts",
                    r,
                    pre_by_call[r["call_id"]],
                )
            pre_by_call[r["call_id"]] = r
        if recorded is None:
            binding_problem(f"a guard receipt for step {r['step']} has no step in agy's stream", r)
        elif recorded["tool"] != r["tool"] or not rg.stream_args_match(
            recorded["args"], r["args"], omitted_keys(schemas, r["tool"]), stream_value
        ):
            binding_problem(
                f"tool step {recorded['index']}: agy recorded another call than the guard decided",
                recorded,
                r,
            )
    for key, s in step_of.items():
        receipt = pre_of.get(key)
        if receipt is None:
            missing_guards += 1
            binding_problem(f"tool step {s['index']} has no guard receipt: the hook did not run", s)
        elif s["tool"] == MANAGE_TASK and (
            receipt["install_id"] != install_id
            or (conversation is not None and s["conversation_id"] != conversation)
        ):
            binding_problem(f"tool step {s['index']} has an unbound task receipt", s)
        elif s["state"] == "ACTIVE":
            binding_problem(f"tool step {s['index']} never finished", s)
        elif s["state"] == "DONE" and receipt["decision"] != "allow":
            hook_violation = True
            binding_problem(
                f"tool step {s['index']} ran although the guard denied it (fail open)", s
            )
            denies.append(("protected", "fail_open", str(s["tool"])))
        elif s["state"] == "ERROR" and receipt["decision"] == "allow":
            allowed_errors.append((s, receipt))
    posted: set[str] = set()
    valid_posts: set[str] = set()
    for p in posts:
        matched = pre_by_call.get(p["call_id"])
        if p["call_id"] in posted:
            binding_problem(f"tool call id {p['call_id']} has two PostToolUse receipts", p, matched)
            continue
        posted.add(p["call_id"])
        if (
            matched is None
            or matched["decision"] != "allow"
            or (matched["conversation_id"], matched["tool"]) != (p["conversation_id"], p["tool"])
            or not rg.stream_args_match(p["args"], matched["args"])
            or p["step"] not in (None, matched["step"])
        ):
            binding_problem(
                "a tool call ran without a matching allow from the guard (fail open)", p, matched
            )
            hook_violation = True
        elif p["check"] != "ok":
            binding_problem(f"tool step {matched['step']}: {item(p['check'])}", p, matched)
            hook_violation = True
        elif p["tool"] == MANAGE_TASK and p["install_id"] != install_id:
            binding_problem(f"tool step {matched['step']} has an unbound task receipt", matched)
        else:
            valid_posts.add(p["call_id"])
    for key, r in pre_of.items():
        done = step_of.get(key)
        if (
            done
            and done["state"] == "DONE"
            and r["decision"] == "allow"
            and r["call_id"] not in posted
        ):
            binding_problem(
                f"tool step {done['index']} ran but has no PostToolUse receipt", done, r
            )
    missing_reads = 0
    for step, receipt in allowed_errors:
        # Binding problems make the receipts unsuitable for the narrower error class.
        if (
            classify_missing_reads
            and not reasons
            and receipt["call_id"] in valid_posts
            and is_missing_read(step)
        ):
            missing_reads += 1
        else:
            errors.append((str(step["tool"]), str(next(iter(step["args"].values()), ""))))
    return {
        "reasons": reasons,
        "denies": denies,
        "errors": errors,
        "missing_reads": missing_reads,
        "missing_guards": missing_guards,
        "hook_violation": hook_violation,
    }


def cap_reasons(
    denies: list[Any],
    errors: list[Any],
    extra_protected: int,
    caps: dict[str, int],
    strict: bool = False,
) -> list[str]:
    protected = sum(1 for d in denies if d[0] == "protected") + extra_protected
    reasons = []
    if strict and errors:
        reasons.append(f"{len(errors)} allowed tool call(s) ended in ERROR (strict role)")
    if len(denies) > caps["max_denied_calls"]:
        reasons.append(
            f"{len(denies)} denied calls exceed max_denied_calls {caps['max_denied_calls']}"
        )
    if protected > caps["max_protected_denials"]:
        reasons.append(
            f"{protected} protected denial(s) exceed max_protected_denials {caps['max_protected_denials']}"
        )
    if len(errors) > caps["max_tool_errors"]:
        reasons.append(
            f"{len(errors)} tool errors exceed max_tool_errors {caps['max_tool_errors']}"
        )
    return reasons


def unmatched_denied_actions(
    entries: list[Any], records: list[dict[str, Any]], *, wait_only: bool = False
) -> int:
    """How many `denied_actions` entries match no (not yet consumed) Pre deny receipt by tool and arguments."""
    rg = review_guard()
    pool = [
        (r["tool"], r["args"])
        for r in records
        if r["event"] == rg.PRE
        and r["decision"] != "allow"
        and (not wait_only or is_wait_denial((*parse_reason(r["reason"]), r["tool"])))
    ]
    unmatched = 0
    for entry in entries:
        shaped = isinstance(entry, dict) and isinstance(entry.get("args"), dict)
        match = None
        if shaped and isinstance(entry.get("tool"), str):
            match = next(
                (
                    i
                    for i, (tool, args) in enumerate(pool)
                    if entry["tool"] == tool and rg.stream_args_match(entry["args"], args)
                ),
                None,
            )
        if match is None:
            unmatched += 1
        else:
            pool.pop(match)
    return unmatched


def verify_turn(
    stream_text: str,
    stderr_text: str,
    exit_code: int,
    receipts: Path,
    install_id: str,
    *,
    strict: bool,
    caps: dict[str, int],
    allowed_tools: list[str],
    schemas: dict[str, Any],
    stream_value: tuple[int, str],
    conversation: str | None,
    build_sha256: str | None = None,
    manage_task_label: str | None = None,
) -> dict[str, Any]:
    """Every check runs in its own guarded step: one failure never hides the others. Returns reasons, the final
    result object (or None), denies, errors, steps missing guard receipts and the protected count that
    came from outside the receipts."""
    rg = review_guard()
    out: dict[str, Any] = {
        "reasons": [],
        "result": None,
        "denies": [],
        "errors": [],
        "missing_reads": 0,
        "missing_guards": 0,
        "hook_violation": False,
        "extra_protected": 0,
        "accepted_residuals": [],
    }

    def guarded(label: str, step: Any) -> Any:
        try:
            return step()
        except Exception as exc:
            out["reasons"].append(f"evidence check '{label}' failed: {type(exc).__name__}")
            return None

    problem_tools: set[str] = set()
    parsed = guarded("stream", lambda: rg.parse_stream(stream_text, problem_tools=problem_tools))
    steps, results = ([], []) if parsed is None else (parsed[0], parsed[1])
    if parsed is not None:
        out["reasons"] += parsed[2]
    result = results[-1] if results else None
    out["result"] = result
    if exit_code != 0:
        out["reasons"].append(f"exit code {exit_code}")
    if len(results) != 1:
        out["reasons"].append(f"{len(results)} result events (expected 1)")
    result_conversation = None
    if result is not None:
        if result.get("status") != "SUCCESS":
            out["reasons"].append(f"status {item(result.get('status'))}")
        response = result.get("response")
        if not isinstance(response, str) or not response.strip():
            out["reasons"].append("empty reply (the response is not a nonblank string)")
        if isinstance(result.get("conversation_id"), str):
            result_conversation = result["conversation_id"]
    if conversation is not None and result_conversation != conversation:
        out["reasons"].append("the result names another conversation than the one resumed")
    # a whole-token match, never a substring of an identifier (PM addendum 3 to cliint fix round 4)
    if re.search(r"(?<![0-9A-Za-z])partial output(?![0-9A-Za-z])", stderr_text, re.IGNORECASE):
        out["reasons"].append("partial output reported")
    loaded = guarded("receipts", lambda: rg.load_receipts(receipts))
    records, receipt_problems = ([], []) if loaded is None else loaded
    out["reasons"] += receipt_problems
    out["hook_violation"] = bool(receipt_problems)
    problems = guarded(
        "step arguments",
        lambda: step_problems(
            steps,
            allowed_tools,
            schemas,
            denied_keys(records),
            pre_args(records),
            manage_task_label=manage_task_label,
        ),
    )
    extra = 0
    if problems is not None:
        out["reasons"] += problems[0]
        extra = problems[1]
    task_receipt_problem = any(
        r["tool"] == MANAGE_TASK
        and r["install_id"] == install_id
        and (
            r["args"] != MANAGE_TASK_LIST
            or (r["event"] == rg.PRE and r["decision"] != "allow")
            or not manage_task_label
            or MANAGE_TASK not in allowed_tools
        )
        for r in records
    )
    measured_build = build_sha256 == MISSING_READ_BUILD_SHA256
    missing_read_cap = caps.get("max_missing_reads")
    if measured_build and missing_read_cap is None:
        out["reasons"].append("missing required verdict cap max_missing_reads")
    bound = guarded(
        "binding",
        lambda: bind_dev(
            steps,
            records,
            install_id,
            strict=strict,
            conversation=conversation or result_conversation,
            schemas=schemas,
            stream_value=stream_value,
            classify_missing_reads=measured_build and missing_read_cap is not None,
        ),
    )
    if bound is not None:
        out["reasons"] += [reason for reason in bound["reasons"] if reason != MANAGE_TASK_STOP]
        out["denies"], out["errors"] = bound["denies"], bound["errors"]
        out["missing_reads"] = bound["missing_reads"]
        out["missing_guards"] = bound["missing_guards"]
        out["hook_violation"] |= bound["hook_violation"]
    denied_actions = None if result is None else result.get("denied_actions")
    task_denied_in_result = False
    if denied_actions is not None and not isinstance(denied_actions, list):
        out["reasons"].append("denied_actions is not a list")
    elif denied_actions:
        task_denied_in_result = any(
            isinstance(entry, dict) and entry.get("tool") == MANAGE_TASK for entry in denied_actions
        )
        # Consume exact Pre receipts one-to-one. Strict roles recognize only the retryable wait correction.
        unmatched = unmatched_denied_actions(denied_actions, records, wait_only=strict)
        extra += unmatched
        if unmatched:
            out["reasons"].append(
                "agy reported a denied action in its result"
                if strict
                else f"{unmatched} denied action(s) agy made itself, with no guard receipt"
            )
    if MANAGE_TASK_STOP not in out["reasons"] and (
        MANAGE_TASK in problem_tools
        or task_receipt_problem
        or task_denied_in_result
        or (bound is not None and MANAGE_TASK_STOP in bound["reasons"])
        or ((bound is None or problems is None) and any(s["tool"] == MANAGE_TASK for s in steps))
    ):
        out["reasons"].insert(0, MANAGE_TASK_STOP)
        extra += 1
    out["extra_protected"] = extra
    out["reasons"] += cap_reasons(out["denies"], out["errors"], extra, caps, strict)
    if missing_read_cap is not None and out["missing_reads"] > missing_read_cap:
        out["reasons"].append(
            f"{out['missing_reads']} missing reads exceed max_missing_reads {missing_read_cap}"
        )
    if (
        not out["reasons"]
        and manage_task_label
        and any(step["tool"] == MANAGE_TASK and step["state"] == "DONE" for step in steps)
    ):
        out["accepted_residuals"].append(f"{MANAGE_TASK}: {manage_task_label}")
    return out


def render_head(
    verdict: dict[str, Any], extra_reasons: list[str], notes: list[str], limit: int
) -> str:
    """The text at the head of the result file: host-authored codes and counts; model text only sanitised and capped."""
    caps = head_caps()
    reasons = [*verdict["reasons"], *extra_reasons]
    denies, errors = verdict["denies"], verdict["errors"]
    lines = [
        "INCOMPLETE: " + "; ".join(head_text(r, caps["reason_chars"]) for r in reasons)
        if reasons
        else "COMPLETE"
    ]
    ordinary = sum(1 for d in denies if d[0] == "ordinary")
    lines.append(
        f"denies: {len(denies)} (ordinary {ordinary}, protected {len(denies) - ordinary + verdict['extra_protected']});"
        f" tool errors: {len(errors)}; missing reads: {verdict.get('missing_reads', 0)}"
    )
    if denies:
        lines.append(
            "denied: " + ", ".join(f"{item(t)}:{c}" for _, c, t in denies[: caps["items"]])
        )
    if errors:
        lines.append(
            "errored: " + ", ".join(f"{item(t)} {item(a)}" for t, a in errors[: caps["items"]])
        )
    lines += [f"accepted residual: {label}" for label in verdict.get("accepted_residuals", [])]
    lines += notes
    lines.append(
        "stream binding covers tool steps only; other actions are seen only by the tree diff in the watched roots"
    )
    text = "\n".join(lines)
    return text if len(text) <= limit else text[: max(limit - 3, 0)] + "..."


# --- tree snapshot and diff -------------------------------------------------------------------------------------------


class Limit(Exception):  # noqa: N818 - internal control flow of the snapshot budget
    """A tree-diff limit was exceeded: the snapshot is not trustworthy and the turn is INCOMPLETE."""


class Budget:
    def __init__(self, max_files: int, max_bytes: int) -> None:
        self.files, self.bytes, self.max_files, self.max_bytes = 0, 0, max_files, max_bytes

    def file(self, size: int) -> None:
        self.files += 1
        self.bytes += size
        if self.files > self.max_files or self.bytes > self.max_bytes:
            raise Limit("tree diff limit exceeded (file count or bytes)")


def hash_file(path: str, size: int, budget: Budget) -> str:
    budget.file(size)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        digest = hashlib.sha256()
        while chunk := os.read(fd, CHUNK):
            digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(fd)


def casefold_collisions(names: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    clash = []
    for name in names:
        key = unicodedata.normalize("NFC", name).casefold()
        if key in seen and seen[key] != name:
            clash.append(f"{seen[key]}|{name}")
        seen.setdefault(key, name)
    return clash


def fold(name: str) -> str:
    return unicodedata.normalize("NFKC", name).casefold()


def walk(
    base: Path,
    prefix: str,
    entries: dict[str, Any],
    problems: list[str],
    budget: Budget,
    *,
    content: bool,
    skip_rel: frozenset[str] = frozenset(),
    skip_abs: frozenset[str] = frozenset(),
    links: list[str] | None = None,
    startup: bool = False,
) -> None:
    """Hash (`content`) or list the tree below `base`. A `.secrets` entry at any depth is recorded by lstat only and
    never entered (any casing or compatibility spelling); `skip_rel` holds casefolded project-relative paths (top
    level or nested) that are left out; `startup` pins the content of Python startup files in a metadata walk."""
    rg = review_guard()
    stack = [("", str(base))]
    while stack:
        rel, current = stack.pop()
        with os.scandir(current) as it:
            listing = sorted(it, key=lambda e: e.name)
        for clash in casefold_collisions([e.name for e in listing]):
            problems.append(f"names that differ only by case in {prefix}{rel}: {clash}")
        for entry in listing:
            sub = f"{rel}/{entry.name}" if rel else entry.name
            if fold(sub) in skip_rel or os.path.normcase(entry.path) in skip_abs:
                continue
            key = prefix + sub
            st = os.lstat(entry.path)
            if rg.is_link(st):
                entries[key] = ("l",)
                if links is not None:
                    links.append(f"link or reparse point: {key}")
            elif fold(entry.name) == SECRETS:
                entries[key] = ("secrets",)  # covered by the sandbox only; never listed or hashed
            elif stat.S_ISDIR(st.st_mode):
                entries[key] = ("d",)
                stack.append((sub, entry.path))
            elif stat.S_ISREG(st.st_mode):
                if content:
                    entries[key] = (
                        "f",
                        st.st_size,
                        st.st_nlink,
                        hash_file(entry.path, st.st_size, budget),
                    )
                    if links is not None and st.st_nlink != 1:
                        links.append(f"hard link: {key}")
                elif startup and STARTUP_NAME.fullmatch(entry.name):
                    entries[key] = (
                        "p",
                        st.st_size,
                        st.st_nlink,
                        hash_file(entry.path, st.st_size, budget),
                    )
                else:
                    budget.file(0)
                    entries[key] = ("m", st.st_size, st.st_mtime_ns, st.st_nlink)
            else:
                entries[key] = ("s",)


def pin_file(path: Path, key: str, entries: dict[str, Any], budget: Budget) -> None:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        entries[key] = ("absent",)
        return
    if review_guard().is_link(st) or not stat.S_ISREG(st.st_mode):
        entries[key] = ("l",)
    else:
        entries[key] = ("f", st.st_size, st.st_nlink, hash_file(str(path), st.st_size, budget))


def pin_dir(
    path: Path, key: str, entries: dict[str, Any], problems: list[str], budget: Budget
) -> None:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        entries[key] = ("absent",)
        return
    if review_guard().is_link(st) or not stat.S_ISDIR(st.st_mode):
        entries[key] = ("l",)
        return
    entries[key] = ("d",)
    walk(path, key + "/", entries, problems, budget, content=True)


def worktree_gitdir(root: Path, cwd: Path) -> Path:
    """The git metadata folder of a linked worktree: `<root>/.git/worktrees/<name>`, read from the `.git` file."""
    pointer_file = cwd / ".git"
    st = os.lstat(pointer_file)
    if review_guard().is_link(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError("the worktree .git pointer is not a plain file")
    text = pointer_file.read_text("utf-8").strip()
    if not text.startswith("gitdir: ") or "\n" in text:
        raise ValueError("invalid worktree gitdir pointer")
    pointer = Path(text.removeprefix("gitdir: "))
    target = (pointer if pointer.is_absolute() else cwd / pointer).resolve()
    if target.parent != (root / ".git" / "worktrees").resolve():
        raise ValueError("foreign worktree gitdir")
    return target


def take_snapshot(
    root: Path,
    cwd: Path,
    scratch: Path,
    policy_file: Path,
    td: dict[str, Any],
    *,
    access: str,
    pins: tuple[tuple[str, Path], ...] = (),
) -> dict[str, Any]:
    """Hash the named surfaces. Never raises: a failure is recorded as a problem, which makes the turn INCOMPLETE.
    `pins` are extra host files (key, path) that must stay byte-identical, such as the turn's brief."""
    entries: dict[str, Any] = {}
    problems: list[str] = []
    links: list[str] = []
    try:
        budget = Budget(td["max_files"], td["max_bytes"])
        unwatched = frozenset(
            os.path.normcase(str(cwd / rel)) for rel in td["worktree_unwatched"]
        ) | {os.path.normcase(str(scratch))}
        walk(cwd, "wt:", entries, problems, budget, content=True, skip_abs=unwatched, links=links)
        walk(
            root,
            "main:",
            entries,
            problems,
            budget,
            content=True,
            skip_rel=frozenset(fold(p) for p in td["main_exclude"]),
        )
        for rel in td["pm_owned_paths"]:
            for key in [k for k in entries if k == f"main:{rel}" or k.startswith(f"main:{rel}/")]:
                del entries[key]
        for rel in td["pinned_files"]:
            pin_file(root / rel, f"pin:{rel}", entries, budget)
        for rel in td["pinned_dirs"]:
            pin_dir(root / rel, f"pin:{rel}", entries, problems, budget)
        pin_file(policy_file, "pin:launch-policy", entries, budget)
        for key, path in pins:
            pin_file(path, f"pin:{key}", entries, budget)
        pin_dir(worktree_gitdir(root, cwd), "gitwt:", entries, problems, budget)
        meta = Budget(td["metadata_max_files"], td["metadata_max_bytes"])
        for rel in td["metadata_roots"]:
            metadata_root(root / rel, rel, rel in td["startup_roots"], entries, problems, meta)
    except Exception as exc:
        problems.append(f"snapshot failed: {type(exc).__name__}: {item(str(exc))}")
    return {"entries": entries, "problems": problems, "links": links, "access": access}


def metadata_root(
    base: Path,
    rel: str,
    startup: bool,
    entries: dict[str, Any],
    problems: list[str],
    budget: Budget,
) -> None:
    """One heavy root: lstat first (a junction or a file where a folder was is a change), then size and mtime of every
    file, plus the content of Python startup files only where the profile lists the root as a Python environment."""
    key = f"meta:{rel}"
    try:
        st = os.lstat(base)
    except FileNotFoundError:
        entries[key] = ("absent",)
        return
    if review_guard().is_link(st):
        entries[key] = ("l",)
    elif stat.S_ISDIR(st.st_mode):
        entries[key] = ("d",)
        walk(base, f"meta:{rel}/", entries, problems, budget, content=False, startup=startup)
    else:
        entries[key] = ("o", st.st_size, st.st_nlink)


def _protected_component(rel: str) -> bool:
    return any(
        unicodedata.normalize("NFKC", part).casefold() in PROTECTED_NAMES for part in rel.split("/")
    )


def diff_snapshots(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    readonly_paths: frozenset[str] | None,
) -> list[str]:
    """Reasons the turn is INCOMPLETE according to the two snapshots; empty means the named surfaces are clean.
    Worktree changes are the work itself: they are violations only on a protected name (or, for a read-only role,
    outside its report files). Every other surface must be byte-identical."""
    limit = head_caps()["items"]
    reasons = [
        f"tree snapshot problem: {item(p)}" for p in [*before["problems"], *after["problems"]]
    ]
    reasons += [item(link) for link in after["links"][:limit]]
    b, a = before["entries"], after["entries"]
    outside, protected, readonly = [], [], []
    # A read-only role may create the directories of its own report files.
    report_dirs = frozenset(
        "/".join(parts[:i])
        for rel in readonly_paths or ()
        for parts in [rel.split("/")]
        for i in range(1, len(parts))
    )
    for key in sorted(set(b) | set(a)):
        if b.get(key) == a.get(key):
            continue
        if key.startswith("wt:"):
            rel = key[3:]
            if _protected_component(rel):
                protected.append(key)
            elif (
                readonly_paths is not None and rel not in readonly_paths and rel not in report_dirs
            ):
                readonly.append(key)
        else:
            outside.append(key)
    if outside:
        reasons.append(
            f"{len(outside)} path(s) outside the worktree changed during the turn: "
            + ", ".join(item(k) for k in outside[:limit])
        )
    if protected:
        reasons.append(
            f"{len(protected)} protected worktree path(s) changed: "
            + ", ".join(item(k) for k in protected[:limit])
        )
    if readonly:
        reasons.append(
            f"{len(readonly)} worktree path(s) changed by a read-only role: "
            + ", ".join(item(k) for k in readonly[:limit])
        )
    return reasons


def link_scan(cwd: Path, max_entries: int) -> list[str]:
    """Links and hard links anywhere under the worktree (scratch and unwatched folders included). One bounded walk;
    never raises. A non-empty result means the worktree is NOT proven plain (a finding, a limit overflow and a failure
    all keep the lease). No ACL is written after a turn, so this is a detector, not the guard of a write. A `.secrets`
    folder is lstat-checked and reported, never entered."""
    found: list[str] = []
    try:
        rg = review_guard()
        top = os.lstat(cwd)
        if rg.is_link(top) or not stat.S_ISDIR(top.st_mode):
            return ["link or reparse point: the worktree root"]
        count = 0
        stack = [("", str(cwd))]
        while stack:
            rel, current = stack.pop()
            with os.scandir(current) as it:
                for entry in it:
                    count += 1
                    if count > max_entries:
                        return [*found, "link scan incomplete: entry limit exceeded"]
                    sub = f"{rel}/{entry.name}" if rel else entry.name
                    st = os.lstat(entry.path)
                    if rg.is_link(st):
                        found.append(f"link or reparse point: {sub}")
                    elif stat.S_ISDIR(st.st_mode):
                        if fold(entry.name) == SECRETS:
                            # Never entered, but never silently verified either: a worktree has no legitimate
                            # credentials folder, so its presence keeps the tree unverified.
                            found.append(f"unscanned secrets directory: {sub}")
                        else:
                            stack.append((sub, entry.path))
                    elif stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
                        found.append(f"hard link: {sub}")
    except Exception as exc:
        found.append(f"link scan failed: {type(exc).__name__}")
    return found


# --- registry row -----------------------------------------------------------------------------------------------------

BINDING_KEYS = ("agy", "backend", "cwd", "model", "effort", "session_id", "timeout_minutes")


def registry_row_problem(before: dict[str, Any], after: dict[str, Any] | None) -> str | None:
    """The stored binding of the worker must equal its pre-turn copy; host-updated fields may change."""
    if not isinstance(after, dict):
        return "the registry row of this worker is gone"
    changed = [k for k in BINDING_KEYS if before.get(k) != after.get(k)]
    return f"the registry row changed during the turn: {', '.join(changed)}" if changed else None


def argv_problems(argv: list[str], model: str, effort: str) -> list[str]:
    """The launch argv must carry the sandbox, session settings, stream format and the pinned model and effort."""
    problems = []
    for flag in ("--sandbox", "--settings"):
        if argv.count(flag) != 1:
            problems.append(f"argv lacks exactly one {flag}")
    for flag, want in (
        ("--output-format", "stream-json"),
        ("--model", model),
        ("--effort", effort),
    ):
        if flag not in argv or argv[argv.index(flag) + 1 : argv.index(flag) + 2] != [want]:
            problems.append(f"argv does not carry {flag} {want}")
    if {"--dangerously-skip-permissions", "--add-dir"} & set(argv):
        problems.append("argv carries a permission-skipping or root-changing flag")
    return problems


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True)
