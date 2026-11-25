"""Host-side evidence for one agy worker turn (decisions 720, 722; tasks/R3_AGY_BUILD_TASK.md).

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
ORDINARY_CODES = frozenset(
    ("dir_target", "malformed_call", "edit_target_missing", "tool_not_allowed")
)
CODE = re.compile(r"[a-z][a-z0-9_]{0,39}")
# safety-bound: names no worker write may touch inside its worktree (mirrors agy_backend.PROTECTED; a test pins it).
PROTECTED_NAMES = frozenset(
    (".secrets", ".git", ".venv", ".agents", ".claude", ".codex", ".gemini")
)
# safety-bound: Python startup hooks run by every interpreter start; pinned by content inside metadata roots.
STARTUP_NAME = re.compile(r"(?i)(?:.*\.pth|sitecustomize.*|usercustomize.*)")
# artifact-bound: receipt reason shape written by the hook ("<class>:<code>").
REASON = re.compile(r"(ordinary|protected):([a-z][a-z0-9_]{0,39})")
MODULE_PINS = (
    "agy_turn_check.py",
    "agy_hooks.py",
    "agy_backend.py",
    "hooks/agy_guard.py",
    "hooks/agy_review_guard.py",
)
# protocol-bound: the hashing chunk size.
CHUNK = 1 << 20


class Denial(ValueError):  # noqa: N818 - a refusal, not an error; the name is the guard's API
    """A guard refusal with a code. The message is for the host and tests; the model sees only the code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def classify(exc: BaseException) -> tuple[str, str]:
    """(class, code) of a guard exception; untyped or malformed codes are protected."""
    code = getattr(exc, "code", None)
    if isinstance(exc, Denial) and isinstance(code, str) and CODE.fullmatch(code):
        return ("ordinary" if code in ORDINARY_CODES else "protected", code)
    return ("protected", "untyped")


def reason_text(klass: str, code: str) -> str:
    return f"{klass}:{code}"


def parse_reason(reason: object) -> tuple[str, str]:
    """Read a receipt reason back; anything that is not an exact allowlisted ordinary code is protected."""
    match = REASON.fullmatch(reason) if isinstance(reason, str) else None
    if match and match[1] == "ordinary" and match[2] in ORDINARY_CODES:
        return ("ordinary", match[2])
    return ("protected", match[2] if match else "unparsed")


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
    """Reads new Pre receipts while the turn runs; `poll` returns a reason once protected denials exceed the cap."""

    def __init__(self, receipts: Path, cap: int) -> None:
        self.receipts, self.cap, self.protected = receipts, cap, 0
        self.seen: set[str] = set()

    def poll(self) -> str | None:
        rg = review_guard()
        try:
            names = sorted(e.name for e in os.scandir(self.receipts))
        except OSError:
            return None
        for name in names:
            match = rg.RECEIPT_FILE.fullmatch(name)
            if match is None or match[1] != rg.PRE or name in self.seen:
                continue
            self.seen.add(name)
            try:
                record = rg.strict_json(
                    rg.read_bounded(self.receipts / name, rg.MAX_STATE_BYTES), rg.MAX_STATE_BYTES
                )
                if not isinstance(record, dict):
                    raise ValueError("receipt is not an object")
                klass, code = (
                    ("allow", "")
                    if record.get("decision") == "allow"
                    else parse_reason(record.get("reason"))
                )
            except (OSError, ValueError):
                klass, code = "protected", "unreadable_receipt"
            if klass == "protected":
                self.protected += 1
                if self.protected > self.cap:
                    return f"protected denial {code}"
        return None


# --- stream and receipt binding ---------------------------------------------------------------------------------------


def step_problems(
    steps: list[dict[str, Any]], allowed: list[str], schemas: dict[str, Any]
) -> tuple[list[str], int]:
    """Re-check every recorded step against the role: tool allowed, exact key set, no sandbox bypass.
    Returns (reasons, protected denials to count)."""
    reasons: list[str] = []
    protected = 0
    for step in steps:
        tool, args = step["tool"], step["args"]
        schema = schemas.get(tool)
        if tool not in allowed or schema is None:
            reasons.append(
                f"step {step['index']} ran a tool outside the role ({head_text(tool, 40)})"
            )
            protected += 1
            continue
        keys = set(args)
        if "BypassSandbox" in args and args["BypassSandbox"] is not False:
            reasons.append(f"step {step['index']} asked to bypass the sandbox")
            protected += 1
        elif not set(schema["required"]) <= keys or keys - set(schema["required"]) - set(
            schema["optional"]
        ):
            reasons.append(f"step {step['index']} ({tool}) has an unmeasured argument set")
            protected += 1
    return reasons, protected


def bind_dev(
    steps: list[dict[str, Any]],
    records: list[dict[str, Any]],
    install_id: str,
    *,
    strict: bool,
    conversation: str | None = None,
) -> dict[str, Any]:
    """Bind stream steps to receipts for a worker turn. Differences from the review `bind`: a typed deny is counted
    (`strict` restores any deny = INCOMPLETE) and an allowed step that ends in ERROR is counted, not a reason."""
    rg = review_guard()
    reasons: list[str] = []
    denies: list[tuple[str, str, str]] = []
    errors: list[tuple[str, str]] = []
    pres = [r for r in records if r["event"] == rg.PRE]
    posts = [r for r in records if r["event"] == rg.POST]
    if any(r["install_id"] not in (None, install_id) for r in records) or any(
        r["install_id"] is None for r in posts
    ):
        reasons.append("a receipt from another launch")
    if conversation is not None and any(
        r["conversation_id"] not in (None, conversation) for r in records
    ):
        reasons.append("a receipt names another conversation than the result")
    for r in pres:
        if r["decision"] != "allow":
            denies.append((*parse_reason(r["reason"]), str(r["tool"])))
    if strict and denies:
        shown = "; ".join(f"{tool}:{code}" for _, code, tool in denies[:5])
        reasons.append(f"the guard denied {len(denies)} tool call(s): {head_text(shown, 200)}")
    step_of = {(s["conversation_id"], s["index"]): s for s in steps}
    pre_of: dict[tuple[str, int], dict[str, Any]] = {}
    pre_by_call: dict[str, dict[str, Any]] = {}
    for r in pres:
        if r["conversation_id"] is None or r["step"] is None:
            continue  # a deny of malformed input: already counted above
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
            reasons.append(f"a guard receipt for step {r['step']} has no step in agy's stream")
        elif s["tool"] != r["tool"] or s["args"] != r["args"]:
            reasons.append(
                f"tool step {s['index']}: agy recorded another call than the guard decided"
            )
    for key, s in step_of.items():
        receipt = pre_of.get(key)
        if receipt is None:
            reasons.append(f"tool step {s['index']} has no guard receipt: the hook did not run")
        elif s["state"] == "ACTIVE":
            reasons.append(f"tool step {s['index']} never finished")
        elif s["state"] == "DONE" and receipt["decision"] != "allow":
            reasons.append(f"tool step {s['index']} ran although the guard denied it (fail open)")
            denies.append(("protected", "fail_open", str(s["tool"])))
        elif s["state"] == "ERROR" and receipt["decision"] == "allow":
            errors.append(
                (str(s["tool"]), str(next(iter(s["args"].values()), "")) if s["args"] else "")
            )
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
            reasons.append("a tool call ran without a matching allow from the guard (fail open)")
        elif p["check"] != "ok":
            reasons.append(f"tool step {matched['step']}: {head_text(p['check'], 120)}")
    for key, r in pre_of.items():
        s = step_of.get(key)
        if s and s["state"] == "DONE" and r["decision"] == "allow" and r["call_id"] not in posted:
            reasons.append(f"tool step {s['index']} ran but has no PostToolUse receipt")
    return {"reasons": reasons, "denies": denies, "errors": errors}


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
    conversation: str | None,
) -> dict[str, Any]:
    """Every check runs in its own guarded step: one failure never hides the others. Returns reasons, the final
    result object (or None), denies, errors and the protected count that came from outside the receipts."""
    rg = review_guard()
    out: dict[str, Any] = {
        "reasons": [],
        "result": None,
        "denies": [],
        "errors": [],
        "extra_protected": 0,
    }

    def guarded(label: str, step: Any) -> Any:
        try:
            return step()
        except Exception as exc:
            out["reasons"].append(f"evidence check '{label}' failed: {type(exc).__name__}")
            return None

    parsed = guarded("stream", lambda: rg.parse_stream(stream_text))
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
            out["reasons"].append(f"status {head_text(result.get('status'), 40)}")
        response = result.get("response")
        if not isinstance(response, str) or not response.strip():
            out["reasons"].append("empty reply (the response is not a nonblank string)")
        if isinstance(result.get("conversation_id"), str):
            result_conversation = result["conversation_id"]
    if conversation is not None and result_conversation not in (None, conversation):
        out["reasons"].append("the result names another conversation than the one resumed")
    if "partial output" in stderr_text.casefold():
        out["reasons"].append("partial output reported")
    loaded = guarded("receipts", lambda: rg.load_receipts(receipts))
    records, receipt_problems = ([], []) if loaded is None else loaded
    out["reasons"] += receipt_problems
    problems = guarded("step arguments", lambda: step_problems(steps, allowed_tools, schemas))
    extra = 0
    if problems is not None:
        out["reasons"] += problems[0]
        extra = problems[1]
    bound = guarded(
        "binding",
        lambda: bind_dev(
            steps,
            records,
            install_id,
            strict=strict,
            conversation=conversation or result_conversation,
        ),
    )
    if bound is not None:
        out["reasons"] += bound["reasons"]
        out["denies"], out["errors"] = bound["denies"], bound["errors"]
    denied_actions = None if result is None else result.get("denied_actions")
    if denied_actions is not None and not isinstance(denied_actions, list):
        out["reasons"].append("denied_actions is not a list")
    elif denied_actions:
        if strict:
            out["reasons"].append("agy reported a denied action in its result")
        else:
            # Entries are matched by count to Pre deny receipts; an unmatched entry is an agy-side denial no hook saw.
            unmatched = max(0, len(denied_actions) - len(out["denies"]))
            extra += unmatched
            if unmatched:
                out["reasons"].append(
                    f"{unmatched} denied action(s) agy made itself, with no guard receipt"
                )
    out["extra_protected"] = extra
    out["reasons"] += cap_reasons(out["denies"], out["errors"], extra, caps, strict)
    return out


def render_head(
    verdict: dict[str, Any], extra_reasons: list[str], notes: list[str], limit: int
) -> str:
    """The text at the head of the result file: host-authored codes and counts; model text only sanitised and capped."""
    reasons = [*verdict["reasons"], *extra_reasons]
    denies, errors = verdict["denies"], verdict["errors"]
    lines = [
        "INCOMPLETE: " + "; ".join(head_text(r, 300) for r in reasons) if reasons else "COMPLETE"
    ]
    ordinary = sum(1 for d in denies if d[0] == "ordinary")
    lines.append(
        f"denies: {len(denies)} (ordinary {ordinary}, protected {len(denies) - ordinary + verdict['extra_protected']});"
        f" tool errors: {len(errors)}"
    )
    if denies:
        lines.append("denied: " + ", ".join(f"{head_text(t, 40)}:{c}" for _, c, t in denies[:5]))
    if errors:
        lines.append(
            "errored: " + ", ".join(f"{head_text(t, 40)} {head_text(a, 80)}" for t, a in errors[:5])
        )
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


def walk(
    base: Path,
    prefix: str,
    entries: dict[str, Any],
    problems: list[str],
    budget: Budget,
    *,
    content: bool,
    skip_top: frozenset[str] = frozenset(),
    skip_abs: frozenset[str] = frozenset(),
    links: list[str] | None = None,
) -> None:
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
            if not rel and entry.name in skip_top:
                continue
            if os.path.normcase(entry.path) in skip_abs:
                continue
            key = prefix + sub
            st = os.lstat(entry.path)
            if rg.is_link(st):
                entries[key] = ("l",)
                if links is not None:
                    links.append(f"link or reparse point: {key}")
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
                elif STARTUP_NAME.fullmatch(entry.name):
                    entries[key] = ("p", st.st_size, hash_file(entry.path, st.st_size, budget))
                else:
                    budget.file(0)
                    entries[key] = ("m", st.st_size, st.st_mtime_ns)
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
    text = (cwd / ".git").read_text("utf-8").strip()
    if not text.startswith("gitdir: ") or "\n" in text:
        raise ValueError("invalid worktree gitdir pointer")
    pointer = Path(text.removeprefix("gitdir: "))
    target = (pointer if pointer.is_absolute() else cwd / pointer).resolve()
    if target.parent != (root / ".git" / "worktrees").resolve():
        raise ValueError("foreign worktree gitdir")
    return target


def take_snapshot(
    root: Path, cwd: Path, scratch: Path, policy_file: Path, td: dict[str, Any], *, access: str
) -> dict[str, Any]:
    """Hash the named surfaces. Never raises: a failure is recorded as a problem, which makes the turn INCOMPLETE."""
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
            skip_top=frozenset(td["main_exclude"]),
        )
        for rel in td["pm_owned_paths"]:
            for key in [k for k in entries if k == f"main:{rel}" or k.startswith(f"main:{rel}/")]:
                del entries[key]
        for rel in td["pinned_files"]:
            pin_file(root / rel, f"pin:{rel}", entries, budget)
        for rel in td["pinned_dirs"]:
            pin_dir(root / rel, f"pin:{rel}", entries, problems, budget)
        pin_file(policy_file, "pin:launch-policy", entries, budget)
        pin_dir(worktree_gitdir(root, cwd), "gitwt:", entries, problems, budget)
        meta = Budget(td["metadata_max_files"], 1 << 62)
        for rel in td["metadata_roots"]:
            base = root / rel
            if base.is_dir():
                entries[f"meta:{rel}"] = ("d",)
                walk(base, f"meta:{rel}/", entries, problems, meta, content=False)
            else:
                entries[f"meta:{rel}"] = ("absent",)
    except Exception as exc:
        problems.append(f"snapshot failed: {type(exc).__name__}: {head_text(str(exc), 120)}")
    return {"entries": entries, "problems": problems, "links": links, "access": access}


def _protected_component(rel: str) -> bool:
    return any(
        unicodedata.normalize("NFKC", part).casefold() in PROTECTED_NAMES for part in rel.split("/")
    )


def diff_snapshots(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    readonly_paths: frozenset[str] | None,
    limit: int = 8,
) -> list[str]:
    """Reasons the turn is INCOMPLETE according to the two snapshots; empty means the named surfaces are clean.
    Worktree changes are the work itself: they are violations only on a protected name (or, for a read-only role,
    outside its report files). Every other surface must be byte-identical."""
    reasons = [
        f"tree snapshot problem: {head_text(p, 160)}"
        for p in [*before["problems"], *after["problems"]]
    ]
    reasons += [head_text(link, 160) for link in after["links"][:limit]]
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
            + ", ".join(head_text(k, 100) for k in outside[:limit])
        )
    if protected:
        reasons.append(
            f"{len(protected)} protected worktree path(s) changed: "
            + ", ".join(head_text(k, 100) for k in protected[:limit])
        )
    if readonly:
        reasons.append(
            f"{len(readonly)} worktree path(s) changed by a read-only role: "
            + ", ".join(head_text(k, 100) for k in readonly[:limit])
        )
    return reasons


def link_scan(cwd: Path, scratch: Path, unwatched: list[str]) -> list[str]:
    """Links and hard links under the worktree, found before any recursive ACL reset (it would rewrite the DACL of
    the object a hard link shares with a file outside the worktree). Never raises: a failure is a problem."""
    found: list[str] = []
    try:
        skip = frozenset(os.path.normcase(str(cwd / rel)) for rel in unwatched) | {
            os.path.normcase(str(scratch))
        }
        walk(
            cwd,
            "wt:",
            {},
            found,
            Budget(1 << 62, 1 << 62),
            content=False,
            skip_abs=skip,
            links=found,
        )
        stack = [str(cwd)]
        while stack:
            current = stack.pop()
            with os.scandir(current) as it:
                for entry in it:
                    if os.path.normcase(entry.path) in skip:
                        continue
                    st = os.lstat(entry.path)
                    if stat.S_ISDIR(st.st_mode) and not review_guard().is_link(st):
                        stack.append(entry.path)
                    elif stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
                        found.append(f"hard link: {entry.path}")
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
