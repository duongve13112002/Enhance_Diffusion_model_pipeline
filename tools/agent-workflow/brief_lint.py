"""Structured worker-brief contract (decisions 628-633).

Only recognized header fields carry policy. Body prose, quotations and task titles
are opaque. See README.md for field names and consumers.
"""

from __future__ import annotations

import argparse
import json
import ntpath
import os
import re
import sys
import unicodedata
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

# Protocol-bound: versioned field/value vocabulary, not model/deployment selections.
FOOTER_HEADING = "# Agent brief footer"
SHORT_KIND = "short"
KINDS = ("feature", "code", "review", "docs", "scout", "run", "trivial", SHORT_KIND)
SHORT_FIELDS = ("Goal", "Finish line", "Scope")
# Safety-bound: a short brief may change only these areas (decision 1230, D3); any other path,
# runtime code, profiles, prompts and contracts included, needs the full form.
SHORT_SCOPE_AREAS = ("docs", "tasks", "tests", "tools/agent-workflow")
# One path per item: a space, a word or another separator would hide a second path.
_SHORT_PATH = re.compile(r"[A-Za-z0-9_.*/-]+")
SETS_KINDS = ("feature", "code", "review")
APPROACH_KINDS = ("feature", "code")
TEST_SET_IDS = frozenset(
    {
        "config_profiles",
        "test_config_key_effect",
        "test_evidence_hash_scopes",
        "test_json_depth",
        "digest_pins",
        "changed_module_importers",
    }
)
RUN_IDS = frozenset({"one_job_smoke", "run_approval_gate_check", "gpu_preflight"})
FIELDS = (
    "Kind",
    "R-IDs",
    "Task file",
    "Root cause",
    "Class sweep",
    "Approach note",
    "Git",
    "Change",
    "Test sets",
    "Environment",
    "Run preconditions",
)
_HEADER = re.compile(r"^(" + "|".join(map(re.escape, FIELDS)) + r"): (.*)$")
_SHORT_HEADER = re.compile(r"^(" + "|".join(map(re.escape, SHORT_FIELDS)) + r"): (.*)$")
_RID = re.compile(r"R-[0-9]+[a-z]?")


class Finding(NamedTuple):
    rule: str
    line: int
    message: str


def _strip_footer(text: str) -> str:
    match = re.search(r"(?m)^" + re.escape(FOOTER_HEADING) + r"(?: \([^\r\n]*\))?[ \t]*\r?$", text)
    return text if match is None else text[: match.start()]


def _clean(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()


def _has_footer(text: str, footer: str | None) -> bool:
    canonical = _clean(footer) if footer is not None else ""
    return bool(canonical) and canonical in _clean(text[len(_strip_footer(text)) :])


def _rows(text: str, header: re.Pattern[str] = _HEADER) -> dict[str, list[tuple[int, str]]]:
    found: dict[str, list[tuple[int, str]]] = {}
    fenced = False
    for number, line in enumerate(_strip_footer(text).replace("\r\n", "\n").split("\n"), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else header.fullmatch(line)
        if match:
            found.setdefault(match[1].lower(), []).append((number, match[2]))
    return found


def header_fields(text: str) -> dict[str, tuple[int, str]]:
    """Only unique exact header fields are exposed to consumers."""
    return {key: rows[0] for key, rows in _rows(text).items() if len(rows) == 1}


def is_brief_message(text: str) -> bool:
    # Task tags are protocol markers; their titles never decide change semantics.
    folded = unicodedata.normalize("NFKC", text)
    folded = "".join(c for c in folded if unicodedata.category(c) != "Cf")
    markers = re.compile(r"^(?:[\s#>*_`+|-]|<!--)*(?:\[\s*new\s+task|kind\s*:)", re.IGNORECASE)
    return any(markers.match(line) for line in folded.splitlines()) or bool(
        set(_rows(text)) - {"git", "environment"}
    )


def is_fix_brief(text: str) -> bool:
    return header_fields(text).get("change", (0, ""))[1] == "fix"


def lint_brief(text: str) -> list[tuple[int, str]]:
    rows = _rows(text).get("git", [])
    return (
        []
        if len(rows) == 1 and rows[0][1] == "forbidden"
        else [(rows[0][0] if rows else 1, "exactly one Git: forbidden is required")]
    )


def _same_approach_task_path(approach: str, task: str) -> bool:
    windows = any(PureWindowsPath(p).drive or "\\" in p for p in (approach, task))
    if windows:
        return ntpath.normcase(ntpath.normpath(approach)) == ntpath.normcase(ntpath.normpath(task))
    return os.path.normcase(os.path.normpath(approach)) == os.path.normcase(os.path.normpath(task))


def _read(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return None


def read_task_file(root: Path, relative: str) -> tuple[str | None, str | None]:
    try:
        base = root.resolve()
        if any(p.casefold() == ".secrets" for p in re.split(r"[\\/]", relative)):
            return None, "private Task file refused"
        target = (base / relative).resolve()
        if (
            not target.is_relative_to(base)
            or target.suffix != ".md"
            or any(p.casefold() == ".secrets" for p in target.parts)
        ):
            return None, "Task file is outside the checkout"
        text = _read(target)
        return (text, None) if text is not None else (None, "Task file is unreadable")
    except (OSError, ValueError, RuntimeError):
        return None, "Task file cannot be resolved"


def task_file_findings(text: str, root: Path) -> tuple[str | None, list[Finding]]:
    row = header_fields(text).get("task file")
    if row is None:
        return None, []
    content, error = read_task_file(root, row[1])
    return content, [Finding("task-file", row[0], error)] if error else []


def _slice_ids(text: str) -> list[str]:
    ids: list[str] = []
    table = False
    for line in text.splitlines():
        if not line.startswith("|"):
            if table:
                break
            continue
        first = line.strip("|").split("|")[0].strip(" `*")
        if not table:
            table = first == "Slice"
        elif re.fullmatch(r"[A-Za-z0-9][\w.-]*", first):
            ids.append(first)
    return ids


def _id_set(value: str) -> set[str] | None:
    values = value.split(",")
    if (
        not values
        or any(not v or v.strip() != v for v in values)
        or len(set(values)) != len(values)
    ):
        return None
    return set(values)


def _short_scope_path(path: str) -> bool:
    """One repository-relative path inside a non-runtime area, or a Markdown file at the root."""
    parts = path.removesuffix("/").split("/")
    if not _SHORT_PATH.fullmatch(path) or any(part in ("", ".", "..") for part in parts):
        return False
    if len(parts) == 1 and path.endswith(".md"):
        return True
    return any(f"{path}/".startswith(f"{area}/") for area in SHORT_SCOPE_AREAS)


def _short_findings(text: str) -> list[Finding]:
    """The short form: goal, finish line and a scope with no runtime path (decision 1230, D3)."""
    rows = _rows(text, _SHORT_HEADER)
    findings = []
    for name in SHORT_FIELDS:
        found = rows.get(name.lower(), [])
        if len(found) != 1 or not found[0][1].strip():
            line = found[0][0] if found else 1
            message = f"a short brief needs exactly one {name}"
            findings.append(Finding(name.lower().replace(" ", "-"), line, message))
    scope = rows.get("scope", [])
    if len(scope) == 1 and scope[0][1].strip():
        refused = [p for p in scope[0][1].split(",") if not _short_scope_path(p.strip())]
        if refused:
            message = "not a non-runtime path, use the full form: " + ", ".join(refused)
            findings.append(Finding("scope", scope[0][0], message))
    return findings


def _json_object(value: str) -> dict[str, object]:
    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        out: dict[str, object] = {}
        for key, item in pairs:
            if key in out:
                raise ValueError("duplicate JSON key")
            out[key] = item
        return out

    raw = json.loads(value, object_pairs_hook=unique)
    if not isinstance(raw, dict):
        raise ValueError("expected an object")
    return raw


def lint_message(
    text: str, *, full: bool = False, footer: str | None = None, task_file_text: str | None = None
) -> list[Finding]:
    rows = _rows(text)
    header = header_fields(text)
    findings = [
        Finding("duplicate-field", group[1][0], f"duplicate {key}")
        for key, group in rows.items()
        if len(group) != 1
    ]

    def value(key: str) -> str:
        return header.get(key, (1, ""))[1]

    def require(key: str, valid: bool, message: str) -> None:
        if not valid:
            findings.append(Finding(key.replace(" ", "-"), header.get(key, (1, ""))[0], message))

    # The footer and the launcher already forbid Git writes and unset the variable for every
    # worker, so a short brief leaves both lines out; a line it does carry is still checked.
    short = full and value("kind") == SHORT_KIND
    require(
        "git",
        value("git") == "forbidden" or (short and "git" not in rows),
        "exactly one Git: forbidden is required",
    )
    try:
        environment = _json_object(value("environment"))
    except (ValueError, TypeError, RecursionError):
        environment = {}
    require(
        "environment",
        environment == {"ANTHROPIC_BASE_URL": "unset"} or (short and "environment" not in rows),
        'Environment must be {"ANTHROPIC_BASE_URL":"unset"}',
    )
    if not full:
        return findings
    kind = value("kind")
    require("kind", kind in KINDS, "Kind must be a canonical kind")
    if short:
        require("footer", _has_footer(text, footer), "canonical footer is required")
        return findings + _short_findings(text)
    require("change", value("change") in {"fix", "other"}, "Change must be fix or other")
    require("footer", _has_footer(text, footer), "canonical footer is required")
    if kind == "feature":
        ids = [item.strip() for item in value("r-ids").split(",")]
        require(
            "r-ids",
            len(set(ids)) == len(ids) and all(_RID.fullmatch(item) for item in ids),
            "feature requires unique canonical R-IDs",
        )
    sets = _id_set(value("test sets"))
    require(
        "test sets",
        (sets == set(TEST_SET_IDS) if kind in SETS_KINDS else sets == {"none"}),
        "Test sets must contain every canonical ID, or none for a non-code kind",
    )
    run = _id_set(value("run preconditions"))
    require(
        "run preconditions",
        run == (RUN_IDS if kind == "run" else {"none"}),
        "Run preconditions must contain the canonical run IDs, or none",
    )
    if value("change") == "fix" and kind != "review":
        for key in ("root cause", "class sweep"):
            require(key, bool(value(key).strip()), f"{key} is required for Change: fix")
    if kind in APPROACH_KINDS:
        approach = value("approach note")
        ok = bool(approach.strip()) and not _same_approach_task_path(approach, value("task file"))
        if approach.startswith("{"):
            try:
                waiver = _json_object(approach)
                ok = (
                    kind == "code"
                    and set(waiver) == {"mode", "reason", "read_file"}
                    and waiver["mode"] == "waived"
                    and all(
                        isinstance(waiver[k], str) and str(waiver[k]).strip()
                        for k in ("reason", "read_file")
                    )
                )
            except (ValueError, TypeError, RecursionError):
                ok = False
        require("approach note", ok, "Approach note needs a distinct path or a typed code waiver")
    if task_file_text is not None:
        # Slice IDs are exact identifiers, not meanings inferred from prose.
        body = _strip_footer(text)
        missing = [
            ident
            for ident in _slice_ids(task_file_text)
            if not re.search(rf"(?<![\w.-]){re.escape(ident)}(?![\w.-])", body)
        ]
        require("slices", not missing, "missing slice IDs: " + ", ".join(missing))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("briefs", nargs="+", type=Path)
    parser.add_argument("--require-footer", action="store_true")
    parser.add_argument("--brief", action="store_true")
    parser.add_argument(
        "--footer",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "tasks" / "AGENT_BRIEF_FOOTER.md",
    )
    args = parser.parse_args(argv)
    footer = _read(args.footer)
    failed = False
    for path in args.briefs:
        text = path.read_text(encoding="utf-8-sig")
        task, extra = task_file_findings(text, args.footer.parents[1]) if args.brief else (None, [])
        findings = lint_message(text, full=args.brief, footer=footer, task_file_text=task)
        for finding in [*findings, *extra]:
            print(f"{path}:{finding.line}: [{finding.rule}] {finding.message}")
            failed = True
        if args.require_footer and not args.brief and not _has_footer(text, footer):
            print(f"{path}: footer missing")
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
