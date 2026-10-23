"""Licence-aware official-API reference collection. Fixtures are not live evidence."""

from __future__ import annotations

import argparse
import hashlib
import html
import http.client
import io
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal, NoReturn, Self, cast
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from PIL import Image, ImageOps
from pydantic import Field, StrictBool, StrictInt, StrictStr, ValidationError, model_validator

from image_correction.wait_limits import bounded_wait

if TYPE_CHECKING or __package__:
    from .tool_config import (
        OPENVERSE_ANONYMOUS_MAX_DEPTH,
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
        OPENVERSE_ANONYMOUS_MAX_DEPTH,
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
# Platform-bound: the largest n for which the float 2.0 ** n is finite (retry back-off doubling).
MAX_BACKOFF_EXPONENT = 1023
# Safety-bound: no arbitrary Openverse origin fetches, ports, proxies or redirects. Originals
# are served from upload.wikimedia.org; Commons serves thumbnails from thumb.wikimedia.org (seen
# in the src of the thumbnail images inside Commons Permission markup in the 2026-10-09 live
# metadata report) and, for pregenerated sizes, possibly from the upload host.
ORIGINAL_HOSTS = frozenset({"upload.wikimedia.org"})
THUMBNAIL_HOSTS = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
DOWNLOAD_HOSTS = ORIGINAL_HOSTS | THUMBNAIL_HOSTS
API_HOSTS = frozenset({"commons.wikimedia.org", "api.openverse.org"})
# These are rejection indicators, never proof of pixel safety. Positive review is separate.
POLICY_WORDS = re.compile(
    r"\b(?:people|person|persons|portrait\w*|face\w*|human\w*|logo\w*|trademark\w*|brand\w*"
    r"|emblem\w*|copyright\w*|watermark\w*|stock|alamy|getty|laion)\b"
    r"|no freedom of panorama|contemporary art"
)
# Safety-bound bounds of the evidence a rejection record keeps (no image bytes, no full pages).
EVIDENCE_TEXT = 300
EVIDENCE_CATEGORIES = 40


# A Commons Permission value is kept longer in a refusal: the 2026-10-09 live report cut every
# licence-template value at 300 characters, which hid the prose a decision depends on.
PERMISSION_EVIDENCE = 8000


class RefusalError(ToolError):
    """A refusal that names the decision site, the matched text and the field it was found in
    with a bounded window of that field's text, for the rejection report."""

    def __init__(
        self,
        reason: str,
        site: str,
        excerpt: str = "",
        *,
        field: str | None = None,
        context: str = "",
        limit: int = EVIDENCE_TEXT,
    ) -> None:
        super().__init__(reason)
        self.site, self.excerpt = site, excerpt[:EVIDENCE_TEXT]
        self.field, self.context = field, context[:limit]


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
    # Safety-bound: a marked-section opener is refused whatever the installed CPython does
    # with it (3.12.10 raises AssertionError from _markupbase; later 3.12 patch releases
    # accept it as a bogus comment), so the refusal never rests on a stdlib quirk.
    if "<![" in value:
        raise ToolError("unparseable_markup")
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
# names and checks, for every key, only that the value is one ASCII character; for Cherokee and
# Lisu keys it also checks the script prefix of the UCD name. The Cyrillic, Greek and other
# Latin-lookalike keys and every target letter rest on the summarised listing and are not
# derived from names. Cherokee keys are the capital forms because casefold() maps Cherokee
# small letters to them. Not a complete confusables table: entries whose target is not a Latin
# letter and any entry the summaries did not show are residuals (recorded in the a6 task file).
# Digits of other scripts are not listed here: DIGIT_TABLE maps every character with a UCD
# decimal or digit value, except the Cherokee four above, to its ASCII digit.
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
#      (enclosed letters spell element codes such as nc, nd, by and sa), and any circled or
#      squared zero in them (U+24EA, 24FF, 1F10B, 1F10C: "CC" plus a circled zero spells CC0);
#   4. a circled or squared mathematical operator (Sm; U+229C is the ND sign) or a combining
#      overlay (Mn; a stroke or solidus turns "$" or "C" into a prohibition or reservation sign).
# Safety-bound (R-185, 207b); over-refusal is accepted and recorded in the a7 task section.
# Reviewed neutral So characters that real own-work metadata carries; each needs a UCD name and a
# reason pinned in tests, and none may be a letter-like enclosed character (rule 3).
NEUTRAL_SYMBOLS = {
    0x00B0: "degree: temperatures, camera and GPS angles (25 C, 52 N)",
    0x2116: "numero: Cyrillic and Romance numbering (No. 3)",
}
# Safety-bound (UCD block ranges used only by the licence-sign rule).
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
        return category != "No" or unicodedata.numeric(ch, None) == 0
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


class DigitTable(dict[int, int | str]):
    """str.translate table filled on demand: any character with a UCD decimal or digit value
    becomes its ASCII digit, so a look-alike version number ("2.0" written with Arabic-Indic or
    dingbat digits) is read as the version it renders as. Safety-bound: the fold may only create
    more licence-version matches, never fewer."""

    def __missing__(self, code_point: int) -> int | str:
        digit = unicodedata.digit(chr(code_point), None)
        value = str(digit) if digit is not None else code_point
        self[code_point] = value
        return value


DIGIT_TABLE = DigitTable()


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
    return " ".join(folded.translate(DIGIT_TABLE).split())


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
# Protocol-bound jurisdiction ports (R-208). CommonsMetadata LicenseParser (master, read
# 2026-10-09) reads the region of a machine name as two word characters or "scotland"; the
# Commons layout templates append "/<country>" to the deed path (Template:Cc-by-sa-layout, raw
# source read 2026-10-09). Ports exist for CC 2.0, 2.5 and 3.0; CC 1.0 and 4.0 are admitted only
# in their international form (assumption: CC announced no new ports for 4.0; 1.0 is excluded
# fail-closed). The port is recorded beside the base licence, never folded into it.
# The machine name only has the shape "-<two letters>" (CommonsMetadata reads any two word
# characters), so the codes are an allowlist: a licence element code (nc, nd, sa, by, cc) is never
# a port. Codes are the ISO 3166-1 alpha-2 codes of Creative Commons URLs, "uk" for England and
# Wales and "scotland"; the list is the CC jurisdiction ports as compiled on Wikipedia
# "Creative Commons jurisdiction ports" (read 2026-10-09). Assumption, not a primary list: the
# CC wiki and licence pages did not list the codes. A real port missing here is refused
# (yield cost only, never a wrong licence); the metadata-only report names any such refusal.
PORT_CODES = (
    "ar au at be bg br ca ch cl cn co cr cz de dk ec ee eg es fi fr gr gt hk hr hu il in it jp"
    " kr lu mk mt mx my nl no nz pe ph pl pt pr ro rs scotland se sg si th tw uk us vn za"
)
PORTS = frozenset(PORT_CODES.split())
PORT_VERSIONS = frozenset({"2.0", "2.5", "3.0"})


def license_identity(tag: str, deed: str, port: str | None = None) -> str:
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
    if port is not None:
        if kind == "CC0" or version not in PORT_VERSIONS or port not in PORTS:
            raise ToolError("invalid_license")
        base += "/" + port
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


def same_licence(code: str, deed: str, port: str | None, tag: str | None = None) -> bool:
    """A tag (default: the code) and deed in a text name the image's own licence: with its
    port, or in the international form of the same licence and version."""
    for candidate_port in dict.fromkeys((port, None)):
        try:
            if license_identity(code if tag is None else tag, deed, candidate_port) == code:
                return True
        except ToolError:
            continue
    return False


# Protocol-bound machine names (CommonsMetadata LicenseParser, master, read 2026-10-09): lowercase
# "cc0", or "cc-" + "by" or "by-sa" + "-" + numeric version + optional "-<region>". The parser
# returns no name for NC/ND licences and for multi-version strings, so those never reach here.
MACHINE_LICENCE = re.compile(r"cc-(by|by-sa)-(1\.0|2\.0|2\.5|3\.0|4\.0)(?:-([a-z]{2}|scotland))?")
CC0_MACHINE_NAMES = frozenset({"cc0", "cc0-1.0", "cc-zero"})


def machine_identity(machine: str) -> tuple[str, str | None]:
    """Canonical code and port of one machine licence name, case and edge spaces normalised.

    ASCII is required before case folding, so no non-ASCII letter can fold into a licence name.
    """
    text = machine.strip()
    if not text.isascii():
        raise ToolError("invalid_machine_license")
    text = text.lower()
    if text in CC0_MACHINE_NAMES:
        return "CC0-1.0", None
    match = MACHINE_LICENCE.fullmatch(text)
    if match is None:
        raise ToolError("invalid_machine_license")
    kind, version, port = match.groups()
    if port is not None and (version not in PORT_VERSIONS or port not in PORTS):
        raise ToolError("invalid_machine_license")
    return f"CC-{kind.upper()}-{version}", port


# Protocol-bound spellings of one licence name (R-204): the documented Commons template output
# (licensetpl_short and licensetpl_long), the canonical code, and the official Creative Commons
# titles. Compared after dropping case, whitespace, hyphens, commas and underscores of an ASCII
# text, so a different spelling of the same licence, version and port is the same licence while
# any extra or missing word is not.
OFFICIAL_SUFFIX = {"1.0": "generic", "2.0": "generic", "2.5": "generic", "3.0": "unported"}


def squash(text: str) -> str | None:
    collapsed = " ".join(text.split())
    if not collapsed.isascii():
        return None
    return re.sub(r"[\s_,\-]+", "", collapsed.lower())


def name_forms(code: str, port: str | None) -> frozenset[str]:
    family, version = code.rsplit("-", 1)
    if family == "CC0":
        return frozenset(
            {
                "cc0",
                "cc01.0",
                "cc01.0universal",
                "creativecommonszero",
                "creativecommonszero1.0",
                "creativecommonszero1.0universal",
                "creativecommonszeropublicdomaindedication",
                "creativecommonszeropublicdomaindedication1.0",
            }
        )
    share = "sharealike" if family == "CC-BY-SA" else ""
    tail = port or ""
    short = f"ccby{'sa' if share else ''}{version}{tail}"
    long_name = f"creativecommonsattribution{share}{version}{tail}"
    official = f"attribution{share}{version}{tail}"
    forms = {short, long_name, official}
    if port is None:
        suffix = OFFICIAL_SUFFIX.get(version, "international")
        forms |= {f"{form}{suffix}" for form in (short, long_name, official)}
    return frozenset(forms)


def names_licence(code: str, port: str | None, text: str) -> bool:
    squashed = squash(text)
    return squashed is not None and squashed in name_forms(code, port)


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
# Words made of element codes that are not licence expressions (a3). "sand" is SA followed by ND,
# a pair no CC licence contains. "by" alone is the English preposition ("Photo by Ann"): a
# licence expression needs an anchor (cc, Creative Commons, a CC URL, a version, a licence
# word) or a second element ("by-sa", "by-nc"), and every other element code, every glued form
# ("bync", "by4") and every version still refuses on its own in residual_licence_claim.
ELEMENT_RUN_WORDS = frozenset({"sand", "by"})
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
# U+2183) or the open o (U+0254; casefold target of U+0186) between any two Unicode brackets
# (Ps/Pe/Pi/Pf: ornament, fullwidth, small and spaced forms). A category does not give the side
# of a bracket (U+FD3E/FD3F swapped Ps and Pe in Unicode 14, and right-to-left text mirrors
# pairs), so both sides accept every bracket category. Brackets all lie in planes 0-1
# (UCD 15.0.0); test_bracket_class_covers_the_ucd rescans the whole range.
def bracket_class(categories: frozenset[str]) -> str:
    return "".join(
        re.escape(chr(cp)) for cp in range(0x20000) if unicodedata.category(chr(cp)) in categories
    )


BRACKETS = bracket_class(frozenset({"Ps", "Pe", "Pi", "Pf"}))
C_SHAPES = "c" + chr(0x2184) + chr(0x0254)
COPYRIGHT_SIGN = re.compile(rf"{SIGN_MARK}|[{BRACKETS}]\s*[{C_SHAPES}]\s*[{BRACKETS}]")


def residual_licence_claim(text: str, words: list[str]) -> tuple[str, str] | None:
    """The first licence-family claim left in a remainder: (decision site, matched text)."""
    for word in words:
        if word in LICENCE_TOKENS:
            return "licence_token", word
        if LICENCE_STEMS.search(word):
            return "licence_stem", word
        if GLUED_CODE.search(word):
            return "glued_code", word
        if (
            LICENCE_ELEMENTS.fullmatch(word)
            and not word.isdigit()
            and word not in ELEMENT_RUN_WORDS
        ):
            return "element_run", word
    if found := LICENCE_PHRASES.search(" ".join(words)):
        return "licence_phrase", found.group(0)
    if found := LICENCE_VERSION.search(text):
        return "licence_version", found.group(0)
    if COPYRIGHT_SIGN.search(text):
        return "copyright_sign", SIGN_MARK
    return None


def refuse_foreign_claims(view: str, code: str, port: str | None = None) -> str:
    """Admission invariant for one folded non-rights text view; anything else refuses.

    After the image's own exact canonical mentions (own deed URL, own names) are removed, the
    remainder may contain no licence-family word, CC element run, licence phrase, CC version
    number, copyright sign or other CC URL. Returns the remainder.
    """

    def own_url(match: re.Match[str]) -> str:
        url = match.group(0).rstrip(URL_TRAILER)
        if not same_licence(code, url, port):
            raise RefusalError("multiple_license_claims", "foreign_deed_url", url)
        return " " + match.group(0)[len(url) :]

    text = own_mentions(code).sub(" ", CC_URL.sub(own_url, view))
    words = re.findall(r"[^\W_]+", text)
    for word in words:
        if LICENCE_WORD.search(word):
            raise RefusalError("ambiguous_supplementary_rights", "licence_word", word)
    if (found := residual_licence_claim(text, words)) is not None:
        raise RefusalError("multiple_license_claims", *found)
    return text


def evidence_window(text: str, needle: str = "") -> str:
    """At most EVIDENCE_TEXT characters of text, around the first hit of needle when found."""
    start = 0
    if needle:
        hit = text.casefold().find(needle.casefold())
        start = max(0, hit - EVIDENCE_TEXT // 2) if hit > 0 else 0
    return text[start : start + EVIDENCE_TEXT]


def scan_field(leaf: str, code: str, port: str | None, field: str) -> None:
    """refuse_foreign_claims on every reading of one field's text; a refusal names the field and
    a window of its text, so the rejection report can decide the site from real values."""
    try:
        for view in text_views(leaf):
            refuse_foreign_claims(view, code, port)
    except RefusalError as error:
        context = evidence_window(leaf, error.excerpt)
        raise RefusalError(
            str(error), error.site, error.excerpt, field=field, context=context
        ) from error
    except ToolError as error:
        raise RefusalError(
            str(error), "text_view", "", field=field, context=evidence_window(leaf)
        ) from error


def keyed_leaves(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """(field path, text) of every key and string value of a nested record."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}" if path and isinstance(key, str) else str(key)
            if isinstance(key, str):
                yield child, key
            yield from keyed_leaves(item, child)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from keyed_leaves(item, f"{path}[{index}]")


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


# Protocol-bound Wikimedia upload paths (R-203). An original is
# /wikipedia/commons/<h>/<hh>/<file>; the thumbnail MediaWiki derives from it is
# /wikipedia/commons/thumb/<h>/<hh>/<file>/<width>px-<file>, with the raster format appended to
# the leaf for converted files ("<width>px-<file>.png" or ".jpg"). Page-prefixed leaves
# (multi-page files) and every other form are refused.
ORIGINAL_PATH = re.compile(r"/wikipedia/commons/([0-9a-f])/([0-9a-f]{2})/([^/]+)")
THUMB_PATH = re.compile(
    r"/wikipedia/commons/thumb/([0-9a-f])/([0-9a-f]{2})/([^/]+)/([0-9]{2,5})px-([^/]+)"
)
THUMB_FORMAT_SUFFIXES = ("", ".png", ".jpg")
# Protocol-bound referrer tag Commons appends to the upload URLs of API output. Observed on the
# "url" of every imageinfo record of the 2026-10-09 live metadata report:
# "?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original". The thumbnail
# form ("utm_content=thumbnail") is assumed from the same tag in Commons parser output (the
# thumbnail images of licence-template markup carry "utm_campaign=parser&utm_content=thumbnail").
# Only this exact shape is accepted, never any other query.
UPLOAD_QUERY = re.compile(
    r"utm_source=commons\.wikimedia\.org&utm_campaign=[a-z]{1,20}&utm_content=(original|thumbnail)"
)


def upload_query(url: str, content: str) -> bool:
    """True for no query, or for the referrer tag whose utm_content names this kind of URL."""
    query = urlsplit(url).query
    match = UPLOAD_QUERY.fullmatch(query)
    return not query or (match is not None and match.group(1) == content)


def rendition_width(original: str, thumbnail: str) -> int:
    """Width encoded in a thumbnail URL that provably derives from the original URL."""
    public_url(original, ORIGINAL_HOSTS)
    public_url(thumbnail, THUMBNAIL_HOSTS)
    source, derived = urlsplit(original), urlsplit(thumbnail)
    kept = ORIGINAL_PATH.fullmatch(source.path)
    thumb = THUMB_PATH.fullmatch(derived.path)
    if (
        not upload_query(original, "original")
        or not upload_query(thumbnail, "thumbnail")
        or kept is None
        or thumb is None
        or kept.groups() != thumb.groups()[:3]
        or thumb.group(5) not in {kept.group(3) + suffix for suffix in THUMB_FORMAT_SUFFIXES}
    ):
        raise ToolError("invalid_rendition_url")
    return int(thumb.group(4))


def scaled_height(original_width: int, original_height: int, width: int) -> int:
    """Height MediaWiki derives for a thumbnail of the given width (rounded, at least 1)."""
    return max(1, round(original_height * width / original_width))


class Candidate(StrictModel):
    api: Literal["wikimedia", "openverse"]
    source_url: StrictStr
    # The URL actually fetched: the scaled rendition, or the original when it already fits.
    download_url: StrictStr
    license: StrictStr
    license_url: StrictStr
    # Jurisdiction port of the licence (R-208) and other licences the file offers beside the
    # selected one (R-207); both are recorded, neither widens the accepted licence set.
    license_port: StrictStr | None
    license_alternatives: list[StrictStr]
    license_evidence: dict[StrictStr, Any]
    author_or_attribution: StrictStr = Field(min_length=1)
    title: StrictStr = Field(min_length=1)
    # Original file as the source API reports it: page id, version timestamp, API SHA1 (of the
    # original, never of a rendition), URL and pixel size.
    pageid: StrictInt | None
    file_timestamp: StrictStr | None
    remote_sha1: StrictStr | None
    original_url: StrictStr
    original_width: StrictInt = Field(gt=0)
    original_height: StrictInt = Field(gt=0)
    # Rendition pixel size as derived before download (checked against the decoded image) and
    # the size the API reported for it, which Commons may report differently (T360589).
    scaled: StrictBool
    rendition_width: StrictInt = Field(gt=0)
    rendition_height: StrictInt = Field(gt=0)
    api_thumb_width: StrictInt | None
    api_thumb_height: StrictInt | None

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if license_identity(self.license, self.license_url, self.license_port) != self.license:
            raise ToolError("invalid_license_identity")
        if self.api == "wikimedia":
            rights = commons_evidence_detail(self.license_evidence)
        else:
            rights = openverse_rights_detail(self.license_evidence)
        if (
            (rights.code, rights.deed) != (self.license, self.license_url)
            or rights.port != self.license_port
            or list(rights.alternatives) != self.license_alternatives
        ):
            raise ToolError("license_evidence_mismatch")
        if self.api == "wikimedia":
            # The Commons page title is non-rights text outside the retained extmetadata
            # (an Openverse title is part of its evidence and scanned there).
            scan_field(self.title, self.license, self.license_port, "title")
        public_url(self.source_url)
        public_url(self.download_url, THUMBNAIL_HOSTS if self.scaled else ORIGINAL_HOSTS)
        public_url(self.original_url, ORIGINAL_HOSTS)
        if not self.author_or_attribution.strip() or not self.title.strip():
            raise ToolError("missing_attribution")
        self.validate_binding()
        return self

    def validate_binding(self) -> None:
        """The rendition belongs to the original it claims, and Openverse has no rendition."""
        thumbnail = (self.api_thumb_width, self.api_thumb_height)
        if self.api == "wikimedia":
            stamp = datetime.fromisoformat(self.file_timestamp or "")
            if self.pageid is None or self.pageid <= 0 or stamp.tzinfo is None:
                raise ToolError("invalid_file_binding")
            if self.remote_sha1 is None:
                raise ToolError("invalid_file_binding")
        elif (
            (self.pageid, self.file_timestamp, self.remote_sha1) != (None, None, None)
            or self.license_evidence.get("url") != self.original_url
            or (self.license_evidence.get("width"), self.license_evidence.get("height"))
            != (self.original_width, self.original_height)
        ):
            raise ToolError("invalid_file_binding")
        if not self.scaled:
            if (
                self.download_url != self.original_url
                or thumbnail != (None, None)
                or (self.rendition_width, self.rendition_height)
                != (self.original_width, self.original_height)
            ):
                raise ToolError("invalid_rendition_binding")
            return
        if (
            self.api != "wikimedia"
            or self.download_url == self.original_url
            or None in thumbnail
            or rendition_width(self.original_url, self.download_url) != self.rendition_width
            or self.rendition_width >= self.original_width
            or self.rendition_height
            != scaled_height(self.original_width, self.original_height, self.rendition_width)
        ):
            raise ToolError("invalid_rendition_binding")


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
        # The stored pixels are the rendition the candidate claimed (height may differ by the
        # rounding of one pixel); an original that fits is bounded by its own size instead.
        if self.scaled and (
            self.width != self.rendition_width or abs(self.height - self.rendition_height) > 1
        ):
            raise ToolError("rendition_mismatch")
        if (
            Candidate.model_validate(self.model_dump(include=set(Candidate.model_fields)))
            not in self.origins
        ):
            raise ToolError("missing_primary_origin")
        return self


def policy_check(record: dict[str, Any]) -> None:
    # Scan all metadata keys and strings, including extensions (e.g. explicit brand fields)
    # and markup-borne text such as alt/title attributes and comments.
    for field, leaf in keyed_leaves(record):
        for view in text_views(leaf):
            if found := POLICY_WORDS.search(view):
                raise RefusalError(
                    "prohibited_metadata",
                    "policy_word",
                    found.group(0),
                    field=field,
                    context=evidence_window(leaf, found.group(0)),
                )


def not_configured(license_code: str, field: str) -> RefusalError:
    """A supported licence that collector.accepted_licenses does not list (decision 226 lists
    CC0 and CC BY / CC BY-SA 2.0-4.0 in the example profile); the report names the licence."""
    return RefusalError(
        "license_not_configured",
        "license_allowlist",
        license_code,
        field=field,
        context=f"{license_code} is not in collector.accepted_licenses",
    )


def commons_candidate(page: dict[str, Any], config: CollectorConfig) -> Candidate:
    if "categories" not in page or not isinstance(page["categories"], list):
        raise ToolError("missing_categories")
    info = page["imageinfo"][0]
    ext = info["extmetadata"]
    evidence = {"extmetadata": ext, "categories": page["categories"]}
    rights = commons_evidence_detail(evidence)
    license_code, deed = rights.code, rights.deed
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
        raise not_configured(license_code, "extmetadata.License")
    author = plain(ext["Artist"]["value"])
    credit = plain(ext["Credit"]["value"])
    if not author:
        raise ToolError("missing_attribution")
    # The title is non-rights text outside the retained extmetadata; scanned here so a refusal
    # keeps its field (the Candidate validator scans it again for cached manifests).
    title = plain(page["title"])
    scan_field(title, license_code, rights.port, "title")
    return Candidate(
        api="wikimedia",
        source_url=info["descriptionurl"],
        license=license_code,
        license_url=deed,
        license_port=rights.port,
        license_alternatives=list(rights.alternatives),
        license_evidence=evidence,
        author_or_attribution=plain(ext["Attribution"]["value"])
        if "Attribution" in ext
        else "; ".join(filter(None, (author, credit))),
        title=title,
        pageid=page.get("pageid"),
        file_timestamp=info.get("timestamp"),
        remote_sha1=info.get("sha1"),
        **commons_rendition(info, config),
    )


def api_pixels(value: Any) -> int:
    """A pixel size from an API: a real positive integer, never a bool, float or string."""
    if type(value) is not int or value <= 0:
        raise ToolError("missing_dimensions")
    return value


def commons_rendition(info: dict[str, Any], config: CollectorConfig) -> dict[str, Any]:
    """Which URL to fetch and the pixel size it must decode to (R-203).

    An original whose long side fits the configured long side is fetched as it is, verified by
    its API SHA1. A larger original is fetched only as the thumbnail MediaWiki derived from it
    (imageinfo iiurlwidth/iiurlheight), whose width is read from the URL because Commons may
    round a request up and report another size in thumbwidth (T360589). The thumbnail must be
    smaller than the original and within the configured delivered ceiling; otherwise the
    candidate is refused, and the original is never fetched instead.
    """
    original = info.get("url")
    if not isinstance(original, str):
        raise ToolError("unsafe_url")
    width, height = api_pixels(info.get("width")), api_pixels(info.get("height"))
    public_url(original, ORIGINAL_HOSTS)
    fields: dict[str, Any] = {
        "original_url": original,
        "original_width": width,
        "original_height": height,
    }
    if max(width, height) <= config.rendition_long_side:
        return {
            **fields,
            "download_url": original,
            "scaled": False,
            "rendition_width": width,
            "rendition_height": height,
            "api_thumb_width": None,
            "api_thumb_height": None,
        }
    thumbnail = info.get("thumburl")
    if not isinstance(thumbnail, str):
        raise RefusalError(
            "rendition_unavailable", "rendition", "no thumburl for an oversize original"
        )
    try:
        thumb_width = rendition_width(original, thumbnail)
    except ToolError as error:
        # The refusal keeps the two URLs, so a report shows what Commons really served.
        raise RefusalError(
            str(error), "rendition_url", thumbnail, field="imageinfo[0].thumburl", context=original
        ) from error
    thumb_height = scaled_height(width, height, thumb_width)
    if thumb_width >= width:
        raise RefusalError("rendition_not_downscaled", "rendition", f"{thumb_width} of {width}")
    if max(thumb_width, thumb_height) > config.rendition_max_long_side:
        raise RefusalError(
            "rendition_exceeds_ceiling", "rendition", f"{thumb_width}x{thumb_height}"
        )
    return {
        **fields,
        "download_url": thumbnail,
        "scaled": True,
        "rendition_width": thumb_width,
        "rendition_height": thumb_height,
        "api_thumb_width": api_pixels(info.get("thumbwidth")),
        "api_thumb_height": api_pixels(info.get("thumbheight")),
    }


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


@dataclass(frozen=True)
class Rights:
    """The one licence a file is admitted under: code, deed, jurisdiction port (R-208) and the
    other licences it offers beside it (R-207)."""

    code: str
    deed: str
    port: str | None = None
    alternatives: tuple[str, ...] = ()


# Protocol-bound Permission boilerplate (R-209). {{Information}} documents Permission as "License
# and other usage limitations and warnings" and tells editors with a long licence section to leave
# it blank (Template:Information, read 2026-10-09), so pointers to that section are a known
# shape. The VRT sentence is the English text of Template:PermissionTicket/en (raw source read
# 2026-10-09). Both are assumptions about the rendered extmetadata value until the metadata-only
# report shows real values; any other text, tag, attribute or link refuses.
PERMISSION_POINTER = re.compile(
    r"see (?:the )?(?:below|(?:licen[cs]e|licen[cs]ing)(?: section| below))\.?"
)
PERMISSION_VRT = re.compile(
    r"this correspondence has been reviewed by a volunteer response team \(vrt\) member and "
    r"stored in our permission archive\.? the correspondence is available to trusted "
    r"volunteers as ticket ?#[0-9]{8,20}\.?"
)
PERMISSION_TAGS = frozenset({"a", "b", "i", "em", "strong", "p", "br", "span", "div", "small"})
PERMISSION_HREF = re.compile(
    r"(?:https:)?//(?:commons\.wikimedia\.org/(?:wiki/|w/index\.php\?title=)"
    r"|ticket\.wikimedia\.org/)[A-Za-z0-9_:%()./,=&?#+-]{1,200}"
    r"|/wiki/[A-Za-z0-9_:%()./,-]{1,200}"
)
# Only attributes that carry no human text. A title or alt attribute is a tooltip, so it refuses.
PERMISSION_TOKEN = re.compile(r"[A-Za-z0-9_ -]{1,60}")
PERMISSION_ATTRIBUTES = {
    "href": PERMISSION_HREF,
    "class": PERMISSION_TOKEN,
    "id": PERMISSION_TOKEN,
    "rel": PERMISSION_TOKEN,
    "lang": re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{1,8})*"),
    "dir": re.compile(r"ltr|rtl"),
}
PERMISSION_BYTES = 4000  # Safety-bound: a pointer or ticket sentence is short.


class _PermissionAudit(HTMLParser):
    """Collects the text and attributes of a Permission value; any markup it cannot account for
    (unlisted tag or attribute, comment, declaration, processing instruction) marks it unsafe."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.data: list[str] = []
        self.attributes: list[tuple[str, str]] = []
        self.safe = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.safe &= tag in PERMISSION_TAGS
        for name, value in attrs:
            pattern = PERMISSION_ATTRIBUTES.get(name)
            if pattern is not None and value is not None and pattern.fullmatch(value):
                self.attributes.append((name, value))
            else:
                self.safe = False

    def handle_endtag(self, tag: str) -> None:
        self.safe &= tag in PERMISSION_TAGS

    def handle_data(self, data: str) -> None:
        self.data.append(data)

    def handle_comment(self, data: str) -> None:
        self.safe = False

    def handle_decl(self, decl: str) -> None:
        self.safe = False

    def handle_pi(self, data: str) -> None:
        self.safe = False

    def unknown_decl(self, data: str) -> None:
        self.safe = False


def permission_is_boilerplate(value: str, code: str, port: str | None) -> bool:
    """True only for a licence-section pointer or a VRT ticket confirmation (R-209)."""
    if len(value) > PERMISSION_BYTES:
        return False
    audit = _PermissionAudit()
    try:
        audit.feed(value)
        audit.close()
    except AssertionError:
        return False
    text = " ".join("".join(audit.data).split())
    if not audit.safe or not text.isascii():
        return False
    text = text.lower()
    if not (PERMISSION_POINTER.fullmatch(text) or PERMISSION_VRT.fullmatch(text)):
        return False
    # The values already match their attribute grammar; they are scanned as any other text too.
    for _, attribute in audit.attributes:
        try:
            for view in text_views(attribute):
                refuse_foreign_claims(view, code, port)
        except ToolError:
            return False
    return True


# Protocol-bound licence-template markup in Permission (a3, R-209). Many Commons files carry a
# rendered licence template in Permission: a div with the classes "responsive-license-cc
# layouttemplate licensetpl" (211 of the 399 Permission refusals of the 2026-10-09 live
# metadata report), a table with the classes "layouttemplate licensetpl" and the Flickr review
# table with id="FlickrReview" (72). That report cut every value at 300 characters, so the prose
# behind the first tags was NOT observed: the sentences below are reconstructed from the CC BY and
# CC BY-SA deed text the templates reproduce (assumption), any other sentence refuses, and a
# refusal now keeps the whole value (PERMISSION_EVIDENCE) so the next report can correct them.
# The identity markers are the documented machine-readable classes licensetpl_short,
# licensetpl_long and licensetpl_link (Commons:Machine-readable_data); they must name exactly the
# file's own licence. The value must consist only of such template elements.
TEMPLATE_BYTES = 16000  # Safety-bound: a larger value refuses.
TEMPLATE_DEPTH = 24  # Safety-bound element nesting.
TEMPLATE_VOID = frozenset({"br", "img"})
TEMPLATE_TAGS = TEMPLATE_VOID | frozenset(
    {"div", "span", "table", "tbody", "tr", "td", "th", "p", "a", "b", "i", "em", "strong"}
    | {"small", "dl", "dt", "dd", "ul", "li", "sup", "sub", "figure"}
)
# Tags whose text is a name (Flickr user, reviewer) in a Flickr review.
TEMPLATE_NAME_TAGS = frozenset({"a", "b", "i", "em", "strong"})
TEMPLATE_MARKERS = {
    "licensetpl_short": "short",
    "licensetpl_long": "long",
    "licensetpl_link": "link",
    "licensetpl_attr_req": "flag",
    "licensetpl_link_req": "flag",
}
TEMPLATE_TOKEN = re.compile(r"[A-Za-z0-9_ -]{1,300}")
# Other licence families named in a class token; the generic text scan cannot read class names.
TEMPLATE_CLASS_FOREIGN = re.compile(
    r"(?:^|[-_ ])(?:nc|nd|pd|pdm|zero|cc0|gfdl|gpl|lgpl|fal|noncommercial|nonderivatives?"
    r"|publicdomain)(?:[-_ ]|$)",
    re.I,
)
# Inline CSS cannot carry human text unless it can generate content or load a resource.
# The character set has no backslash (escapes), at sign (@import), asterisk (comments),
# quote or angle bracket; the deny list names the remaining content and loader forms.
TEMPLATE_CSS = re.compile(r"[A-Za-z0-9 #%.,:;()_/!-]{0,600}")
TEMPLATE_CSS_DENY = re.compile(
    r"url\s*\(|expression|javascript|behaviou?r|attr\s*\(|(?<![\w-])content\s*:", re.I
)
TEMPLATE_ATTRIBUTES = {
    "id": TEMPLATE_TOKEN,
    "dir": re.compile(r"ltr|rtl"),
    "lang": re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{1,8})*"),
    "typeof": re.compile(r"mw:[A-Za-z/]{1,40}"),
    "rel": TEMPLATE_TOKEN,
    "width": re.compile(r"[0-9]{1,4}%?"),
    "height": re.compile(r"[0-9]{1,4}%?"),
    "border": re.compile(r"[0-9]{1,2}"),
    "cellpadding": re.compile(r"[0-9]{1,3}(?:px)?"),
    "cellspacing": re.compile(r"[0-9]{1,3}(?:px)?"),
    "colspan": re.compile(r"[0-9]{1,2}"),
    "rowspan": re.compile(r"[0-9]{1,2}"),
    "align": re.compile(r"left|right|center"),
    "valign": re.compile(r"top|middle|bottom"),
    "decoding": re.compile(r"async|auto|sync"),
    "loading": re.compile(r"lazy|eager"),
    "data-file-width": re.compile(r"[0-9]{1,6}"),
    "data-file-height": re.compile(r"[0-9]{1,6}"),
    "data-file-type": re.compile(r"[a-z]{1,20}"),
}
TEMPLATE_URL = re.compile(r"[A-Za-z0-9_:%()./,=&?#+~@!$*'-]{1,400}")
TEMPLATE_WIKI_PATH = re.compile(r"/wiki/[A-Za-z0-9_:%()./,-]{1,200}")
TEMPLATE_PAGE_HOST = re.compile(
    r"commons\.wikimedia\.org|creativecommons\.org|(?:www\.)?flickr\.com"
    r"|[a-z]{2,12}\.wikipedia\.org"
)
TEMPLATE_IMAGE_HOSTS = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
TEMPLATE_SRCSET_ITEM = re.compile(r"(\S+)(?: [0-9.]{1,4}x)?")
MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
TEMPLATE_DATE = (
    rf"(?:(?:[0-9]{{1,4}}|{MONTHS})(?: (?:[0-9]{{1,4}}|{MONTHS}|utc)){{0,6}}"
    r"|nameslot(?: nameslot)*)"
)


def phrases(*sentences: str) -> re.Pattern[str]:
    """Whole sentences of normalised words (lower case, single spaces); longest source first."""
    ordered = sorted(sentences, key=len, reverse=True)
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(ordered) + r")(?![a-z0-9])")


# Own licence name, replaced before the sentences are matched ("ownmention"), then the
# reconstructed template sentences of CC BY / CC BY-SA 2.0-4.0 (assumption, see above).
LICENCE_SUFFIX = r"(?: international| unported| generic)?"
LICENCE_SENTENCES = phrases(
    rf"this file is licensed under the ownmention{LICENCE_SUFFIX} license",
    rf"ownmention{LICENCE_SUFFIX}",
    "you are free",
    "to share to copy distribute and transmit the work",
    "to remix to adapt the work",
    "under the following conditions",
    "attribution you must give appropriate credit provide a link to the license and indicate if "
    "changes were made you may do so in any reasonable manner but not in any way that suggests "
    "the licensor endorses you or your use",
    "attribution you must attribute the work in the manner specified by the author or licensor "
    "but not in any way that suggests that they endorse you or your use of the work",
    "share alike if you remix transform or build upon the material you must distribute your "
    "contributions under the same or compatible license as the original",
    "share alike if you alter transform or build upon this work you may distribute the resulting "
    "work only under the same or similar license to this one",
    "attribution",
    "share alike",
    "creative commons",
    "some rights reserved",
    "w en creative commons",
)
ICON_TEXTS = phrases(
    "creative commons",
    "w en creative commons",
    "attribution",
    "share alike",
    "some rights reserved",
)
# The Flickr review sentences (assumption, see above); "nameslot" stands for one name or link.
FLICKR_SENTENCES = phrases(
    "this image was originally posted to flickr by nameslot(?: nameslot)* at "
    "nameslot(?: nameslot)*",
    rf"it was reviewed on {TEMPLATE_DATE} by nameslot(?: nameslot)* and was confirmed to be "
    r"licensed under the terms of (?:the )?ownmention",
)
# Characters of the template sentences that carry no meaning: letters, digits, white space, the
# listed punctuation and the hyphen and dash forms. Anything else is an unlisted symbol.
TEMPLATE_UNLISTED_CHARACTER = re.compile(r"[^\w\s.,:;()'\"!?/&\u2010-\u2015-]")
# Placeholder words of the audit itself ("ownmention", "nameslot"); text may not contain them.
TEMPLATE_RESERVED = re.compile(r"ownmention|nameslot")
FLICKR_CONFIRMED = re.compile(
    r"was confirmed to be licensed under the terms of (?:the )?ownmention(?![a-z0-9])"
)


@dataclass
class _Unit:
    kind: Literal["licence", "flickr"]
    chunks: list[str] = dataclass_field(default_factory=list)
    names: list[str] = dataclass_field(default_factory=list)
    attr_texts: list[str] = dataclass_field(default_factory=list)
    markers: dict[str, list[str]] = dataclass_field(
        default_factory=lambda: {"short": [], "long": [], "link": [], "flag": []}
    )


def template_css(value: str) -> bool:
    return TEMPLATE_CSS.fullmatch(value) is not None and TEMPLATE_CSS_DENY.search(value) is None


def template_link(value: str, code: str, port: str | None, *, image: bool) -> bool:
    """An address inside template markup: Wikimedia, Wikipedia, Flickr pages or this image's own
    Creative Commons deed; images only from the Wikimedia upload hosts."""
    if TEMPLATE_URL.fullmatch(value) is None:
        return False
    if value.startswith("/") and not value.startswith("//"):
        return not image and TEMPLATE_WIKI_PATH.fullmatch(value) is not None
    url = "https:" + value if value.startswith("//") else value
    try:
        parts = urlsplit(url)
        port_number = parts.port
    except ValueError:
        return False
    host = parts.hostname
    if parts.scheme not in {"http", "https"} or host is None or parts.username or port_number:
        return False
    if image:
        return host in TEMPLATE_IMAGE_HOSTS and (
            not parts.query or UPLOAD_QUERY.fullmatch(parts.query) is not None
        )
    if TEMPLATE_PAGE_HOST.fullmatch(host) is None:
        return False
    if host == "creativecommons.org":
        return not parts.query and not parts.fragment and same_licence(code, url, port)
    return True


def strict_name(text: str, code: str, port: str | None) -> bool:
    """A name or address in a Flickr review: the full admission scan, no template vocabulary."""
    try:
        for view in text_views(text):
            refuse_foreign_claims(view, code, port)
    except ToolError:
        return False
    return True


def template_words(text: str, code: str, *, isolate: bool) -> str:
    """Folded words of a text, single-spaced, with the image's own licence name replaced by
    the word ownmention."""
    view = own_mentions(code).sub(" ownmention ", fold(text, isolate_symbols=isolate))
    # Only plain punctuation may disappear between words; a sign (copyright, trade mark, licence
    # symbols) or any other symbol stays as a word that no template sentence contains.
    view = TEMPLATE_UNLISTED_CHARACTER.sub(" unlistedsymbol ", view)
    return " ".join(re.sub(r"[\W_]+", " ", view).split())


def sentence_remainder(text: str, code: str, sentences: re.Pattern[str]) -> list[str]:
    """What is left of a text after the own licence name and the template sentences are removed,
    for each folded reading; empty when the text is only template sentences."""
    return [
        " ".join(sentences.sub(" ", template_words(text, code, isolate=isolate)).split())
        for isolate in (False, True)
    ]


class _TemplateAudit(HTMLParser):
    """Splits a Permission value into licence-template units. Any element, attribute, address,
    comment or text it cannot account for sets ``reason``."""

    def __init__(self, code: str, port: str | None) -> None:
        super().__init__(convert_charrefs=True)
        self.code, self.port = code, port
        self.units: list[_Unit] = []
        self.cur: _Unit | None = None
        self.stack: list[tuple[str, str | None, bool]] = []
        self.marker_text: list[list[str]] = []
        self.reason: str | None = None

    def fail(self, reason: str) -> None:
        if self.reason is None:
            self.reason = reason

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.reason is not None:
            return
        if tag not in TEMPLATE_TAGS:
            return self.fail(f"unlisted element <{tag}>")
        values = dict(attrs)
        if len(values) != len(attrs):
            return self.fail("repeated attribute")
        classes = (values.get("class") or "").split()
        if not self.stack:
            if "licensetpl" in classes:
                self.cur = _Unit("licence")
            elif tag == "table" and values.get("id") == "FlickrReview":
                self.cur = _Unit("flickr")
            else:
                return self.fail("top-level element is not a licence template")
            self.units.append(self.cur)
        if self.cur is None or len(self.stack) >= TEMPLATE_DEPTH:
            return self.fail("nesting")
        markers = {TEMPLATE_MARKERS[token] for token in classes if token in TEMPLATE_MARKERS}
        if len(markers) > 1:
            return self.fail("several identity markers on one element")
        for name, value in attrs:
            if value is None or not self.attribute(tag, name, value):
                return self.fail(f"unlisted attribute {name}")
        if tag in TEMPLATE_VOID:
            return
        marker = next(iter(markers), None)
        self.stack.append((tag, marker, tag in TEMPLATE_NAME_TAGS))
        if marker is not None:
            self.marker_text.append([])

    def attribute(self, tag: str, name: str, value: str) -> bool:
        assert self.cur is not None
        if name == "class":
            return (
                TEMPLATE_TOKEN.fullmatch(value) is not None
                and TEMPLATE_CLASS_FOREIGN.search(value) is None
            )
        if name == "style":
            return template_css(value)
        if name in {"title", "alt"}:
            self.cur.attr_texts.append(value)
            return len(value) <= 200
        if name == "href":
            # A page address is also read as text: no other licence or restriction in its path.
            return (
                tag == "a"
                and template_link(value, self.code, self.port, image=False)
                and strict_name(value, self.code, self.port)
            )
        if name == "src":
            return tag == "img" and template_link(value, self.code, self.port, image=True)
        if name == "srcset":
            items = [item.strip() for item in value.split(",")]
            matches = [TEMPLATE_SRCSET_ITEM.fullmatch(item) for item in items]
            return tag == "img" and all(
                m is not None and template_link(m.group(1), self.code, self.port, image=True)
                for m in matches
            )
        pattern = TEMPLATE_ATTRIBUTES.get(name)
        return pattern is not None and pattern.fullmatch(value) is not None

    def handle_endtag(self, tag: str) -> None:
        if self.reason is not None or tag in TEMPLATE_VOID:
            return
        if not self.stack or self.stack[-1][0] != tag or self.cur is None:
            return self.fail("unbalanced elements")
        _, marker, _ = self.stack.pop()
        if marker is not None:
            self.cur.markers[marker].append(" ".join(" ".join(self.marker_text.pop()).split()))
        if not self.stack:
            self.cur = None

    def handle_data(self, data: str) -> None:
        if self.reason is not None:
            return
        if self.cur is None:
            if data.strip():
                self.fail("text outside a licence template")
        elif self.marker_text:
            self.marker_text[-1].append(data)
        elif self.cur.kind == "flickr" and any(frame[2] for frame in self.stack):
            self.cur.names.append(data)
            self.cur.chunks.append(" nameslot ")
        elif any(
            TEMPLATE_RESERVED.search(fold(data, isolate_symbols=iso)) for iso in (False, True)
        ):
            # The audit's own placeholder words cannot be typed into a value to forge a mention.
            self.fail("reserved word")
        else:
            self.cur.chunks.append(data)

    def handle_comment(self, data: str) -> None:
        self.fail("comment")

    def handle_decl(self, decl: str) -> None:
        self.fail("declaration")

    def handle_pi(self, data: str) -> None:
        self.fail("processing instruction")

    def unknown_decl(self, data: str) -> None:
        self.fail("declaration")


def unit_reason(unit: _Unit, code: str, port: str | None) -> str | None:
    """Why one template unit is not verified as this image's own licence, or None."""
    markers = unit.markers
    if any(flag not in {"true", "false"} for flag in markers["flag"]):
        return "requirement marker is not true or false"
    flickr = unit.kind == "flickr"
    for text in unit.attr_texts:
        if flickr:
            if not strict_name(text, code, port):
                return f"attribute text {text[:80]}"
        elif any(sentence_remainder(text, code, ICON_TEXTS)):
            return f"attribute text {text[:80]}"
    text = " ".join(unit.chunks)
    if flickr:
        if any(not strict_name(name, code, port) for name in unit.names):
            return "name or address names another licence"
        views = sentence_remainder(text, code, FLICKR_SENTENCES)
        if not all(
            FLICKR_CONFIRMED.search(template_words(text, code, isolate=isolate))
            for isolate in (False, True)
        ):
            return "no passed review of this licence"
    else:
        if not (markers["short"] or markers["long"] or markers["link"]):
            return "no identity marker"
        for name in (*markers["short"], *markers["long"]):
            if not names_licence(code, port, name):
                return f"marker names another licence: {name[:80]}"
        for link in markers["link"]:
            if not same_licence(code, link, port):
                return f"marker links another licence: {link[:80]}"
        views = sentence_remainder(text, code, LICENCE_SENTENCES)
    for left in views:
        if left:
            return f"text outside the template sentences: {left[:200]}"
    return None


def template_verdict(value: str, code: str, port: str | None) -> str | None:
    """None when a Permission value is only licence-template markup that names exactly this
    image's licence (or a passed Flickr review of it); else the first reason it is not."""
    if len(value) > TEMPLATE_BYTES:
        return "oversize"
    audit = _TemplateAudit(code, port)
    try:
        audit.feed(value)
        audit.close()
    except AssertionError:
        return "unparseable markup"
    if audit.reason is None and audit.stack:
        audit.fail("unclosed element")
    if audit.reason is not None:
        return audit.reason
    if not audit.units:
        return "no licence template"
    for unit in audit.units:
        if (reason := unit_reason(unit, code, port)) is not None:
            return reason
    return None


def looks_like_template(value: str) -> bool:
    lowered = value.lower()
    return "licensetpl" in lowered or "flickrreview" in lowered


def permission_refusal(value: str, code: str, port: str | None) -> tuple[str, str] | None:
    """None for a licence pointer, a VRT confirmation or a verified licence template (R-209);
    else the decision site and the excerpt of the refusal."""
    if permission_is_boilerplate(value, code, port):
        return None
    if looks_like_template(value):
        reason = template_verdict(value, code, port)
        return None if reason is None else ("permission_template", reason)
    return "permission", value


def commons_rights_detail(ext: dict[str, Any]) -> Rights:
    """PM readiness policy: independently reconcile the singular rights claims."""
    if not isinstance(ext, dict):
        raise ToolError("missing_rights_metadata")

    def value(key: str) -> str:
        raw = ext.get(key)
        if not isinstance(raw, dict) or not isinstance(raw.get("value"), str):
            raise ToolError("missing_rights_metadata")
        return str(raw["value"])

    code, port = machine_identity(value("License"))
    deed = value("LicenseUrl")
    license_identity(code, deed, port)
    # The same licence, version and port may be spelled differently (case, separators, official
    # Creative Commons title, Commons template output); a different licence, version, port or an
    # extra word is not a spelling (R-204).
    if not names_licence(code, port, value("LicenseShortName")):
        raise ToolError("license_metadata_mismatch")
    family = code.rsplit("-", 1)[0]
    if not names_licence(code, port, value("UsageTerms")):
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
    if "DeletionReason" in ext and value("DeletionReason") != "":
        raise RefusalError(
            "unverified_rights_restriction",
            "deletion_reason",
            value("DeletionReason"),
            field="DeletionReason",
            context=value("DeletionReason"),
        )
    if "Permission" in ext and value("Permission") != "":
        refused = permission_refusal(value("Permission"), code, port)
        if refused is not None:
            raise RefusalError(
                "unverified_rights_restriction",
                *refused,
                field="Permission",
                context=value("Permission"),
                limit=PERMISSION_EVIDENCE,
            )
    for key in ext:
        if (
            re.search(r"licen[cs]e|rights|copyright|permission|restriction|attribution", key, re.I)
            and key not in RIGHTS_FIELDS
        ):
            raise ToolError("unknown_rights_field")
    return Rights(code, deed, port)


def commons_rights(ext: dict[str, Any]) -> tuple[str, str]:
    rights = commons_rights_detail(ext)
    return rights.code, rights.deed


# Protocol-bound GFDL offer (R-207). Commons lets a contributor offer several licences and the
# re-user chooses (Commons:Multi-licensing, read 2026-10-09). CommonsMetadata keeps only the
# highest-priority licence in License (DataCollector::selectLicense), so the other licence is
# visible only in the categories its template adds: Template:GFDL "automatically sets
# Category:GFDL" (documentation, read 2026-10-09). GFDL is therefore admitted only as exactly
# these category names beside the category of the selected CC licence; the same word anywhere
# else (description, credit, permission, URL, any other category) still refuses. The dual-licence
# category form is recorded from a Commons mirror (assumption).
GFDL_CATEGORY = "gfdl"
# Explicit multi/dual-licensing and other-licence signals searched in the whole retained evidence.
MULTI_LICENCE_SIGNAL = re.compile(
    r"(?:multi|dual|multiple)[\s_-]*licen[cs]|licen[cs][\w\s-]*migration", re.I
)
OTHER_LICENCE_TOKEN = re.compile(r"\b(?:GFDL|FAL|LGPL|GPL|PDM)\b|public[ _-]domain[ _-]mark", re.I)


def locate_text(evidence: dict[str, Any], matches: Callable[[str], bool]) -> tuple[str, str]:
    """Field and original text of the first retained string whose NFKC reading satisfies
    matches; the whole-evidence regex sites use it to name where their match came from."""

    def hit(text: str) -> bool:
        return matches(unicodedata.normalize("NFKC", text))

    for key, raw in evidence["extmetadata"].items():
        for text in (key, *string_leaves(raw)):
            if hit(text):
                return f"extmetadata.{key}", text
    for row in evidence["categories"]:
        for text in string_leaves(row, keys=True):
            if hit(text):
                return "categories", text
    return "evidence", ""


def refuse_at(
    site: str, found: str, evidence: dict[str, Any], matches: Callable[[str], bool]
) -> NoReturn:
    field, text = locate_text(evidence, matches)
    raise RefusalError(
        "multiple_license_claims",
        site,
        found,
        field=field,
        context=evidence_window(text or found, found),
    )


def contains(needle: str) -> Callable[[str], bool]:
    return lambda text: needle.casefold() in text.casefold()


def category_key(name: str) -> str | None:
    collapsed = " ".join(name.split())
    return collapsed.lower() if collapsed.isascii() else None


def dual_offer_names(names: list[str], rights: Rights) -> set[str]:
    """Exact category names that are a GFDL offer beside this image's own CC licence."""
    own = rights.code.lower() if rights.code != "CC0-1.0" else "cc-zero"
    own_keys = {own} | ({f"{own}-{rights.port}"} if rights.port else set())
    keys = {name: category_key(name) for name in names}
    if not own_keys & {key for key in keys.values() if key is not None}:
        return set()
    dual = {f"files dual-licensed under {key} and gfdl-1.2 and later versions" for key in own_keys}
    return {
        name for name, key in keys.items() if key is not None and (key == "gfdl" or key in dual)
    }


def commons_evidence_detail(evidence: dict[str, Any]) -> Rights:
    """Retain raw extmetadata and category claims, including unknown evidence fields."""
    if set(evidence) != {"extmetadata", "categories"}:
        raise ToolError("missing_raw_rights_evidence")
    ext = evidence["extmetadata"]
    rights = commons_rights_detail(ext)
    code, deed, port = rights.code, rights.deed, rights.port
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
    # The GFDL offer is separated before any text scan; what is left is checked as before.
    offered = dual_offer_names(names, rights)
    if offered:
        names = [name for name in names if name not in offered]
        scanned_ext = dict(ext)
        if "Categories" in ext:
            joined = "|".join(t for t in ext["Categories"]["value"].split("|") if t not in offered)
            scanned_ext["Categories"] = {**ext["Categories"], "value": joined}
        evidence = {
            "extmetadata": scanned_ext,
            "categories": [
                row for row in categories if row["title"].removeprefix("Category:") not in offered
            ],
        }
        rights = Rights(code, deed, port, ("GFDL",))
    # Unstructured supplementary terms cannot supply a canonical identity. Every reading of
    # every non-rights string (entities, markup, NFKC, zero-width, confusables) must satisfy
    # the admission invariant of refuse_foreign_claims.
    for key, raw in ext.items():
        if (key not in RIGHTS_FIELDS and key != "Categories") or key == "Attribution":
            for leaf in string_leaves(raw):
                scan_field(leaf, code, port, f"extmetadata.{key}")
    # Explicit multi/dual-licensing signals cannot be overridden by a singular field.
    text = unicodedata.normalize("NFKC", json.dumps(evidence, ensure_ascii=False))
    if found := MULTI_LICENCE_SIGNAL.search(text):
        refuse_at(
            "multi_licence_signal",
            found.group(0),
            evidence,
            lambda t: MULTI_LICENCE_SIGNAL.search(t) is not None,
        )
    if found := OTHER_LICENCE_TOKEN.search(text):
        refuse_at(
            "other_licence_token",
            found.group(0),
            evidence,
            lambda t: OTHER_LICENCE_TOKEN.search(t) is not None,
        )
    claims = re.findall(r"\bCC[ -]BY(?:[ -](?:SA|NC|ND))*[ -][0-9]+\.[0-9]+\b", text, re.I)
    urls = [
        url.rstrip(URL_TRAILER)
        for url in re.findall(r"https?://creativecommons\.org/[^\s\"'<>\\]+", text)
    ]
    # A claim in a text names the image's own licence with or without its port; the deed in
    # LicenseUrl was reconciled above.
    for claim in claims:
        if not same_licence(code, deed, port, claim):
            refuse_at("unreconciled_cc_claim", claim, evidence, contains(claim))
    for url in urls:
        if not same_licence(code, url, port):
            refuse_at("unreconciled_cc_claim", url, evidence, contains(url))
    for name in names:
        normalized = name.strip().upper().replace(" ", "-")
        if re.search(r"\bLICEN[CS](?:E|ED|ES|ING)\b", normalized):
            raise RefusalError(
                "ambiguous_supplementary_rights",
                "category_licence_word",
                name,
                field="categories",
                context=evidence_window(name),
            )
        if re.search(r"\b(?:CC|CC0|GFDL|FAL|GPL|LGPL|PD|PDM|PUBLIC-DOMAIN)(?:-|\b)", normalized):
            # Rights-bearing categories must identify exactly the same licence/version.
            category = "CC0-1.0" if normalized in {"CC0", "CC-ZERO"} else normalized
            if port and category.endswith("-" + port.upper()):
                category = category[: -len(port) - 1]
            try:
                same = license_identity(category, deed, port) == code
            except ToolError as error:
                raise RefusalError(
                    str(error),
                    "category_licence",
                    name,
                    field="categories",
                    context=evidence_window(name),
                ) from error
            if not same:
                raise RefusalError(
                    "multiple_license_claims",
                    "category_licence",
                    name,
                    field="categories",
                    context=evidence_window(name),
                )
        scan_field(name, code, port, "categories")
    return rights


def commons_evidence_rights(evidence: dict[str, Any]) -> tuple[str, str]:
    rights = commons_evidence_detail(evidence)
    return rights.code, rights.deed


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
    rights = openverse_rights_detail(record)
    return rights.code, rights.deed


def openverse_rights_detail(record: dict[str, Any]) -> Rights:
    """Openverse records name the international licence only; ports and alternatives refuse."""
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
    for key, value in supplementary.items():
        for leaf in string_leaves(value):
            scan_field(leaf, license_code, None, key)
    return Rights(license_code, deed)


def openverse_candidate(record: dict[str, Any], config: CollectorConfig) -> Candidate:
    policy_check(record)
    if record.get("mature") is not False or record.get("source") != "wikimedia":
        raise ToolError("unverified_source_or_maturity")
    rights = openverse_rights_detail(record)
    license_code, deed = rights.code, rights.deed
    if license_code not in config.accepted_licenses:
        raise not_configured(license_code, "license")
    # Openverse has no official rendition at a chosen size: its thumbnail endpoint renders a
    # fixed thumbnail (full_size is its only size parameter, openverse
    # media_serializers.MediaThumbnailRequestSerializer, main, read 2026-10-09) from an
    # api.openverse.org host the collector never fetches. An image is therefore stored only
    # when the original already fits the long side; a larger one is refused, never resized.
    width, height = api_pixels(record.get("width")), api_pixels(record.get("height"))
    if max(width, height) > config.rendition_long_side:
        raise RefusalError("rendition_unavailable_oversize", "rendition", f"{width}x{height}")
    return Candidate(
        api="openverse",
        source_url=record["foreign_landing_url"],
        download_url=record["url"],
        license=license_code,
        license_url=deed,
        license_port=None,
        license_alternatives=[],
        license_evidence=record,
        author_or_attribution=plain(record["creator"]),
        title=plain(record["title"]),
        pageid=None,
        file_timestamp=None,
        remote_sha1=None,
        original_url=record["url"],
        original_width=width,
        original_height=height,
        scaled=False,
        rendition_width=width,
        rendition_height=height,
        api_thumb_width=None,
        api_thumb_height=None,
    )


class SourceStoppedError(ToolError):
    """A source cannot be retried safely during this client/collection run."""

    def __init__(self, source: str, reason: str) -> None:
        super().__init__(reason)
        self.source = source


class HttpFailureError(ToolError):
    """A permanent HTTP status (4xx, or an unfollowed 3xx) from one source at one site.

    The detail is the source, the numeric status and the site only: never the URL, the query,
    the response body or the User-Agent (which carries the operator's contact address).
    """

    def __init__(self, reason: str, source: str, status: int, site: str) -> None:
        super().__init__(reason)
        self.source, self.status, self.site = source, status, site

    def detail(self) -> dict[str, Any]:
        return {"source": self.source, "status": self.status, "site": self.site}


# A refused credential (anonymous access) is a property of the source for the whole run; any
# other permanent status concerns the one request.
SOURCE_REFUSAL_STATUSES = frozenset({401, 403})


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
                self.sleep(bounded_wait(delay))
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
                raise HttpFailureError(
                    "redirect_refused" if 300 <= status < 400 else "permanent_http_error",
                    source,
                    status,
                    "image" if image else "search",
                )
            # The retry count has no source ceiling, so the exponent is capped where a float
            # still holds 2.0**n (platform-bound); the product is capped by max_backoff_seconds.
            delay = min(
                self.config.max_backoff_seconds,
                self.config.backoff_seconds * 2.0 ** min(attempt, MAX_BACKOFF_EXPONENT),
            )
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
                "iiprop": "url|size|sha1|timestamp|extmetadata",
                # MediaWiki scales to fit both bounds; the long side is the configured value.
                "iiurlwidth": self.config.rendition_long_side,
                "iiurlheight": self.config.rendition_long_side,
                "cllimit": "max",
                **cursor,
            }
            endpoint = self.config.commons_endpoint
        else:
            params = {
                "q": query,
                "page": page,
                "page_size": self.config.openverse_page_size,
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


def verify_decoded_size(
    candidate: Candidate, size: tuple[int, int], config: CollectorConfig
) -> None:
    """Bind the decoded pixels to the candidate before anything is stored (R-203).

    An original (verified by its API SHA1 before decoding) must fit the configured long side. A
    rendition cannot be verified by that SHA1, which is the original's, so its decoded size must
    equal the size derived from its URL and stay within the delivered-size ceiling.
    """
    width, height = size
    if not candidate.scaled:
        if max(width, height) > config.rendition_long_side:
            raise ToolError(
                "rendition_unavailable_oversize"
                if candidate.api == "openverse"
                else "rendition_mismatch"
            )
        return
    if width != candidate.rendition_width or abs(height - candidate.rendition_height) > 1:
        raise ToolError("rendition_mismatch")
    if max(width, height) > config.rendition_max_long_side:
        raise ToolError("rendition_exceeds_ceiling")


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


def create_json(
    root: Path, path: Path, value: Any, *, before_write: Callable[[int], None] | None = None
) -> None:
    """Write a new file only: an existing file is never overwritten."""
    path = project_path(root, path)
    payload = json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False).encode("utf-8")
    if before_write is not None:
        before_write(len(payload))
    try:
        with path.open("xb") as handle:
            handle.write(payload)
    except FileExistsError as error:
        raise ToolError("report_file_exists") from error
    except BaseException:
        path.unlink(missing_ok=True)
        raise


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
                from .review_references import ReviewRecord, concepts_bound
            else:
                from review_references import ReviewRecord, concepts_bound
            record = ReviewRecord.model_validate(
                strict_json(read_bounded(approval, config.max_api_bytes))
            )
            if (
                record.decision != "approved"
                or record.sha256 != manifest.sha256
                or record.manifest_sha256
                != hashlib.sha256(read_bounded(manifest_path, config.max_api_bytes)).hexdigest()
                or not concepts_bound(manifest, record)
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


RIGHTS_EVIDENCE_KEYS = ("license", "license_version", "license_url", "source", "mature")


def validation_detail(error: ValidationError) -> str:
    """The first failing rule of a pydantic error: the wrapped ToolError reason, else the
    failing field and error type (never the input value)."""
    first = error.errors(include_input=False, include_url=False)[0]
    inner = first.get("ctx", {}).get("error")
    if isinstance(inner, ToolError):
        return str(inner)[:EVIDENCE_TEXT]
    return (".".join(str(part) for part in first["loc"]) + ":" + first["type"])[:EVIDENCE_TEXT]


def rejection_evidence(prompt_id: str, api: str, raw: Any, error: BaseException) -> dict[str, Any]:
    """What decided a rejection: API, identity, decision site and the bounded raw rights fields."""
    entry: dict[str, Any] = {
        "prompt_id": prompt_id,
        "api": api,
        "reason": str(error) if isinstance(error, ToolError) else "invalid_candidate",
        "site": error.site if isinstance(error, RefusalError) else None,
        "excerpt": error.excerpt if isinstance(error, RefusalError) else None,
        "field": error.field if isinstance(error, RefusalError) else None,
        "context": (error.context or None) if isinstance(error, RefusalError) else None,
    }
    if isinstance(error, HttpFailureError):
        entry["http"] = error.detail()
    if isinstance(error, ValidationError):
        # A validator's ToolError reaches here wrapped; name the rule or the failing field.
        entry["detail"] = validation_detail(error)
    if not isinstance(raw, dict):
        return entry

    def scalar(value: Any, limit: int = EVIDENCE_TEXT) -> Any:
        if isinstance(value, str):
            return value[:limit]
        return value if isinstance(value, bool | int | float) or value is None else None

    def bounded(value: Any, limit: int = EVIDENCE_TEXT) -> Any:
        # A list-valued field (Restrictions) is kept as a bounded list of bounded scalars.
        if isinstance(value, list):
            return [scalar(item, limit) for item in value[:EVIDENCE_CATEGORIES]]
        return scalar(value, limit)

    if api == "wikimedia":
        info = raw.get("imageinfo")
        ext = info[0].get("extmetadata") if isinstance(info, list) and info else None
        rights: dict[str, Any] = {}
        if isinstance(ext, dict):
            for key in sorted(ext):
                if key in RIGHTS_FIELDS and key != "Attribution":
                    cell = ext[key]
                    rights[key] = bounded(
                        cell.get("value") if isinstance(cell, dict) else cell,
                        PERMISSION_EVIDENCE if key == "Permission" else EVIDENCE_TEXT,
                    )
        categories = raw.get("categories")
        entry.update(
            title=bounded(raw.get("title")),
            pageid=bounded(raw.get("pageid")),
            rights=rights,
            categories=[
                bounded(row.get("title"))
                for row in (categories if isinstance(categories, list) else [])[
                    :EVIDENCE_CATEGORIES
                ]
                if isinstance(row, dict)
            ],
        )
    else:
        entry.update(
            id=bounded(raw.get("id")),
            title=bounded(raw.get("title")),
            rights={key: bounded(raw.get(key)) for key in RIGHTS_EVIDENCE_KEYS if key in raw},
            width=bounded(raw.get("width")),
            height=bounded(raw.get("height")),
        )
    return entry


PURGE_FILES = frozenset({"image.png", "manifest.json"})


def purge_quarantine(
    root: Path, config: CollectorConfig, *, confirm: bool, review_records: str | None = None
) -> dict[str, Any]:
    """Remove the collector's own quarantine entries so a re-collection starts empty (R-203).

    Only directories named by their pixel SHA-256 that hold exactly image.png and manifest.json,
    whose manifest names the same SHA-256, status quarantined and the stored size, are removed.
    Anything else (approval or other files, staging, links, unknown names, review records) refuses
    the whole purge before any file is deleted. The report file stays. Dry run unless confirmed.
    """
    output = project_path(root, config.output_directory, area=PRIVATE_AREA / "references")
    summary: dict[str, Any] = {
        "mode": "purge" if confirm else "purge_dry_run",
        "directory": str(output.relative_to(root.resolve())),
        "entries": [],
        "removed": 0,
    }
    if not output.exists():
        return summary
    with output_lock(root, output):
        if (
            review_records is not None
            and project_path(root, review_records, area=PRIVATE_AREA).exists()
        ):
            raise ToolError("review_records_present")
        plan: list[Path] = []
        for directory in sorted(output.iterdir()):
            project_path(root, directory)
            name = directory.name
            if name == ".collector.lock" or (
                name == "collection-report.json" and directory.is_file()
            ):
                continue
            if not re.fullmatch(r"[0-9a-f]{64}", name) or not directory.is_dir():
                raise ToolError("unexpected_reference_artifact")
            if {child.name for child in directory.iterdir()} != PURGE_FILES:
                raise ToolError("unexpected_quarantine_content")
            manifest = strict_json(
                read_bounded(project_path(root, directory / "manifest.json"), config.max_api_bytes)
            )
            image = read_bounded(project_path(root, directory / "image.png"), config.max_bytes)
            if (
                not isinstance(manifest, dict)
                or manifest.get("schema_version") != SCHEMA
                or manifest.get("sha256") != name
                or manifest.get("status") != "quarantined"
                or type(manifest.get("size_bytes")) is not int
                or manifest["size_bytes"] != len(image)
                or hashlib.sha256(image).hexdigest() != name
            ):
                raise ToolError("quarantine_entry_not_collector_bound")
            plan.append(directory)
            summary["entries"].append(
                {
                    "sha256": name,
                    "api": manifest.get("api"),
                    "size_bytes": len(image),
                    "rendition_bound": "scaled" in manifest,
                }
            )
        if confirm:
            for directory in plan:
                for filename in sorted(PURGE_FILES):
                    project_path(root, directory / filename).unlink()
                project_path(root, directory).rmdir()
                summary["removed"] += 1
    return summary


def collect(
    root: Path,
    config: CollectorConfig,
    prompts: list[dict[str, Any]],
    client: Any,
    approved_directory: str | None = None,
    hard_cases: HardCaseConfig | None = None,
    selection_seed: int | None = None,
    review_files: list[str] | None = None,
    metadata_only: bool = False,
    report_path: str | None = None,
) -> dict[str, Any]:
    """Collect references; with metadata_only run the same admission without any download.

    A metadata-only run uses the network, pacing, caps and User-Agent of a collection but fetches
    no image and writes nothing to the quarantine or the approved directory: its single output is
    the report at report_path (outside both reference stores), listing the admitted candidates
    and each rejection with its evidence. Existing stores are not read, so its totals are the
    yield of the queries alone.
    """
    if not config.network_enabled:
        raise ToolError("network_disabled")
    if metadata_only != (report_path is not None):
        raise ToolError("report_file_requires_metadata_only")
    output = project_path(root, config.output_directory, area=PRIVATE_AREA / "references")
    report: dict[str, Any] = {
        "schema_version": SCHEMA,
        "evidence_class": "unqualified_collection",
        "mode": "metadata_only" if metadata_only else "collect",
        "concepts": [],
        "rejections": [],
        "source_stops": {},
        "http_failures": [],
    }
    admitted: dict[str, Candidate] = {}
    with nullcontext() if metadata_only else output_lock(root, output):
        assets = {} if metadata_only else cached_assets(root, output, config)
        previously_approved: dict[str, ReferenceManifest] = {}
        if approved_directory is not None and not metadata_only:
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

        def check_cap(extra: int, limit: int) -> None:
            if storage_bytes(root, storage_directories) + extra > limit:
                raise ToolError("total_byte_cap_exceeded")

        def before_write(extra: int) -> None:
            # Images and manifests stop short of the report reserve.
            check_cap(extra, config.max_total_bytes - config.report_reserve_bytes)

        def report_write(extra: int) -> None:
            check_cap(extra, config.max_total_bytes)

        def store_json(path: Path, value: Any) -> None:
            atomic_json(root, path, value, before_write=before_write)

        cap_reached = False

        def held() -> int:
            return (
                len(admitted) if metadata_only else len(assets.keys() | previously_approved.keys())
            )

        if metadata_only:
            target = project_path(root, cast(str, report_path), area=PRIVATE_AREA)
            if any(target.is_relative_to(directory) for directory in storage_directories):
                raise ToolError("report_file_in_reference_storage")
            reports = project_path(root, config.report_directory, area=PRIVATE_AREA)
            if target == reports or not target.is_relative_to(reports):
                raise ToolError("report_file_outside_report_directory")
            if os.path.lexists(target):
                raise ToolError("report_file_exists")
        else:
            # The start-up check uses the whole cap: a rerun over a quarantine inside the
            # reserve reuses its files and writes its report; only new admission is refused.
            report_write(0)
            if hard_cases is not None and selection_seed is None:
                raise ToolError("selection_seed_required")
        if assets.keys() & previously_approved.keys():
            raise ToolError("duplicate_quarantined_approved_asset")
        if held() > config.total_limit:
            raise ToolError("cached_total_exceeds_limit")
        if not metadata_only:
            # Every start-up check has passed: the previous run's report no longer describes
            # the quarantine, so it is removed rather than left looking current. A run that
            # then fails before writing its own report leaves no report at all.
            project_path(root, output / "collection-report.json").unlink(missing_ok=True)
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
            if cap_reached:
                concept["stop_reason"] = "total_byte_cap_exceeded"
                continue
            try:
                for api in ("wikimedia", "openverse"):
                    if cap_reached:
                        break
                    if api in report["source_stops"]:
                        concept.setdefault("source_stops", {})[api] = report["source_stops"][api]
                        continue
                    for query_index, query in enumerate(row["reference_queries"]):
                        if cap_reached or api in report["source_stops"]:
                            break
                        cursor: dict[str, Any] = {}
                        for page in range(1, config.max_pages_per_query + 1):
                            if (
                                cap_reached
                                or count >= config.per_concept_limit
                                or held() >= config.total_limit
                            ):
                                break
                            if (
                                api == "openverse"
                                and page * config.openverse_page_size
                                > OPENVERSE_ANONYMOUS_MAX_DEPTH
                            ):
                                # Anonymous pagination depth: the API refuses a deeper page.
                                break
                            try:
                                payload = client.search(api, query, page, cursor)
                            except SourceStoppedError as error:
                                report["source_stops"][api] = str(error)
                                concept.setdefault("source_stops", {})[api] = str(error)
                                break
                            except HttpFailureError as error:
                                # One source's refusal never discards the files already
                                # admitted or the other source and queries: 401/403 stops this
                                # source for the run, any other status skips this query.
                                effect = (
                                    "source_access_refused"
                                    if error.status in SOURCE_REFUSAL_STATUSES
                                    else "query_refused"
                                )
                                failure = {
                                    "prompt_id": prompt_id,
                                    **error.detail(),
                                    "query_index": query_index,
                                    "effect": effect,
                                }
                                report["http_failures"].append(failure)
                                concept.setdefault("http_failures", []).append(failure)
                                if effect == "source_access_refused":
                                    report["source_stops"][api] = effect
                                    concept.setdefault("source_stops", {})[api] = effect
                                break
                            if api == "wikimedia":
                                records = list(payload.get("query", {}).get("pages", {}).values())
                            else:
                                records = payload["results"]
                            for raw in records:
                                if (
                                    count >= config.per_concept_limit
                                    or held() >= config.total_limit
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
                                    if metadata_only:
                                        # Another query or page may return the same file again:
                                        # it is listed and counted once per concept (a download
                                        # run reuses the stored manifest the same way).
                                        admitted.setdefault(candidate.download_url, candidate)
                                        if candidate.download_url not in counted:
                                            counted.add(candidate.download_url)
                                            concept.setdefault("admitted", []).append(
                                                candidate.download_url
                                            )
                                        count = len(counted)
                                        continue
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
                                        # An original is bound by its API SHA1 before it is
                                        # decoded; a rendition by its decoded size (R-203).
                                        if not candidate.scaled:
                                            verify_remote_sha1(data, candidate.remote_sha1)
                                        clean, width, height = clean_image(
                                            data,
                                            headers.get("content-type", "").split(";")[0],
                                            config,
                                        )
                                        verify_decoded_size(candidate, (width, height), config)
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
                                    report["rejections"].append(
                                        rejection_evidence(prompt_id, api, raw, error)
                                    )
                                    if (
                                        isinstance(error, ToolError)
                                        and str(error) == "total_byte_cap_exceeded"
                                    ):
                                        # Later files would only fill the reserve: stop the run's
                                        # admission and keep the report.
                                        cap_reached = True
                                        concept["stop_reason"] = "total_byte_cap_exceeded"
                                        break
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
            except (ToolError, KeyError, IndexError, TypeError, ValueError, OSError) as error:
                # The reason of a failed concept is kept (a fixed category or the exception
                # type, never its message), so a report can say why a source gave up.
                concept.update(
                    count=count,
                    status="failed",
                    failure=str(error) if isinstance(error, ToolError) else type(error).__name__,
                )
        report["total_images"] = held()
        report["cap_reached"] = cap_reached
        report["status"] = (
            "complete"
            if not cap_reached
            and config.minimum_total <= report["total_images"] <= config.total_limit
            and all(c["status"] == "complete" for c in report["concepts"])
            else "incomplete"
        )
        # Hard-case selection reads the stores, which a metadata-only run does not touch: its
        # report has no hard cases rather than misleading empty ones.
        if hard_cases is not None and not metadata_only:
            # The seed was checked at start-up; a selection failure after the images are stored
            # is reported, never allowed to discard the report.
            try:
                report["hard_cases"] = hard_case_selection(
                    hard_cases,
                    prompts,
                    {**previously_approved, **assets},
                    cast(int, selection_seed),
                )
            except (ToolError, KeyError, IndexError, TypeError, ValueError) as error:
                report["hard_cases_failure"] = (
                    str(error) if isinstance(error, ToolError) else type(error).__name__
                )
                report["status"] = "incomplete"
        report["max_total_bytes"] = config.max_total_bytes
        if metadata_only:
            report["admitted"] = [
                {
                    "api": c.api,
                    "title": c.title,
                    "source_url": c.source_url,
                    "license": c.license,
                    "license_port": c.license_port,
                    "license_alternatives": c.license_alternatives,
                    "scaled": c.scaled,
                    "original_size": [c.original_width, c.original_height],
                    "rendition_size": [c.rendition_width, c.rendition_height],
                }
                for c in admitted.values()
            ]
            target.parent.mkdir(parents=True, exist_ok=True)

            def report_cap(extra: int) -> None:
                if extra > config.max_total_bytes:
                    raise ToolError("total_byte_cap_exceeded")

            create_json(root, target, report, before_write=report_cap)
        else:
            report["stored_bytes_before_report"] = storage_bytes(root, storage_directories)
            target_report = output / "collection-report.json"
            try:
                atomic_json(root, target_report, report, before_write=report_write)
            except ToolError as error:
                if str(error) != "total_byte_cap_exceeded":
                    raise
                # Even the reserve is too small for the full evidence: keep the totals and the
                # per-reason counts, and say so, rather than ending the run without a report.
                counts: dict[str, int] = {}
                for rejection in report["rejections"]:
                    counts[rejection["reason"]] = counts.get(rejection["reason"], 0) + 1
                report["rejections"] = []
                report["rejection_reasons"] = dict(sorted(counts.items()))
                report["http_failures"] = []
                report.pop("hard_cases", None)
                report["report_compacted"] = True
                report["status"] = "incomplete"
                atomic_json(root, target_report, report, before_write=report_write)
    return report


def rejection_summary(report: dict[str, Any]) -> tuple[int, dict[str, int]]:
    """Rejection total and per-reason counts; a compacted report keeps its own counts."""
    if report.get("report_compacted"):
        counts = dict(report["rejection_reasons"])
        return sum(counts.values()), counts
    counts = {}
    for rejection in report["rejections"]:
        counts[rejection["reason"]] = counts.get(rejection["reason"], 0) + 1
    return len(report["rejections"]), dict(sorted(counts.items()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--prompts", help="Optional exact configured prompt path assertion.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--metadata-only",
        action="store_true",
        help="Run the search and admission without downloading images or writing the quarantine.",
    )
    parser.add_argument(
        "--report-file",
        help="New JSON report file inside collector.report_directory; required with, and only"
        " valid for, --metadata-only.",
    )
    parser.add_argument(
        "--purge-quarantine",
        action="store_true",
        help="List the collector's quarantine entries a re-collection would remove (dry run).",
    )
    parser.add_argument(
        "--confirm-purge",
        action="store_true",
        help="With --purge-quarantine, delete the listed entries.",
    )
    args = parser.parse_args()
    try:
        if args.confirm_purge and not args.purge_quarantine:
            raise ToolError("confirm_purge_requires_purge_quarantine")
        if args.purge_quarantine and (args.metadata_only or args.report_file or args.dry_run):
            raise ToolError("purge_quarantine_is_exclusive")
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
        if args.purge_quarantine:
            print(
                json.dumps(
                    purge_quarantine(
                        root,
                        config,
                        confirm=args.confirm_purge,
                        review_records=evaluation.review.records_file,
                    ),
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
            metadata_only=args.metadata_only,
            report_path=args.report_file,
        )
        # The full report, with every rejection's evidence, is on disk; print the totals.
        rejection_total, reasons = rejection_summary(report)
        print(
            json.dumps(
                {
                    "mode": report["mode"],
                    "status": report["status"],
                    "total_images": report["total_images"],
                    "concepts": report["concepts"],
                    "rejections": rejection_total,
                    "rejection_reasons": reasons,
                    "source_stops": report["source_stops"],
                },
                indent=2,
            )
        )
        return 0 if report["status"] == "complete" else 2
    except (ValueError, OSError, KeyError) as error:
        detail = f": {error}" if isinstance(error, ToolError) else ""
        print(f"collector refused: {type(error).__name__}{detail}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
