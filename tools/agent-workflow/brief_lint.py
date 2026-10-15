"""Reject a worker brief that asks the worker to run Git writes (R3 audit F-10, P-10).

Usage: python -B -I brief_lint.py [--require-footer] <brief.md>...
Exit 0: clean. Exit 1: findings (one `file:line: text` per hit). Workers never commit, merge, stash,
push or create branches (footer rule 2; the PM does). Only Git actions are flagged: `git <verb>`, a
branch-creating phrase, or a bare verb followed by a Git object in the same clause ("merge the
masks" or "commit the transaction" are plain English and pass). Checked per clause (split on commas
and but/and/then/so/or/nor): a clause with a negation ("do not", "is forbidden", "is denied") or the
PM before the verb is allowed, and that allowance carries to the next list item of a Git verb ("never
merge, stash or push") but not across but/then/so. Not checked: the footer block, fenced code,
blockquotes, inline code, double- and single-quoted text.
"""

from __future__ import annotations

import argparse
import bisect
import re
import sys
from pathlib import Path

FOOTER_HEADING = "# Agent brief footer"

_VERBS = r"(?:commit|merge|stash|push|rebase|cherry-pick)"
# Bare verb in imperative or infinitive form; "commits", "merged", "merge-tree", "merge check" do not match.
_VERB = re.compile(
    rf"(?<![\w-]){_VERBS}(?![\w-])"
    r"(?!\s+(?:check|gate|base|conflicts?|procedure|candidates?|commits?|requests?)\b)",
    re.IGNORECASE,
)
_GIT_CMD = re.compile(rf"(?<![\w-])git\s+{_VERBS}(?![\w-])", re.IGNORECASE)
# A Git object after the verb makes the bare verb a Git action.
_OBJECT = re.compile(
    r"\b(?:changes?|commits?|branch(?:es)?|worktree|HEAD|origin|upstream|remote|main|master|locally|"
    r"the\s+batch|REFNAME)\b",
    re.IGNORECASE,
)
_BRANCH = re.compile(
    r"(?<![\w-])(?:(?:create|make|open|cut|start|switch\s+to|check\s*out)\s+"
    r"(?:an?\s+|the\s+|your\s+)?(?:new\s+|own\s+|separate\s+)?branch"
    r"|branch\s+off|git\s+branch|git\s+checkout\s+-b|git\s+switch\s+-c)(?![\w-])",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:do\s+not|don't|dont|never|must\s+not|may\s+not|cannot|can't|not\s+allowed|forbidden|"
    r"denied|without|no\s+one|nobody|not)\b",
    re.IGNORECASE,
)
_PM = re.compile(r"\bPM\b")
_LQ, _RQ = chr(0x201C), chr(0x201D)
_QUOTED = re.compile(rf'"[^"\n]*"|{_LQ}[^{_RQ}\n]*{_RQ}|(?<!\w)\'[^\'\n]*\'(?!\w)')
_CODE = re.compile(r"`[^`\n]*`")
_REF_LIKE = re.compile(r"[\w.-]+/[\w./-]+|[A-Za-z][\w.]*-[\w.-]*\d{6,}")
_SENTENCE_END = re.compile(r"(?<=[.;:!?])\s+|\s+[-" + chr(0x2013) + chr(0x2014) + r"]\s+")
_CLAUSE_SEP = re.compile(
    r"\s*,\s*(?:(?:but|and|then|so|or|nor)\s+)?|\s+(?:but|and|then|so|or|nor)\s+", re.IGNORECASE
)
_NO_CARRY = {"but", "then", "so"}
_LIST_START = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\||#)")


def _strip_footer(text: str) -> str:
    cut = text.find(FOOTER_HEADING)
    return text if cut < 0 else text[:cut]


def _mask(text: str) -> str:
    """Blank quoted text and code (same length); a ref-like code span becomes the word REFNAME."""

    def code(match: re.Match[str]) -> str:
        span = match.group()
        if len(span) >= 9 and _REF_LIKE.fullmatch(span[1:-1]):
            return ("REFNAME" + " " * len(span))[: len(span)]
        return " " * len(span)

    text = _CODE.sub(code, text)
    return _QUOTED.sub(lambda m: " " * len(m.group()), text)


def _blocks(text: str) -> list[list[tuple[int, str]]]:
    """Paragraph blocks of (line number, stripped line); wrapped lines of one paragraph stay together."""
    blocks: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    in_fence = False
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            skip = True
        else:
            skip = in_fence or stripped.startswith(">")
        if skip or not stripped or _LIST_START.match(line):
            if current:
                blocks.append(current)
            current = []
        if skip or not stripped:
            continue
        current.append((number, stripped))
    if current:
        blocks.append(current)
    return blocks


def _segments(text: str, pattern: re.Pattern[str]) -> list[tuple[int, str, str]]:
    """(start offset, segment, lower-cased separator before it) for each piece between separators."""
    out: list[tuple[int, str, str]] = []
    pos, before = 0, ""
    for match in pattern.finditer(text):
        out.append((pos, text[pos : match.start()], before))
        pos, before = match.end(), match.group().strip().lower()
    out.append((pos, text[pos:], before))
    return out


def _lint_sentence(sentence: str) -> int | None:
    """Offset of the first Git-write request in the sentence, or None."""
    carry = False
    for start, clause, separator in _segments(sentence, _CLAUSE_SEP):
        words = re.findall(r"[a-z]+", separator)
        inherit = carry and bool(separator) and not (words and words[-1] in _NO_CARRY)
        git = _GIT_CMD.search(clause) or _BRANCH.search(clause)
        bare = _VERB.search(clause)
        hit = git or bare
        if hit is None:
            carry = False
            continue
        is_action = git is not None or (
            bare is not None and _OBJECT.search(clause[bare.end() :]) is not None
        )
        allowed = bool(_NEGATION.search(clause) or _PM.search(clause[: hit.start()])) or inherit
        if is_action and not allowed:
            return start + hit.start()
        carry = allowed
    return None


def lint_brief(text: str) -> list[tuple[int, str]]:
    """Return (1-based line number, offending sentence) for every worker Git-write request."""
    findings: list[tuple[int, str]] = []
    for block in _blocks(_strip_footer(text)):
        joined = _mask(" ".join(line for _, line in block))
        starts: list[int] = []
        offset = 0
        for _, line in block:
            starts.append(offset)
            offset += len(line) + 1
        for s_start, sentence, _ in _segments(joined, _SENTENCE_END):
            found = _lint_sentence(sentence)
            if found is not None:
                index = bisect.bisect_right(starts, s_start + found) - 1
                findings.append((block[index][0], sentence.strip()))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("briefs", nargs="+", type=Path)
    parser.add_argument(
        "--require-footer", action="store_true", help="also fail when the footer heading is absent"
    )
    args = parser.parse_args(argv)
    failed = False
    for path in args.briefs:
        text = path.read_text(encoding="utf-8")
        for number, sentence in lint_brief(text):
            print(f"{path}:{number}: worker Git write requested: {sentence}")
            failed = True
        if args.require_footer and FOOTER_HEADING not in text:
            print(f"{path}: footer missing")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
