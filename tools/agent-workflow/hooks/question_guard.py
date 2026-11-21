"""Validate structured question references and exact NFC user-evidence binding; fail closed."""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_config as gc

TOOL_NAME = "ArtifactData"  # protocol-bound: the tool name Claude Code reports
WRITE_OPS = ("set", "update")  # protocol-bound: the ArtifactData operations that store a document
# Protocol-bound: the keys of an option object in a question document (an option may also be a plain string).
OPTION_KEYS = ("label", "description")


def read_event() -> str:
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return sys.stdin.read()
    return str(stream.read().decode("utf-8-sig"))


def writes_of(
    tool_input: dict[str, Any], guarded_collection: str
) -> tuple[list[dict[str, Any]], list[str]]:
    """Classify writes that can reach the configured collection."""
    action = tool_input.get("action")
    collection = tool_input.get("collection")
    items = tool_input.get("writes")

    def outside(target: object) -> bool:
        return isinstance(target, str) and bool(target.strip()) and target != guarded_collection

    if action in ("get", "list"):
        return [], []
    if action == "batch" and isinstance(items, list) and items:
        writes, problems = [], []
        for item in items:
            if not isinstance(item, dict):
                problems.append("malformed ArtifactData batch item")
                continue
            target = item.get("collection", collection)
            if outside(target):
                continue
            if item.get("op") not in WRITE_OPS or target != guarded_collection:
                problems.append("unclassified ArtifactData batch write")
            else:
                writes.append({**item, "collection": target})
        return writes, problems
    if outside(collection) and items is None and action != "batch":
        return [], []
    if action in WRITE_OPS and collection == guarded_collection and items is None:
        return [{**tool_input, "op": action}], []
    return [], ["unclassified ArtifactData action or target collection"]


def normalise(text: str) -> str:
    """Case, accent, punctuation and spacing folded: two spellings of one sentence compare equal."""
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    stripped = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", stripped)).split())


def option_texts(option: Any, min_chars: int) -> set[str]:
    """The normalised texts an option can repeat: its label, its description and both together."""
    parts: list[str] = []
    if isinstance(option, str):
        parts = [option]
    elif isinstance(option, dict):
        values = [option.get(key) for key in OPTION_KEYS]
        texts = [v for v in values if isinstance(v, str)]
        parts = [*texts, " ".join(texts)] if texts else []
    return {n for n in (normalise(p) for p in parts) if len(n) >= min_chars}


def evidence_problem(name: str, data: dict[str, Any], field: str) -> str | None:
    verified = data.get(field)
    if (
        not isinstance(verified, list)
        or not verified
        or not all(isinstance(v, str) and v.strip() for v in verified)
    ):
        return (
            f"question `{name}` has options but `data.{field}` is not a non-empty list of non-empty strings "
            "(evidence such as `file.py:123`, `decision 148`, `user words`)"
        )
    options = data["options"]
    if isinstance(options, list) and len(verified) not in (1, len(options)):
        return (
            f"question `{name}` has {len(options)} options but `data.{field}` has {len(verified)} entries: "
            "give one per option or one for the whole question"
        )
    return None


def authority_path(root: Path, path: Path) -> Path:
    base = root.resolve()

    def check(relative: Path) -> None:
        if any(part.casefold() in {".secrets", "auth.json"} for part in relative.parts):
            raise ValueError("private authority path refused")

    check(path.relative_to(root))
    resolved = path.resolve()
    check(resolved.relative_to(base))
    return resolved


def known_ids(root: Path, patterns: Iterable[str], row_pattern: str) -> tuple[set[str], list[str]]:
    """The ids found in the first cell of the rows of the files matched by ``patterns``.

    Returns the ids (casefolded) and the files that matched nothing or could not be read."""
    found: set[str] = set()
    unreadable: list[str] = []
    for pattern in patterns:
        matched = sorted(p for p in root.glob(pattern) if p.is_file())
        if not matched:
            unreadable.append(pattern)
        for path in matched:
            try:
                text = authority_path(root, path).read_text(encoding="utf-8-sig")
            except (OSError, ValueError, RuntimeError):
                unreadable.append(path.relative_to(root).as_posix())
                continue
            found.update(i.casefold() for i in re.findall(row_pattern, text))
    return found, unreadable


def checked_against_problem(
    name: str, data: dict[str, Any], cfg: dict[str, Any], root: Path
) -> str | None:
    """S03: the question names the decisions and standing rules it was checked against, and they exist."""
    field = cfg["checked_against_field"]
    refs = data.get(field)
    if not isinstance(refs, dict) or set(refs) != {"decisions", "rules"}:
        return f"question `{name}`: {field} requires typed decisions and rules"
    decisions_raw, rules_raw = refs["decisions"], refs["rules"]
    if not all(
        isinstance(v, list) and v and all(isinstance(i, str) for i in v) and len(set(v)) == len(v)
        for v in (decisions_raw, rules_raw)
    ):
        return f"question `{name}`: {field} requires nonempty unique ID lists"
    if any(not re.fullmatch(r"[0-9]+[a-z]?", i) for i in decisions_raw) or any(
        not re.fullmatch(r"S[0-9]{2}", i) for i in rules_raw
    ):
        return f"question `{name}`: invalid typed ID"
    decisions = set(decisions_raw)
    rules = {i.casefold() for i in rules_raw}
    known_decisions, bad_d = known_ids(root, cfg["decision_files"], cfg["decision_row_pattern"])
    known_rules, bad_r = known_ids(root, [cfg["rules_file"]], cfg["rule_row_pattern"])
    if bad_d or bad_r:
        return f"question `{name}`: cannot read the id files to check `data.{field}`: {', '.join(bad_d + bad_r)}"
    unknown = sorted(decisions - known_decisions) + sorted(r.upper() for r in rules - known_rules)
    if unknown:
        return (
            f"question `{name}`: `data.{field}` names ids that do not exist: {', '.join(unknown)}"
        )
    return None


def answered_options(
    root: Path, cfg: dict[str, Any]
) -> tuple[list[tuple[set[str], list[set[str]]]], list[str]]:
    """Per answered question: its ids (file stem, `ref`) and the texts of each option; plus unreadable files."""
    directory = authority_path(root, root / cfg["answered_dir"])
    if not directory.is_dir():
        return [], [cfg["answered_dir"]]
    answered: list[tuple[set[str], list[set[str]]]] = []
    unreadable: list[str] = []
    used_ids: set[str] = set()
    for path in sorted(directory.glob("*.json")):
        try:
            document = gc.parse_json(authority_path(root, path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            unreadable.append(path.name)
            continue
        if not isinstance(document, dict):
            # A valid JSON file that is not an object (`[]`, `null`) cannot be compared: fail closed.
            unreadable.append(path.name)
            continue
        if document.get(cfg["status_field"]) != cfg["answered_status"]:
            continue
        options = document.get("options")
        if options is not None and not isinstance(options, list):
            unreadable.append(path.name)
            continue
        ids = {path.stem}
        if isinstance(document.get("ref"), str):
            ids.add(document["ref"])
        if ids & used_ids:
            unreadable.append(path.name)
            continue
        used_ids.update(ids)
        texts = (
            [option_texts(o, cfg["min_option_chars"]) for o in options]
            if isinstance(options, list)
            else []
        )
        answered.append((ids, texts))
    return answered, unreadable


def repeat_problem(name: str, data: dict[str, Any], cfg: dict[str, Any], root: Path) -> str | None:
    """S06: no option repeats an option of an answered question unless the user reopened that question."""
    options = data.get("options")
    if not isinstance(options, list):
        return None
    answered, unreadable = answered_options(root, cfg)
    if unreadable:
        return (
            f"question `{name}`: cannot compare its options with the answered questions, unreadable: "
            f"{', '.join(unreadable)}"
        )
    reopens: set[str] = set()
    references = data.get(cfg["reopens_field"], [])
    if not isinstance(references, list):
        return f"question `{name}`: reopening references must be a list"
    if references:
        try:
            path = authority_path(root, root / cfg["user_evidence_file"])
            records = gc.parse_json(path.read_text(encoding="utf-8-sig"))
            if not isinstance(records, list) or not all(
                isinstance(r, dict)
                and set(r) == {"id", "quote", "reopens"}
                and isinstance(r["id"], str)
                and isinstance(r["quote"], str)
                and isinstance(r["reopens"], list)
                and all(isinstance(q, str) for q in r["reopens"])
                for r in records
            ):
                raise ValueError("invalid authoritative evidence records")
            if len({r["id"] for r in records}) != len(records):
                raise ValueError("duplicate evidence identity")
            authority = {r["id"]: r for r in records}
            for ref in references:
                if (
                    not isinstance(ref, dict)
                    or set(ref) != {"question_id", "evidence_id", "quote"}
                    or not all(isinstance(v, str) and v for v in ref.values())
                ):
                    raise ValueError("invalid reopening reference")
                record = authority[ref["evidence_id"]]
                if (
                    ref["question_id"] not in record["reopens"]
                    or not record["quote"]
                    or unicodedata.normalize("NFC", ref["quote"])
                    != unicodedata.normalize("NFC", record["quote"])
                ):
                    raise ValueError("reopening does not bind exact NFC user quotation")
                if ref["question_id"] in reopens:
                    raise ValueError("duplicate reopening reference")
                reopens.add(ref["question_id"])
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            return f"question `{name}`: invalid user evidence: {exc}"
    repeats: list[str] = []
    own = {name}
    for index, option in enumerate(options, start=1):
        mine = option_texts(option, cfg["min_option_chars"])
        if not mine:
            continue
        for ids, theirs in answered:
            if ids & own or not any(mine & t for t in theirs):
                continue
            label = sorted(ids)[0]
            if ids & reopens:
                continue
            repeats.append(f"option {index} repeats an option of the answered question `{label}`")
    if not repeats:
        return None
    hint = f"set `data.{cfg['reopens_field']}` to reopening records with question_id, evidence_id and quote"
    return f"question `{name}`: " + "; ".join(repeats) + f" ({hint})"


def problem(write: dict[str, Any], cfg: dict[str, Any], root: Path) -> list[str]:
    """Why this write is refused (empty when it passes)."""
    if write.get("op") not in WRITE_OPS or write.get("collection") != cfg["collection"]:
        return []
    data = write.get("data")
    if write.get("op") == "update" and isinstance(data, dict) and "options" not in data:
        return []
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("options"), list)
        or not data["options"]
    ):
        return ["question write requires nonempty options"]
    name = str(write.get("doc_id") or "?")
    checks = (
        evidence_problem(name, data, cfg["verified_field"]),
        checked_against_problem(name, data, cfg, root),
        repeat_problem(name, data, cfg, root),
    )
    return [c for c in checks if c]


def main() -> int:
    try:
        event = gc.parse_json(read_event())
        if (
            not isinstance(event, dict)
            or not isinstance(event.get("tool_name"), str)
            or not event["tool_name"].strip()
        ):
            raise ValueError("tool event requires a name")
        if event["tool_name"] != TOOL_NAME:
            return 0
        tool_input = event.get("tool_input")
        if not isinstance(tool_input, dict):
            raise ValueError("ArtifactData tool_input must be an object")
        cfg = gc.load()["question_guard"]
        if cfg["mode"] == "off":
            return 0
        writes, found = writes_of(tool_input, cfg["collection"])
        found.extend(p for w in writes for p in problem(w, cfg, gc.ROOT))
        if not found:
            return 0
        message = "question_guard: " + "; ".join(found)
        if cfg["mode"] == "warn":
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "additionalContext": message,
                        }
                    }
                )
            )
            return 0
        sys.stderr.write("BLOCKED by " + message + "\n")
        return 2
    except Exception as exc:
        sys.stderr.write(
            f"BLOCKED by question_guard: validation unavailable ({type(exc).__name__}: {exc})\n"
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
