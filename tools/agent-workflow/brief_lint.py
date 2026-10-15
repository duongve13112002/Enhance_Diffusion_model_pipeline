"""Reject a worker brief that asks the worker to run Git writes (R3 audit F-10, P-10).

Usage: python -B -I brief_lint.py [--require-footer] <brief.md>...
Exit 0: clean. Exit 1: findings (one `file:line: text` per hit). Workers never commit, merge, stash,
push or create branches (footer rule 2; the PM does). The footer block, fenced code, inline code,
blockquotes and double-quoted text (user words, quotations) are not checked, and neither is a
sentence that negates the action ("do not commit", "never merge") or names the PM as the actor.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

FOOTER_HEADING = "# Agent brief footer"

# Verb forms that mean "do it" (imperative or infinitive); "commits", "merged", "merge-tree", "merge check" do not match.
_VERB = re.compile(
    r"(?<![\w-])(?:git\s+)?(?:commit|merge|stash|push|rebase|cherry-pick)(?![\w-])"
    r"(?!\s+(?:check|gate|base|conflicts?|procedure|candidates?|commits?|requests?)\b)",
    re.IGNORECASE,
)
_BRANCH = re.compile(
    r"(?<![\w-])(?:(?:create|make|open|cut|start|switch\s+to|check\s*out)\s+(?:an?\s+|the\s+|your\s+)?(?:new\s+|own\s+|separate\s+)?branch"
    r"|branch\s+off|git\s+branch|git\s+checkout\s+-b|git\s+switch\s+-c)(?![\w-])",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:do\s+not|don't|dont|never|must\s+not|may\s+not|cannot|can't|not\s+allowed|forbidden|denied|without|no\s+one|nobody|not)\b|"
    r"\bPM\b",
    re.IGNORECASE,
)
_QUOTED = re.compile(r'"[^"\n]*"|“[^”\n]*”|`[^`\n]*`')
_SENTENCE_END = re.compile(r"(?<=[.;:!?])\s+|\s+[-" + chr(0x2013) + chr(0x2014) + r"]\s+")


def _strip_footer(text: str) -> str:
    cut = text.find(FOOTER_HEADING)
    return text if cut < 0 else text[:cut]


def lint_brief(text: str) -> list[tuple[int, str]]:
    """Return (1-based line number, offending sentence) for every worker Git-write request."""
    findings: list[tuple[int, str]] = []
    in_fence = False
    for number, line in enumerate(_strip_footer(text).splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or stripped.startswith(">"):
            continue
        visible = _QUOTED.sub(" ", line)
        for sentence in _SENTENCE_END.split(visible):
            hit = _VERB.search(sentence) or _BRANCH.search(sentence)
            if hit is None or _NEGATION.search(sentence[: hit.start()]):
                continue
            findings.append((number, sentence.strip()))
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
