"""Name keys of numeral-bearing proper names (R3-NAME-IDENTITY P3, decisions 355 and 380).

A numeral in a generation keyword ("Landmark 81", "Henry VIII", "Apollo Eleven") is lifted
only when the knowledge service holds an approved concept whose preferred label or alias has
the same name key as the ENTITY excerpt. ``name-key-v1`` (protocol-bound;
``auto-bundle-request-v2`` names it; the format exists only on this branch, so it was amended
in place and keeps its version string):

1. ``fold_lexical_text`` (the lexical shadow fold: ``đ``→``d``, NFD, drop nonspacing marks,
   casefold, NFC), then split on runs of ASCII spaces and hyphens, the only separators.
2. Pieces. A separator-delimited token is one numeral piece when it is, as a whole, a Roman
   numeral of the gate's range (I-LXXXIX) or a cardinal number word of
   ``number_words.CARDINAL_WORDS`` or ``VIETNAMESE_CARDINALS``; otherwise each maximal ASCII
   digit run in it is a numeral piece and the rest are name pieces ("Landmark81" is "Landmark"
   and "81"). A Roman or worded tail glued to a name token ("HariII", "Levi", "Fourteen" inside
   a longer word) is no numeral: the glued word stays a plain name token. Punctuation also
   ends a word, so a query's "Henry VIII, king" holds the numeral VIII (a key itself has no
   punctuation).
3. The key is the name pieces joined, with every numeral piece written between two
   ``NUMERAL_MARK`` characters: "Landmark 81", "LANDMARK-81" and "landmark81" share the key
   ``landmark|81|``, "Henry VIII" is ``henry|viii|`` and "Louis XIV" is ``louis|xiv|``. The mark
   is not a letter, digit, mark or separator, so it never occurs inside a normalised token;
   wrapping each numeral (not only marking name/numeral changes) keeps two adjacent numerals
   and a numeral beside a joined name segment unambiguous. Letter-letter separators are
   still dropped ("Land mark 81" is "Landmark 81"). The key therefore fixes the numeral
   pieces of its text: "Hari II" (``hari|ii|``) and "Har III" (``har|iii|``) differ,
   "Fourteen" (``|fourteen|``) and "Four Teen" (``|four|teen``) differ, and a glued word
   shares no key with a separated numeral. Two texts share a key only when they differ in
   letter-letter separators, case, marks the fold removes or the choice of space or hyphen.
4. Allowlist: every character of the pieces is a letter with no numeric value, a spacing or
   nonspacing mark on a letter or mark, or an ASCII digit; the key holds at least one
   letter. Anything else (another space or punctuation character, a fullwidth,
   superscript, circled, Roman or non-ASCII digit, a numeric letter such as ``五``, an
   enclosing mark or a mark on a digit) has no key, so it never matches. The key proves no
   numeral by itself: the gate proved it on the prompt, the label side only needs equality.
5. Digit rules of fix round 1 stay: the ASCII digit runs of the text must equal those of its
   pieces ("Route 1-10", "Area 5-1", "Boeing 7 47" and a mark between digits have no key), and
   two numeral tokens (a digit run or a Roman token of I, V, X, L) never meet across a dropped
   space or hyphen ("Louis X IV", "Henry V III"), nor do two numeral pieces ("Audi A8 L").
   A key is never written unless ``is_name_key`` accepts it.
6. Exact equality only: no fuzzy, prefix or containment match ("landmak81" and
   "Landmark 81 Tower" do not match "Landmark 81"). The service checks a request key with
   ``is_name_key`` (the shape ``name_key`` writes: folded, allowlisted, balanced marks around
   digit runs and numerals only) and finds it in ``compact_name_text`` of the query (the same
   pieces and marks, no allowlist); a literal mark character in a query is a separator there,
   so user text never writes a mark.

The module is pure; the label keys are read per record from the snapshot's frozen evidence
document, never cached across calls or snapshots.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from typing import Final

from pydantic import ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.knowledge_text_projection import fold_lexical_text
from image_correction.number_words import CARDINAL_WORDS, VIETNAMESE_CARDINALS
from image_correction.references import LifecycleState, ReferenceConcept

NAME_KEY_VERSION: Final = "name-key-v1"
# Protocol-bound: a name key is at most the editor subject bound (the ENTITY excerpt it
# comes from is a roster subject), counting the numeral marks.
MAX_NAME_KEY_CHARACTERS: Final = 256
# Protocol-bound: the character that wraps each numeral piece of a key. It is none of the
# characters a key piece may hold, so no token can contain it.
NUMERAL_MARK: Final = "|"
# Safety-bound: the only numerals a key may hold. Other decimal digits are stable under
# NFKC but read as other numbers to a user of another script; they stay refused.
_DIGITS: Final = frozenset("0123456789")
# Safety-bound: the mark categories a key may hold, each only on a letter or another mark
# (spacing and nonspacing combining marks; never an enclosing mark, Me).
_KEY_MARKS: Final = frozenset({"Mn", "Mc"})
# Safety-bound: the maximal ASCII digit runs, the numerals a key must keep apart; and the
# split of a token into digit runs and the text between them.
_DIGIT_RUN: Final = re.compile(r"[0-9]+", re.ASCII)
_DIGIT_OR_REST: Final = re.compile(r"[0-9]+|[^0-9]+", re.ASCII)
# Protocol-bound: the separators the key splits on (and drops).
_SEPARATOR_RUN: Final = re.compile(r"[ \-]+")
# Safety-bound: where a dropped separator may not join two numeral tokens (a digit run or a
# Roman numeral token of the gate's range letters, I V X L).
_NUMERAL_TOKEN: Final = re.compile(r"[0-9]+|[ivxl]+")
# Safety-bound: a Roman numeral of the gate's range (I-LXXXIX, mirror of the gate's ``_ROMAN``;
# a parity test pins it), the only Roman tokens a prompt can waive. A larger numeral on a label
# is an ordinary name piece, which differs from every separated prompt numeral by its mark.
_ROMAN_NUMERAL: Final = re.compile(r"(?:xl|l?x{0,3})(?:ix|iv|v?i{0,3})")
# Safety-bound: the cardinal number words folded like a key, the worded numerals it marks.
_NUMBER_WORD_KEYS: Final = frozenset(
    fold_lexical_text(word) for word in CARDINAL_WORDS | VIETNAMESE_CARDINALS
)


class NameMatchError(ValueError):
    """A snapshot evidence document has no readable concept list."""


def _folded(text: str) -> str:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return fold_lexical_text(text)


def _bare(token: str) -> str:
    return "".join(char for char in token if unicodedata.category(char)[0] != "M")


def _word_char(char: str) -> bool:
    return unicodedata.category(char)[0] in "LMN"


def _numeral_token(token: str) -> bool:
    return _NUMERAL_TOKEN.fullmatch(_bare(token)) is not None


def _number_token(token: str) -> bool:
    """A whole token that is a Roman numeral of the gate's range or a cardinal number word."""

    bare = _bare(token)
    return bool(bare) and (_ROMAN_NUMERAL.fullmatch(bare) is not None or token in _NUMBER_WORD_KEYS)


def _pieces(folded: str) -> list[tuple[str, bool]]:
    """The (text, is_numeral) pieces of folded text, separators dropped."""

    pieces: list[tuple[str, bool]] = []
    for token in _SEPARATOR_RUN.split(folded):
        # Punctuation and symbols end a word too, so "VIII," in a query is the numeral VIII;
        # they stay in the text as plain pieces (a key refuses them, the query keeps them).
        for is_word, run in itertools.groupby(token, key=_word_char):
            text = "".join(run)
            if not is_word:
                pieces.append((text, False))
            elif _number_token(text):
                pieces.append((text, True))
            else:
                pieces.extend((part, part[0] in _DIGITS) for part in _DIGIT_OR_REST.findall(text))
    return pieces


def _marked(pieces: list[tuple[str, bool]]) -> str:
    return "".join(
        f"{NUMERAL_MARK}{text}{NUMERAL_MARK}" if numeral else text for text, numeral in pieces
    )


def compact_name_text(text: str) -> str:
    """``text`` as a name key would be written, with no allowlist: where keys are looked for.

    A literal ``NUMERAL_MARK`` in ``text`` is read as a separator, so only numeral pieces write
    marks ("Hari|II5" never holds the key of "Hari II").
    """

    return _marked(_pieces(_folded(text).replace(NUMERAL_MARK, " ")))


def _allowed(compact: str) -> bool:
    """Every character is an ASCII digit, a letter or a mark on a letter; one letter at least."""

    letter = False
    previous = ""
    for char in compact:
        category = unicodedata.category(char)
        if char in _DIGITS:
            pass
        elif unicodedata.numeric(char, None) is not None:
            return False
        elif category[0] == "L":
            letter = True
        elif category not in _KEY_MARKS or previous in _DIGITS or not previous:
            # An enclosing mark, or a mark on a digit or at the start, changes what the
            # digit reads as ("8" in a circle); it is never part of a key.
            return False
        previous = char
    return letter


def name_key(text: str) -> str | None:
    """The ``name-key-v1`` key of ``text``, or None when it has none (see the module doc)."""

    folded = _folded(text)
    pieces = _pieces(folded)
    compact = "".join(part for part, _ in pieces)
    if not _allowed(compact) or _DIGIT_RUN.findall(text) != _DIGIT_RUN.findall(compact):
        # A separator or a removed mark between digits would merge two numbers ("1-10").
        return None
    tokens = [token for token in _SEPARATOR_RUN.split(folded) if token]
    if any(
        _numeral_token(left) and _numeral_token(right) for left, right in itertools.pairwise(tokens)
    ):
        return None
    if any(
        left_numeral and right_numeral and _numeral_token(left) and _numeral_token(right)
        for (left, left_numeral), (right, right_numeral) in itertools.pairwise(pieces)
    ):
        # The same rule on pieces: "A8 L" is a digit run beside the Roman numeral L.
        return None
    key = _marked(pieces)
    # Fail closed: a key the service would refuse is no key (the service reads the same shape).
    return key if len(key) <= MAX_NAME_KEY_CHARACTERS and is_name_key(key) else None


def is_name_key(key: str) -> bool:
    """True when ``key`` has the shape ``name_key`` writes: a request key the service accepts.

    Name parts (even positions between marks) hold no digit; numeral parts (odd positions) are
    a digit run or a Roman or worded numeral; two numerals with no name between them are not
    two adjacent numeral tokens. Re-keying the key as text is not a test (``|0|l`` is the key of
    "0L" but "0 l" has none), so the shape is checked directly.
    """

    if not isinstance(key, str) or len(key) > MAX_NAME_KEY_CHARACTERS:
        return False
    if _folded(key) != key:
        return False
    parts = key.split(NUMERAL_MARK)
    if len(parts) % 2 == 0:
        return False
    compact = "".join(parts)
    if not _allowed(compact):
        return False
    for index, part in enumerate(parts):
        if index % 2 == 0:
            if _DIGIT_RUN.search(part):
                return False
        elif not (_DIGIT_RUN.fullmatch(part) or _number_token(part)):
            return False
    return not any(
        not between and _numeral_token(left) and _numeral_token(right)
        for left, between, right in zip(parts[1::2], parts[2::2], parts[3::2], strict=False)
    )


def concept_name_keys(evidence_document: str) -> frozenset[str]:
    """Name keys of every active concept label and alias a snapshot record joined.

    ``evidence_document`` is ``RetrievalRecord.evidence_document`` (bound into the snapshot
    by ``records_sha256``): each ``evidence`` item's ``subject`` is the joined assertion
    subject, a concept or an asset. Only concepts count; a label with no key adds nothing.
    Raises ``NameMatchError`` when the document or a concept in it does not validate.
    """

    try:
        document = loads_bounded(evidence_document, max_depth=MAX_STORED_JSON_DEPTH)
        items = document["evidence"]
        if not isinstance(items, list):
            raise TypeError("evidence must be a list")
        keys: set[str] = set()
        for item in items:
            subject = item["subject"]
            if not isinstance(subject, dict):
                raise TypeError("subject must be an object")
            if "concept_id" not in subject:
                continue
            concept = ReferenceConcept.model_validate(subject)
            if concept.lifecycle_state is not LifecycleState.ACTIVE:
                continue
            for label in (concept.preferred_label, *concept.labels.values()):
                key = name_key(label)
                if key is not None:
                    keys.add(key)
    except (KeyError, TypeError, ValueError, ValidationError):
        raise NameMatchError("snapshot evidence has no readable concept list") from None
    return frozenset(keys)


__all__ = [
    "MAX_NAME_KEY_CHARACTERS",
    "NAME_KEY_VERSION",
    "NUMERAL_MARK",
    "NameMatchError",
    "compact_name_text",
    "concept_name_keys",
    "is_name_key",
    "name_key",
]
