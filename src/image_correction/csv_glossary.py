"""Admin-configured UTF-8 CSV glossary loading, matching, rendering, and prompt hinting."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from image_correction.text_carriers import _is_word, _splits_word
from image_correction.unicode_folding import base_letter, fold_composed_letters

if TYPE_CHECKING:
    from image_correction.config import GlossarySettings
    from image_correction.paths import ProjectPaths

GlossaryRenderMode = Literal["replace", "annotate"]
GlossaryMatchPass = Literal["exact", "folded", "restored"]

# Protocol-bound: SHA-256 hex digest format for optional CSV pinning.
_SHA256_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")
# Protocol-bound: deterministic whitespace collapse helper for tokens, gaps, and CSV cells.
_WHITESPACE_RUN: Final = re.compile(r"\s+")
# Protocol-bound: tie-break preference when two passes cover an identical span.
_PASS_PRIORITY: Final[dict[GlossaryMatchPass, int]] = {
    "exact": 0,
    "restored": 1,
    "folded": 2,
}
# Safety-bound: bounds in-memory CSV decode when reading an admin-configured glossary file.
_MAX_GLOSSARY_CSV_BYTES: Final = 16 * 1024 * 1024


class GlossaryError(ValueError):
    """Raised fail-closed when a CSV glossary file or option cannot be admitted safely."""


@dataclass(frozen=True, slots=True)
class GlossaryMatch:
    """One resolved non-overlapping glossary match mapped to exact original offsets."""

    start: int
    end: int
    matched: str
    source: str
    target: str
    match_pass: GlossaryMatchPass


@dataclass(frozen=True, slots=True)
class GlossaryHint:
    """One deduplicated meaning hint derived from glossary matches on prompt/query text."""

    source: str
    matched: str
    target: str
    match_pass: GlossaryMatchPass


@dataclass(frozen=True, slots=True)
class GlossaryRenderResult:
    """Rendered text alongside resolved matches and count of modified spans."""

    text: str
    matches: tuple[GlossaryMatch, ...]
    applied_count: int


@dataclass(frozen=True, slots=True)
class _WordToken:
    start: int
    end: int
    raw: str
    exact_key: str
    folded_key: str


@dataclass(frozen=True, slots=True)
class _GlossaryEntry:
    source: str
    target: str
    exact_tokens: tuple[str, ...]
    folded_tokens: tuple[str, ...]
    gaps: tuple[str, ...]
    prefix: str
    suffix: str

    @property
    def word_count(self) -> int:
        return len(self.exact_tokens)


def _collapse_spaces(text: str) -> str:
    return " ".join(text.split())


def _normalize_gap(gap: str) -> str:
    if not gap:
        return ""
    if gap.isspace():
        return " "
    return _WHITESPACE_RUN.sub(" ", unicodedata.normalize("NFC", gap)).casefold()


def _has_control_chars(text: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in text)


def _tokenize_with_gaps(text: str) -> tuple[tuple[_WordToken, ...], tuple[str, ...]]:
    """Extract contiguous Unicode word-token spans in ``text`` without NFD/NFC index drift."""

    tokens: list[_WordToken] = []
    index = 0
    length = len(text)
    while index < length:
        if _is_word(text[index]):
            start = index
            end = index + 1
            while end < length and _splits_word(text[end - 1], text[end]):
                end += 1
            raw = text[start:end]
            tokens.append(
                _WordToken(
                    start=start,
                    end=end,
                    raw=raw,
                    exact_key=unicodedata.normalize("NFC", raw).casefold(),
                    folded_key=fold_composed_letters(raw),
                )
            )
            index = end
        else:
            index += 1
    gaps = tuple(
        _normalize_gap(text[tokens[pos].end : tokens[pos + 1].start])
        for pos in range(len(tokens) - 1)
    )
    return tuple(tokens), gaps


def _char_marks_and_base(char: str) -> tuple[str, frozenset[str]]:
    base = base_letter(char)
    modifier = frozenset({"_WITH"}) if base != char else frozenset()
    parts = list(unicodedata.normalize("NFD", base))
    marks = modifier | {part for part in parts if unicodedata.category(part).startswith("M")}
    stripped = "".join(part for part in parts if not unicodedata.category(part).startswith("M"))
    return stripped.casefold(), marks


def _tokens_restoration_compatible(original_raw: str, restored_raw: str) -> bool:
    """Permit adding marks onto unmarked characters; refuse altering existing explicit marks."""

    if fold_composed_letters(original_raw) != fold_composed_letters(restored_raw):
        return False
    orig_nfc = unicodedata.normalize("NFC", original_raw).casefold()
    rest_nfc = unicodedata.normalize("NFC", restored_raw).casefold()
    if orig_nfc == rest_nfc:
        return True
    if orig_nfc == fold_composed_letters(original_raw):
        return True
    if len(orig_nfc) != len(rest_nfc):
        return False
    for orig_char, rest_char in zip(orig_nfc, rest_nfc, strict=True):
        orig_base, orig_marks = _char_marks_and_base(orig_char)
        rest_base, rest_marks = _char_marks_and_base(rest_char)
        if orig_base != rest_base:
            return False
        if orig_marks and orig_marks != rest_marks:
            return False
    return True


def _split_parenthetical_variants(cell: str) -> tuple[str, ...]:
    """Split ``Base (alias1) (alias2)`` into normalized variants; fail on malformed parens."""

    variants: list[str] = []
    base_parts: list[str] = []
    depth = 0
    group_start = -1
    last_slice = 0
    for idx, ch in enumerate(cell):
        if ch == "(":
            if depth > 0:
                raise GlossaryError("nested parentheses in glossary source term are unsupported")
            base_parts.append(cell[last_slice:idx])
            depth = 1
            group_start = idx + 1
        elif ch == ")":
            if depth == 0:
                raise GlossaryError("unmatched closing parenthesis in glossary source term")
            inner = _collapse_spaces(cell[group_start:idx])
            if not inner:
                raise GlossaryError("empty parenthetical alias in glossary source term")
            variants.append(inner)
            depth = 0
            last_slice = idx + 1
    if depth != 0:
        raise GlossaryError("unclosed parenthetical alias in glossary source term")
    base_parts.append(cell[last_slice:])
    base = _collapse_spaces(" ".join(base_parts))
    if not base:
        raise GlossaryError("glossary source base term cannot be blank after splitting aliases")
    ordered: list[str] = []
    for item in (base, *variants):
        if item not in ordered:
            ordered.append(item)
    return tuple(ordered)


def _compile_entry(alias: str, target: str) -> _GlossaryEntry:
    tokens, gaps = _tokenize_with_gaps(alias)
    if not tokens:
        raise GlossaryError("glossary alias must contain at least one word token")
    prefix = _normalize_gap(alias[: tokens[0].start]) if alias[: tokens[0].start] else ""
    suffix = _normalize_gap(alias[tokens[-1].end :]) if alias[tokens[-1].end :] else ""
    return _GlossaryEntry(
        source=unicodedata.normalize("NFC", alias),
        target=unicodedata.normalize("NFC", target),
        exact_tokens=tuple(tok.exact_key for tok in tokens),
        folded_tokens=tuple(tok.folded_key for tok in tokens),
        gaps=gaps,
        prefix=prefix,
        suffix=suffix,
    )


def _on_boundary(text: str, start: int, end: int) -> bool:
    if not 0 <= start < end <= len(text):
        return False
    if start > 0 and _splits_word(text[start - 1], text[start]):
        return False
    return not (end < len(text) and _splits_word(text[end - 1], text[end]))


def _span_with_affixes(
    text: str,
    tokens: tuple[_WordToken, ...],
    start_tok: int,
    word_count: int,
    prefix: str,
    suffix: str,
) -> tuple[int, int] | None:
    raw_start = tokens[start_tok].start
    raw_end = tokens[start_tok + word_count - 1].end
    if prefix:
        start = raw_start - len(prefix)
        if start < 0 or _normalize_gap(text[start:raw_start]) != prefix:
            return None
    else:
        start = raw_start
    if suffix:
        end = raw_end + len(suffix)
        if end > len(text) or _normalize_gap(text[raw_end:end]) != suffix:
            return None
    else:
        end = raw_end
    if not _on_boundary(text, start, end):
        return None
    return start, end


@dataclass(frozen=True, slots=True)
class CompiledGlossary:
    """Immutable compiled CSV glossary supporting exact, restored, and folded phrase matching."""

    sha256: str
    render_mode: GlossaryRenderMode
    split_parenthetical_aliases: bool
    diacritic_fold_min_words: int
    source_column: str | None
    target_column: str | None
    entry_count: int
    _entries: tuple[_GlossaryEntry, ...] = field(repr=False)
    _exact_index: dict[tuple[str, ...], tuple[_GlossaryEntry, ...]] = field(
        repr=False, compare=False
    )
    _folded_index: dict[tuple[str, ...], tuple[_GlossaryEntry, ...]] = field(
        repr=False, compare=False
    )
    _lengths: tuple[int, ...] = field(repr=False, compare=False)

    def _exact_candidates_on(
        self,
        text: str,
        tokens: tuple[_WordToken, ...],
        gaps: tuple[str, ...],
        *,
        pass_kind: GlossaryMatchPass,
    ) -> list[tuple[int, int, int, int, _GlossaryEntry]]:
        found: list[tuple[int, int, int, int, _GlossaryEntry]] = []
        total = len(tokens)
        exact_keys = tuple(tok.exact_key for tok in tokens)
        for length in self._lengths:
            if length > total:
                continue
            for idx in range(total - length + 1):
                key = exact_keys[idx : idx + length]
                entries = self._exact_index.get(key)
                if not entries:
                    continue
                span_gaps = gaps[idx : idx + length - 1]
                for entry in entries:
                    if entry.gaps != span_gaps:
                        continue
                    bounds = _span_with_affixes(
                        text, tokens, idx, length, entry.prefix, entry.suffix
                    )
                    if bounds is not None:
                        found.append((bounds[0], bounds[1], idx, idx + length, entry))
        return found

    def _folded_candidates(
        self,
        text: str,
        tokens: tuple[_WordToken, ...],
        gaps: tuple[str, ...],
    ) -> list[GlossaryMatch]:
        found: list[GlossaryMatch] = []
        total = len(tokens)
        folded_keys = tuple(tok.folded_key for tok in tokens)
        for length in self._lengths:
            if length < self.diacritic_fold_min_words or length > total:
                continue
            for idx in range(total - length + 1):
                key = folded_keys[idx : idx + length]
                entries = self._folded_index.get(key)
                if not entries:
                    continue
                span_gaps = gaps[idx : idx + length - 1]
                for entry in entries:
                    if entry.gaps != span_gaps:
                        continue
                    bounds = _span_with_affixes(
                        text, tokens, idx, length, entry.prefix, entry.suffix
                    )
                    if bounds is not None:
                        start, end = bounds
                        found.append(
                            GlossaryMatch(
                                start=start,
                                end=end,
                                matched=text[start:end],
                                source=entry.source,
                                target=entry.target,
                                match_pass="folded",
                            )
                        )
        return found

    def _restored_candidates(
        self,
        text: str,
        tokens: tuple[_WordToken, ...],
        gaps: tuple[str, ...],
        restored_text: str,
    ) -> list[GlossaryMatch]:
        r_tokens, r_gaps = _tokenize_with_gaps(restored_text)
        if not r_tokens or not tokens:
            return []
        raw_hits = self._exact_candidates_on(restored_text, r_tokens, r_gaps, pass_kind="restored")
        if not raw_hits:
            return []
        t_folded = tuple(tok.folded_key for tok in tokens)
        r_folded = tuple(tok.folded_key for tok in r_tokens)
        aligned_exact = len(tokens) == len(r_tokens) and t_folded == r_folded
        found: list[GlossaryMatch] = []
        for _r_start, _r_end, r_idx, r_end_idx, entry in raw_hits:
            word_count = r_end_idx - r_idx
            if aligned_exact:
                target_spans = [(r_idx, r_end_idx)]
            else:
                slice_folded = r_folded[r_idx:r_end_idx]
                target_spans = [
                    (t_pos, t_pos + word_count)
                    for t_pos in range(len(tokens) - word_count + 1)
                    if t_folded[t_pos : t_pos + word_count] == slice_folded
                ]
                if len(target_spans) != 1:
                    continue
            t_idx, t_end_idx = target_spans[0]
            if gaps[t_idx : t_end_idx - 1] != entry.gaps:
                continue
            if not all(
                _tokens_restoration_compatible(tokens[t_pos].raw, r_tokens[r_pos].raw)
                for t_pos, r_pos in zip(
                    range(t_idx, t_end_idx), range(r_idx, r_end_idx), strict=True
                )
            ):
                continue
            bounds = _span_with_affixes(text, tokens, t_idx, word_count, entry.prefix, entry.suffix)
            if bounds is not None:
                start, end = bounds
                found.append(
                    GlossaryMatch(
                        start=start,
                        end=end,
                        matched=text[start:end],
                        source=entry.source,
                        target=entry.target,
                        match_pass="restored",
                    )
                )
        return found

    def _collect_candidates(
        self, text: str, *, restored_text: str | None = None
    ) -> list[GlossaryMatch]:
        if not text or not self._entries:
            return []
        tokens, gaps = _tokenize_with_gaps(text)
        if not tokens:
            return []
        candidates: list[GlossaryMatch] = [
            GlossaryMatch(
                start=start,
                end=end,
                matched=text[start:end],
                source=entry.source,
                target=entry.target,
                match_pass="exact",
            )
            for start, end, _tok_s, _tok_e, entry in self._exact_candidates_on(
                text, tokens, gaps, pass_kind="exact"
            )
        ]
        if restored_text is not None and restored_text != text:
            candidates.extend(self._restored_candidates(text, tokens, gaps, restored_text))
        candidates.extend(self._folded_candidates(text, tokens, gaps))
        return candidates

    def match(self, text: str, *, restored_text: str | None = None) -> tuple[GlossaryMatch, ...]:
        """Resolve longest non-overlapping glossary matches in ``text``."""

        candidates = self._collect_candidates(text, restored_text=restored_text)
        if not candidates:
            return ()
        ordered = sorted(
            candidates,
            key=lambda item: (
                -(item.end - item.start),
                item.start,
                _PASS_PRIORITY[item.match_pass],
            ),
        )
        kept: list[GlossaryMatch] = []
        for cand in ordered:
            if any(cand.start < prev.end and prev.start < cand.end for prev in kept):
                continue
            kept.append(cand)
        kept.sort(key=lambda item: item.start)
        return tuple(kept)

    def render_with_matches(
        self, text: str, *, restored_text: str | None = None
    ) -> GlossaryRenderResult:
        """Render ``text`` per configured ``render_mode`` (idempotent for ``annotate``)."""

        candidates = self._collect_candidates(text, restored_text=restored_text)
        if not candidates:
            return GlossaryRenderResult(text=text, matches=(), applied_count=0)
        ordered = sorted(
            candidates,
            key=lambda item: (
                -(item.end - item.start),
                item.start,
                _PASS_PRIORITY[item.match_pass],
            ),
        )
        kept: list[GlossaryMatch] = []
        protected_ranges: list[tuple[int, int]] = []
        if self.render_mode == "annotate":
            # Pre-scan all candidates before longest-first selection so any shorter already-
            # annotated span like ``áo (wooden daybed)`` shields words inside ``(wooden daybed)``.
            for cand in ordered:
                suffix = f" ({cand.target})"
                if not text.startswith(suffix, cand.end):
                    continue
                span_end = cand.end + len(suffix)
                if any(cand.start < end and start < span_end for start, end in protected_ranges):
                    continue
                kept.append(cand)
                protected_ranges.append((cand.start, span_end))
        for cand in ordered:
            if any(cand.start < end and start < cand.end for start, end in protected_ranges):
                continue
            kept.append(cand)
            protected_ranges.append((cand.start, cand.end))
        kept.sort(key=lambda item: item.start)
        parts: list[str] = []
        cursor = 0
        applied = 0
        for item in kept:
            parts.append(text[cursor : item.start])
            if self.render_mode == "replace":
                parts.append(item.target)
                applied += 1
            else:
                suffix = f" ({item.target})"
                if text.startswith(suffix, item.end):
                    parts.append(item.matched)
                else:
                    parts.append(f"{item.matched}{suffix}")
                    applied += 1
            cursor = item.end
        parts.append(text[cursor:])
        return GlossaryRenderResult(
            text="".join(parts),
            matches=tuple(kept),
            applied_count=applied,
        )

    def render(self, text: str, *, restored_text: str | None = None) -> str:
        """Apply ``render_mode`` (``replace`` or idempotent ``annotate``) to ``text``."""

        return self.render_with_matches(text, restored_text=restored_text).text

    def hints(self, text: str, *, restored_text: str | None = None) -> tuple[GlossaryHint, ...]:
        """Return deduplicated matched glossary hints for VLM prompt context."""

        seen: set[tuple[str, str]] = set()
        result: list[GlossaryHint] = []
        for item in self.match(text, restored_text=restored_text):
            key = (item.matched, item.target)
            if key in seen:
                continue
            seen.add(key)
            result.append(
                GlossaryHint(
                    source=item.source,
                    matched=item.matched,
                    target=item.target,
                    match_pass=item.match_pass,
                )
            )
        return tuple(result)


def _iter_csv_pairs(
    text: str, *, source_column: str | None, target_column: str | None
) -> Iterable[tuple[str, str]]:
    if (source_column is None) != (target_column is None):
        raise GlossaryError("source_column and target_column must both be null or both be strings")
    reader = csv.reader(io.StringIO(text, newline=""))
    rows = [row for row in reader if row]
    if not rows:
        raise GlossaryError("CSV glossary file contains no entries")
    if source_column is None:
        assert target_column is None
        for line_no, row in enumerate(rows, start=1):
            if len(row) != 2:
                raise GlossaryError(
                    f"headerless glossary row {line_no} must have exactly 2 columns"
                )
            src = _collapse_spaces(row[0])
            dst = _collapse_spaces(row[1])
            if not src or not dst:
                raise GlossaryError(f"glossary row {line_no} contains a blank cell")
            yield src, dst
        return

    assert source_column is not None and target_column is not None
    src_name = source_column.strip()
    dst_name = target_column.strip()
    if not src_name or not dst_name or src_name == dst_name:
        raise GlossaryError("headered glossary columns must be distinct non-empty strings")
    header = [col.strip() for col in rows[0]]
    if len(set(header)) != len(header):
        raise GlossaryError("CSV glossary header row contains duplicate column names")
    try:
        src_idx = header.index(src_name)
    except ValueError as error:
        raise GlossaryError(f"missing source_column header {src_name!r}") from error
    try:
        dst_idx = header.index(dst_name)
    except ValueError as error:
        raise GlossaryError(f"missing target_column header {dst_name!r}") from error
    if len(rows) < 2:
        raise GlossaryError("headered CSV glossary contains no data rows")
    header_width = len(header)
    for row_idx, row in enumerate(rows[1:], start=2):
        if len(row) != header_width:
            raise GlossaryError(
                f"glossary row {row_idx} width {len(row)} does not match "
                f"header width {header_width}"
            )
        src = _collapse_spaces(row[src_idx])
        dst = _collapse_spaces(row[dst_idx])
        if not src or not dst:
            raise GlossaryError(f"glossary row {row_idx} contains a blank value")
        yield src, dst


def compile_glossary_pairs(
    pairs: Sequence[tuple[str, str]],
    *,
    render_mode: GlossaryRenderMode,
    split_parenthetical_aliases: bool,
    diacritic_fold_min_words: int,
    sha256: str = "",
    source_column: str | None = None,
    target_column: str | None = None,
) -> CompiledGlossary:
    """Compile normalized ``(source, target)`` pairs with conflict refusal and folded safety."""

    if render_mode not in {"replace", "annotate"}:
        raise GlossaryError("glossary render_mode must be 'replace' or 'annotate'")
    if type(split_parenthetical_aliases) is not bool:
        raise GlossaryError("split_parenthetical_aliases must be a boolean")
    if type(diacritic_fold_min_words) is not int or diacritic_fold_min_words < 1:
        raise GlossaryError("diacritic_fold_min_words must be a positive integer")
    if not pairs:
        raise GlossaryError("glossary contains no entries")

    exact_buckets: dict[tuple[tuple[str, ...], str, str, tuple[str, ...]], _GlossaryEntry] = {}
    all_entries: list[_GlossaryEntry] = []
    for raw_source, raw_target in pairs:
        source_cell = unicodedata.normalize("NFC", _collapse_spaces(raw_source))
        target = unicodedata.normalize("NFC", _collapse_spaces(raw_target))
        if not source_cell or not target:
            raise GlossaryError("glossary entries must be non-empty")
        if _has_control_chars(source_cell) or _has_control_chars(target):
            raise GlossaryError("glossary entries must not contain control characters")
        aliases = (
            _split_parenthetical_variants(source_cell)
            if split_parenthetical_aliases
            else (source_cell,)
        )
        for alias in aliases:
            entry = _compile_entry(alias, target)
            key = (entry.exact_tokens, entry.prefix, entry.suffix, entry.gaps)
            existing = exact_buckets.get(key)
            if existing is not None:
                if existing.target != entry.target:
                    raise GlossaryError(
                        f"conflicting glossary alias {alias!r} maps to distinct targets"
                    )
                continue
            exact_buckets[key] = entry
            all_entries.append(entry)

    exact_index: dict[tuple[str, ...], list[_GlossaryEntry]] = {}
    folded_raw: dict[tuple[tuple[str, ...], str, str, tuple[str, ...]], list[_GlossaryEntry]] = {}
    for entry in all_entries:
        exact_index.setdefault(entry.exact_tokens, []).append(entry)
        if entry.word_count >= diacritic_fold_min_words:
            fkey = (entry.folded_tokens, entry.prefix, entry.suffix, entry.gaps)
            folded_raw.setdefault(fkey, []).append(entry)

    # Folded lookup stays unambiguous: if two distinct exact phrases fold to the same key
    # with distinct targets, skip that folded bucket rather than picking arbitrarily.
    folded_index: dict[tuple[str, ...], list[_GlossaryEntry]] = {}
    for group in folded_raw.values():
        distinct_targets = {item.target for item in group}
        if len(distinct_targets) == 1:
            folded_index.setdefault(group[0].folded_tokens, []).append(group[0])

    lengths = tuple(sorted({entry.word_count for entry in all_entries}, reverse=True))
    return CompiledGlossary(
        sha256=sha256,
        render_mode=render_mode,
        split_parenthetical_aliases=split_parenthetical_aliases,
        diacritic_fold_min_words=diacritic_fold_min_words,
        source_column=source_column,
        target_column=target_column,
        entry_count=len(pairs),
        _entries=tuple(all_entries),
        _exact_index={key: tuple(value) for key, value in exact_index.items()},
        _folded_index={key: tuple(value) for key, value in folded_index.items()},
        _lengths=lengths,
    )


def load_csv_glossary(
    path: str | Path,
    *,
    source_column: str | None,
    target_column: str | None,
    render_mode: GlossaryRenderMode,
    split_parenthetical_aliases: bool,
    diacritic_fold_min_words: int,
    sha256: str | None = None,
) -> CompiledGlossary:
    """Strictly read, validate, hash, and compile a project-local UTF-8 CSV glossary."""

    if sha256 is not None and _SHA256_PATTERN.fullmatch(sha256) is None:
        raise GlossaryError("glossary sha256 must be a lowercase 64-hex digest")
    csv_path = Path(path)
    try:
        with csv_path.open("rb") as handle:
            raw = handle.read(_MAX_GLOSSARY_CSV_BYTES + 1)
    except OSError as error:
        raise GlossaryError("glossary CSV file could not be read") from error
    if len(raw) > _MAX_GLOSSARY_CSV_BYTES:
        raise GlossaryError("glossary CSV file exceeds the size bound")
    digest = hashlib.sha256(raw).hexdigest()
    if sha256 is not None and digest != sha256:
        raise GlossaryError("glossary CSV sha256 does not match the pinned digest")
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise GlossaryError("glossary CSV file must be valid UTF-8") from error
    pairs = tuple(
        _iter_csv_pairs(decoded, source_column=source_column, target_column=target_column)
    )
    return compile_glossary_pairs(
        pairs,
        render_mode=render_mode,
        split_parenthetical_aliases=split_parenthetical_aliases,
        diacritic_fold_min_words=diacritic_fold_min_words,
        sha256=digest,
        source_column=source_column,
        target_column=target_column,
    )


def render_glossary_text(text: str, glossary: CompiledGlossary | None) -> str:
    """Apply ``glossary`` to ``text`` when configured, otherwise return ``text`` unchanged."""

    return text if glossary is None else glossary.render(text)


def require_optional_compiled_glossary(value: object) -> CompiledGlossary | None:
    """Validate that an optional adapter field carries a ``CompiledGlossary`` instance."""

    if value is None or isinstance(value, CompiledGlossary):
        return value
    raise ValueError("glossary must be a CompiledGlossary or None")


def load_configured_glossary(
    glossary_settings: GlossarySettings, project_paths: ProjectPaths
) -> tuple[Path, CompiledGlossary]:
    """Resolve, validate, and compile an admin-configured ``GlossarySettings`` block."""

    glossary_path = project_paths.resolve(
        glossary_settings.path,
        approved_directories=frozenset({"data", "configs"}),
        require_exists=True,
    )
    compiled = load_csv_glossary(
        glossary_path,
        source_column=glossary_settings.source_column,
        target_column=glossary_settings.target_column,
        render_mode=glossary_settings.render_mode,
        split_parenthetical_aliases=glossary_settings.split_parenthetical_aliases,
        diacritic_fold_min_words=glossary_settings.diacritic_fold_min_words,
    )
    return glossary_path, compiled


__all__ = [
    "CompiledGlossary",
    "GlossaryError",
    "GlossaryHint",
    "GlossaryMatch",
    "GlossaryMatchPass",
    "GlossaryRenderMode",
    "GlossaryRenderResult",
    "compile_glossary_pairs",
    "load_configured_glossary",
    "load_csv_glossary",
    "render_glossary_text",
    "require_optional_compiled_glossary",
]
