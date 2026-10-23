"""Decision 342: the optional named-person block of the generation pipeline (best effort).

``generation_pipeline.likeness`` lists the names a deployment does not want rendered. With the
block on, admission refuses a request whose prompt (or caller-supplied enhanced prompt) contains
a listed name, before any job or model call exists. This is a text match, not recognition: an
alias, a misspelling or a description that is not listed is served, so it is not a safety
control and no hard safety invariant depends on it.

The match is Unicode-aware: both sides are casefolded, the diacritics are folded (a prompt typed
without them still matches, R-261 T6) and a match must stand on word boundaries, except next to
a script that is written without spaces.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from typing import Final

# Protocol-bound: the refusal code the HTTP route and the job store carry.
LIKENESS_REFUSAL_CODE: Final = "named_person_likeness_blocked"

# Unicode letters of an unspaced script (CJK, Thai, ...) carry the category ``Lo``; a name
# written in one has no space-bounded edge, so its edge needs no boundary (Unicode data).
_UNSPACED_LETTER: Final = "Lo"


def fold_text(text: str) -> str:
    """Casefold, drop combining marks, map ``đ`` to ``d`` and collapse whitespace runs."""

    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    kept = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(kept.split())


def name_problem(name: str) -> str | None:
    """Why ``name`` cannot be a listed name, else ``None`` (used by the profile validator)."""

    if any(unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Co", "Cn"} for ch in name):
        return "contains a control, format or unassigned character"
    folded = fold_text(name)
    if not any(ch.isalnum() for ch in folded):
        return "contains no letter or digit"
    return None


def _edge_ok(folded_text: str, index: int, name_edge: str) -> bool:
    if unicodedata.category(name_edge) == _UNSPACED_LETTER:
        return True
    return not folded_text[index].isalnum()


def matching_names(names: Iterable[str], *texts: str) -> tuple[str, ...]:
    """The listed names (as written in the profile) found in any of ``texts``, in list order."""

    folded_texts = [fold_text(text) for text in texts]
    found: list[str] = []
    for name in names:
        needle = fold_text(name)
        if not needle:
            continue
        for haystack in folded_texts:
            if _contains(haystack, needle):
                found.append(name)
                break
    return tuple(found)


def _contains(haystack: str, needle: str) -> bool:
    start = haystack.find(needle)
    while start != -1:
        before, after = start - 1, start + len(needle)
        if (before < 0 or _edge_ok(haystack, before, needle[0])) and (
            after >= len(haystack) or _edge_ok(haystack, after, needle[-1])
        ):
            return True
        start = haystack.find(needle, start + 1)
    return False


__all__ = ["LIKENESS_REFUSAL_CODE", "fold_text", "matching_names", "name_problem"]
