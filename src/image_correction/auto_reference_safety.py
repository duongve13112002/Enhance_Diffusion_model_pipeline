"""Prompt-safety allowlist for automatic references (R3-A3 invariant I3, A1 F1 and F1b).

In automatic mode a reference reaches an editor only when every text that reaches the
editor prompt is free of image naming, and the reference subject is a plain noun phrase.
Image indices are then assigned only by the A1 compiler from the final sent list.

``text_names_image`` works on a confusable skeleton, so spelling tricks do not hide an
image reference:

1. NFKD, then every combining mark (Mn, Me) and format character (Cf) is dropped, so
   fullwidth, parenthesized and accented forms (fullwidth ``IMAGE``, a parenthesized
   digit, a dotted capital I) fold to ASCII;
2. Cyrillic and Greek letters that look like Latin ones, the dotless i and the d with
   stroke are mapped to Latin; then the text is casefolded;
3. the text is split into tokens: Latin letter runs, digit runs and ``#``.

A text names an image when (a) a token is a reference word (``reference``, ``ref`` and
plurals), or (b) an image noun (``image``, ``img``, ``picture``, ``pic``, ``photo``,
``photograph``, ``figure``, ``fig``, ``input`` and their plurals) is

* directly followed by a number (digits, number words up to twenty, ordinals, Roman
  numerals) or ``#``, or by an index marker (``no``, ``number``, ``num``, ``nr``) and
  then a number: ``image 2``, ``image-2``, ``<image_2>``, ``image two``, ``image no. 2``;
* directly preceded by a number, an ordinal suffix (``2nd``) or a relative word
  (``other``, ``another``, ``last``, ``previous``, ``prior``, ``next``, ``former``,
  ``latter``, ``final``, ``both``, ``each``, ``these``, ``those``, ``above``, ``below``,
  ``provided``, ``given``, ``attached``, ``supplied``), or preceded by one of those with
  only another image noun between them (``the second input image``).

"A photo of two cats" is not refused (the number does not index the noun). The rule is
still a conservative over-approximation: "one picture on the wall" is refused, which
only caps the job at review (named limit L4: English image nouns; other languages rely
on the letters-only subject rule).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT

# Safety-bound: confusable letters folded to Latin before matching (Cyrillic, Greek,
# dotless i, d with stroke). Lowercase and uppercase forms are both listed.
_CONFUSABLES = str.maketrans(
    {
        "\u0430": "a",
        "\u0432": "b",
        "\u0435": "e",
        "\u0451": "e",
        "\u043a": "k",
        "\u043c": "m",
        "\u043d": "h",
        "\u043e": "o",
        "\u0440": "p",
        "\u0441": "c",
        "\u0442": "t",
        "\u0443": "y",
        "\u0445": "x",
        "\u0456": "i",
        "\u0457": "i",
        "\u0458": "j",
        "\u0455": "s",
        "\u0501": "d",
        "\u0261": "g",
        "\u04bb": "h",
        "\u04cf": "l",
        "\u051b": "q",
        "\u051d": "w",
        "\u0410": "a",
        "\u0412": "b",
        "\u0415": "e",
        "\u041a": "k",
        "\u041c": "m",
        "\u041d": "h",
        "\u041e": "o",
        "\u0420": "p",
        "\u0421": "c",
        "\u0422": "t",
        "\u0423": "y",
        "\u0425": "x",
        "\u0406": "i",
        "\u0408": "j",
        "\u0405": "s",
        "\u03b1": "a",
        "\u03b2": "b",
        "\u03b5": "e",
        "\u03b9": "i",
        "\u03ba": "k",
        "\u03bd": "v",
        "\u03bf": "o",
        "\u03c1": "p",
        "\u03c4": "t",
        "\u03c5": "u",
        "\u03c7": "x",
        "\u03b3": "y",
        "\u03bc": "m",
        "\u0391": "a",
        "\u0392": "b",
        "\u0395": "e",
        "\u0396": "z",
        "\u0397": "h",
        "\u0399": "i",
        "\u039a": "k",
        "\u039c": "m",
        "\u039d": "n",
        "\u039f": "o",
        "\u03a1": "p",
        "\u03a4": "t",
        "\u03a5": "y",
        "\u03a7": "x",
        "\u0131": "i",
        "\u0237": "j",
        "\u0111": "d",
        "\u0110": "d",
        "\u0142": "l",
        "\u0141": "l",
        "\xf8": "o",
        "\xd8": "o",
    }
)
_TOKEN = re.compile(r"[a-z]+|[0-9]+|#")
_IMAGE_NOUNS = frozenset(
    {"image", "img", "picture", "pic", "photo", "photograph", "figure", "fig", "input"}
)
_IMAGE_PLURALS = frozenset(
    {
        "images",
        "imgs",
        "pictures",
        "pics",
        "photos",
        "photographs",
        "figures",
        "figs",
        "inputs",
    }
)
_REFERENCE_WORDS = frozenset({"reference", "references", "ref", "refs"})
_NUMBER_WORDS = frozenset(
    {
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "thirteen",
        "fourteen",
        "fifteen",
        "sixteen",
        "seventeen",
        "eighteen",
        "nineteen",
        "twenty",
        "first",
        "second",
        "third",
        "fourth",
        "fifth",
        "sixth",
        "seventh",
        "eighth",
        "ninth",
        "tenth",
        "eleventh",
        "twelfth",
        "thirteenth",
        "fourteenth",
        "fifteenth",
        "sixteenth",
        "seventeenth",
        "eighteenth",
        "nineteenth",
        "twentieth",
        "ii",
        "iii",
        "iv",
        "v",
        "vi",
        "vii",
        "viii",
        "ix",
        "x",
    }
)
# Index markers that follow an image noun ("image no. 2") and ordinal suffixes that
# precede one ("2nd image"); "no" before a noun ("no image") is ordinary text.
_INDEX_MARKERS = frozenset({"no", "number", "num", "nr"})
_ORDINAL_SUFFIXES = frozenset({"st", "nd", "rd", "th"})
_RELATIVE_WORDS = frozenset(
    {
        "other",
        "another",
        "last",
        "previous",
        "prior",
        "next",
        "former",
        "latter",
        "final",
        "both",
        "each",
        "these",
        "those",
        "above",
        "below",
        "provided",
        "given",
        "attached",
        "supplied",
    }
)
# Safety-bound: the only non-letter characters a reference subject may contain.
_SUBJECT_PUNCTUATION = frozenset({" ", "-", "'", "\u2019"})
_WINDOW = 2


def skeleton_tokens(text: str) -> list[str]:
    """Return the confusable-folded tokens of ``text``."""

    decomposed = unicodedata.normalize("NFKD", text)
    kept = "".join(
        character
        for character in decomposed
        if unicodedata.category(character) not in {"Mn", "Me", "Cf"}
    )
    folded = kept.translate(_CONFUSABLES).casefold()
    return _TOKEN.findall(folded)


def _is_number(token: str) -> bool:
    return token.isdigit() or token in _NUMBER_WORDS


def _names_index_after(tokens: list[str], position: int) -> bool:
    """``image 2``, ``image #2``, ``image two``, ``image no. 2``, ``image number two``."""

    following = tokens[position + 1 : position + 1 + _WINDOW]
    if not following:
        return False
    first = following[0]
    if _is_number(first) or first == "#":
        return True
    return first in _INDEX_MARKERS and len(following) > 1 and _is_number(following[1])


def _names_index_before(tokens: list[str], position: int) -> bool:
    """``second image``, ``2nd image``, ``2 images``, ``other image``, ``both images``."""

    preceding = tokens[max(0, position - _WINDOW) : position]
    if not preceding:
        return False
    last = preceding[-1]
    if _is_number(last) or last in _ORDINAL_SUFFIXES or last in _RELATIVE_WORDS or last == "#":
        return True
    # One word may sit between an ordinal or relative word and the noun only when that
    # word is itself an image noun ("the second input image", "another reference photo").
    if len(preceding) == _WINDOW and (last in _IMAGE_NOUNS or last in _IMAGE_PLURALS):
        earlier = preceding[0]
        return _is_number(earlier) or earlier in _RELATIVE_WORDS
    return False


def text_names_image(text: str) -> bool:
    """Return True when ``text`` may name an input image (see the module docstring)."""

    tokens = skeleton_tokens(text)
    for position, token in enumerate(tokens):
        if token in _REFERENCE_WORDS:
            return True
        if (token in _IMAGE_NOUNS or token in _IMAGE_PLURALS) and (
            _names_index_after(tokens, position) or _names_index_before(tokens, position)
        ):
            return True
    return False


def any_text_names_image(texts: Iterable[str]) -> bool:
    return any(text_names_image(text) for text in texts)


def subject_is_safe(subject: str | None) -> bool:
    """A subject is letters (with marks), spaces, hyphens and apostrophes only.

    It must be non-blank, within the A1 subject bound and contain no image noun or
    reference word, so it can never carry a role, an instruction or an index.
    """

    if not isinstance(subject, str) or not subject.strip():
        return False
    if len(subject) > MAX_REFERENCE_SUBJECT:
        return False
    for character in subject:
        category = unicodedata.category(character)
        if category[0] in {"L", "M"}:
            continue
        if character in _SUBJECT_PUNCTUATION:
            continue
        return False
    tokens = set(skeleton_tokens(subject))
    return not (tokens & (_IMAGE_NOUNS | _IMAGE_PLURALS | _REFERENCE_WORDS))


def transfer_text_is_safe(text: str) -> bool:
    """A curator transfer phrase may not name an image or carry sentence punctuation."""

    if not isinstance(text, str) or not text.strip() or len(text) > MAX_REFERENCE_SUBJECT:
        return False
    if any(character in text for character in ".;:!?<>\r\n\t"):
        return False
    if any(unicodedata.category(character)[0] == "C" for character in text):
        return False
    return not text_names_image(text)


__all__ = [
    "any_text_names_image",
    "skeleton_tokens",
    "subject_is_safe",
    "text_names_image",
    "transfer_text_is_safe",
]
