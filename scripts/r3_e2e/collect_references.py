"""Licence-aware official-API reference collection. Fixtures are not live evidence."""

from __future__ import annotations

import argparse
import hashlib
import html
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal, Self, cast
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from PIL import Image, ImageOps
from pydantic import Field, StrictInt, StrictStr, model_validator

if TYPE_CHECKING or __package__:
    from .tool_config import (
        PRIVATE_AREA,
        CollectorConfig,
        HardCaseConfig,
        StrictModel,
        ToolError,
        configured_prompts,
        hard_case_selection,
        load_config,
        project_path,
        read_bounded,
        strict_json,
    )
else:
    from tool_config import (
        PRIVATE_AREA,
        CollectorConfig,
        HardCaseConfig,
        StrictModel,
        ToolError,
        configured_prompts,
        hard_case_selection,
        load_config,
        project_path,
        read_bounded,
        strict_json,
    )

# Protocol-bound licence grammar, raster formats and manifest schema.
VERSIONS = {"1.0", "2.0", "2.5", "3.0", "4.0"}
RASTER_TYPES = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
SCHEMA: Literal["r3-e2e-reference-v1"] = "r3-e2e-reference-v1"
CHUNK_BYTES = 64 * 1024  # Bounded transfer buffer; safety-bound.
# Safety-bound: no arbitrary Openverse origin fetches, ports, proxies or redirects.
DOWNLOAD_HOSTS = frozenset({"upload.wikimedia.org"})
API_HOSTS = frozenset({"commons.wikimedia.org", "api.openverse.org"})
# These are rejection indicators, never proof of pixel safety. Positive review is separate.
POLICY_WORDS = re.compile(
    r"\b(?:people|person|persons|portrait\w*|face\w*|human\w*|logo\w*|trademark\w*|brand\w*"
    r"|emblem\w*|copyright\w*|watermark\w*|stock|alamy|getty|laion)\b"
    r"|no freedom of panorama|contemporary art"
)


class _Views(HTMLParser):
    """Text data plus every markup-borne string (tag, attribute, comment, declaration)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.data: list[str] = []
        self.markup: list[str] = []

    def handle_data(self, data: str) -> None:
        self.data.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.markup.append(tag)
        for name, value in attrs:
            self.markup.extend((name, value or ""))

    def handle_comment(self, data: str) -> None:
        self.markup.append(data)

    def handle_decl(self, decl: str) -> None:
        self.markup.append(decl)

    def handle_pi(self, data: str) -> None:
        self.markup.append(data)

    def unknown_decl(self, data: str) -> None:
        self.markup.append(data)


def _parse(value: str) -> _Views:
    parser = _Views()
    try:
        parser.feed(value)
        # close() flushes text held back behind an unterminated tag or entity.
        parser.close()
    except AssertionError as error:
        # CPython 3.12 _markupbase reports malformed declarations with AssertionError.
        raise ToolError("unparseable_markup") from error
    return parser


def plain(value: Any) -> str:
    if not isinstance(value, str):
        raise ToolError("missing_metadata")
    return html.unescape(" ".join(_parse(value).data)).strip()


# Safety-bound: nested entity encodings deeper than this refuse rather than being guessed.
MAX_DECODE_ROUNDS = 4


# Safety-bound skeleton: letters of other scripts that render like the Latin letters of licence
# names (after casefolding, so uppercase lookalikes are covered too). Where one letter resembles
# two Latin letters, the licence-relevant one is chosen (fail closed: a mapping can only create
# more licence matches). Sources: Cyrillic and Greek chosen by hand; the Latin small capitals
# are the UCD names "LATIN LETTER SMALL CAPITAL <letter>" (UCD 15.0.0 as shipped with CPython
# 3.12.10); Cherokee, Lisu and the remaining Latin lookalikes are the Latin-letter targets of
# Unicode security data confusables.txt, Version 18.0.0, dated 2026-08-06 (a pre-release
# header; accessed 2026-10-09 through WebFetch, which returns summaries). The test
# test_confusable_map_matches_ucd_names derives the 25 small capitals from their exact UCD
# names and, for every other key, checks only that it is a letter (Cherokee and Lisu keys: the
# script prefix of the UCD name) mapped to one ASCII character; the Latin target of the other
# entries rests on the summarised listing. Cherokee keys
# are the capital forms because casefold() maps Cherokee small letters to them. Not a complete
# confusables table: entries whose target is not a Latin letter, digits other than U+13CE, and
# any entry the summaries did not show are residuals (recorded in the a6 task file).
CONFUSABLES = str.maketrans(
    {
        # Latin small capitals (UCD names)
        0x0262: "g",
        0x026A: "i",
        0x0274: "n",
        0x0280: "r",
        0x028F: "y",
        0x0299: "b",
        0x029C: "h",
        0x029F: "l",
        0x1D00: "a",
        0x1D04: "c",
        0x1D05: "d",
        0x1D07: "e",
        0x1D0A: "j",
        0x1D0B: "k",
        0x1D0D: "m",
        0x1D0F: "o",
        0x1D18: "p",
        0x1D1B: "t",
        0x1D1C: "u",
        0x1D20: "v",
        0x1D21: "w",
        0x1D22: "z",
        0xA730: "f",
        0xA731: "s",
        0xA7AF: "q",
        # Other Latin lookalikes (confusables.txt)
        0x0251: "a",
        0x0261: "g",
        0x0263: "y",
        0x0269: "i",
        0x026F: "w",
        0x0284: "f",
        0x028B: "u",
        0x1D11: "o",
        0x1D26: "r",
        0x1D83: "g",
        0x1D8C: "y",
        0xA781: "l",
        0xA799: "f",
        0xA7AE: "l",
        0xA7FA: "w",
        0xA7FE: "l",
        # Cherokee (confusables.txt; 13CE is a digit lookalike, kept because 4.0 is a version)
        0x13A0: "d",
        0x13A1: "r",
        0x13A2: "t",
        0x13A5: "i",
        0x13A9: "y",
        0x13AA: "a",
        0x13AB: "j",
        0x13AC: "e",
        0x13B3: "w",
        0x13B7: "m",
        0x13BB: "h",
        0x13BD: "y",
        0x13BE: "o",
        0x13C0: "g",
        0x13C2: "h",
        0x13C3: "z",
        0x13CE: "4",
        0x13CF: "b",
        0x13D2: "r",
        0x13D4: "w",
        0x13D5: "s",
        0x13D9: "v",
        0x13DA: "s",
        0x13DE: "l",
        0x13DF: "c",
        0x13E2: "p",
        0x13E6: "k",
        0x13E7: "d",
        0x13EB: "o",
        0x13F3: "g",
        0x13F4: "b",
        # Lisu (confusables.txt)
        0xA4D0: "b",
        0xA4D1: "p",
        0xA4D2: "d",
        0xA4D3: "d",
        0xA4D4: "t",
        0xA4D6: "g",
        0xA4D7: "k",
        0xA4D9: "j",
        0xA4DA: "c",
        0xA4DC: "z",
        0xA4DD: "f",
        0xA4DF: "m",
        0xA4E0: "n",
        0xA4E1: "l",
        0xA4E2: "s",
        0xA4E3: "r",
        0xA4E6: "v",
        0xA4E7: "h",
        0xA4EA: "w",
        0xA4EB: "x",
        0xA4EC: "y",
        0xA4EE: "a",
        0xA4F0: "e",
        0xA4F2: "l",
        0xA4F3: "o",
        0xA4F4: "u",
        # Cyrillic
        0x0430: "a",
        0x0432: "b",
        0x0435: "e",
        0x043A: "k",
        0x043C: "m",
        0x043D: "h",
        0x043E: "o",
        0x043F: "n",
        0x0440: "p",
        0x0441: "c",
        0x0442: "t",
        0x0443: "y",
        0x0445: "x",
        0x0455: "s",
        0x0456: "i",
        0x0458: "j",
        0x04AF: "y",
        0x04CF: "l",
        0x0501: "d",
        # Greek
        0x03B1: "a",
        0x03B2: "b",
        0x03B5: "e",
        0x03B6: "z",
        0x03B7: "n",
        0x03B9: "i",
        0x03BA: "k",
        0x03BC: "m",
        0x03BD: "n",
        0x03BF: "o",
        0x03C1: "p",
        0x03C4: "t",
        0x03C5: "y",
        0x03C7: "x",
        0x03F2: "c",
    }
)


# Admission invariant over Unicode categories, not over a list of code points (a7). Every
# character of every text view is classified on the raw text, before any normalisation can drop or
# rewrite it; a licence sign becomes a copyright sign, which refuse_foreign_claims refuses in the
# remainder. A character is a licence sign when it is
#   1. of general category Me (combining enclosing marks turn any base into a sign: a circled C,
#      a prohibited dollar), Co (private use), Cn (unassigned in the interpreter's UCD: a later
#      Unicode version may give it a sign) or Cs (unpaired surrogate);
#   2. of category So, unless listed in NEUTRAL_SYMBOLS: this covers the Creative Commons and
#      copyright symbols, circled, squared, parenthesized and regional-indicator letters and
#      keycaps as a class;
#   3. any character other than a number in the Enclosed Alphanumerics (U+2460-24FF) and Enclosed
#      Alphanumeric Supplement (U+1F100-1F1FF) blocks, which NEUTRAL_SYMBOLS cannot override
#      (enclosed letters spell element codes such as nc, nd, by and sa);
#   4. a circled or squared mathematical operator (Sm; U+229C is the ND sign) or a combining
#      overlay (Mn; a stroke or solidus turns "$" or "C" into a prohibition or reservation sign).
# Safety-bound (R-185, 207b); over-refusal is accepted and recorded in the a7 task section.
# Reviewed neutral So characters that real own-work metadata carries; each needs a UCD name and a
# reason pinned in tests, and none may be a letter-like enclosed character (rule 3).
NEUTRAL_SYMBOLS = {
    0x00B0: "degree: temperatures, camera and GPS angles (25 C, 52 N)",
    0x2116: "numero: Cyrillic and Romance numbering (No. 3)",
}
ENCLOSED_BLOCKS = ((0x2460, 0x24FF), (0x1F100, 0x1F1FF))
ENCLOSURE_NAME = re.compile(r"\b(?:CIRCLED|SQUARED)\b")
OVERLAY_NAME = re.compile(r"\bOVERLAY$")
SIGN_MARK = chr(0xA9)  # COPYRIGHT_SIGN matches it


def is_licence_sign(ch: str) -> bool:
    """The category invariant above for one character."""
    category = unicodedata.category(ch)
    if category in {"Me", "Co", "Cn", "Cs"}:
        return True
    if any(low <= ord(ch) <= high for low, high in ENCLOSED_BLOCKS):
        return category != "No"
    if category == "So":
        return ord(ch) not in NEUTRAL_SYMBOLS
    name = unicodedata.name(ch, "")
    return bool(
        (category == "Sm" and ENCLOSURE_NAME.search(name))
        or (category == "Mn" and OVERLAY_NAME.search(name))
    )


class SignTable(dict[int, int | str]):
    """str.translate table filled on demand: a licence sign becomes a spaced copyright sign."""

    def __missing__(self, code_point: int) -> int | str:
        value = f" {SIGN_MARK} " if is_licence_sign(chr(code_point)) else code_point
        self[code_point] = value
        return value


SIGN_TABLE = SignTable()


def fold(text: str, *, isolate_symbols: bool = False) -> str:
    """Compatibility-folded (NFKD/NFKC), without format characters (zero-width) or combining
    marks, casefolded, confusable-skeletonised and whitespace-collapsed. Licence signs become
    a copyright sign first (is_licence_sign), before normalisation can erase or rewrite them.

    With ``isolate_symbols``, a punctuation, symbol or separator character whose compatibility
    form contains letters or digits (U+2103 becomes a degree sign and "c") is set apart by
    spaces, and a format character (zero-width or visible, such as U+06DD) or a standalone
    combining mark becomes a space, so none of them can glue two words together. Without it,
    they are dropped, so they cannot split one word apart. Callers check both foldings.
    """
    text = text.translate(SIGN_TABLE)
    if isolate_symbols:
        text = "".join(
            " "
            if unicodedata.category(ch) in {"Cf", "Mn", "Me"}
            else f" {ch} "
            if unicodedata.category(ch)[0] in "PSZ"
            and any(part.isalnum() for part in unicodedata.normalize("NFKC", ch))
            else ch
            for ch in text
        )
    text = "".join(
        ch
        for ch in unicodedata.normalize("NFKD", text)
        if unicodedata.category(ch) not in {"Cf", "Mn"}
    )
    folded = unicodedata.normalize("NFKC", text.casefold()).translate(CONFUSABLES)
    return " ".join(folded.split())


def text_views(value: Any) -> list[str]:
    """Every reading of one metadata string: rendered text, markup text, decoded source.

    Each entity-decoding layer is parsed as HTML (a renderer's reading); the fully decoded
    layer is also read verbatim, so markup that was itself entity-encoded stays visible.
    """
    if not isinstance(value, str):
        raise ToolError("missing_metadata")
    layers = [value]
    while (decoded := html.unescape(layers[-1])) != layers[-1]:
        if len(layers) > MAX_DECODE_ROUNDS:
            raise ToolError("unbounded_markup_encoding")
        layers.append(decoded)
    views = [layers[-1]]
    for layer in layers:
        parsed = _parse(layer)
        # Glued data catches claims split by tags; spaced data keeps tag word boundaries.
        views.extend(("".join(parsed.data), " ".join(parsed.data), " ".join(parsed.markup)))
    # Both foldings are checked: glued compatibility letters and symbol-isolated words.
    return [fold(view, isolate_symbols=isolate) for view in views for isolate in (False, True)]


def string_leaves(value: Any, *, keys: bool = False) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if keys and isinstance(key, str):
                yield key
            yield from string_leaves(item, keys=keys)
    elif isinstance(value, list):
        for item in value:
            yield from string_leaves(item, keys=keys)


# Protocol-bound Creative Commons deed grammar. Confirmed from the raw source of
# Template:Cc-by-layout, Template:Cc-by-sa-layout and Template:Cc-zero (2026-10-09):
# "https://creativecommons.org/licenses/{by,by-sa}/<version>" with no trailing slash, and
# "http://creativecommons.org/publicdomain/zero/1.0/deed.en". Assumed from CC deed URL
# conventions, not observed in CommonsMetadata output: "//" scheme-relative, trailing "/",
# "/deed.<lang>" for other languages and "/legalcode". Host, family and version stay exact.
DEED_PREFIXES = (
    "https://creativecommons.org",
    "http://creativecommons.org",
    "//creativecommons.org",
)
DEED_SUFFIX = re.compile(r"(?:/|/deed\.[a-z]{2,3}(?:[-_][A-Za-z0-9]{2,8}){0,2}|/legalcode)?")


def license_identity(tag: str, deed: str) -> str:
    """Accept only explicit ASCII canonical identifiers reconciled with a CC deed."""
    if not isinstance(tag, str) or not isinstance(deed, str) or not tag.isascii():
        raise ToolError("invalid_license")
    normalized = tag.strip().upper().replace(" ", "-")
    if normalized == "CC0-1.0":
        kind, version, base = "CC0", "1.0", "/publicdomain/zero/1.0"
    else:
        match = re.fullmatch(r"CC-(BY|BY-SA)-(1\.0|2\.0|2\.5|3\.0|4\.0)", normalized)
        if match is None:
            raise ToolError("invalid_license")
        kind, version = match.groups()
        base = f"/licenses/{kind.lower()}/{version}"
    # Exact prefix comparison, not urlsplit: it lowercases schemes and drops tab/CR/LF.
    prefix = next((p for p in DEED_PREFIXES if deed.startswith(p + "/")), None)
    path = deed[len(prefix) :] if prefix is not None else ""
    if (
        prefix is None
        or not path.startswith(base)
        or DEED_SUFFIX.fullmatch(path[len(base) :]) is None
    ):
        raise ToolError("license_url_mismatch")
    return f"{kind if kind in {'CC0'} else 'CC-' + kind}-{version}"


# Protocol-bound separators between the words of one licence name, on fold() output.
SEP = r"[\s_.,:;/\-\u2010-\u2015\u2212]*"
CC_URL = re.compile(r"(?:https?:)?(?://)?(?:www\.)?creativecommons\.org[^\s\"'<>\\|()\[\]{}]*")
URL_TRAILER = ".,;:!?)]}"
# Word edges on fold() output: no letter or digit of any script next to a match.
EDGE_BEFORE = r"(?<![^\W_])"
EDGE_AFTER = r"(?![^\W_])"


def own_mentions(code: str) -> re.Pattern[str]:
    """Exact canonical names of one licence identity, word by word on fold() output.

    Protocol-bound: the documented Commons licensetpl_short and licensetpl_long values
    (Template:Cc-by-layout, Template:Cc-by-sa-layout, Template:Cc-zero), the Openverse display
    names ("CC BY 4.0", "CC BY-SA 4.0", "CC0 1.0", openverse-attribution LicenseName) and the
    canonical codes. No optional part is a licence element, and a following digit (another
    version) blocks the match, so removing a mention never removes a qualifier or a second
    version next to it.
    """
    family, version = code.rsplit("-", 1)
    number = re.escape(version)
    if family == "CC0":
        names = [
            rf"cc{SEP}(?:0|zero)(?:{SEP}{number})?",
            rf"creative{SEP}commons{SEP}zero(?:{SEP}public{SEP}domain{SEP}dedication)?",
        ]
    else:
        share_alike = family == "CC-BY-SA"
        names = [
            rf"cc{SEP}by{SEP + 'sa' if share_alike else ''}{SEP}{number}",
            rf"creative{SEP}commons{SEP}attribution"
            rf"{SEP + 'share' + SEP + 'alike' if share_alike else ''}(?:{SEP}{number})?",
        ]
    return re.compile(rf"{EDGE_BEFORE}(?:{'|'.join(names)}){EDGE_AFTER}(?!{SEP}[0-9])")


# Licence-family vocabulary for the remainder of a non-rights text view (fold() output with the
# image's own mentions removed). The vocabulary is protocol-bound (CC licence element codes and
# names, other licence names); refusing on it is safety-bound and deliberately over-inclusive.
# Any word made only of CC element codes and digits ("nc", "by", "cc0", "bync", "nc4").
LICENCE_ELEMENTS = re.compile(r"(?:cc|by|sa|nc|nd|pd|zero|[0-9])+")
# "sand" is SA followed by ND, a pair no CC licence contains, so it is not an element run.
ELEMENT_RUN_WORDS = frozenset({"sand"})
# Short licence codes, matched as whole words only.
LICENCE_TOKENS = frozenset({"agpl", "fal", "fdl", "gpl", "lgpl", "pdm"})
# Licence words found anywhere inside a word, so gluing ("CC0NonCommercial") cannot hide them:
# Attribution, NonCommercial, NoDerivatives, ShareAlike, restriction prose, other licences.
# "copyright" is left to POLICY_WORDS, which refuses it as prohibited_metadata first.
LICENCE_STEMS = re.compile(
    r"attribution|commercial|deriv|sharealik|copyleft|creativecommons|publicdomain|gfdl|odbl"
)
# A word that starts with a CC, NC or ND code or ends with CC/CC0 glues a licence code onto
# other letters ("NCphoto", "cc0public", "publiccc").
GLUED_CODE = re.compile(r"^(?:cc|nc|nd)|cc0?$")
LICENCE_PHRASES = re.compile(
    r"\b(?:public domain|creative commons|share alike|rights reserved|art libre|free art)\b"
)
LICENCE_WORD = re.compile(r"licen[cs]")
# A CC licence version number left over (for example "NC 4.0" or a localised licence name).
LICENCE_VERSION = re.compile(
    rf"(?<![0-9])(?<![0-9]\.)(?:{'|'.join(map(re.escape, sorted(VERSIONS)))})(?![0-9])"
)


# A copyright sign: the sign itself, or "c", the reversed c (U+2184, copyleft; casefold target of
# U+2183) or the open o (U+0254; casefold target of U+0186) inside any Unicode opening and closing
# bracket (Ps/Pi, Pe/Pf: ornament, fullwidth, small and spaced forms). Brackets all lie in planes
# 0-1 (UCD 15.0.0); test_bracket_class_covers_the_ucd rescans the whole range.
def bracket_class(categories: frozenset[str]) -> str:
    return "".join(
        re.escape(chr(cp)) for cp in range(0x20000) if unicodedata.category(chr(cp)) in categories
    )


OPENING = bracket_class(frozenset({"Ps", "Pi"}))
CLOSING = bracket_class(frozenset({"Pe", "Pf"}))
C_SHAPES = "c" + chr(0x2184) + chr(0x0254)
COPYRIGHT_SIGN = re.compile(rf"{SIGN_MARK}|[{OPENING}]\s*[{C_SHAPES}]\s*[{CLOSING}]")


def refuse_foreign_claims(view: str, code: str) -> str:
    """Admission invariant for one folded non-rights text view; anything else refuses.

    After the image's own exact canonical mentions (own deed URL, own names) are removed, the
    remainder may contain no licence-family word, CC element run, licence phrase, CC version
    number, copyright sign or other CC URL. Returns the remainder.
    """

    def own_url(match: re.Match[str]) -> str:
        url = match.group(0).rstrip(URL_TRAILER)
        try:
            same = license_identity(code, url) == code
        except ToolError:
            same = False
        if not same:
            raise ToolError("multiple_license_claims")
        return " " + match.group(0)[len(url) :]

    text = own_mentions(code).sub(" ", CC_URL.sub(own_url, view))
    words = re.findall(r"[^\W_]+", text)
    if any(LICENCE_WORD.search(word) for word in words):
        raise ToolError("ambiguous_supplementary_rights")
    if (
        any(
            word in LICENCE_TOKENS
            or LICENCE_STEMS.search(word)
            or GLUED_CODE.search(word)
            or (
                LICENCE_ELEMENTS.fullmatch(word)
                and not word.isdigit()
                and word not in ELEMENT_RUN_WORDS
            )
            for word in words
        )
        or LICENCE_PHRASES.search(" ".join(words))
        or LICENCE_VERSION.search(text)
        or COPYRIGHT_SIGN.search(text)
    ):
        raise ToolError("multiple_license_claims")
    return text


def public_url(value: str, hosts: frozenset[str] | None = None) -> str:
    if not isinstance(value, str) or any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        raise ToolError("unsafe_url")
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.port not in {None, 443}
        or url.fragment
    ):
        raise ToolError("unsafe_url")
    if not url.hostname.isascii() or (hosts is not None and url.hostname not in hosts):
        raise ToolError("unapproved_host")
    try:
        address = ipaddress.ip_address(url.hostname)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ToolError("private_address")
    return value


class Candidate(StrictModel):
    api: Literal["wikimedia", "openverse"]
    source_url: StrictStr
    download_url: StrictStr
    license: StrictStr
    license_url: StrictStr
    license_evidence: dict[StrictStr, Any]
    author_or_attribution: StrictStr = Field(min_length=1)
    title: StrictStr = Field(min_length=1)
    remote_sha1: StrictStr | None

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if license_identity(self.license, self.license_url) != self.license:
            raise ToolError("invalid_license_identity")
        identity = (
            commons_evidence_rights(self.license_evidence)
            if self.api == "wikimedia"
            else openverse_rights(self.license_evidence)
        )
        if identity != (self.license, self.license_url):
            raise ToolError("license_evidence_mismatch")
        if self.api == "wikimedia":
            # The Commons page title is non-rights text outside the retained extmetadata
            # (an Openverse title is part of its evidence and scanned there).
            for view in text_views(self.title):
                refuse_foreign_claims(view, self.license)
        public_url(self.source_url)
        public_url(self.download_url, DOWNLOAD_HOSTS)
        if not self.author_or_attribution.strip() or not self.title.strip():
            raise ToolError("missing_attribution")
        return self


class ReferenceManifest(Candidate):
    schema_version: Literal["r3-e2e-reference-v1"]
    retrieval_time: StrictStr
    sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    download_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: StrictInt = Field(gt=0)
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    prompt_ids_requested: list[StrictStr] = Field(min_length=1)
    status: Literal["quarantined"]
    origins: list[Candidate] = Field(min_length=1)

    @model_validator(mode="after")
    def validity(self) -> Self:
        stamp = datetime.fromisoformat(self.retrieval_time)
        if stamp.tzinfo is None or len(set(self.prompt_ids_requested)) != len(
            self.prompt_ids_requested
        ):
            raise ToolError("invalid_manifest")
        if any(not re.fullmatch(r"[A-Za-z0-9_-]+", item) for item in self.prompt_ids_requested):
            raise ToolError("invalid_manifest")
        if (
            Candidate.model_validate(self.model_dump(include=set(Candidate.model_fields)))
            not in self.origins
        ):
            raise ToolError("missing_primary_origin")
        return self


def policy_check(record: dict[str, Any]) -> None:
    # Scan all metadata keys and strings, including extensions (e.g. explicit brand fields)
    # and markup-borne text such as alt/title attributes and comments.
    for leaf in string_leaves(record, keys=True):
        if any(POLICY_WORDS.search(view) for view in text_views(leaf)):
            raise ToolError("prohibited_metadata")


def commons_candidate(page: dict[str, Any], config: CollectorConfig) -> Candidate:
    if "categories" not in page or not isinstance(page["categories"], list):
        raise ToolError("missing_categories")
    info = page["imageinfo"][0]
    ext = info["extmetadata"]
    evidence = {"extmetadata": ext, "categories": page["categories"]}
    license_code, deed = commons_evidence_rights(evidence)
    # Rights flags are reconciled separately; their key names are not image content.
    policy_check(
        {
            **page,
            "imageinfo": [
                {**info, "extmetadata": {k: v for k, v in ext.items() if k != "Copyrighted"}}
            ],
        }
    )
    if license_code not in config.accepted_licenses:
        raise ToolError("license_not_configured")
    author = plain(ext["Artist"]["value"])
    credit = plain(ext["Credit"]["value"])
    if not author:
        raise ToolError("missing_attribution")
    return Candidate(
        api="wikimedia",
        source_url=info["descriptionurl"],
        download_url=info["url"],
        license=license_code,
        license_url=deed,
        license_evidence=evidence,
        author_or_attribution=plain(ext["Attribution"]["value"])
        if "Attribution" in ext
        else "; ".join(filter(None, (author, credit))),
        title=plain(page["title"]),
        remote_sha1=info.get("sha1"),
    )


# Protocol fields documented by CommonsMetadata. Unknown rights fields refuse.
RIGHTS_FIELDS = frozenset(
    {
        "License",
        "LicenseShortName",
        "LicenseUrl",
        "UsageTerms",
        "Copyrighted",
        "AttributionRequired",
        "Attribution",
        "NonFree",
        "Restrictions",
        "Permission",
        "DeletionReason",
    }
)


def commons_rights(ext: dict[str, Any]) -> tuple[str, str]:
    """PM readiness policy: independently reconcile the singular rights claims."""
    if not isinstance(ext, dict):
        raise ToolError("missing_rights_metadata")

    def value(key: str) -> str:
        raw = ext.get(key)
        if not isinstance(raw, dict) or not isinstance(raw.get("value"), str):
            raise ToolError("missing_rights_metadata")
        return str(raw["value"])

    machine = value("License")
    if machine == "cc0":
        code = "CC0-1.0"
    elif re.fullmatch(r"cc-(?:by|by-sa)-(?:1\.0|2\.0|2\.5|3\.0|4\.0)", machine):
        code = machine.upper()
    else:
        raise ToolError("invalid_machine_license")
    deed = value("LicenseUrl")
    license_identity(code, deed)
    # Template short/long names end with an empty "{{{country|}}}" parameter, so trailing
    # and repeated whitespace is not identity; names themselves stay exact.
    short = " ".join(value("LicenseShortName").split())
    if license_identity("CC0-1.0" if short == "CC0" else short, deed) != code:
        raise ToolError("license_metadata_mismatch")
    family, version = code.rsplit("-", 1)
    # Documented licensetpl_long values; short name and canonical code are retained a3 forms.
    if family == "CC0":
        terms = {short, code, "Creative Commons Zero, Public Domain Dedication"}
    else:
        long_name = {
            "CC-BY": "Creative Commons Attribution",
            "CC-BY-SA": "Creative Commons Attribution-Share Alike",
        }[family]
        terms = {short, code, long_name, long_name + " " + version}
    if " ".join(value("UsageTerms").split()) not in terms:
        raise ToolError("usage_terms_mismatch")
    # CommonsMetadata TemplateParser::parseLicenses sets Copyrighted to 'False' only when
    # UsageTerms === 'Public domain' (src/TemplateParser.php, master, read 2026-10-09), which
    # no allowlisted UsageTerms value is, so every admitted licence carries 'True'.
    # AttributionRequired is licensetpl_attr_req: 'false' in Template:Cc-zero, else 'true'.
    flags = {"Copyrighted": "True", "AttributionRequired": "False" if family == "CC0" else "True"}
    for key, expected in flags.items():
        if value(key).lower() != expected.lower():
            raise ToolError("rights_flag_mismatch")
    if "NonFree" in ext and value("NonFree").lower() != "false":
        raise ToolError("nonfree_rights")
    restrictions = ext.get("Restrictions")
    if not isinstance(restrictions, dict) or restrictions.get("value") not in ("", []):
        raise ToolError("missing_or_nonempty_restrictions")
    for key in ("Permission", "DeletionReason"):
        if key in ext and value(key) != "":
            raise ToolError("unverified_rights_restriction")
    for key in ext:
        if (
            re.search(r"licen[cs]e|rights|copyright|permission|restriction|attribution", key, re.I)
            and key not in RIGHTS_FIELDS
        ):
            raise ToolError("unknown_rights_field")
    return code, deed


def commons_evidence_rights(evidence: dict[str, Any]) -> tuple[str, str]:
    """Retain raw extmetadata and category claims, including unknown evidence fields."""
    if set(evidence) != {"extmetadata", "categories"}:
        raise ToolError("missing_raw_rights_evidence")
    ext = evidence["extmetadata"]
    identity = commons_rights(ext)
    categories = evidence["categories"]
    if not isinstance(categories, list) or any(
        not isinstance(row, dict) or not isinstance(row.get("title"), str) for row in categories
    ):
        raise ToolError("invalid_categories")
    names = [row["title"].removeprefix("Category:") for row in categories]
    if "Categories" in ext:
        raw = ext["Categories"]
        if not isinstance(raw, dict) or not isinstance(raw.get("value"), str):
            raise ToolError("invalid_categories")
        names.extend(raw["value"].split("|"))
    # Unstructured supplementary terms cannot supply a canonical identity. Every reading of
    # every non-rights string (entities, markup, NFKC, zero-width, confusables) must satisfy
    # the admission invariant of refuse_foreign_claims.
    for key, raw in ext.items():
        if (key not in RIGHTS_FIELDS and key != "Categories") or key == "Attribution":
            for leaf in string_leaves(raw):
                for view in text_views(leaf):
                    refuse_foreign_claims(view, identity[0])
    # Explicit multi/dual-licensing signals cannot be overridden by a singular field.
    text = unicodedata.normalize("NFKC", json.dumps(evidence, ensure_ascii=False))
    if re.search(r"(?:multi|dual|multiple)[\s_-]*licen[cs]|licen[cs][\w\s-]*migration", text, re.I):
        raise ToolError("multiple_license_claims")
    if re.search(r"\b(?:GFDL|FAL|LGPL|GPL|PDM)\b|public[ _-]domain[ _-]mark", text, re.I):
        raise ToolError("multiple_license_claims")
    claims = re.findall(r"\bCC[ -]BY(?:[ -](?:SA|NC|ND))*[ -][0-9]+\.[0-9]+\b", text, re.I)
    urls = [
        url.rstrip(URL_TRAILER)
        for url in re.findall(r"https?://creativecommons\.org/[^\s\"'<>\\]+", text)
    ]
    pairs = [(claim, identity[1]) for claim in claims] + [(identity[0], url) for url in urls]
    for claim, deed in pairs:
        try:
            same = license_identity(claim, deed) == identity[0]
        except ToolError:
            same = False
        if not same:
            raise ToolError("multiple_license_claims")
    for name in names:
        normalized = name.strip().upper().replace(" ", "-")
        if re.search(r"\bLICEN[CS](?:E|ED|ES|ING)\b", normalized):
            raise ToolError("ambiguous_supplementary_rights")
        if re.search(r"\b(?:CC|CC0|GFDL|FAL|GPL|LGPL|PD|PDM|PUBLIC-DOMAIN)(?:-|\b)", normalized):
            # Rights-bearing categories must identify exactly the same licence/version.
            category = "CC0-1.0" if normalized in {"CC0", "CC-ZERO"} else normalized
            if license_identity(category, identity[1]) != identity[0]:
                raise ToolError("multiple_license_claims")
        for view in text_views(name):
            refuse_foreign_claims(view, identity[0])
    return identity


# Protocol-bound Openverse rights fields, reconciled by openverse_rights.
OPENVERSE_RIGHTS_KEYS = frozenset({"license", "license_version", "license_url"})


def openverse_attribution(record: dict[str, Any], code: str, deed: str) -> str:
    """The attribution text Openverse generates for this record (protocol-bound).

    Source: openverse-attribution License.get_attribution_text and LicenseName.display_name
    (github.com/WordPress/openverse, main, read 2026-10-09), called by the API media model
    with the record's title, creator and license_url. Jurisdiction ports are not admitted.
    """
    family, version = code.rsplit("-", 1)
    zero = family == "CC0"
    title, creator = record.get("title"), record.get("creator")
    name = f"{'CC0' if zero else 'CC ' + family[3:]} {version}"
    url = record.get("license_url", deed)
    title_part = f'"{title}"' if isinstance(title, str) and title else "This work"
    creator_part = f"by {creator}" if isinstance(creator, str) and creator else ""
    # CC0 is a public-domain slug: "is marked with" and "the terms" (documented schema example).
    marked = "is marked with" if zero else "is licensed under"
    terms = "the terms" if zero else "a copy of this license"
    text = f"{title_part} {creator_part} {marked} {name}. To view {terms}, visit {url}."
    return re.sub(r"\s{2,}", " ", text).strip()


def openverse_rights(record: dict[str, Any]) -> tuple[str, str]:
    code = record["license"]
    if code not in {"cc0", "by", "by-sa"} or record["license_version"] not in VERSIONS:
        raise ToolError("invalid_license")
    prefix = code.upper() if code in {"cc0"} else "CC-" + code.upper()
    tag = f"{prefix}-{record['license_version']}"
    # Optional deed does not erase the explicit machine identity; construct its
    # canonical attribution link, retaining supplied URLs verbatim in raw evidence.
    deed = (
        "https://creativecommons.org/publicdomain/zero/1.0/"
        if code == "cc0"
        else f"https://creativecommons.org/licenses/{code}/{record['license_version']}/"
    )
    license_code = license_identity(tag, deed)
    if "license_url" in record and license_identity(tag, record["license_url"]) != license_code:
        raise ToolError("license_url_mismatch")
    if "meta_data" in record:
        meta = record["meta_data"]
        if not isinstance(meta, dict):
            raise ToolError("invalid_rights_metadata")
        if "license_url" in meta and license_identity(tag, meta["license_url"]) != license_code:
            raise ToolError("license_url_mismatch")
        if any(
            re.search(r"licen[cs]e|rights|copyright|permission|restriction", key, re.I)
            and key != "license_url"
            for key in meta
        ):
            raise ToolError("unknown_rights_field")
    for key in record:
        if (
            re.search(r"licen[cs]e|rights|copyright|permission|restriction", key, re.I)
            and key not in OPENVERSE_RIGHTS_KEYS
        ):
            raise ToolError("unknown_rights_field")
    # Sibling of the Commons supplementary scan (also on cached-manifest revalidation): every
    # non-rights field (title, creator, tags, URLs, attribution text) must satisfy the admission
    # invariant before the fetch. Openverse's own generated attribution sentence is an own
    # canonical mention only when it equals the documented template exactly; its title and
    # creator parts are scanned in their own fields.
    supplementary = {k: v for k, v in record.items() if k not in OPENVERSE_RIGHTS_KEYS}
    if supplementary.get("attribution") == openverse_attribution(record, license_code, deed):
        del supplementary["attribution"]
    if isinstance(supplementary.get("meta_data"), dict):
        supplementary["meta_data"] = {
            k: v for k, v in supplementary["meta_data"].items() if k != "license_url"
        }
    for leaf in string_leaves(supplementary):
        for view in text_views(leaf):
            refuse_foreign_claims(view, license_code)
    return license_code, deed


def openverse_candidate(record: dict[str, Any], config: CollectorConfig) -> Candidate:
    policy_check(record)
    if record.get("mature") is not False or record.get("source") != "wikimedia":
        raise ToolError("unverified_source_or_maturity")
    license_code, deed = openverse_rights(record)
    if license_code not in config.accepted_licenses:
        raise ToolError("license_not_configured")
    return Candidate(
        api="openverse",
        source_url=record["foreign_landing_url"],
        download_url=record["url"],
        license=license_code,
        license_url=deed,
        license_evidence=record,
        author_or_attribution=plain(record["creator"]),
        title=plain(record["title"]),
        remote_sha1=None,
    )


class SourceStoppedError(ToolError):
    """A source cannot be retried safely during this client/collection run."""

    def __init__(self, source: str, reason: str) -> None:
        super().__init__(reason)
        self.source = source


class OfficialClient:
    """Anonymous HTTPS, pinned public DNS address, no proxy/redirect, bounded reads."""

    def __init__(
        self,
        config: CollectorConfig,
        *,
        exchange: Callable[..., tuple[int, dict[str, str], bytes]] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.config, self.exchange = config, exchange or self._exchange
        self.sleep, self.clock = sleep, clock
        self.wall_clock = wall_clock
        self.last_start: float | None = None
        self.consecutive_throttles = {"wikimedia": 0, "openverse": 0}
        self.stopped_sources: dict[str, str] = {}
        self.not_before = {"wikimedia": 0.0, "openverse": 0.0}
        # APIs can name the same binary host: changing API cannot bypass its advice.
        self.origin_not_before: dict[str, float] = {}
        self.stopped_origins: dict[str, str] = {}
        self._request_lock = Lock()

    def _exchange(
        self, url: str, maximum: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        parsed = urlsplit(url)
        if parsed.hostname is None:
            raise ToolError("unsafe_url")
        addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
        if not addresses or any(
            not ipaddress.ip_address(item[4][0]).is_global for item in addresses
        ):
            raise ToolError("private_dns")
        address = str(addresses[0][4][0])
        connection = http.client.HTTPSConnection(
            parsed.hostname,
            timeout=self.config.request_timeout,
            context=ssl.create_default_context(),
        )
        deadline = self.clock() + self.config.request_timeout
        try:
            # Bind the actual socket to the checked IP; SNI/certificate still names the host.
            raw = socket.create_connection((address, 443), timeout=self.config.request_timeout)
            try:
                connection.sock = cast(Any, connection)._context.wrap_socket(
                    raw, server_hostname=parsed.hostname
                )
                tls_socket = connection.sock
            except BaseException:
                raw.close()
                raise
            connection.request(
                "GET", parsed.path + ("?" + parsed.query if parsed.query else ""), headers=headers
            )
            response = connection.getresponse()
            response_headers = {k.lower(): v for k, v in response.getheaders()}
            if response.status != 200:
                return response.status, response_headers, b""
            if response_headers.get("content-encoding", "identity") != "identity":
                raise ToolError("encoded_response")
            data = bytearray()
            while True:
                remaining = deadline - self.clock()
                if remaining <= 0:
                    raise TimeoutError
                tls_socket.settimeout(remaining)
                chunk = response.read1(min(CHUNK_BYTES, maximum + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > maximum:
                    raise ToolError("payload_too_large")
            return response.status, response_headers, bytes(data)
        finally:
            connection.close()

    def get(
        self, url: str, *, image: bool = False, source: str | None = None
    ) -> tuple[dict[str, str], bytes]:
        # Even independent callers share one serial request/pacing owner.
        if not self._request_lock.acquire(timeout=self.config.request_timeout):
            raise ToolError("request_queue_timeout")
        try:
            return self._get_serial(url, image=image, source=source)
        finally:
            self._request_lock.release()

    def _get_serial(
        self, url: str, *, image: bool, source: str | None
    ) -> tuple[dict[str, str], bytes]:
        if not self.config.network_enabled:
            raise ToolError("network_disabled")
        if (
            "REPLACE_WITH_CONTACT" in self.config.user_agent
            or "example.invalid" in self.config.user_agent
        ):
            raise ToolError("contact_placeholder")
        public_url(url, DOWNLOAD_HOSTS if image else API_HOSTS)
        hostname = str(urlsplit(url).hostname)
        host_source = "openverse" if hostname == "api.openverse.org" else "wikimedia"
        source = host_source if source is None else source
        if source not in self.consecutive_throttles or (not image and source != host_source):
            raise ToolError("invalid_acquisition_source")
        if source in self.stopped_sources:
            raise SourceStoppedError(source, self.stopped_sources[source])
        if hostname in self.stopped_origins:
            self.stopped_sources[source] = self.stopped_origins[hostname]
            raise SourceStoppedError(source, self.stopped_sources[source])
        for attempt in range(self.config.retries + 1):
            earliest = max(
                self.not_before[source],
                self.origin_not_before.get(hostname, 0.0),
                self.last_start + 1 / self.config.requests_per_second
                if self.last_start is not None
                else 0.0,
            )
            delay = max(0.0, earliest - self.clock())
            if delay:
                self.sleep(delay)
            self.last_start = self.clock()
            try:
                status, headers, data = self.exchange(
                    url,
                    self.config.max_bytes if image else self.config.max_api_bytes,
                    {"User-Agent": self.config.user_agent, "Accept-Encoding": "identity"},
                )
            except (OSError, http.client.HTTPException):
                # A transport error is not an HTTP throttle response.
                status, headers, data = 0, {}, b""
            if status in {429, 503}:
                self.consecutive_throttles[source] += 1
                if self.consecutive_throttles[source] >= self.config.max_consecutive_throttles:
                    self.stopped_sources[source] = "consecutive_throttle_limit"
                    self.stopped_origins[hostname] = self.stopped_sources[source]
                    raise SourceStoppedError(source, self.stopped_sources[source])
            elif status:
                self.consecutive_throttles[source] = 0
            if status == 200:
                if len(data) > (self.config.max_bytes if image else self.config.max_api_bytes):
                    raise ToolError("payload_too_large")
                return headers, data
            if status not in {0, 429} and not 500 <= status <= 599:
                raise ToolError(
                    "redirect_refused" if 300 <= status < 400 else "permanent_http_error"
                )
            delay = min(self.config.max_backoff_seconds, self.config.backoff_seconds * 2**attempt)
            if "retry-after" in headers:
                try:
                    delay = retry_after_delay(
                        headers["retry-after"], self.wall_clock(), self.config.max_backoff_seconds
                    )
                except ToolError as error:
                    self.stopped_sources[source] = str(error)
                    self.stopped_origins[hostname] = str(error)
                    raise SourceStoppedError(source, str(error)) from error
            # Retain advice even when this call's retry budget is exhausted.
            self.not_before[source] = self.clock() + delay
            self.origin_not_before[hostname] = self.not_before[source]
            if attempt == self.config.retries:
                raise ToolError("retries_exhausted")
        raise AssertionError("unreachable retry loop")

    def search(self, api: str, query: str, page: int, cursor: dict[str, Any]) -> dict[str, Any]:
        if api == "wikimedia":
            params = {
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": query,
                "gsrnamespace": 6,
                "gsrlimit": self.config.page_size,
                "prop": "imageinfo|categories",
                "iiprop": "url|size|sha1|extmetadata",
                "cllimit": "max",
                **cursor,
            }
            endpoint = self.config.commons_endpoint
        else:
            params = {
                "q": query,
                "page": page,
                "page_size": self.config.page_size,
                "mature": "false",
            }
            endpoint = self.config.openverse_endpoint
        _, data = self.get(endpoint + "?" + urlencode(params), source=api)
        result = strict_json(data)
        if not isinstance(result, dict):
            raise ToolError("invalid_api_response")
        return result


def retry_after_delay(value: str, now: float, maximum: float) -> float:
    """RFC 9110 delta-seconds or IMF-fixdate, bounded without shortening advice."""
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ToolError("unsupported_retry_after")
    if value.isascii() and value.isdecimal():
        delay = float(int(value))
    else:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None or format_datetime(parsed, usegmt=True) != value:
                raise ValueError("noncanonical_http_date")
            delay = max(0.0, parsed.timestamp() - now)
        except (ValueError, TypeError, OverflowError) as error:
            raise ToolError("unsupported_retry_after") from error
    if delay > maximum:
        raise ToolError("retry_after_exceeds_budget")
    return delay


def clean_image(data: bytes, mime: str, config: CollectorConfig) -> tuple[bytes, int, int]:
    if len(data) > config.max_bytes or mime not in RASTER_TYPES:
        raise ToolError("invalid_image_payload")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if (
                image.format != RASTER_TYPES[mime]
                or image.width * image.height > config.max_pixels
                or getattr(image, "n_frames", 1) != 1
            ):
                raise ToolError("invalid_image_geometry_or_format")
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            oriented = ImageOps.exif_transpose(image)
            # Fresh pixel allocation prevents EXIF, ICC, comments and text from leaking.
            clean = Image.new("RGB", oriented.size)
            clean.paste(oriented.convert("RGB"))
            buffer = io.BytesIO()
            clean.save(buffer, format="PNG")
            result = buffer.getvalue()
            if len(result) > config.max_bytes:
                raise ToolError("normalized_image_too_large")
            return result, clean.width, clean.height
    except (OSError, Image.DecompressionBombError, SyntaxError) as error:
        raise ToolError("invalid_image_payload") from error


def verify_remote_sha1(data: bytes, expected: str | None) -> None:
    if expected is None:
        return
    if re.fullmatch(r"[0-9a-f]{40}", expected):
        value = int(expected, 16)
    elif re.fullmatch(r"[0-9a-z]{31}", expected):
        value = int(expected, 36)  # MediaWiki protocol can use base36 SHA1.
    else:
        raise ToolError("invalid_remote_sha1")
    if int(hashlib.sha1(data).hexdigest(), 16) != value:
        raise ToolError("remote_hash_mismatch")


def storage_bytes(root: Path, directories: list[Path]) -> int:
    """Physical stored bytes, including provenance, reports and transient files."""

    def size(path: Path) -> int:
        path = project_path(root, path)
        if not path.exists():
            return 0
        if path.is_dir():
            return sum(size(child) for child in path.iterdir())
        if not path.is_file():
            raise ToolError("unexpected_storage_artifact")
        return path.stat().st_size

    return sum(size(directory) for directory in directories)


def atomic_json(
    root: Path, path: Path, value: Any, *, before_write: Callable[[int], None] | None = None
) -> None:
    path = project_path(root, path)
    temporary = project_path(root, path.with_name(path.name + "." + uuid4().hex + ".part"))
    payload = json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False).encode("utf-8")
    try:
        if before_write is not None:
            before_write(len(payload))
        with temporary.open("xb") as handle:
            handle.write(payload)
            handle.flush()
        temporary.replace(project_path(root, path))
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def output_lock(root: Path, output: Path) -> Iterator[None]:
    output = project_path(root, output)
    output.mkdir(parents=True, exist_ok=True)
    lock = project_path(root, output / ".collector.lock")
    try:
        handle = lock.open("x", encoding="ascii")
    except FileExistsError as error:
        raise ToolError("collector_already_running_or_unclean_stop") from error
    try:
        # Exclusive creation owns the lock; a payload would bypass tiny storage caps.
        handle.close()
        yield
    finally:
        handle.close()
        lock.unlink(missing_ok=True)


def cached_assets(
    root: Path, output: Path, config: CollectorConfig, *, require_approval: bool = False
) -> dict[str, ReferenceManifest]:
    result = {}
    for directory in output.iterdir():
        project_path(root, directory)
        if directory.name.startswith("."):
            # A interrupted staging directory is never admitted as a reference.
            if directory.name.startswith(".staging-"):
                raise ToolError("incomplete_staging_requires_review")
            continue
        if directory.name in {"collection-report.json", "needs-user-label-manifest.json"}:
            continue
        if not directory.is_dir() or not re.fullmatch(r"[0-9a-f]{64}", directory.name):
            raise ToolError("unexpected_reference_artifact")
        manifest_path = project_path(root, directory / "manifest.json")
        image_path = project_path(root, directory / "image.png")
        manifest = ReferenceManifest.model_validate(
            strict_json(read_bounded(manifest_path, config.max_api_bytes))
        )
        approval = project_path(root, directory / "approval.json")
        if require_approval or approval.exists():
            if TYPE_CHECKING or __package__:
                from .review_references import ReviewRecord, context_hash
            else:
                from review_references import ReviewRecord, context_hash
            record = ReviewRecord.model_validate(
                strict_json(read_bounded(approval, config.max_api_bytes))
            )
            if (
                record.decision != "approved"
                or record.sha256 != manifest.sha256
                or record.manifest_sha256
                != hashlib.sha256(read_bounded(manifest_path, config.max_api_bytes)).hexdigest()
                or set(record.concepts) != set(manifest.prompt_ids_requested)
                or record.context_sha256 != context_hash(manifest, record.concepts)
            ):
                raise ToolError("stale_review_binding")
        if (
            manifest.license not in config.accepted_licenses
            or any(c.license not in config.accepted_licenses for c in manifest.origins)
            or manifest.width * manifest.height > config.max_pixels
        ):
            raise ToolError("cached_policy_mismatch")
        data = read_bounded(image_path, config.max_bytes)
        if (
            hashlib.sha256(data).hexdigest() != manifest.sha256
            or directory.name != manifest.sha256
            or len(data) != manifest.size_bytes
        ):
            raise ToolError("cached_hash_mismatch")
        with Image.open(io.BytesIO(data)) as image:
            if image.size != (manifest.width, manifest.height):
                raise ToolError("cached_dimensions_mismatch")
            image.verify()
        result[manifest.sha256] = manifest
    return result


def collect(
    root: Path,
    config: CollectorConfig,
    prompts: list[dict[str, Any]],
    client: Any,
    approved_directory: str | None = None,
    hard_cases: HardCaseConfig | None = None,
    selection_seed: int | None = None,
    review_files: list[str] | None = None,
) -> dict[str, Any]:
    if not config.network_enabled:
        raise ToolError("network_disabled")
    output = project_path(root, config.output_directory, area=PRIVATE_AREA / "references")
    report: dict[str, Any] = {
        "schema_version": SCHEMA,
        "evidence_class": "unqualified_collection",
        "concepts": [],
        "rejections": [],
        "source_stops": {},
    }
    with output_lock(root, output):
        assets = cached_assets(root, output, config)
        previously_approved: dict[str, ReferenceManifest] = {}
        if approved_directory is not None:
            approved_path = project_path(root, approved_directory, area=PRIVATE_AREA / "references")
            if approved_path.exists():
                previously_approved = cached_assets(
                    root, approved_path, config, require_approval=True
                )
                for digest in previously_approved:
                    approval = strict_json(
                        read_bounded(
                            project_path(root, approved_path / digest / "approval.json"),
                            config.max_api_bytes,
                        )
                    )
                    if approval.get("decision") != "approved" or approval.get("sha256") != digest:
                        raise ToolError("invalid_approved_cache")
        storage_directories = [output]
        if approved_directory is not None:
            storage_directories.append(
                project_path(root, approved_directory, area=PRIVATE_AREA / "references")
            )
        storage_directories.extend(
            project_path(root, filename, area=PRIVATE_AREA) for filename in (review_files or [])
        )
        if len(set(storage_directories)) != len(storage_directories) or any(
            a.is_relative_to(b) or b.is_relative_to(a)
            for i, a in enumerate(storage_directories)
            for b in storage_directories[i + 1 :]
        ):
            raise ToolError("overlapping_reference_storage")

        def before_write(extra: int) -> None:
            if storage_bytes(root, storage_directories) + extra > config.max_total_bytes:
                raise ToolError("total_byte_cap_exceeded")

        def store_json(path: Path, value: Any) -> None:
            atomic_json(root, path, value, before_write=before_write)

        before_write(0)
        if assets.keys() & previously_approved.keys():
            raise ToolError("duplicate_quarantined_approved_asset")
        if len(assets.keys() | previously_approved.keys()) > config.total_limit:
            raise ToolError("cached_total_exceeds_limit")
        for row in prompts:
            if not row["needs_reference"]:
                continue
            prompt_id = row["id"]
            counted = {
                h
                for h, m in {**previously_approved, **assets}.items()
                if prompt_id in m.prompt_ids_requested
            }
            count = len(counted)
            concept = {"prompt_id": prompt_id, "count": count, "status": "incomplete"}
            report["concepts"].append(concept)
            try:
                for api in ("wikimedia", "openverse"):
                    if api in report["source_stops"]:
                        concept.setdefault("source_stops", {})[api] = report["source_stops"][api]
                        continue
                    for query in row["reference_queries"]:
                        if api in report["source_stops"]:
                            break
                        cursor: dict[str, Any] = {}
                        for page in range(1, config.max_pages_per_query + 1):
                            if (
                                count >= config.per_concept_limit
                                or len(assets.keys() | previously_approved.keys())
                                >= config.total_limit
                            ):
                                break
                            try:
                                payload = client.search(api, query, page, cursor)
                            except SourceStoppedError as error:
                                report["source_stops"][api] = str(error)
                                concept.setdefault("source_stops", {})[api] = str(error)
                                break
                            if api == "wikimedia":
                                records = list(payload.get("query", {}).get("pages", {}).values())
                            else:
                                records = payload["results"]
                            for raw in records:
                                if (
                                    count >= config.per_concept_limit
                                    or len(assets.keys() | previously_approved.keys())
                                    >= config.total_limit
                                ):
                                    break
                                try:
                                    # Batch-level truncation cannot establish safety for any
                                    # page in that batch. Reject conservatively; keep searching.
                                    if api == "wikimedia" and "clcontinue" in payload.get(
                                        "continue", {}
                                    ):
                                        raise ToolError("incomplete_categories")
                                    candidate = (
                                        commons_candidate(raw, config)
                                        if api == "wikimedia"
                                        else openverse_candidate(raw, config)
                                    )
                                    existing = next(
                                        (
                                            m
                                            for m in {**previously_approved, **assets}.values()
                                            if any(
                                                c.download_url == candidate.download_url
                                                for c in m.origins
                                            )
                                        ),
                                        None,
                                    )
                                    manifest: ReferenceManifest | None
                                    if existing is not None:
                                        manifest = existing
                                    else:
                                        headers, data = client.get(
                                            candidate.download_url, image=True, source=api
                                        )
                                        verify_remote_sha1(data, candidate.remote_sha1)
                                        clean, width, height = clean_image(
                                            data,
                                            headers.get("content-type", "").split(";")[0],
                                            config,
                                        )
                                        digest = hashlib.sha256(clean).hexdigest()
                                        manifest = {**previously_approved, **assets}.get(digest)
                                        if manifest is None:
                                            manifest = ReferenceManifest(
                                                **candidate.model_dump(),
                                                schema_version=SCHEMA,
                                                retrieval_time=datetime.now(UTC).isoformat(),
                                                sha256=digest,
                                                download_sha256=hashlib.sha256(data).hexdigest(),
                                                size_bytes=len(clean),
                                                width=width,
                                                height=height,
                                                prompt_ids_requested=[prompt_id],
                                                status="quarantined",
                                                origins=[candidate],
                                            )
                                            # Preflight pixels and provenance together.
                                            before_write(
                                                len(clean)
                                                + len(
                                                    json.dumps(
                                                        manifest.model_dump(mode="json"),
                                                        ensure_ascii=True,
                                                        indent=2,
                                                    ).encode("utf-8")
                                                )
                                            )
                                            staging = project_path(
                                                root, output / (".staging-" + uuid4().hex)
                                            )
                                            staging.mkdir()
                                            try:
                                                before_write(len(clean))
                                                with (staging / "image.png").open("xb") as handle:
                                                    handle.write(clean)
                                                store_json(
                                                    staging / "manifest.json",
                                                    manifest.model_dump(mode="json"),
                                                )
                                                staging.rename(project_path(root, output / digest))
                                            finally:
                                                if staging.exists():
                                                    # Remove only staging files owned by this call.
                                                    for name in ("image.png", "manifest.json"):
                                                        project_path(root, staging / name).unlink(
                                                            missing_ok=True
                                                        )
                                                    staging.rmdir()
                                            assets[digest] = manifest
                                    if manifest.sha256 in previously_approved:
                                        counted.add(manifest.sha256)
                                        count = len(counted)
                                        # An existing pixel review cannot approve a new concept.
                                        # Keep approved provenance immutable; report this query hit.
                                        new_concept = prompt_id not in manifest.prompt_ids_requested
                                        concept.setdefault("approved_cache_matches", []).append(
                                            {
                                                "sha256": manifest.sha256,
                                                "origin": candidate.model_dump(),
                                                "requires_concept_review": new_concept,
                                            }
                                        )
                                        continue
                                    ids = sorted(set(manifest.prompt_ids_requested) | {prompt_id})
                                    origins = list(manifest.origins)
                                    if candidate not in origins:
                                        origins.append(candidate)
                                    updated = ReferenceManifest.model_validate(
                                        {
                                            **manifest.model_dump(),
                                            "prompt_ids_requested": ids,
                                            "origins": [c.model_dump() for c in origins],
                                        }
                                    )
                                    if updated != manifest:
                                        destination_root = output
                                        store_json(
                                            destination_root / manifest.sha256 / "manifest.json",
                                            updated.model_dump(mode="json"),
                                        )
                                        assets[manifest.sha256] = updated
                                    counted.add(manifest.sha256)
                                    count = len(counted)
                                except SourceStoppedError as error:
                                    report["source_stops"][api] = str(error)
                                    concept.setdefault("source_stops", {})[api] = str(error)
                                    break
                                except (
                                    KeyError,
                                    IndexError,
                                    TypeError,
                                    ValueError,
                                    OSError,
                                ) as error:
                                    reason = (
                                        str(error)
                                        if isinstance(error, ToolError)
                                        else "invalid_candidate"
                                    )
                                    report["rejections"].append(
                                        {"prompt_id": prompt_id, "api": api, "reason": reason}
                                    )
                            if api in report["source_stops"]:
                                break
                            if api == "wikimedia":
                                continuation = payload.get("continue", {})
                                if "clcontinue" in continuation:
                                    # A later query/source can still fill this concept.
                                    break
                                if not continuation:
                                    break
                                # Only the API's documented search cursor is forwarded; never a URL.
                                if (
                                    set(continuation) - {"continue", "gsroffset"}
                                    or type(continuation.get("gsroffset")) is not int
                                ):
                                    raise ToolError("invalid_continuation")
                                cursor = continuation
                            elif not payload.get("next"):
                                break
                concept.update(
                    count=count,
                    status="complete"
                    if count >= config.per_concept_limit and not concept.get("source_stops")
                    else "incomplete",
                )
            except (ToolError, KeyError, IndexError, TypeError, ValueError, OSError):
                concept.update(count=count, status="failed")
        report["total_images"] = len(assets.keys() | previously_approved.keys())
        report["status"] = (
            "complete"
            if config.minimum_total <= report["total_images"] <= config.total_limit
            and all(c["status"] == "complete" for c in report["concepts"])
            else "incomplete"
        )
        if hard_cases is not None:
            if selection_seed is None:
                raise ToolError("selection_seed_required")
            report["hard_cases"] = hard_case_selection(
                hard_cases, prompts, {**previously_approved, **assets}, selection_seed
            )
        report["max_total_bytes"] = config.max_total_bytes
        report["stored_bytes_before_report"] = storage_bytes(root, storage_directories)
        store_json(output / "collection-report.json", report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--prompts", help="Optional exact configured prompt path assertion.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        root = Path(args.project_root).absolute()
        evaluation = load_config(root, args.config)
        config = evaluation.collector
        prompts = configured_prompts(root, evaluation.prompt_set, args.prompts)
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "network_enabled": config.network_enabled,
                        "concepts": [
                            {"id": r["id"], "queries": r["reference_queries"]}
                            for r in prompts
                            if r["needs_reference"]
                        ],
                        "config": config.model_dump(),
                    },
                    indent=2,
                )
            )
            return 0
        report = collect(
            root,
            config,
            prompts,
            OfficialClient(config),
            evaluation.review.approved_directory,
            evaluation.hard_cases,
            evaluation.review.sample_seed,
            [evaluation.review.selection_file, evaluation.review.records_file],
        )
        print(json.dumps(report, indent=2))
        return 0 if report["status"] == "complete" else 2
    except (ValueError, OSError, KeyError) as error:
        print(f"collector refused: {type(error).__name__}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
