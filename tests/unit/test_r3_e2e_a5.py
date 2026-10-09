"""a5 regressions: CommonsMetadata Copyrighted flag (F-1) and the supplementary-text admission
invariant (F-2, N-1): after the image's own exact canonical mentions are removed, no
licence-family token may remain. Synthetic records and labelled replay doubles only; no network.
"""

from __future__ import annotations

import re
import socket
import string
import unicodedata
from typing import Any

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from test_r3_e2e_a4 import all_licences, documented_page
from test_r3_e2e_collector import ReplayClient, commons, openverse, prompts

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import LICENSES, ToolError


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in a5 tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


CFG = all_licences()


def openverse_record(code: str) -> dict[str, Any]:
    family, version = code.rsplit("-", 1)
    record = openverse()
    if family == "CC0":
        record.update(
            license="cc0",
            license_version="1.0",
            license_url="https://creativecommons.org/publicdomain/zero/1.0/",
        )
    else:
        kind = family[3:].lower()
        record.update(
            license=kind,
            license_version=version,
            license_url=f"https://creativecommons.org/licenses/{kind}/{version}/",
        )
    return record


def commons_admits(code: str, text: str, field: str = "ImageDescription") -> bool:
    page = documented_page(code)
    page["imageinfo"][0]["extmetadata"][field] = {"value": text}
    try:
        return c.commons_candidate(page, CFG).license == code
    except ToolError:
        return False


def openverse_admits(code: str, text: str, field: str = "title") -> bool:
    record = openverse_record(code)
    record[field] = text
    try:
        return c.openverse_candidate(record, CFG).license == code
    except ToolError:
        return False


# F-1: CommonsMetadata TemplateParser::parseLicenses (src/TemplateParser.php, master, read
# 2026-10-09): $licenseData['Copyrighted'] = ( $licenseData['UsageTerms'] === 'Public domain' )
# ? 'False' : 'True'. The documented CC0 UsageTerms is not 'Public domain', so CC0 is 'True'.
def test_documented_cc0_copyrighted_true_is_admitted(tmp_path: Any) -> None:
    page = documented_page("CC0-1.0")
    assert page["imageinfo"][0]["extmetadata"]["Copyrighted"]["value"] == "True"
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, CFG, prompts(), client)
    assert report["total_images"] == 1 and client.downloads == 1, report["rejections"]


@pytest.mark.parametrize("code", sorted(LICENSES))
@pytest.mark.parametrize(
    ("key", "value"),
    [("Copyrighted", "False"), ("Copyrighted", ""), ("AttributionRequired", "flip")],
)
def test_rights_flags_follow_commonsmetadata(code: str, key: str, value: str) -> None:
    ext = documented_page(code)["imageinfo"][0]["extmetadata"]
    if value == "flip":
        value = "true" if code == "CC0-1.0" else "false"
    ext[key]["value"] = value
    with pytest.raises(ToolError, match="rights_flag_mismatch"):
        c.commons_rights(ext)


# F-2: every form the a4 review reproduced as admitted, beside each own licence.
OWN_TEXT = {"CC-BY-4.0": "CC BY 4.0", "CC-BY-SA-4.0": "CC BY-SA 4.0", "CC0-1.0": "CC0"}
REVIEW_TEMPLATES = [
    "NC {own}",
    "NC-{own}",
    "NC/{own}",
    "NC, {own}",
    "ND {own}",
    "{own} NC",
    "{own}-NC",
    "{own} (NC)",
    "{own}, NC",
    "{own} / NC",
    "{own} + NC",
    "{own}; NC only",
    "{own} - not for commercial use",
    "{own}, commercial use prohibited",
    "{own}, no commercial use",
    "{own}, no derivative works",
    "{own}, all rights reserved",
    "{own} \u00a9 2020 Ann",
    "Not for commercial use",
    "Commercial use prohibited",
    "Attribution 4.0 International",
    "Attribution-ShareAlike 4.0 International",
    "Attribution 2.0 Generic",
    "BY 4.0",
    "BY-SA 4.0",
    "by-sa",
    "NC 4.0",
    "No Rights Reserved",
    "All rights reserved",
    "PD old",
    "ODbL",
    "Namensnennung - Nicht kommerziell 4.0",
    "Copyleft",
    "Public Domain Dedication",
    "CC Zero",
    "CC BY-NC",
    "Creative-Commons BY 4.0",
]
REVIEW_CASES = [
    (code, template.format(own=own))
    for code, own in OWN_TEXT.items()
    for template in REVIEW_TEMPLATES
    if not (code == "CC0-1.0" and template == "CC Zero")  # CC Zero is CC0's own name
]


@pytest.mark.parametrize(("code", "text"), REVIEW_CASES)
def test_review_forms_refuse_in_commons_and_openverse(code: str, text: str) -> None:
    assert not commons_admits(code, "Basenji. " + text), text
    assert not openverse_admits(code, "Basenji " + text), text


@pytest.mark.parametrize("code", sorted(OWN_TEXT))
def test_review_form_refuses_before_fetch(tmp_path: Any, code: str) -> None:
    page = documented_page(code)
    page["imageinfo"][0]["extmetadata"]["ImageDescription"] = {"value": f"NC {OWN_TEXT[code]}"}
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, CFG, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0
    assert report["rejections"][0]["reason"] == "multiple_license_claims"


# The review's single-character escape class: NC/ND next to the own claim across any ASCII
# punctuation or space (10,585 admitted forms in the a4 review enumeration).
SEPARATOR_TEMPLATES = ["{own}{sep}NC", "NC{sep}{own}", "{own} {sep}ND{sep}"]


@pytest.mark.parametrize("template", SEPARATOR_TEMPLATES)
@pytest.mark.parametrize("code", sorted(OWN_TEXT))
def test_nc_nd_next_to_own_claim_any_ascii_separator(code: str, template: str) -> None:
    admitted = [
        text
        for sep in " " + string.punctuation
        if commons_admits(code, (text := template.format(own=OWN_TEXT[code], sep=sep)))
        or openverse_admits(code, text)
    ]
    assert admitted == []


# a7: Me, Co and Cn added (the explore profile missed the a6 escapes because they were absent).
SEPARATOR_CHARS = st.characters(
    categories=(
        *("Pd", "Ps", "Pe", "Pi", "Pf", "Po", "Pc", "Sm", "Sc", "Sk", "So", "Zs", "Cf", "Mn"),
        *("Me", "Co", "Cn"),
    )
)


@settings(max_examples=300, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(sorted(OWN_TEXT)),
    st.sampled_from(["NC", "ND", "NonCommercial", "NoDerivs", "BY-NC", "NC-SA"]),
    st.text(SEPARATOR_CHARS.filter(lambda ch: ch != "&"), min_size=0, max_size=3),
    st.booleans(),
)
def test_nc_nd_next_to_own_claim_unicode_separator(
    code: str, token: str, sep: str, before: bool
) -> None:
    own = OWN_TEXT[code]
    text = f"{token}{sep}{own}" if before else f"{own}{sep}{token}"
    assert not commons_admits(code, "Basenji. " + text), text


# N-1 and the reviewer's surviving mutant R3: bare element codes without a CC anchor.
@pytest.mark.parametrize(
    "text", ["BY-NC 4.0", "BY-NC", "by nc", "BY-ND 3.0", "SA-NC", "NC-ND", "BY", "by-sa", "BYNC"]
)
@pytest.mark.parametrize("code", sorted(OWN_TEXT))
def test_bare_by_nc_without_cc_refuses(code: str, text: str) -> None:
    assert not commons_admits(code, "Basenji. " + text)
    assert not openverse_admits(code, "Basenji " + text)


# Siblings: glued element runs, symbol-made letters and cross-script lookalikes.
CYRILLIC_ES = chr(0x0421)
GREEK_NU = chr(0x039D)

# a6 (F-A): Unicode licence and copyright symbols, pinned here independently of the runtime
# constant so that deleting one from the runtime set fails a test. Names are UCD 15.0.0.
LICENCE_SYMBOLS = {
    0x2117: "SOUND RECORDING COPYRIGHT",
    0x229C: "CIRCLED EQUALS",
    0x24B8: "CIRCLED LATIN CAPITAL LETTER C",
    0x24C5: "CIRCLED LATIN CAPITAL LETTER P",
    0x24D2: "CIRCLED LATIN SMALL LETTER C",
    0x1F10D: "CIRCLED ZERO WITH SLASH",
    0x1F10E: "CIRCLED ANTICLOCKWISE ARROW",
    0x1F10F: "CIRCLED DOLLAR SIGN WITH OVERLAID BACKSLASH",
    0x1F12B: "CIRCLED ITALIC LATIN CAPITAL LETTER C",
    0x1F12F: "COPYLEFT SYMBOL",
    0x1F132: "SQUARED LATIN CAPITAL LETTER C",
    0x1F152: "NEGATIVE CIRCLED LATIN CAPITAL LETTER C",
    0x1F16D: "CIRCLED CC",
    0x1F16E: "CIRCLED C WITH OVERLAID BACKSLASH",
    0x1F16F: "CIRCLED HUMAN FIGURE",
    0x1F172: "NEGATIVE SQUARED LATIN CAPITAL LETTER C",
    0x1F1AD: "MASK WORK SYMBOL",
}
SYMBOL_FORMS = [chr(cp) for cp in LICENCE_SYMBOLS]
# a6 (N-A): look-alike letters outside the Cyrillic and Greek map spelling licence codes:
# Latin small capitals (NC), Lisu (NC), Cherokee (CC via TLI), parenthesized letters (ND).
LOOKALIKE_FORMS = [
    chr(0x0274) + chr(0x1D04),
    chr(0xA4E0) + chr(0xA4DA),
    chr(0x13DF) + chr(0x13DF),
    chr(0x24A9) + chr(0x249F),
    chr(0x0299) + chr(0x028F),
    chr(0xA731) + chr(0x1D00),
]
SIBLING_FORMS = [
    "NCC BY 4.0",
    "CC BY-NC4.0",
    "NC4.0",
    "BYNC",
    "CCBYNC",
    "CC BY 4.0" + chr(0x2103) + "NC",
    "CC BY 4.0" + chr(0x2122) + "ND",
    CYRILLIC_ES * 2 + "0",
    "CC " + chr(0x0412) + "Y-NC 4.0",
    GREEK_NU + "C",
    chr(0x33C4) + " zero",
    "Creative Commons Attribution 3.0",
    "CC0 2.0",
    "Creative Commons Attribution-NonCommercial 4.0",
    "https://wiki.creativecommons.org/wiki/NC",
    "see creativecommons.org",
    "GNU Free Documentation License",
    "dual-licensed",
    # Glued words (a5 self-review hunt: "CC0NonCommercial" was admitted before the fix).
    "CC0NonCommercial",
    "NonCommercialCC0",
    "CC BY 4.0Attribution",
    "NCphoto",
    "cc0public domain",
    "publicCC BY 4.0",
    # Format characters and standalone combining marks between words (self-review hunt:
    # U+06DD ARABIC END OF AYAH glued "Basenji" onto "NC").
    "Basenji" + chr(0x06DD) + "NC",
    "Basenji" + chr(0x200B) + "NC",
    "Basenji" + chr(0x0301) + "NC",
    # a6 (N-E, reviewer mutant R1): a licence code glued to the end of a word.
    "photoCC0",
    "photoCC",
    # a6 (F-A): symbols alone, glued to a word, as entities and in the reviewer's compositions.
    *SYMBOL_FORMS,
    *("Basenji" + form for form in SYMBOL_FORMS),
    *(f"&#x{cp:X};" for cp in LICENCE_SYMBOLS),
    chr(0x1F16D) + chr(0x1F16F) + chr(0x1F10F),
    chr(0x1F16D) + chr(0x1F16F) + chr(0x1F10E),
    chr(0x1F16D) + chr(0x1F10D),
    "<b>" + chr(0x1F10F) + "</b>",
    *LOOKALIKE_FORMS,
]


# This spells CC0 itself (lookalike letters): an own mention of CC0 only. U+33C4 SQUARE CC was
# admitted on CC0 by a6; as a So character it is refused everywhere since a7.
CC0_SPELLINGS = {CYRILLIC_ES * 2 + "0"}


@pytest.mark.parametrize("text", SIBLING_FORMS)
@pytest.mark.parametrize("code", ["CC-BY-4.0", "CC-BY-SA-2.5", "CC0-1.0"])
def test_sibling_forms_refuse(code: str, text: str) -> None:
    if code == "CC0-1.0" and text in CC0_SPELLINGS:
        assert commons_admits(code, "Basenji. " + text), text
        return
    assert not commons_admits(code, "Basenji. " + text), text
    assert not openverse_admits(code, "Basenji " + text), text


# Own documented forms and neutral text stay admitted (yield controls).
def own_forms(code: str) -> list[str]:
    family, version = code.rsplit("-", 1)
    if family == "CC0":
        return [
            "CC0",
            "CC0 1.0",
            "CC-Zero",
            "Creative Commons Zero, Public Domain Dedication",
            "http://creativecommons.org/publicdomain/zero/1.0/deed.en",
            "https://creativecommons.org/publicdomain/zero/1.0/",
        ]
    kind = family[3:].lower()
    long_name = {
        "CC-BY": ["Creative Commons Attribution"],
        "CC-BY-SA": [
            "Creative Commons Attribution-Share Alike",
            "Creative Commons Attribution-ShareAlike",
        ],
    }[family]
    return [
        f"CC {family[3:]} {version}",
        code,
        *(f"{name} {version}" for name in long_name),
        *long_name,
        f"https://creativecommons.org/licenses/{kind}/{version}",
        f"https://creativecommons.org/licenses/{kind}/{version}/deed.en",
    ]


NEUTRAL_WORDS = [
    "Basenji",
    "dog",
    "puppy",
    "red",
    "collar",
    "Sand",
    "dunes",
    "desert",
    "in",
    "the",
    "Kenya",
    "photo",
    "taken",
    "Wikimedia",
    "Commons",
    "International",
    "Universal",
    "Unported",
    "Own",
    "work",
]
NEUTRAL_SEPARATORS = [" ", ", ", "; ", ". ", " - ", " / ", " (", ") ", ": "]


@settings(max_examples=300, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(sorted(LICENSES)),
    st.data(),
    st.lists(st.sampled_from(NEUTRAL_WORDS), max_size=6),
    st.integers(min_value=0, max_value=6),
    st.lists(st.sampled_from(NEUTRAL_SEPARATORS), min_size=8, max_size=8),
)
def test_invariant_own_licence_and_neutral_words_admitted(
    code: str, data: st.DataObject, words: list[str], position: int, separators: list[str]
) -> None:
    pieces = list(words)
    pieces.insert(min(position, len(pieces)), data.draw(st.sampled_from(own_forms(code))))
    text = pieces[0] + "".join(s + p for s, p in zip(separators, pieces[1:], strict=False))
    assert commons_admits(code, text), text
    assert openverse_admits(code, text), text


FAMILY_FORMS = [
    "NC",
    "ND",
    "SA",
    "BY",
    "CC",
    "CC0",
    "zero",
    "Attribution",
    "NonCommercial",
    "Non-Commercial",
    "NoDerivatives",
    "no derivatives",
    "ShareAlike",
    "Share Alike",
    "public domain",
    "Creative Commons",
    "License 4.0",
    "licence",
    "licensed",
    "https://creativecommons.org/licenses/by-nc/4.0/",
    "creativecommons.org",
    "NC 4.0",
    "BY-NC",
    "BY-SA 2.5",
    "\u00a9",
    "(c)",
    "all rights reserved",
    "GFDL",
    "PD-self",
    "copyleft",
    "bync",
    "nc4",
    # a6: licence symbols and look-alike spellings (the same families as the sibling table).
    *SYMBOL_FORMS,
    *LOOKALIKE_FORMS,
    "photoCC0",
    # a7: enclosing marks and overlays on sign bases, enclosed-letter spellings, bracket forms.
    *(base + chr(mark) for base in ("C", "$", "=", "0") for mark in (0x20DD, 0x20E0, 0x0338)),
    chr(0x1F15D) + chr(0x1F153),
    chr(0x1F1F3) + chr(0x1F1E9),
    chr(0x24C3) + chr(0x24B9),
    "(" + chr(0x2184) + ")",
    "(" + chr(0x0254) + ")",
    chr(0x2768) + "c" + chr(0x2769),
    "( c )",
    chr(0xAE),
]


@settings(max_examples=400, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(sorted(LICENSES)),
    st.data(),
    st.sampled_from(FAMILY_FORMS),
    st.lists(st.sampled_from(NEUTRAL_WORDS), max_size=4),
    st.integers(min_value=0, max_value=5),
    st.lists(
        st.one_of(
            st.sampled_from(NEUTRAL_SEPARATORS),
            st.text(SEPARATOR_CHARS.filter(lambda ch: ch != "&"), min_size=1, max_size=2),
        ),
        min_size=6,
        max_size=6,
    ),
)
def test_invariant_own_licence_plus_family_token_refused(
    code: str,
    data: st.DataObject,
    token: str,
    words: list[str],
    position: int,
    separators: list[str],
) -> None:
    assume(not (code == "CC0-1.0" and token == "CC0"))  # CC0 is that image's own mention
    pieces = [data.draw(st.sampled_from(own_forms(code))), *words]
    pieces.insert(min(position, len(pieces)), token)
    text = pieces[0] + "".join(s + p for s, p in zip(separators, pieces[1:], strict=False))
    assert not commons_admits(code, text), text
    assert not openverse_admits(code, text), text


# Openverse's own generated attribution (openverse-attribution get_attribution_text; CC0
# example verbatim from the api.openverse.org/v1/schema/ Image example).
def test_openverse_documented_cc0_example_admitted() -> None:
    record = openverse_record("CC0-1.0")
    record.update(
        title="Tree Bark Photo",
        creator="Tim Sullivan",
        attribution='"Tree Bark Photo" by Tim Sullivan is marked with CC0 1.0. To view the '
        "terms, visit https://creativecommons.org/publicdomain/zero/1.0/.",
        tags=[{"name": "tree", "accuracy": None, "unstable__provider": "wikimedia"}],
    )
    assert c.openverse_candidate(record, CFG).license == "CC0-1.0"


@pytest.mark.parametrize("code", sorted(set(LICENSES) - {"CC0-1.0"}))
def test_openverse_generated_attribution_admitted(code: str) -> None:
    record = openverse_record(code)
    name = f"CC {code.rsplit('-', 1)[0][3:]} {code.rsplit('-', 1)[1]}"
    record["attribution"] = (
        f'"Basenji" by Fixture author is licensed under {name}. To view a copy of this '
        f"license, visit {record['license_url']}."
    )
    assert c.openverse_candidate(record, CFG).license == code


@pytest.mark.parametrize(
    "attribution",
    [
        # Invented a4 fixture wording: BY is "licensed under", not "marked with".
        '"Basenji" by Fixture author is marked with CC BY 4.0. To view the terms, visit '
        "https://creativecommons.org/licenses/by/4.0/.",
        '"Basenji" by Fixture author is licensed under CC BY-NC 4.0. To view a copy of this '
        "license, visit https://creativecommons.org/licenses/by/4.0/.",
        '"Basenji" by Fixture author is licensed under CC BY 4.0 (NC). To view a copy of '
        "this license, visit https://creativecommons.org/licenses/by/4.0/.",
        '"Other" by Fixture author is licensed under CC BY 4.0. To view a copy of this '
        "license, visit https://creativecommons.org/licenses/by/4.0/.",
        # a6 (N-E, reviewer mutant R3): the exact generated sentence plus a trailing qualifier
        # is not the generated sentence.
        '"Basenji" by Fixture author is licensed under CC BY 4.0. To view a copy of this '
        "license, visit https://creativecommons.org/licenses/by/4.0/. NC",
        '"Basenji" by Fixture author is licensed under CC BY 4.0. To view a copy of this '
        "license, visit https://creativecommons.org/licenses/by/4.0/. ND",
        "NC " + '"Basenji" by Fixture author is licensed under CC BY 4.0. To view a copy of '
        "this license, visit https://creativecommons.org/licenses/by/4.0/.",
        '"Basenji" by Fixture author is licensed under CC BY 4.0. To view a copy of this '
        "license, visit https://creativecommons.org/licenses/by/4.0/." + chr(0x1F10F),
    ],
)
def test_openverse_attribution_must_equal_generated_text(attribution: str) -> None:
    record = openverse_record("CC-BY-4.0")
    record["attribution"] = attribution
    with pytest.raises(ToolError):
        c.openverse_candidate(record, CFG)


def test_cached_openverse_attribution_is_revalidated() -> None:
    record = openverse_record("CC-BY-4.0")
    candidate = c.openverse_candidate(record, CFG)
    evidence = dict(
        candidate.license_evidence,
        attribution='"Basenji" by Fixture author is marked with CC BY-NC 4.0.',
    )
    with pytest.raises(ValueError, match="multiple_license_claims"):
        c.Candidate.model_validate({**candidate.model_dump(), "license_evidence": evidence})


# Sibling field: the Commons page title, fresh and on cached revalidation.
@pytest.mark.parametrize("title", ["File:Basenji CC BY-NC 4.0.jpg", "File:NC Basenji.png"])
def test_commons_page_title_is_scanned_before_fetch(tmp_path: Any, title: str) -> None:
    client = ReplayClient(records=[commons(title=title)])
    report = c.collect(tmp_path, CFG, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0


def test_cached_commons_title_is_revalidated() -> None:
    candidate = c.commons_candidate(commons(), CFG)
    with pytest.raises(ValueError, match="multiple_license_claims"):
        c.Candidate.model_validate({**candidate.model_dump(), "title": "File:Basenji NC.jpg"})


# Known over-refusals (fail closed, yield only). Each is refused on purpose.
OVER_REFUSED = [
    "Photo by Ann",
    "125 cc engine",
    "Sand dunes; stand by",
    "CC BY 4.0, 2019",
    "Zero Mile marker",
    "commercial street",
    "2nd place",
    "Bluetooth 4.0",
    "lens at f/2.5",
    "(c) Ann",
    "Creative Commons Attribution 4.0 Unported 2.0",
    "CC BY",
    "Attribution 4.0 International",
    "Licensed under CC BY 4.0",
    "transferred from en.wikipedia by Ann",
    # The verbatim decoded-source view keeps the tags, so a tag-split own name is not exact.
    "CC <b>BY</b> 4.0",
]


@pytest.mark.parametrize("text", OVER_REFUSED)
def test_known_over_refusals(text: str) -> None:
    assert not commons_admits("CC-BY-4.0", "Basenji. " + text)


@pytest.mark.parametrize(
    "text",
    [
        "Sand dunes",
        "A Basenji dog in Kenya, 2019",
        "<a href='//commons.wikimedia.org/wiki/User:Ann' title='User:Ann'>Ann</a>",
        '<div class="description en" lang="en">A dog</div>',
        "CC BY 4.0 International",
        "Version 1.2 of the photo",
        "Build 1.2.4.0 of the photo",  # a6: a longer dotted number is not a licence version
        "Version 3.1 of the photo",  # a6: 3.1 is not a Creative Commons version (VERSIONS)
    ],
)
def test_neutral_and_own_controls_admitted(text: str) -> None:
    assert commons_admits("CC-BY-4.0", text)
    assert openverse_admits("CC-BY-4.0", text)


def test_skeleton_and_symbol_isolation_are_fail_closed() -> None:
    # Mapping only produces Latin licence letters; isolation adds a view, never removes one.
    assert c.fold(CYRILLIC_ES * 2 + "0") == "cc0"
    assert c.fold("4.0" + chr(0x2103) + "nc", isolate_symbols=True).split()[-1] == "nc"
    for code_point, latin in c.CONFUSABLES.items():
        assert unicodedata.category(chr(code_point)).startswith("L") and latin.isascii()


# a6 audit row: the identity allowlist in openverse_rights (207b: NC and ND are never admitted).
@pytest.mark.parametrize(
    "slug", ["by-nc", "by-nd", "by-nc-sa", "by-nc-nd", "sampling+", "nc-sampling+", "pdm", "cc0 "]
)
def test_openverse_slug_outside_allowlist_refuses(slug: str) -> None:
    record = openverse_record("CC-BY-4.0")
    record["license"] = slug
    with pytest.raises(ToolError, match="invalid_license"):
        c.openverse_rights(record)
    with pytest.raises(ToolError):
        c.openverse_candidate(record, CFG)


@pytest.mark.parametrize("version", ["0.9", "3.1", "4.1", "5.0", "4", ""])
def test_openverse_version_outside_list_refuses(version: str) -> None:
    record = openverse_record("CC-BY-4.0")
    record["license_version"] = version
    with pytest.raises(ToolError, match="invalid_license"):
        c.openverse_rights(record)


def view_refused(text: str, code: str = "CC-BY-4.0") -> bool:
    for view in c.text_views(text):
        try:
            c.refuse_foreign_claims(view, code)
        except ToolError:
            return True
    return False


# a6 N-C: a licence version after a period (not after a digit and a period) is a leftover
# version. Reviewer form ".4.0:CC BY 1.0" on a CC-BY-1.0 image was admitted by a4/a5.
@pytest.mark.parametrize(
    ("code", "text"),
    [
        ("CC-BY-1.0", ".4.0:CC BY 1.0"),
        ("CC-BY-1.0", "CC BY 1.0 x:.4.0"),
        ("CC-BY-4.0", "CC BY 4.0 x.3.0"),
        ("CC-BY-4.0", "CC BY 4.0 (.3.0"),
        ("CC-BY-4.0", "CC BY 4.0 ...2.0"),
        ("CC-BY-SA-4.0", "a.2.5 CC BY-SA 4.0"),
        ("CC0-1.0", "CC0 x.4.0"),
        ("CC0-1.0", ".3.0 CC0"),
    ],
)
def test_version_after_period_refuses(code: str, text: str) -> None:
    assert not commons_admits(code, "Basenji. " + text), text
    assert not openverse_admits(code, "Basenji " + text), text


@pytest.mark.parametrize("code", sorted(OWN_TEXT))
@pytest.mark.parametrize("cp", sorted(LICENCE_SYMBOLS))
def test_licence_symbol_refuses_next_to_own_claim(code: str, cp: int) -> None:
    own = OWN_TEXT[code]
    for text in (f"{own} {chr(cp)}", f"{chr(cp)} {own}", f"{own}{chr(cp)}", f"Basenji{chr(cp)}x"):
        assert not commons_admits(code, "Basenji. " + text), (hex(cp), text)
        assert not openverse_admits(code, "Basenji " + text), (hex(cp), text)


@pytest.mark.parametrize("cp", sorted(LICENCE_SYMBOLS))
def test_licence_symbol_refuses_before_fetch(tmp_path: Any, cp: int) -> None:
    page = documented_page("CC-BY-4.0")
    page["imageinfo"][0]["extmetadata"]["ImageDescription"] = {"value": f"CC BY 4.0 {chr(cp)}"}
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, CFG, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0
    assert report["rejections"][0]["reason"] == "multiple_license_claims"


@pytest.mark.parametrize(("cp", "name"), sorted(LICENCE_SYMBOLS.items()))
def test_licence_symbol_names_are_ucd_names(cp: int, name: str) -> None:
    assert unicodedata.name(chr(cp)) == name
    assert c.is_licence_sign(chr(cp))


# UCD sweep (class: licence and copyright symbols). Re-run on the interpreter's own Unicode
# data, so a newer Unicode version that adds a matching code point fails here.
SYMBOL_NAME = re.compile(
    r"CREATIVE COMMONS|COPYLEFT|COPYRIGHT|OVERLAID BACKSLASH"
    r"|(?:CIRCLED|SQUARED)(?: ITALIC)? LATIN (?:CAPITAL|SMALL) LETTER C$|^CIRCLED CC$"
)
SQUARE_CC = 0x33C4  # folds to "cc" (refused as a word) and is a spelling of CC0 itself


def ucd_symbol_points() -> list[int]:
    points = []
    for cp in range(0x110000):
        name = unicodedata.name(chr(cp), "")
        if not name:
            continue
        folds_to_c = unicodedata.category(chr(cp)) == "So" and unicodedata.normalize(
            "NFKC", chr(cp)
        ).casefold() in {"c", "cc"}
        if (SYMBOL_NAME.search(name) or folds_to_c) and cp != SQUARE_CC:
            points.append(cp)
    return points


def test_ucd_sweep_symbols_all_refuse() -> None:
    points = ucd_symbol_points()
    assert {0xA9, 0x2117, 0x1F12F, 0x24B8, 0x24D2, 0x1F16D, 0x1F16E, 0x1F10F} <= set(points)
    missing = [hex(cp) for cp in points if not view_refused(f"Basenji {chr(cp)}")]
    assert missing == []


def test_no_codepoint_normalises_into_a_licence_symbol() -> None:
    symbols = {chr(cp) for cp in LICENCE_SYMBOLS}
    leaks = [
        hex(cp)
        for cp in range(0x110000)
        if chr(cp) not in symbols
        and any(symbols & set(unicodedata.normalize(f, chr(cp))) for f in ("NFKC", "NFKD"))
    ]
    assert leaks == []


def test_parenthesized_letters_are_all_licence_signs() -> None:
    # a7: parenthesized letters are So characters, so every one is a copyright sign.
    for base in (0x249C, 0x1F110):
        for offset in range(26):
            assert c.fold(chr(base + offset)) == c.SIGN_MARK
            assert view_refused(chr(base + offset))


# a6 N-A: the confusable map against the UCD names and the Unicode security data.
def test_confusable_map_matches_ucd_names() -> None:
    small_caps = {}
    for cp in range(0x110000):
        found = re.fullmatch(r"LATIN LETTER SMALL CAPITAL ([A-Z])", unicodedata.name(chr(cp), ""))
        if found:
            small_caps[cp] = found.group(1).lower()
    assert len(small_caps) == 25
    assert all(c.CONFUSABLES[cp] == letter for cp, letter in small_caps.items())
    for cp, letter in c.CONFUSABLES.items():
        char = chr(cp)
        name = unicodedata.name(char)
        if 0x13A0 <= cp <= 0x13F5:
            assert name.startswith("CHEROKEE LETTER ")
        elif 0xA4D0 <= cp <= 0xA4FF:
            assert name.startswith("LISU LETTER ")
        assert letter.isascii() and len(letter) == 1


@pytest.mark.parametrize(
    ("cp", "letter"),
    [
        (0x0274, "n"),
        (0x1D04, "c"),
        (0xA4E0, "n"),
        (0xA4DA, "c"),
        (0x13DF, "c"),
        (0x13CF, "b"),
        (0x13E7, "d"),
        (0xA731, "s"),
        (0x028F, "y"),
    ],
)
def test_confusable_letters_fold_to_latin(cp: int, letter: str) -> None:
    assert c.fold(chr(cp)) == letter


@pytest.mark.parametrize("form", LOOKALIKE_FORMS)
@pytest.mark.parametrize("code", ["CC-BY-4.0", "CC-BY-SA-2.5", "CC0-1.0"])
def test_lookalike_forms_refuse(code: str, form: str) -> None:
    assert not commons_admits(code, "Basenji. " + form), form
    assert not openverse_admits(code, "Basenji " + form), form
