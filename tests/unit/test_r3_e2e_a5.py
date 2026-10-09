"""a5 regressions: CommonsMetadata Copyrighted flag (F-1) and the supplementary-text admission
invariant (F-2, N-1): after the image's own exact canonical mentions are removed, no
licence-family token may remain. Synthetic records and labelled replay doubles only; no network.
"""

from __future__ import annotations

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


SEPARATOR_CHARS = st.characters(
    categories=("Pd", "Ps", "Pe", "Pi", "Pf", "Po", "Pc", "Sm", "Sc", "Sk", "So", "Zs", "Cf", "Mn")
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
]


# These two spell CC0 itself (lookalike letters, U+33C4 SQUARE CC): own mentions of CC0 only.
CC0_SPELLINGS = {CYRILLIC_ES * 2 + "0", chr(0x33C4) + " zero"}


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
