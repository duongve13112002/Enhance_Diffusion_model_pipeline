"""Deterministic admission of reviewed ledger proposals, never live inference."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.config import RequirementPlannerSettings
from image_correction.contracts import CorrectionPolicy, RegistryId, Sha256Digest
from image_correction.json_depth import decode_string_token, require_json_depth
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompt_segments import (
    _JSON_SCALAR,
    _XML_ATTRIBUTE,
    _XML_TOKEN,
    DECLARED_KIND_KEYS,
    PromptSegment,
    PromptSegmentationError,
    excerpt_units,
    locate_excerpt,
    segment_prompt,
)
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptFormat, PromptRole, TagToken
from image_correction.requirement_ledger import (
    LEDGER_CONTRACT_VERSION,
    LOCAL_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
    resolve_planner_payload,
)
from image_correction.vlm_provider_ids import same_stored_identity

# Safety-bound recognition allowlist. A segment can only be proven affirmative when every
# character of its recognition view (see `_build_view`) is in one of the closed classes
# below; any other code point, including bidi and other format controls, zero-width
# characters, variation selectors, small capitals and IPA letters, gives no proof and
# refuses the ledger. Nothing is stripped or ignored. Classes: ASCII letters and digits,
# Latin-1 Supplement letters, Latin Extended-A and B, Latin Extended Additional
# (Vietnamese), CJK Unified Ideographs U+4E00-U+9FFF, four whitespace characters and the
# closed punctuation set below. A combining mark that survives NFKC (no precomposed
# form), a format character, a variation selector, a small capital, an IPA letter, a
# symbol or any other script is outside the list.
_LATIN_RANGES = (
    (0x41, 0x5A),
    (0x61, 0x7A),
    (0xC0, 0xD6),
    (0xD8, 0xF6),
    (0xF8, 0x24F),
    (0x1E00, 0x1EFF),
)
_LATIN = "".join(f"{chr(first)}-{chr(last)}" for first, last in _LATIN_RANGES)
_CJK_RANGE = (0x4E00, 0x9FFF)
_APOSTROPHES = str.maketrans(
    dict.fromkeys(map(chr, (0x2018, 0x2019, 0x201B, 0x02BC, 0x02B9, 0x2032, 0x00B4)), "'")
    | {"`": "'"}
)
_VIEW_PUNCTUATION = frozenset(
    "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
    + "".join(
        map(
            chr,
            (
                0x00A1,
                0x00AB,
                0x00B0,
                0x00B7,
                0x00BB,
                0x00BF,
                0x2010,
                0x2012,
                0x2013,
                0x2014,
                0x2015,
                0x201C,
                0x201D,
                0x201E,
                0x2022,
                0x3001,
                0x3002,
                0x3003,
                *range(0x3008, 0x3012),
                *range(0x3014, 0x301D),
                0x30FB,
            ),
        )
    )
)
_VIEW_WHITESPACE = frozenset(" \t\n\r")
# Safety-bound closed absence and denial lexicon. It is matched on the recognition view
# (decoded, NFKC, case-folded), never on raw bytes. A Latin cue is bounded by anything
# that is not a letter of the allowed Latin set (`_LATIN`): a digit, punctuation, a CJK
# ideograph or the text edge is a boundary. CJK cues match as substrings. A cue in
# `_NEGATION_MARKERS` is a supported simple denial: a NEGATIVE span must cover it
# through the end of its segment. A cue in `_UNSUPPORTED_DENIAL` refuses the ledger.
# Every cue, and `_ABSENCE_TAINT`, taints its whole segment (`reviewed_negative_scope`).
# The lexicon is closed: unlisted idioms, morphological negation (`un-`), lookalike
# letters inside the allowed set and other languages are not recognized. The documented
# over-refusals and misses are residuals (N054).
_BEFORE = f"(?<![{_LATIN}])"
_AFTER = f"(?![{_LATIN}])"
_WORD = f"[{_LATIN}]"
_NEGATION_MARKERS = re.compile(
    _BEFORE
    + "(?:no|not|without|never|none|nor|neither|free[\\s_]+of|"
    + _WORD
    + "+n't"
    + "|isnt|arent|wasnt|werent|dont|doesnt|didnt|wont|cant|couldnt|shouldnt|wouldnt"
    + "|havent|hasnt|hadnt|mustnt|neednt|aint)"
    + _AFTER
    + "|"
    + _BEFORE
    + "(?:không(?:[\\s_]+có)?|khong|chẳng|chưa|đừng|chớ|chả)"
    + _AFTER
    + "|没有|沒有|不|没|沒|别|別|无|無|非|勿|莫|未|免|毋|甭|否"
)
_UNSUPPORTED_DENIAL = re.compile(
    _BEFORE
    + "(?:"
    + "|".join(
        f"{stem}{_WORD}*"
        for stem in ("lack", "absen", "except", "exclud", "avoid", "prohibit", "forbid", "omit")
    )
    + "|deny|denied|cannot|unable|non|sans|instead|rather|minus|devoid|missing"
    + "|ban(?:ned|s|ning)?|nil|w/o(?:ut)?|thiếu|vắng)"
    + _AFTER
    + "|缺|禁|除"
)
_ABSENCE_TAINT = re.compile(
    _BEFORE
    + "(?:nothing|nobody|nowhere|zero|negatives?|negation|neg|exclusions?|unwanted|undesired"
    + "|remov(?:e|es|ed|ing|al)|"
    + _WORD
    + "*(?:free|less))"
    + _AFTER
)
_SIMPLE_DENIED_CONTENT = re.compile(r"[\w\s'\-]+[.!?]?", re.UNICODE)
_DENIED_COORDINATION = re.compile(
    _BEFORE
    + "(?:or|and|but|nor|neither|either|only|merely|necessarily|và|hoặc|hay|nhưng)"
    + _AFTER
    + "|[和或及、"
    + chr(0xFF0C)
    + ",]"
)
# Safety-bound closed set of affirmative structure names (decision 144). Every JSON key
# on a leaf's pointer, every XML tag and every attribute name of every element on its
# path, and a tags-format key must be in this set (compared case-folded and exactly) for
# the leaf to keep non-removal authority; array indices and XML position steps are
# positional. Every other name, including `negative`, `negative_prompt`, `exclusions`,
# `unwanted`, `remove` and `neg`, makes its whole subtree removal-only. The first group
# is the accepted structured-prompt protocol (the non-NEGATIVE declared kind keys and the
# `kind`/`text` pair); the rest are common affirmative field names, including every key
# used by the WP8 structured prompts. Declarations on the path are proven separately
# (`_path_proven`).
_STRUCTURE_NAMES = frozenset(
    {
        "entity",
        "entities",
        "object",
        "objects",
        "subject",
        "subjects",
        "attribute",
        "attributes",
        "detail",
        "details",
        "count",
        "identity",
        "relation",
        "relations",
        "event",
        "action",
        "global",
        "scene",
        "context",
        "kind",
        "text",
        "description",
        "prompt",
        "request",
        "root",
        "item",
        "items",
        "style",
        "color",
        "colour",
        "background",
        "foreground",
        "setting",
        "composition",
        "lighting",
        "caption",
        "weather",
        "requirement",
        "requirements",
        "group",
        "edit",
        "edits",
        "target",
        "targets",
        "preserve",
    }
)
# Protocol-bound: the prose locator of `prompt_segments` (`sentence[N]`).
_SENTENCE_LOCATOR = re.compile(r"sentence\[[0-9]+\]")
# Protocol-bound: the member or attribute name that the structured-prompt protocol reads
# as an explicit requirement-kind declaration (`prompt_segments`). Any name whose
# recognition view reads as it, or whose view cannot be built, is a declaration here.
_DECLARATION_NAME = "kind"
# Protocol-bound: the JSON value-text member that a `kind` declaration binds, and the
# segmenter's JSON whitespace set and nesting bound, mirrored so the structural view
# walks exactly the segmenter's tokens.
_DECLARED_TEXT_MEMBER = "text"
_JSON_SPACE = frozenset(" \t\r\n")
_JSON_MAX_DEPTH = 256
_JSON_DECODER = json.JSONDecoder()
# Fixed refusal: a structured prompt whose structure cannot be derived strictly.
_STRUCTURE_UNPARSED = "ledger_structure_unparsed"
# Protocol-bound: the one XML declaration form exempted, and only at offset 0 (the XML
# 1.0 `XMLDecl` restricted to version 1.0, an optional UTF-8 encoding in any letter case
# and an optional standalone yes or no, in that order, either quote style). Any other
# declaration, comment, processing instruction, DOCTYPE or CDATA section is markup the
# proof does not read as one unit, so no leaf of such a prompt is proven.
_XML_SPACE = r"[ \t\r\n]"
_XML_EQ = rf"{_XML_SPACE}*={_XML_SPACE}*"
_XML_DECLARATION = re.compile(
    rf"<\?xml{_XML_SPACE}+version{_XML_EQ}(?:\"1\.0\"|'1\.0')"
    rf"(?:{_XML_SPACE}+encoding{_XML_EQ}(?:\"(?i:utf-8)\"|'(?i:utf-8)'))?"
    rf"(?:{_XML_SPACE}+standalone{_XML_EQ}(?:\"(?:yes|no)\"|'(?:yes|no)'))?"
    rf"{_XML_SPACE}*\?>"
)
# Protocol-bound: JSON string escapes (RFC 8259) and XML references (XML 1.0).
_JSON_SIMPLE_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}
_JSON_HEX = re.compile(r"[0-9a-fA-F]{4}")
_XML_REFERENCE = re.compile(r"&(?:#([0-9]+)|#x([0-9a-fA-F]+)|(amp|lt|gt|quot|apos));")
_XML_NAMED = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
_XML_MAX_REFERENCE_DIGITS = 16
# Protocol-bound: the planner implements one normal call and one bounded retry.
_RETRY_FAILURES = frozenset(
    {
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
    }
)
LEDGER_FAILURE_CODES = frozenset({"planner_incomplete", "planner_execution_failed"})
# Only output failures with a recorded response from the configured model qualify.
_QWEN_OUTPUT_FAILURES = frozenset(
    {
        PlannerQwenFailureCode.INVALID_COMPLETION,
        PlannerQwenFailureCode.TRUNCATED_RESPONSE,
        PlannerQwenFailureCode.UNSUPPORTED_FINISH_STATE,
        PlannerQwenFailureCode.RESPONSE_TOO_LARGE,
    }
)


class ReviewedLedgerError(ValueError):
    """Fixed, redacted admission code; no proposed text is exposed."""


class ReviewedLedgerProposal(BaseModel):
    """Application-owned IDs and verdicts cannot be supplied by the reviewer."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    schema_version: Literal["reviewed-ledger-proposal-v1"]
    original_prompt_id: RegistryId
    original_prompt_sha256: Sha256Digest
    enhanced_prompt_id: RegistryId | None
    enhanced_prompt_sha256: Sha256Digest | None
    payload: RequirementPlannerPayload

    @model_validator(mode="after")
    def paired_enhanced_identity(self) -> Self:
        if (self.enhanced_prompt_id is None) != (self.enhanced_prompt_sha256 is None):
            raise ValueError("enhanced prompt identity must be paired")
        # Reviewed omissions cannot be excused by a model's non-visual assertion.
        if self.payload.non_visual:
            raise ValueError("reviewed ledger proposals cannot suppress source coverage")
        return self


def require_qwen_failure_proof(
    *,
    reason_codes: tuple[str, ...],
    ledger: RequirementLedger | None,
    attempts: tuple[PlannerAttemptEvidence, ...],
    qwen_provider: str,
    qwen_model: str,
) -> None:
    """Admit actual terminal Qwen output failures, never infrastructure or fallback."""

    if not reason_codes or not set(reason_codes).issubset(LEDGER_FAILURE_CODES):
        raise ReviewedLedgerError("ledger_parent_failure_not_allowed")
    expected_provider = (
        LOCAL_PLANNER_PROVIDER_ID if qwen_provider == "configured_vision" else qwen_provider
    )
    if ledger is not None and (
        ledger.contract_version != LEDGER_CONTRACT_VERSION
        or ledger.upgraded_from_version is not None
        or ledger.reviewed_proposal_sha256 is not None
        or ledger.coverage_verdict is CoverageVerdict.TRUSTED
        or ledger.planner_attempts != attempts
        or any(
            item.source.extraction_method
            not in {ExtractionMethod.STRUCTURED, ExtractionMethod.LOCAL}
            or (
                item.source.extraction_method is ExtractionMethod.LOCAL
                and not same_stored_identity(item.source.provider_id, expected_provider)
            )
            for item in ledger.requirements
        )
        or any(item.code == "planner_deadline_exceeded" for item in ledger.diagnostics)
    ):
        raise ReviewedLedgerError("ledger_parent_not_replaceable")
    if (
        not 1 <= len(attempts) <= 2
        or attempts[0].attempt is not PlannerAttemptKind.NORMAL
        or any(
            item.provider_id != expected_provider
            or item.model_id != qwen_model
            or item.response_sha256 is None
            or item.outcome not in _RETRY_FAILURES | {PlannerAttemptOutcome.SUCCEEDED}
            or (
                item.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
                and item.qwen_failure_code not in _QWEN_OUTPUT_FAILURES
            )
            for item in attempts
        )
    ):
        raise ReviewedLedgerError("ledger_qwen_attempts_not_exhausted")
    terminal_coverage = (
        ledger is not None
        and ledger.status is LedgerStatus.COMPLETE
        and ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    )
    if len(attempts) == 1:
        if attempts[0].outcome is not PlannerAttemptOutcome.SUCCEEDED or not terminal_coverage:
            raise ReviewedLedgerError("ledger_qwen_attempts_not_exhausted")
    elif (
        attempts[0].outcome not in _RETRY_FAILURES
        or attempts[1].attempt
        is not (
            PlannerAttemptKind.REEVALUATION
            if attempts[0].outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
            else PlannerAttemptKind.REPAIR
        )
        or (attempts[1].outcome is PlannerAttemptOutcome.SUCCEEDED and not terminal_coverage)
    ):
        raise ReviewedLedgerError("ledger_qwen_attempts_not_exhausted")


def request_prompt_envelopes(request: object) -> tuple[PromptEnvelope, PromptEnvelope | None]:
    """Use the exact production parser/identity checks, including wire 0.6."""
    from image_correction.contracts import CorrectionRequest, CorrectionRequestV06

    if not isinstance(request, (CorrectionRequest, CorrectionRequestV06)):
        raise ReviewedLedgerError("ledger_request_invalid")
    evidence = request.prompt_evidence if isinstance(request, CorrectionRequestV06) else None
    original = build_verified_prompt_envelope(
        request_id=request.request_id,
        role=PromptRole.ORIGINAL,
        raw_content=request.original_prompt,
        evidence=None if evidence is None else evidence.original,
    )
    enhanced = None
    if request.enhanced_prompt is not None:
        enhanced = build_verified_prompt_envelope(
            request_id=request.request_id,
            role=PromptRole.ENHANCED,
            raw_content=request.enhanced_prompt,
            evidence=None if evidence is None else evidence.enhanced,
        )
    return original, enhanced


# A recognition view is the meaning of a segment as a reader sees it: the declared
# format's string decoding, then NFKC, case folding and the closed character classes.
# Every view character keeps the raw offsets of the characters it came from. The raw
# prompt, its spans and the ledger IDs are never rewritten; the view only recognizes.
_DecodedCharacters = list[tuple[str, int, int]]


@dataclass(frozen=True, slots=True)
class _View:
    text: str
    ranges: tuple[tuple[int, int], ...]


@dataclass(frozen=True, slots=True)
class _SegmentProof:
    """Whether a segment is tainted and the exact raw spans a NEGATIVE must cover."""

    tainted: bool
    denials: tuple[tuple[int, int], ...]


def _inexact() -> ReviewedLedgerError:
    return ReviewedLedgerError("ledger_recognition_unsupported")


def _identity_characters(raw: str, start: int, end: int) -> _DecodedCharacters:
    return [(raw[index], index, index + 1) for index in range(start, end)]


def _decode_json(raw: str, start: int, end: int) -> _DecodedCharacters:
    """Decode JSON string escapes exactly; anything else refuses (no proof)."""

    characters: _DecodedCharacters = []
    index = start
    while index < end:
        character = raw[index]
        if character != "\\":
            characters.append((character, index, index + 1))
            index += 1
            continue
        if index + 1 >= end:
            raise _inexact()
        code = raw[index + 1]
        if code in _JSON_SIMPLE_ESCAPES:
            characters.append((_JSON_SIMPLE_ESCAPES[code], index, index + 2))
            index += 2
            continue
        if code != "u" or index + 6 > end or _JSON_HEX.fullmatch(raw, index + 2, index + 6) is None:
            raise _inexact()
        value = int(raw[index + 2 : index + 6], 16)
        if 0xD800 <= value <= 0xDBFF:
            low = (
                int(raw[index + 8 : index + 12], 16)
                if index + 12 <= end
                and raw[index + 6 : index + 8] == "\\u"
                and _JSON_HEX.fullmatch(raw, index + 8, index + 12) is not None
                else -1
            )
            if not 0xDC00 <= low <= 0xDFFF:
                raise _inexact()
            characters.append(
                (chr(0x10000 + ((value - 0xD800) << 10) + (low - 0xDC00)), index, index + 12)
            )
            index += 12
            continue
        if 0xDC00 <= value <= 0xDFFF:
            raise _inexact()
        characters.append((chr(value), index, index + 6))
        index += 6
    return characters


def _decode_xml(raw: str, start: int, end: int) -> _DecodedCharacters:
    """Decode XML character and predefined entity references; `&` otherwise is literal."""

    characters: _DecodedCharacters = []
    index = start
    while index < end:
        character = raw[index]
        match = _XML_REFERENCE.match(raw, index, end) if character == "&" else None
        if match is None:
            characters.append((character, index, index + 1))
            index += 1
            continue
        if match.group(3) is not None:
            decoded = _XML_NAMED[match.group(3)]
        else:
            digits, base = (
                (match.group(1), 10) if match.group(1) is not None else (match.group(2), 16)
            )
            value = int(digits, base) if len(digits) <= _XML_MAX_REFERENCE_DIGITS else -1
            if not (
                value in (0x9, 0xA, 0xD)
                or 0x20 <= value <= 0xD7FF
                or 0xE000 <= value <= 0xFFFD
                or 0x10000 <= value <= 0x10FFFF
            ):
                raise _inexact()
            decoded = chr(value)
        characters.append((decoded, index, match.end()))
        index = match.end()
    return characters


def _fold(text: str) -> str:
    """Apostrophe-like marks to `'`, NFKC, case folding, NFKC. Nothing is removed.

    The translation runs before NFKC (U+00B4 would become space plus a mark) and after it
    (a fullwidth grave accent becomes a plain one), so every spelling reaches `'`.
    """

    folded = unicodedata.normalize("NFKC", text.translate(_APOSTROPHES))
    folded = unicodedata.normalize("NFKC", folded.translate(_APOSTROPHES).casefold())
    return folded.translate(_APOSTROPHES)


def _view_character_allowed(character: str) -> bool:
    if character in _VIEW_WHITESPACE or character in _VIEW_PUNCTUATION or "0" <= character <= "9":
        return True
    codepoint = ord(character)
    category = unicodedata.category(character)
    if any(first <= codepoint <= last for first, last in _LATIN_RANGES):
        return category.startswith("L")
    return _CJK_RANGE[0] <= codepoint <= _CJK_RANGE[1] and category == "Lo"


def _build_view(characters: Sequence[tuple[str, int, int]]) -> _View:
    """Normalize decoded characters with an exact view-to-raw mapping, or refuse."""

    chunks: list[list[tuple[str, int, int]]] = []
    for item in characters:
        # A combining mark folds together with its base; other starters stand alone.
        if chunks and unicodedata.combining(item[0]):
            chunks[-1].append(item)
        else:
            chunks.append([item])
    pieces: list[str] = []
    ranges: list[tuple[int, int]] = []
    for chunk in chunks:
        piece = _fold("".join(character for character, _, _ in chunk))
        span = (min(start for _, start, _ in chunk), max(end for _, _, end in chunk))
        pieces.append(piece)
        ranges.extend([span] * len(piece))
    text = "".join(pieces)
    # A chunking that does not reproduce whole-text normalization is not an exact map.
    if text != _fold("".join(character for character, _, _ in characters)):
        raise _inexact()
    # The allowlist applies to the whole view: anything else gives no proof.
    if not all(_view_character_allowed(character) for character in text):
        raise _inexact()
    return _View(text, tuple(ranges))


def _read_denial(view: _View) -> tuple[bool, tuple[int, int] | None]:
    """Return (tainted, raw span a NEGATIVE must cover) for one recognition view."""

    text = view.text
    if _UNSUPPORTED_DENIAL.search(text):
        raise ReviewedLedgerError("ledger_negation_unsupported")
    markers = tuple(_NEGATION_MARKERS.finditer(text))
    lexical = _ABSENCE_TAINT.search(text) is not None
    if not markers:
        return lexical, None
    marker = markers[0]
    content = text[marker.end() :].strip()
    if (
        len(markers) != 1
        or not content
        or _SIMPLE_DENIED_CONTENT.fullmatch(content) is None
        or _DENIED_COORDINATION.search(content)
    ):
        raise ReviewedLedgerError("ledger_negation_unsupported")
    # Trailing punctuation is not content; the raw source spans themselves stay verbatim.
    last = len(text.rstrip(" \t\r\n.!?")) - 1
    return True, (view.ranges[marker.start()][0], view.ranges[last][1])


@dataclass(frozen=True, slots=True)
class _Declaration:
    """A requirement-kind declaration found on a structure path.

    `kind` is the kind its value decodes to exactly (format decoding only), or None when
    the value is not exactly a kind. `bound` is True only where the segmenter binds the
    declaration to this very leaf.
    """

    kind: RequirementKind | None
    bound: bool


@dataclass(frozen=True, slots=True)
class _PathLeaf:
    """A structural leaf with every name and declaration on its root-to-leaf path."""

    locator: str
    start: int
    end: int
    names: tuple[str, ...]
    declarations: tuple[_Declaration, ...]
    # A leaf under a `kind` member, which the segmenter consumes when it binds it.
    droppable: bool = False


@dataclass(frozen=True, slots=True)
class _TypedSegment:
    """A planner segment, the segmenter's own declaration and the structure proof."""

    segment: PromptSegment
    declared: RequirementKind | None
    structured: bool


def _structure_error() -> ReviewedLedgerError:
    return ReviewedLedgerError(_STRUCTURE_UNPARSED)


def _exact_kind(value: str) -> RequirementKind | None:
    try:
        return RequirementKind(value)
    except ValueError:
        return None


def _declaration_like(name: str) -> bool:
    """A name reads as the declaration name, or it cannot be proven not to.

    The letters of its recognition view are compared, so case, compatibility forms,
    spacing and punctuation (`KIND`, `kind `, `_kind`, `@kind`) are declarations too.
    """

    try:
        view = _build_view(_identity_characters(name, 0, len(name)))
    except ReviewedLedgerError:
        return True
    return "".join(character for character in view.text if character.isalpha()) == (
        _DECLARATION_NAME
    )


@dataclass(frozen=True, slots=True)
class _JsonNode:
    """A JSON value with exact raw offsets (string content, scalar token or container)."""

    start: int
    end: int
    value: str | None
    string: bool = False
    members: tuple[tuple[str, _JsonNode], ...] | None = None
    items: tuple[_JsonNode, ...] | None = None
    # The members of an object whose names are declarations (see `_declaration_like`).
    declarations: tuple[tuple[str, _JsonNode], ...] = ()


def _json_tree(raw: str) -> _JsonNode:
    """Re-walk a strictly parsed JSON prompt over the segmenter's own token rules."""
    try:
        require_json_depth(raw, max_depth=_JSON_MAX_DEPTH)
    except ValueError:
        raise _structure_error() from None

    def skip(index: int) -> int:
        while index < len(raw) and raw[index] in _JSON_SPACE:
            index += 1
        return index

    def string(index: int) -> tuple[str, int]:
        value, end = decode_string_token(_JSON_DECODER, raw, index)
        if not isinstance(value, str):
            raise _structure_error()
        # Names and declarations use the recognition view's own JSON decoding.
        if "".join(item[0] for item in _decode_json(raw, index + 1, end - 1)) != value:
            raise _inexact()
        return value, end

    def node(index: int, depth: int) -> tuple[_JsonNode, int]:
        if depth > _JSON_MAX_DEPTH:
            raise _structure_error()
        index = skip(index)
        start = index
        character = raw[index]
        if character == "{":
            members: list[tuple[str, _JsonNode]] = []
            index = skip(index + 1)
            if raw[index] != "}":
                while True:
                    if raw[index] != '"':
                        raise _structure_error()
                    name, index = string(index)
                    index = skip(index)
                    if raw[index] != ":":
                        raise _structure_error()
                    child, index = node(index + 1, depth + 1)
                    members.append((name, child))
                    index = skip(index)
                    if raw[index] == ",":
                        index = skip(index + 1)
                        continue
                    if raw[index] != "}":
                        raise _structure_error()
                    break
            return _JsonNode(
                start,
                index + 1,
                None,
                members=tuple(members),
                declarations=tuple(item for item in members if _declaration_like(item[0])),
            ), index + 1
        if character == "[":
            items: list[_JsonNode] = []
            index = skip(index + 1)
            if raw[index] != "]":
                while True:
                    child, index = node(index, depth + 1)
                    items.append(child)
                    index = skip(index)
                    if raw[index] == ",":
                        index = skip(index + 1)
                        continue
                    if raw[index] != "]":
                        raise _structure_error()
                    break
            return _JsonNode(start, index + 1, None, items=tuple(items)), index + 1
        if character == '"':
            decoded, end = string(index)
            return _JsonNode(index + 1, end - 1, decoded, string=True), end
        match = _JSON_SCALAR.match(raw, index)
        if match is None:
            raise _structure_error()
        text = match.group(0)
        return _JsonNode(match.start(), match.end(), None if text == "null" else text), match.end()

    try:
        root, end = node(0, 0)
    except (IndexError, json.JSONDecodeError) as error:
        raise _structure_error() from error
    if skip(end) != len(raw):
        raise _structure_error()
    return root


# One step per container on a JSON path: the container and the member key (None for an
# array position).
_JsonSteps = tuple[tuple[_JsonNode, str | None], ...]


def _json_pointer(pointer: str, token: str) -> str:
    escaped = token.replace("~", "~0").replace("/", "~1")
    return f"/{escaped}" if pointer == "/" else f"{pointer}/{escaped}"


def _json_leaves(raw: str) -> list[_PathLeaf]:
    """Every JSON scalar leaf with the keys and declarations of its whole path."""

    leaves: list[_PathLeaf] = []

    def leaf(node: _JsonNode, pointer: str, steps: _JsonSteps) -> _PathLeaf:
        names: list[str] = []
        declarations: list[_Declaration] = []
        last = len(steps) - 1
        for position, (container, key) in enumerate(steps):
            if key is None:
                continue
            names.append(key)
            keyed = DECLARED_KIND_KEYS.get(key.casefold())
            if keyed is not None:
                # A declared key binds the leaves it reaches through arrays only.
                nearest = all(item is None for _, item in steps[position + 1 :])
                declarations.append(_Declaration(keyed, nearest))
            for member, value in container.declarations:
                exact = _exact_kind(value.value) if value.string and value.value else None
                # The segmenter binds `kind` to the scalar `text` member of the same object.
                bound = (
                    member == _DECLARATION_NAME
                    and value.string
                    and position == last
                    and key == _DECLARED_TEXT_MEMBER
                )
                declarations.append(_Declaration(exact, bound))
        return _PathLeaf(
            pointer,
            node.start,
            node.end,
            tuple(names),
            tuple(declarations),
            droppable=any(key == _DECLARATION_NAME for _, key in steps),
        )

    def walk(node: _JsonNode, pointer: str, steps: _JsonSteps) -> None:
        if node.members is not None:
            for key, child in node.members:
                walk(child, _json_pointer(pointer, key), (*steps, (node, key)))
        elif node.items is not None:
            for position, child in enumerate(node.items):
                walk(child, _json_pointer(pointer, str(position)), (*steps, (node, None)))
        elif node.value is not None:
            leaves.append(leaf(node, pointer, steps))

    walk(_json_tree(raw), "/", ())
    return leaves


@dataclass(slots=True)
class _XmlElement:
    tag: str
    xpath: str
    # The tag and every attribute name of the element.
    names: tuple[str, ...]
    # (exact kind, binds the element's own text) for each declaration on the element.
    declarations: tuple[tuple[RequirementKind | None, bool], ...]
    children: dict[str, int]


def _xml_path_leaf(
    locator: str, start: int, end: int, path: Sequence[_XmlElement], *, text: bool
) -> _PathLeaf:
    owner = path[-1]
    return _PathLeaf(
        locator,
        start,
        end,
        tuple(name for element in path for name in element.names),
        tuple(
            _Declaration(kind, binds and text and element is owner)
            for element in path
            for kind, binds in element.declarations
        ),
    )


def _xml_leaves(raw: str) -> list[_PathLeaf]:
    """Every XML text and attribute value with the names and declarations of its path."""

    leaves: list[_PathLeaf] = []
    stack: list[_XmlElement] = []
    root_seen = False
    unread = False
    text_counts: dict[str, int] = {}

    def add_text(start: int, end: int) -> None:
        if not stack:
            if raw[start:end].strip():
                raise _structure_error()
            return
        xpath = stack[-1].xpath
        text_counts[xpath] = text_counts.get(xpath, 0) + 1
        locator = f"{xpath}/text()[{text_counts[xpath]}]"
        leaves.append(_xml_path_leaf(locator, start, end, stack, text=True))

    position = 0
    for token in _XML_TOKEN.finditer(raw):
        add_text(position, token.start())
        position = token.end()
        if token.group("cdata") is not None:
            # In XML a CDATA section continues the surrounding character data, but the
            # segmenter cuts the run at its edges, so a cue split across them (`wi` CDATA
            # `thout`) would be in no segment: the section gives no proof.
            unread = True
            add_text(token.start("cdata"), token.end("cdata"))
        elif token.group("close") is not None:
            if not stack or stack[-1].tag != token.group("close"):
                raise _structure_error()
            stack.pop()
        elif token.group("open") is not None:
            tag = token.group("open")
            if stack:
                siblings = stack[-1].children
                siblings[tag] = siblings.get(tag, 0) + 1
                xpath = f"{stack[-1].xpath}/{tag}[{siblings[tag]}]"
            else:
                if root_seen:
                    raise _structure_error()
                root_seen = True
                xpath = f"/{tag}[1]"
            offset = token.start("attrs")
            names = [tag]
            declarations: list[tuple[RequirementKind | None, bool]] = []
            values: list[tuple[str, int, int]] = []
            for attribute in _XML_ATTRIBUTE.finditer(token.group("attrs")):
                name = attribute.group(1)
                group = 2 if attribute.group(2) is not None else 3
                start = offset + attribute.start(group)
                end = offset + attribute.end(group)
                names.append(name)
                if _declaration_like(name):
                    decoded = "".join(item[0] for item in _decode_xml(raw, start, end))
                    # The segmenter reads only an exact `kind` whose raw value is the kind.
                    declarations.append(
                        (
                            _exact_kind(decoded),
                            name == _DECLARATION_NAME and decoded == raw[start:end],
                        )
                    )
                if name != _DECLARATION_NAME:
                    values.append((f"{xpath}/@{name}", start, end))
            tag_kind = DECLARED_KIND_KEYS.get(tag.casefold())
            if tag_kind is not None:
                declarations.append((tag_kind, True))
            element = _XmlElement(tag, xpath, tuple(names), tuple(declarations), {})
            path = (*stack, element)
            for locator, start, end in values:
                leaves.append(_xml_path_leaf(locator, start, end, path, text=False))
            if not token.group("selfclose"):
                stack.append(element)
        elif not (token.start() == 0 and _XML_DECLARATION.fullmatch(token.group(0))):
            unread = True
    add_text(position, len(raw))
    if stack or not root_seen:
        raise _structure_error()
    if unread:
        # A comment, processing instruction (`<?kind negative?>`), other XML declaration
        # or DOCTYPE is never read, and CDATA splits one text run, so a denial it carries
        # or splits cannot be bound: no leaf of this prompt is proven.
        unbound = _Declaration(None, False)
        return [
            _PathLeaf(
                leaf.locator,
                leaf.start,
                leaf.end,
                leaf.names,
                (*leaf.declarations, unbound),
                leaf.droppable,
            )
            for leaf in leaves
        ]
    return leaves


def _tag_leaves(raw: str, parsed: object) -> list[_PathLeaf]:
    """Every tags-format token with its key as the path name and declaration."""

    if not isinstance(parsed, (tuple, list)):
        raise _structure_error()
    leaves: list[_PathLeaf] = []
    for position, token in enumerate(parsed, start=1):
        if not isinstance(token, TagToken) or raw[token.start : token.end] != token.value:
            raise _structure_error()
        locator = f"tag[{position}]"
        separator = ":" if ":" in token.value else "=" if "=" in token.value else None
        if separator is None:
            leaves.append(_PathLeaf(locator, token.start, token.end, (), ()))
            continue
        key, value = token.value.split(separator, 1)
        name = key.strip()
        declarations: list[_Declaration] = []
        keyed = DECLARED_KIND_KEYS.get(name.casefold())
        typed = keyed is not None and bool(value.strip())
        if keyed is not None:
            declarations.append(_Declaration(keyed, typed))
        if _declaration_like(name):
            declarations.append(_Declaration(None, False))
        start = token.start + len(key) + len(separator) if typed else token.start
        leaves.append(_PathLeaf(locator, start, token.end, (name,), tuple(declarations)))
    return leaves


def _align(
    raw: str, leaves: Sequence[_PathLeaf], sources: Sequence[PromptSegment]
) -> tuple[_PathLeaf, ...]:
    """Pair each segment with exactly one structural leaf, or refuse."""

    pending: dict[tuple[str, int, int], _PathLeaf] = {}
    for leaf in leaves:
        start, end = leaf.start, leaf.end
        while start < end and raw[start].isspace():
            start += 1
        while end > start and raw[end - 1].isspace():
            end -= 1
        if end <= start or not any(character.isalnum() for character in raw[start:end]):
            continue
        key = (leaf.locator, start, end)
        if key in pending:
            raise _structure_error()
        pending[key] = leaf
    aligned: list[_PathLeaf] = []
    for source in sources:
        source_key = (source.locator, source.start, source.end)
        if source_key not in pending:
            raise _structure_error()
        aligned.append(pending.pop(source_key))
    # Only a `kind` value that the segmenter consumed as a declaration may be absent.
    if not all(leaf.droppable for leaf in pending.values()):
        raise _structure_error()
    return tuple(aligned)


def _path_proven(leaf: _PathLeaf, declared: RequirementKind | None) -> bool:
    """The whole path is affirmative structure: allowlisted names, bound declarations.

    Every name on the path must be in the closed set. Every declaration on the path must
    decode exactly to a non-NEGATIVE kind that the segmenter bound to this leaf, and the
    segmenter's own declaration must be one of them. Anything else (unknown, inexact,
    encoded, non-scalar, inherited from an ancestor or contradicting) gives no proof.
    """

    if declared is RequirementKind.NEGATIVE:
        return False
    if not all(name.casefold() in _STRUCTURE_NAMES for name in leaf.names):
        return False
    if not all(
        item.bound
        and item.kind is not None
        and item.kind is not RequirementKind.NEGATIVE
        and item.kind is declared
        for item in leaf.declarations
    ):
        return False
    return declared is None or any(item.kind is declared for item in leaf.declarations)


def _typed_segments(
    original: PromptEnvelope, settings: RequirementPlannerSettings
) -> tuple[_TypedSegment, ...]:
    """Planner segments with the segmenter's declaration and the path-wide proof.

    A prompt declared JSON, XML or tags must parse strictly; its structure is re-derived
    here over the segmenter's own tokens, with every name and declaration on each leaf's
    path, and must align one to one with the segments. There is no prose fallback for
    authority: prose proves structure only for a prompt declared natural language. The
    declared kind is the segmenter's own, even where `planner_segments` dropped it from
    a value longer than the atomic bound.
    """

    prompt_format = original.declared_format
    if (
        original.parse_status is not ParseStatus.PARSED
        or original.detected_format is not prompt_format
        or prompt_format is PromptFormat.OPAQUE
    ):
        raise _structure_error()
    raw = original.raw_content
    try:
        sources = segment_prompt(original)
        segments = planner_segments(
            original, max_atomic_excerpt_units=settings.max_atomic_excerpt_units
        )
    except PromptSegmentationError as error:
        raise _structure_error() from error
    if len(segments) != len(sources):
        raise _structure_error()
    if prompt_format is PromptFormat.NATURAL_LANGUAGE:
        if not all(_SENTENCE_LOCATOR.fullmatch(item.locator) for item in sources):
            raise _structure_error()
        paths = tuple(_PathLeaf(item.locator, item.start, item.end, (), ()) for item in sources)
    elif prompt_format is PromptFormat.JSON:
        paths = _align(raw, _json_leaves(raw), sources)
    elif prompt_format is PromptFormat.XML:
        paths = _align(raw, _xml_leaves(raw), sources)
    else:
        paths = _align(raw, _tag_leaves(raw, original.parsed_content), sources)
    return tuple(
        _TypedSegment(segment, source.declared_kind, _path_proven(path, source.declared_kind))
        for segment, source, path in zip(segments, sources, paths, strict=True)
    )


def _analyse_segment(original: PromptEnvelope, typed: _TypedSegment) -> _SegmentProof:
    """Prove a segment affirmative or taint it; refuse any unsupported representation."""

    segment, declared = typed.segment, typed.declared
    if declared is RequirementKind.NEGATIVE and segment.declared_kind is None:
        # The parser typed this value NEGATIVE, but it is longer than the atomic bound,
        # so its kind was dropped and a free typing could launder it: no proof.
        raise ReviewedLedgerError("ledger_negation_unsupported")
    raw = original.raw_content
    identity = _identity_characters(raw, segment.start, segment.end)
    candidates = [identity]
    formats = {original.declared_format, original.detected_format}
    for prompt_format, decode in (
        (PromptFormat.JSON, _decode_json),
        (PromptFormat.XML, _decode_xml),
    ):
        if prompt_format in formats:
            decoded = decode(raw, segment.start, segment.end)
            if [item[0] for item in decoded] != [item[0] for item in identity]:
                candidates.append(decoded)
    tainted = not typed.structured
    denials: list[tuple[int, int]] = []
    for characters in candidates:
        flagged, denial = _read_denial(_build_view(characters))
        tainted = tainted or flagged
        if denial is not None:
            denials.append(denial)
    return _SegmentProof(tainted, tuple(denials))


def construct_reviewed_ledger(
    proposal: ReviewedLedgerProposal,
    *,
    original: PromptEnvelope,
    enhanced: PromptEnvelope | None,
    settings: RequirementPlannerSettings,
    policy: CorrectionPolicy,
    provider_id: str,
) -> RequirementLedger:
    """Construct source-bound coverage; edit policy is enforced with the plan.

    The policy argument retains the existing admission interface. Requirement kinds
    describe prompt content and do not consume or grant its edit permissions.
    """

    if (
        proposal.original_prompt_id != original.prompt_id
        or proposal.original_prompt_sha256 != original.sha256
        or proposal.enhanced_prompt_id != (None if enhanced is None else enhanced.prompt_id)
        or proposal.enhanced_prompt_sha256 != (None if enhanced is None else enhanced.sha256)
    ):
        raise ReviewedLedgerError("ledger_prompt_identity_mismatch")
    typed = _typed_segments(original, settings)
    by_index = {item.segment.index: item.segment for item in typed}
    for item in proposal.payload.requirements:
        segment = by_index.get(item.segment)
        if segment is None or segment.declared_kind is not None:
            raise ReviewedLedgerError("ledger_segment_invalid")
        span = locate_excerpt(original.raw_content, segment, item.excerpt)
        # The planner can align separators, but reviewed proposals must be verbatim.
        if span is None or original.raw_content[span[0] : span[1]] != item.excerpt:
            raise ReviewedLedgerError("ledger_excerpt_not_exact")
        if excerpt_units(item.excerpt) > settings.max_atomic_excerpt_units:
            raise ReviewedLedgerError("ledger_segment_not_atomic")
    bound, issues = resolve_planner_payload(
        original, proposal.payload, max_atomic_excerpt_units=settings.max_atomic_excerpt_units
    )
    if any(
        item.blocking or item.code in {"excerpt_not_found", "segment_invalid"} for item in issues
    ):
        raise ReviewedLedgerError("ledger_planner_validation_failed")
    # Only a full simple denied suffix establishes scope. A marker-only negative
    # cannot certify its following words, and ambiguous coordination is refused.
    # Recognition runs on every view of every segment, so a spelling variant, a
    # normalization form or a JSON/XML escape cannot hide a supported cue.
    for typed_segment in typed:
        for start, end in _analyse_segment(original, typed_segment).denials:
            if not any(
                item.kind is RequirementKind.NEGATIVE and item.start <= start and item.end >= end
                for item in bound
            ):
                raise ReviewedLedgerError("ledger_negation_unbound")
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=enhanced,
        payload=proposal.payload,
        extraction_method=ExtractionMethod.REVIEWED_REPLAY,
        provider_id=provider_id,
        attempts=(),
        max_atomic_excerpt_units=settings.max_atomic_excerpt_units,
        min_blocking_uncovered_run_units=settings.min_blocking_uncovered_run_units,
        max_uncovered_unit_fraction=settings.max_uncovered_unit_fraction,
        # T-LEDGER-FOLD: a reviewed replay is bound to the saved proposal digest, which holds no
        # job kind; the fold stays off so the replayed ledger is exactly the reviewed one.
        edit_instruction=False,
        order_verdicts=None,
    )
    if (
        ledger.status is not LedgerStatus.COMPLETE
        or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    ):
        raise ReviewedLedgerError("ledger_coverage_not_trusted")
    for requirement in ledger.requirements:
        # Kinds record requirements, not edit permission. The plan validator enforces
        # the immutable policy, including global, pose and layout operations.
        if requirement.kind is RequirementKind.NEGATIVE and not requirement.depends_on:
            raise ReviewedLedgerError("ledger_negative_anchor_missing")
    proposal_digest = hashlib.sha256(
        json.dumps(
            proposal.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()
    return RequirementLedger.model_validate(
        {
            **ledger.model_dump(mode="python"),
            "reviewed_proposal_sha256": proposal_digest,
        }
    )


def reviewed_negative_scope(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    settings: RequirementPlannerSettings,
) -> frozenset[str]:
    """IDs that carry removal-only edit authority, computed from the raw prompt.

    A requirement may carry non-removal authority only when the application proves its
    whole segment affirmative: its recognition views hold no cue from the closed
    lexicon, and no NEGATIVE requirement is anchored in or overlaps the segment. Any
    other segment taints every requirement it contains, on both sides of a cue.
    """

    typed = _typed_segments(original, settings)
    segments = tuple(item.segment for item in typed)
    spans: dict[str, tuple[int, int]] = {}
    for requirement in ledger.requirements:
        start, end = requirement.source.start, requirement.source.end
        if start is None or end is None:
            raise ReviewedLedgerError("ledger_source_offsets_missing")
        spans[requirement.id] = (start, end)

    def segment_index(identifier: str) -> int:
        if identifier not in spans:
            raise ReviewedLedgerError("ledger_source_offsets_missing")
        start, end = spans[identifier]
        for segment in segments:
            if segment.start <= start and end <= segment.end:
                return segment.index
        raise ReviewedLedgerError("ledger_source_offsets_missing")

    tainted = {item.segment.index for item in typed if _analyse_segment(original, item).tainted}
    negatives = [item for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE]
    for requirement in negatives:
        tainted.add(segment_index(requirement.id))
        tainted.update(segment_index(identifier) for identifier in requirement.depends_on)
    scope = {item.id for item in ledger.requirements if segment_index(item.id) in tainted}
    for requirement in negatives:
        scope.add(requirement.id)
        scope.update(requirement.depends_on)
    negative_spans = tuple(spans[item.id] for item in negatives)
    scope.update(
        identifier
        for identifier, (start, end) in spans.items()
        if any(
            start < negative_end and negative_start < end
            for negative_start, negative_end in negative_spans
        )
    )
    # An obligation depending on a denied object cannot escape via a different ID.
    while True:
        expanded = scope | {
            requirement.id
            for requirement in ledger.requirements
            if scope.intersection(requirement.depends_on)
        }
        if expanded == scope:
            return frozenset(scope)
        scope = expanded


def require_reviewed_negative_operations(
    ledger: RequirementLedger,
    plan: AuditPlan,
    *,
    original: PromptEnvelope,
    settings: RequirementPlannerSettings,
) -> None:
    """Only removal is certified for edits bound to a removal-only scope."""

    scope = reviewed_negative_scope(ledger, original=original, settings=settings)
    for edit in plan.edits:
        if (
            scope.intersection(edit.requirement_ids)
            and edit.operation is not EditOperationKind.REMOVE
        ):
            raise ReviewedLedgerError("ledger_negative_operation_not_allowed")


def require_affirmative_relation_group(
    ledger: RequirementLedger,
    plan: AuditPlan,
    group_requirement_ids: Sequence[str],
    *,
    original: PromptEnvelope,
    settings: RequirementPlannerSettings,
) -> None:
    """Mechanical negative gate for a reviewed relation envelope (N055 gate 2).

    Every group requirement, including participant and component dependencies, must
    be outside the removal-only scope recomputed from the raw prompt, and the whole
    plan must still pass the negative-operation gate. An operator's affirmative
    certificate never overrides either check. The plan's requirement identities and
    kinds must equal the admitted ledger's exactly.
    """

    if tuple((item.id, item.kind) for item in plan.requirements) != tuple(
        (item.id, item.kind) for item in ledger.requirements
    ):
        raise ReviewedLedgerError("relation_envelope_ledger_mismatch")
    known = {item.id for item in ledger.requirements}
    if not group_requirement_ids or not set(group_requirement_ids) <= known:
        raise ReviewedLedgerError("relation_envelope_ledger_mismatch")
    scope = reviewed_negative_scope(ledger, original=original, settings=settings)
    if scope.intersection(group_requirement_ids):
        raise ReviewedLedgerError("relation_envelope_negative_scope")
    require_reviewed_negative_operations(ledger, plan, original=original, settings=settings)
