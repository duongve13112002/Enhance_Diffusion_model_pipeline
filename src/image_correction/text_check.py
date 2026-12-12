"""Text verification of a rendered image (decisions 346, 347, 348, 512; R-262 case 6).

One pure judge shared by the generation coordinator and the text-edit path of T-AUTO-GAPS C2.
No language table and no spelling rule: the match is Unicode normalisation plus the OCR readers'
own multilingual output.

Modes (decisions 346, 347):

* ``strict``: Unicode NFC on both sides, then an exact comparison (case, diacritics, spacing and
  punctuation all count).
* ``lenient``: NFKC, then every letter is reduced to its Unicode base letter and case folded
  (``unicode_folding.fold_composed_letters``); spacing, punctuation and format characters
  (``Cf``: ZWSP, ZWJ, BOM, LRM) are dropped. The base comes from Unicode data only, in every
  script and for every language: a letter with a canonical decomposition loses its marks
  (``é``, ``ở``, ``й`` -> ``и``, ``ά`` loses its tone mark), and a letter whose Unicode name reads
  ``<BASE> WITH <modifier>`` is read as that named base (``đ`` -> ``d``, which Vietnamese writes
  without diacritics; by the same rule ``ø`` -> ``o``, ``ł`` -> ``l``, ``ħ`` -> ``h``). Marks
  that are independent characters (Thai, Devanagari, a mark with no base) stay, so a mark error
  there still fails. A letter Unicode does not name as a modified base still fails (``ð``,
  ``þ``, ``æ``), and a homoglyph from another script is never folded into Latin.
* ``off``: the text is reported ``not_checked`` with the label ``text not checked`` (decision 348).

Fail-closed invariant: ``matched`` only if at least ``min_agreeing_readers`` distinct, complete
readers (not failed, not truncated, no malformed row) each satisfy every expectation. A failed or
incomplete read is excluded from the quorum; too few readers left is ``unverified``. Nothing but
``matched`` verifies a text claim, and a reader that cannot be asked never turns into a pass.

A match unit is a contiguous run of whole OCR lines, so ``STOPS`` is not ``STOP``.
"""

# The quote delimiters below are look-alike characters by design.
# ruff: noqa: RUF001

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Final, Literal, Protocol

from image_correction.ocr_contracts import EVIDENCE_WIRE_VERSION, OBSERVED_READERS, OcrResponse
from image_correction.unicode_folding import fold_composed_letters

TEXT_CHECK_MODES: Final = frozenset({"lenient", "strict", "off"})
TextCheckMode = Literal["lenient", "strict", "off"]
TextStatus = Literal["matched", "mismatch", "unverified", "not_checked"]
ExpectationKind = Literal["present", "absent", "none"]

# Protocol-bound labels and reason codes (stable, searchable).
LABEL_TEXT_NOT_CHECKED: Final = "text not checked"
TEXT_OFF: Final = "text_off"
TEXT_PLANNER_BYPASSED: Final = "text_planner_bypassed"
TEXT_PLANNER_FAILED: Final = "text_planner_failed"
TEXT_MATCHED: Final = "text_matched"
TEXT_MISMATCH: Final = "text_mismatch"
TEXT_MISSING: Final = "text_missing"
TEXT_UNEXPECTED: Final = "text_unexpected"
TEXT_READER_UNAVAILABLE: Final = "text_reader_unavailable"
TEXT_READER_INCOMPLETE: Final = "text_reader_incomplete"
TEXT_READER_IDENTITY_UNVERIFIED: Final = "text_reader_identity_unverified"
TEXT_READER_DISSENT: Final = "text_reader_dissent"
TEXT_QUORUM_NOT_MET: Final = "text_quorum_not_met"
TEXT_READERS_DISAGREE: Final = "text_readers_disagree"
TEXT_EXPECTED_EMPTY: Final = "text_expected_empty"
TEXT_INVALID_EXPECTED: Final = "text_invalid_expected"
TEXT_INVALID_MODE: Final = "text_invalid_mode"
TEXT_INVALID_QUORUM: Final = "text_invalid_quorum"
TEXT_INVALID_IMAGE: Final = "text_invalid_image"
TEXT_DUPLICATE_READER: Final = "text_duplicate_reader"
NOT_CHECKED_REASONS: Final = frozenset({TEXT_OFF, TEXT_PLANNER_BYPASSED, TEXT_PLANNER_FAILED})

# Safety-bound: the fold is applied until it is stable; the loop is bounded, never open-ended.
_FOLD_ROUNDS: Final = 8
# Protocol-bound: the delimiter pairs a planner may wrap around an excerpt (opening, closing).
_QUOTE_PAIRS: Final = frozenset(
    {
        ('"', '"'),
        ("'", "'"),
        ("“", "”"),
        ("‘", "’"),
        ("„", "“"),
        ("‚", "‘"),
        ("«", "»"),
        ("»", "«"),
        ("‹", "›"),
        ("「", "」"),
        ("『", "』"),
        ("＂", "＂"),
        ("＇", "＇"),
    }
)
QUOTE_PAIRS: Final = _QUOTE_PAIRS
# Protocol-bound: every delimiter character of a pair. An excerpt that starts or ends with one of
# these but is not one whole pair has an asymmetric or unclosed outer quote and is refused.
QUOTE_CHARACTERS: Final = frozenset(char for pair in _QUOTE_PAIRS for char in pair)
# Safety-bound (Unicode bidi overrides U+202A-202E and isolates U+2066-2069): they reorder the
# displayed text, so an expected text that holds one is refused. The other format characters
# (``Cf``: zero width, direction marks, soft hyphen) follow the strict and lenient keys below.
BIDI_CONTROLS: Final = frozenset(
    chr(code) for code in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))
)


def strict_key(text: str) -> str:
    """Strict form: NFC only."""

    return unicodedata.normalize("NFC", text)


def _dropped(char: str, category: str) -> bool:
    return char.isspace() or category == "Cf" or category[0] in ("Z", "P")


def _fold_once(text: str) -> str:
    # Fold letters before compatibility normalization separates their marks. Independent
    # marks remain; invisible/punctuation removal never chooses a script or language.
    text = fold_composed_letters(unicodedata.normalize("NFKC", text))
    return "".join(char for char in text if not _dropped(char, unicodedata.category(char)))


def lenient_key(text: str) -> str:
    """Lenient form: stable under a repeat and under any prior normalisation form."""

    current = text
    for _ in range(_FOLD_ROUNDS):
        folded = _fold_once(current)
        if folded == current:
            return folded
        current = folded
    return current


@dataclass(frozen=True, slots=True)
class TextExpectation:
    """What the image must show: a text, the absence of a text, or no text at all."""

    kind: ExpectationKind
    text: str | None = None


@dataclass(frozen=True, slots=True)
class ReaderReading:
    """One reader's clean answer for one image."""

    reader_id: str
    identity_sha256: str
    lines: tuple[str, ...]
    complete: bool
    truncated: bool
    malformed_rows: int

    @property
    def is_complete(self) -> bool:
        return self.complete and not self.truncated and self.malformed_rows == 0


@dataclass(frozen=True, slots=True)
class ReaderFailure:
    """A reader that could not answer (error, timeout, refused or unreadable reply)."""

    reader_id: str
    reason_code: str = TEXT_READER_UNAVAILABLE


@dataclass(frozen=True, slots=True)
class ReaderVerdict:
    reader_id: str
    outcome: Literal["match", "mismatch", "excluded"]
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TextCheckResult:
    status: TextStatus
    mode: str
    label: str | None
    reason_codes: tuple[str, ...]
    verdicts: tuple[ReaderVerdict, ...]
    agreeing_readers: int
    min_agreeing_readers: int | None

    @property
    def verified(self) -> bool:
        """True only for ``matched``; ``not_checked`` never verifies a text claim."""

        return self.status == "matched"


def _result(
    status: TextStatus,
    mode: object,
    reasons: Iterable[str],
    *,
    verdicts: tuple[ReaderVerdict, ...] = (),
    agreeing: int = 0,
    quorum: object = None,
) -> TextCheckResult:
    return TextCheckResult(
        status=status,
        mode=mode if isinstance(mode, str) else "invalid",
        label=LABEL_TEXT_NOT_CHECKED if status == "not_checked" else None,
        reason_codes=tuple(sorted(set(reasons))),
        verdicts=verdicts,
        agreeing_readers=agreeing,
        min_agreeing_readers=quorum if type(quorum) is int else None,
    )


def not_checked(reason: str, *, mode: str = "off") -> TextCheckResult:
    """Decision 348: the text was not checked (switched off, or no expectation was derived)."""

    if reason not in NOT_CHECKED_REASONS:
        raise ValueError("not_checked reason must be one of NOT_CHECKED_REASONS")
    return _result("not_checked", mode, (reason,))


def reading_from_response(
    reader_id: str, response: OcrResponse, *, source_sha256: str | None = None
) -> ReaderReading | ReaderFailure:
    """Read one image. VLM votes require a byte-bound, matched upstream model observation."""

    if len(response.results) != 1 or response.results[0].index != 0:
        return ReaderFailure(reader_id, TEXT_READER_INCOMPLETE)
    item = response.results[0]
    identity = response.identity_sha256
    if reader_id in OBSERVED_READERS or response.reader in OBSERVED_READERS:
        observed = item.observation
        if (
            response.schema_ != EVIDENCE_WIRE_VERSION
            or observed is None
            or observed.status != "matched"
            or observed.model is None
            or observed.source_sha256 != source_sha256
        ):
            return ReaderFailure(reader_id, TEXT_READER_IDENTITY_UNVERIFIED)
        # The same upstream model cannot vote twice through different declaring profiles.
        identity = hashlib.sha256(f"{response.reader}\0{observed.model}".encode()).hexdigest()
    lines = tuple(line.plain_text for line in item.lines)
    if not lines and item.plain_text.strip():
        lines = tuple(item.plain_text.split("\n"))
    return ReaderReading(
        reader_id=reader_id,
        identity_sha256=identity,
        lines=lines,
        complete=item.complete,
        truncated=item.truncated,
        malformed_rows=item.malformed_rows,
    )


def _well_formed(text: object) -> bool:
    if type(text) is not str:
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return "\x00" not in text


def _expectation_problem(expectations: object, mode: str) -> str | None:
    if not isinstance(expectations, tuple) or not expectations:
        return TEXT_EXPECTED_EMPTY
    wanted: set[str] = set()
    removed: set[str] = set()
    for item in expectations:
        if not isinstance(item, TextExpectation) or item.kind not in ("present", "absent", "none"):
            return TEXT_INVALID_EXPECTED
        if item.kind == "none":
            if item.text is not None:
                return TEXT_INVALID_EXPECTED
            continue
        if not _well_formed(item.text) or not item.text or BIDI_CONTROLS & set(item.text):
            return TEXT_INVALID_EXPECTED
        key = lenient_key(item.text) if mode == "lenient" else strict_key(item.text)
        # A text that folds to nothing would match any image.
        if not key.strip():
            return TEXT_INVALID_EXPECTED
        (wanted if item.kind == "present" else removed).add(key)
    # The same text wanted and removed can never hold (and would excuse itself below).
    if wanted & removed:
        return TEXT_INVALID_EXPECTED
    return None


def _keys(lines: Sequence[str], mode: str) -> list[str]:
    fold = lenient_key if mode == "lenient" else strict_key
    return [fold(line) for line in lines]


def _joiner(mode: str) -> str:
    return "" if mode == "lenient" else "\n"


def _run_matches(expected: str, parts: Sequence[str], mode: str) -> bool:
    """True when whole lines ``parts`` read as ``expected``.

    Lenient mode drops spacing, so the lines are concatenated. Strict mode keeps spacing exact
    inside a line, but a line break stands for one whitespace run of the expected text (a sign
    drawn on two lines carries the prompt's single space).
    """

    if len(parts) == 1:
        return parts[0] == expected
    if mode == "lenient":
        return "".join(parts) == expected
    return re.fullmatch(r"\s+".join(map(re.escape, parts)), expected) is not None


def _run_spans(expected: str, keys: Sequence[str], mode: str) -> list[tuple[int, int]]:
    """Character spans of every whole-line run of ``expected`` in the joined reading."""

    joiner = _joiner(mode)
    offsets: list[int] = []
    position = 0
    for key in keys:
        offsets.append(position)
        position += len(key) + len(joiner)
    # A run starts and ends on a line with text (blank lines inside it only separate), and every
    # line break of a strict run needs one whitespace character of the expected text, so the work
    # is bounded by the expected text's length, not by the number of blank lines a reader returns.
    separator = len(joiner)
    filled = [index for index, key in enumerate(keys) if key]
    spans: list[tuple[int, int]] = []
    for position, start in enumerate(filled):
        if not expected.startswith(keys[start]):
            continue
        total = 0
        for end in filled[position:]:
            total += len(keys[end])
            if total + (end - start) * separator > len(expected):
                break
            if expected.endswith(keys[end]) and _run_matches(expected, keys[start : end + 1], mode):
                spans.append((offsets[start], offsets[end] + len(keys[end])))
    return spans


def _has_run(expected: str, keys: Sequence[str], mode: str) -> bool:
    return bool(_run_spans(expected, keys, mode))


def _occurrences(expected: str, joined: str, mode: str) -> list[tuple[int, int]]:
    """Every (overlapping) place ``expected`` occurs in the joined reading.

    Strict mode reads a whitespace run of the expected text as any whitespace run of the reading,
    so a removed text is also seen across a line break. The whitespace is matched possessively and
    a leading one only from the start of a run, so a reading of thousands of blank lines costs one
    pass over each run, not one per character of it; the occurrence kept for a run is its longest,
    and a shorter one inside it is excused (or not) with it, so the verdict is the same.
    """

    if mode == "lenient":
        found: list[tuple[int, int]] = []
        at = joined.find(expected)
        while at >= 0:
            found.append((at, at + len(expected)))
            at = joined.find(expected, at + 1)
        return found
    parts = [part for part in re.split(r"(\s+)", expected) if part]
    pieces = [r"\s++" if part.isspace() else re.escape(part) for part in parts]
    if parts and parts[0].isspace():
        pieces.insert(0, r"(?<!\s)")
    pattern = re.compile("".join(pieces))
    matches: list[tuple[int, int]] = []
    match = pattern.search(joined)
    while match is not None:
        matches.append((match.start(), match.end()))
        match = pattern.search(joined, match.start() + 1)
    return matches


def _judge_reading(
    reading: ReaderReading, expectations: tuple[TextExpectation, ...], mode: str
) -> tuple[bool, set[str]]:
    keys = _keys(reading.lines, mode)
    joined = _joiner(mode).join(keys)
    shows_text = bool(joined.strip())
    reasons: set[str] = set()
    verified: list[tuple[int, int]] = []
    for item in expectations:
        if item.kind != "present":
            continue
        assert item.text is not None
        expected = lenient_key(item.text) if mode == "lenient" else strict_key(item.text)
        spans = _run_spans(expected, keys, mode)
        if spans:
            verified.extend(spans)
        else:
            reasons.add(TEXT_MISMATCH if shows_text else TEXT_MISSING)
    for item in expectations:
        if item.kind == "none":
            if shows_text:
                reasons.add(TEXT_UNEXPECTED)
        elif item.kind == "absent":
            assert item.text is not None
            expected = lenient_key(item.text) if mode == "lenient" else strict_key(item.text)
            # An occurrence inside a whole-line run of a wanted text is that new text (the old
            # text contained in the new one); any other occurrence is a leftover.
            if any(
                not any(a <= start and end <= b for a, b in verified)
                for start, end in _occurrences(expected, joined, mode)
            ):
                reasons.add(TEXT_UNEXPECTED)
    return not reasons, reasons


def judge_text(
    expectations: tuple[TextExpectation, ...],
    readings: Sequence[ReaderReading | ReaderFailure],
    *,
    mode: str,
    min_agreeing_readers: int,
) -> TextCheckResult:
    """Pure verdict over the readers' answers; never raises on bad data, never passes on it."""

    if mode == "off":
        return not_checked(TEXT_OFF)
    if not isinstance(mode, str) or mode not in TEXT_CHECK_MODES:
        return _result("unverified", mode, (TEXT_INVALID_MODE,), quorum=min_agreeing_readers)
    if type(min_agreeing_readers) is not int or min_agreeing_readers < 1:
        return _result("unverified", mode, (TEXT_INVALID_QUORUM,))
    problem = _expectation_problem(expectations, mode)
    if problem is not None:
        return _result("unverified", mode, (problem,), quorum=min_agreeing_readers)
    ids = [reading.reader_id for reading in readings]
    identities = [item.identity_sha256 for item in readings if isinstance(item, ReaderReading)]
    if len(set(ids)) != len(ids) or len(set(identities)) != len(identities):
        return _result("unverified", mode, (TEXT_DUPLICATE_READER,), quorum=min_agreeing_readers)

    verdicts: list[ReaderVerdict] = []
    reasons: set[str] = set()
    matched = mismatched = 0
    for reading in readings:
        if isinstance(reading, ReaderFailure):
            verdicts.append(ReaderVerdict(reading.reader_id, "excluded", (reading.reason_code,)))
            reasons.add(reading.reason_code)
        elif not reading.is_complete:
            verdicts.append(ReaderVerdict(reading.reader_id, "excluded", (TEXT_READER_INCOMPLETE,)))
            reasons.add(TEXT_READER_INCOMPLETE)
        else:
            ok, why = _judge_reading(reading, expectations, mode)
            verdicts.append(
                ReaderVerdict(reading.reader_id, "match" if ok else "mismatch", tuple(sorted(why)))
            )
            matched += ok
            mismatched += not ok
            reasons |= why
    healthy = matched + mismatched

    def finish(status: TextStatus, codes: set[str]) -> TextCheckResult:
        return _result(
            status,
            mode,
            codes,
            verdicts=tuple(verdicts),
            agreeing=matched,
            quorum=min_agreeing_readers,
        )

    if healthy < min_agreeing_readers:
        return finish("unverified", reasons | {TEXT_QUORUM_NOT_MET})
    if matched >= min_agreeing_readers:
        extra = {TEXT_MATCHED} | ({TEXT_READER_DISSENT} if mismatched else set())
        return finish("matched", (reasons - {TEXT_MISMATCH, TEXT_MISSING}) | extra)
    if mismatched >= min_agreeing_readers:
        return finish("mismatch", reasons)
    return finish("unverified", reasons | {TEXT_READERS_DISAGREE})


class TextReader(Protocol):
    """One configured OCR reader (a client of an ``ocr-v1`` service)."""

    @property
    def reader_id(self) -> str: ...

    def read(self, image_bytes: bytes) -> OcrResponse:
        """Raise on any failure or timeout; the caller turns it into an excluded reader."""
        ...


def verify_text(
    expectations: tuple[TextExpectation, ...],
    image_bytes: bytes,
    *,
    mode: str,
    min_agreeing_readers: int,
    readers: Sequence[TextReader],
) -> TextCheckResult:
    """Ask every reader concurrently, then judge. ``off`` calls no reader."""

    if mode == "off":
        return not_checked(TEXT_OFF)
    if type(image_bytes) is not bytes or not image_bytes:
        return _result("unverified", mode, (TEXT_INVALID_IMAGE,), quorum=min_agreeing_readers)
    ids = [reader.reader_id for reader in readers]
    # Invalid arguments and duplicate ids are refused before any reader is asked.
    probe = judge_text(
        expectations,
        [ReaderFailure(reader_id) for reader_id in ids],
        mode=mode,
        min_agreeing_readers=min_agreeing_readers,
    )
    refusing = {TEXT_INVALID_MODE, TEXT_INVALID_QUORUM, TEXT_INVALID_EXPECTED}
    refusing |= {TEXT_EXPECTED_EMPTY, TEXT_DUPLICATE_READER}
    if refusing & set(probe.reason_codes):
        return probe
    if not readers:
        return probe

    source_sha256 = hashlib.sha256(image_bytes).hexdigest()

    def ask(reader: TextReader) -> ReaderReading | ReaderFailure:
        try:
            return reading_from_response(
                reader.reader_id, reader.read(image_bytes), source_sha256=source_sha256
            )
        except Exception:
            return ReaderFailure(reader.reader_id)

    with ThreadPoolExecutor(max_workers=len(readers)) as pool:
        readings = list(pool.map(ask, readers))
    return judge_text(expectations, readings, mode=mode, min_agreeing_readers=min_agreeing_readers)


@dataclass(frozen=True, slots=True)
class PromptExcerpt:
    text: str
    # The surrounding pair that was removed, recorded because the planner's text differed.
    quotes_stripped: tuple[str, str] | None
    # The quote delimiters that stay inside the text (literal sign text), recorded and sorted.
    inner_quotes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ExcerptCheck:
    excerpt: PromptExcerpt | None
    reason_code: str | None


def extract_prompt_excerpt(prompt: str, candidate: str) -> ExcerptCheck:
    """Bind an already structured text literal by exact NFC occurrence (decision 631).

    Delimiters, case and whitespace belong to the model/user-supplied literal. Code cannot
    remove them to make unsupported evidence match. Bidi controls remain a display-integrity
    refusal; OCR comparison is a separate operation.
    """

    if not _well_formed(prompt) or not _well_formed(candidate):
        return ExcerptCheck(None, TEXT_INVALID_EXPECTED)
    text = candidate
    if BIDI_CONTROLS & set(text):
        return ExcerptCheck(None, TEXT_INVALID_EXPECTED)
    if not text:
        return ExcerptCheck(None, TEXT_EXPECTED_EMPTY)
    normalized = strict_key(text)
    if normalized not in strict_key(prompt):
        return ExcerptCheck(None, TEXT_INVALID_EXPECTED)
    inner = tuple(sorted(set(normalized) & QUOTE_CHARACTERS))
    return ExcerptCheck(PromptExcerpt(normalized, None, inner), None)
