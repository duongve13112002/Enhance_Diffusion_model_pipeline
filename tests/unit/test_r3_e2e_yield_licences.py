"""R3-COLLECTOR-YIELD a1: licence admission (R-204, R-207, R-208, R-209) and the a7 residuals.

Every rule is an allowlist: a test of the accepted shape sits beside tests of each nearby refused
shape (different licence or version, NC/ND, GFDL alone, restriction text, Unicode confusables and
zero-width characters, negation). Synthetic Commons and Openverse records only; no network.

Sources for the shapes are quoted where the rule is defined in scripts/r3_e2e/collect_references.py:
CommonsMetadata LicenseParser (machine names and regions), Template:Information (Permission),
Template:PermissionTicket/en (VRT sentence), Template:GFDL (category) and Commons:Multi-licensing,
all read 2026-10-09. The ported-name and GFDL dual-category spellings are assumptions pending the
metadata-only report, and the tests say so where they pin one.
"""

from __future__ import annotations

import re
import socket
import string
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_r3_e2e_a4 import LONG, all_licences, documented, documented_page
from test_r3_e2e_a5 import openverse_record
from test_r3_e2e_collector import ReplayClient, prompts

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import ToolError

CFG = all_licences()


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in yield licence tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def set_fields(page: dict[str, Any], **fields: str) -> dict[str, Any]:
    ext = page["imageinfo"][0]["extmetadata"]
    for key, value in fields.items():
        ext[key] = {"value": value, "source": "commons-desc-page", "hidden": ""}
    return page


def ported_fields(code: str, port: str, deed_suffix: str = "") -> dict[str, str]:
    family, version = code.rsplit("-", 1)
    return {
        "License": f"{code.lower()}-{port}",
        "LicenseShortName": f"{family.replace('-', ' ', 1)} {version} {port}",
        "LicenseUrl": f"https://creativecommons.org/licenses/{family[3:].lower()}/{version}/{port}"
        f"{deed_suffix}",
        "UsageTerms": f"{LONG[family]} {version} {port}",
    }


def ported_page(code: str, port: str, deed_suffix: str = "", **overrides: str) -> dict[str, Any]:
    return set_fields(
        documented_page(code), **{**ported_fields(code, port, deed_suffix), **overrides}
    )


def admits(page: dict[str, Any]) -> bool:
    try:
        c.commons_candidate(page, CFG)
    except ToolError:
        return False
    return True


def refusal(page: dict[str, Any]) -> ToolError:
    with pytest.raises(ToolError) as caught:
        c.commons_candidate(page, CFG)
    return caught.value


# ---------------------------------------------------------------------------------------------
# R-208: jurisdiction ports of an allowlisted licence and version.
# ---------------------------------------------------------------------------------------------

PORTED = [
    ("CC-BY-3.0", "de"),
    ("CC-BY-SA-3.0", "de"),
    ("CC-BY-SA-3.0", "at"),
    ("CC-BY-2.5", "pl"),
    ("CC-BY-SA-2.0", "uk"),
    ("CC-BY-SA-2.5", "scotland"),
    ("CC-BY-2.0", "fr"),
]


@pytest.mark.parametrize(("code", "port"), PORTED)
@pytest.mark.parametrize("deed_suffix", ["", "/", "/deed.en", "/legalcode"])
def test_port_of_an_allowlisted_licence_is_admitted_and_recorded(
    code: str, port: str, deed_suffix: str
) -> None:
    candidate = c.commons_candidate(ported_page(code, port, deed_suffix), CFG)
    assert (candidate.license, candidate.license_port) == (code, port)
    assert candidate.license_url.endswith(f"/{port}{deed_suffix}")
    assert candidate.license_alternatives == []


def test_port_is_admitted_only_when_its_base_licence_is_configured() -> None:
    only_by = CFG.model_copy(update={"accepted_licenses": ["CC-BY-4.0"]})
    with pytest.raises(ToolError, match="license_not_configured"):
        c.commons_candidate(ported_page("CC-BY-SA-3.0", "de"), only_by)


def test_port_collection_end_to_end_records_the_port(tmp_path: Any) -> None:
    client = ReplayClient(records=[ported_page("CC-BY-SA-3.0", "de")])
    report = c.collect(tmp_path, CFG, prompts(), client)
    assert report["total_images"] == 1 and report["rejections"] == []
    manifest = next(iter(c.cached_assets(tmp_path, tmp_path / CFG.output_directory, CFG).values()))
    assert (manifest.license, manifest.license_port) == ("CC-BY-SA-3.0", "de")


@pytest.mark.parametrize(
    ("label", "overrides"),
    [
        # A port beside a version that has none, or a licence that cannot be ported.
        ("port on 4.0", ported_fields("CC-BY-4.0", "de")),
        ("port on 1.0", ported_fields("CC-BY-1.0", "de")),
        ("port on CC0", {"License": "cc0-de"}),
        ("NC port", {**ported_fields("CC-BY-3.0", "de"), "License": "cc-by-nc-3.0-de"}),
        ("ND port", {**ported_fields("CC-BY-3.0", "de"), "License": "cc-by-nd-3.0-de"}),
        ("three letter region", {**ported_fields("CC-BY-3.0", "de"), "License": "cc-by-3.0-deu"}),
        ("digit region", {**ported_fields("CC-BY-3.0", "de"), "License": "cc-by-3.0-d1"}),
        ("empty region", {**ported_fields("CC-BY-3.0", "de"), "License": "cc-by-3.0-"}),
        ("two regions", {**ported_fields("CC-BY-3.0", "de"), "License": "cc-by-3.0-de-at"}),
        (
            "zero-width in region",
            {**ported_fields("CC-BY-3.0", "de"), "License": "cc-by-3.0-d\u200be"},
        ),
        (
            "fullwidth region",
            {**ported_fields("CC-BY-3.0", "de"), "License": "cc-by-3.0-\uff44\uff45"},
        ),
        # Port in the machine name but another port, or none, in the other fields.
        (
            "deed names another port",
            {
                **ported_fields("CC-BY-3.0", "de"),
                "LicenseUrl": ported_fields("CC-BY-3.0", "fr")["LicenseUrl"],
            },
        ),
        (
            "deed international",
            {
                **ported_fields("CC-BY-3.0", "de"),
                "LicenseUrl": documented("CC-BY-3.0")["LicenseUrl"],
            },
        ),
        (
            "short name another port",
            {**ported_fields("CC-BY-3.0", "de"), "LicenseShortName": "CC BY 3.0 fr"},
        ),
        (
            "short name international",
            {**ported_fields("CC-BY-3.0", "de"), "LicenseShortName": "CC BY 3.0"},
        ),
        (
            "usage terms another port",
            {
                **ported_fields("CC-BY-3.0", "de"),
                "UsageTerms": "Creative Commons Attribution 3.0 fr",
            },
        ),
        (
            "usage terms another version",
            {
                **ported_fields("CC-BY-3.0", "de"),
                "UsageTerms": "Creative Commons Attribution 2.5 de",
            },
        ),
        (
            "usage terms another licence",
            {
                **ported_fields("CC-BY-3.0", "de"),
                "UsageTerms": "Creative Commons Attribution-ShareAlike 3.0 de",
            },
        ),
    ],
)
def test_port_refused_shapes(label: str, overrides: dict[str, str]) -> None:
    assert not admits(set_fields(documented_page("CC-BY-3.0"), **overrides)), label


def test_international_licence_with_a_ported_deed_is_refused() -> None:
    page = set_fields(
        documented_page("CC-BY-SA-3.0"),
        LicenseUrl=ported_fields("CC-BY-SA-3.0", "de")["LicenseUrl"],
    )
    assert not admits(page)


def test_port_claim_in_free_text_names_the_files_own_licence_and_version() -> None:
    own = ported_page("CC-BY-SA-3.0", "de")
    set_fields(own, ImageDescription="Photo, CC BY-SA 3.0 de")
    assert admits(own)
    for text in ("Photo, CC BY-SA 2.5", "Photo, CC BY 3.0", "Photo, CC BY-NC-SA 3.0 de"):
        sibling = ported_page("CC-BY-SA-3.0", "de")
        set_fields(sibling, ImageDescription=text)
        assert not admits(sibling), text


def test_known_residual_a_free_text_port_is_not_compared_with_the_rights_port() -> None:
    # Pinned residual (reported in the task file): after the own "CC BY-SA 3.0" mention is
    # removed, a trailing two-letter region cannot be told from a word ("by", "in", "de"), so a
    # description naming another port of the same allowlisted licence and version is not
    # refused. The rights fields decide the recorded port.
    page = ported_page("CC-BY-SA-3.0", "de")
    set_fields(page, ImageDescription="Photo, CC BY-SA 3.0 fr")
    assert c.commons_candidate(page, CFG).license_port == "de"


def test_port_category_matches_the_files_own_port_only() -> None:
    page = ported_page("CC-BY-SA-3.0", "de")
    page["categories"] = [{"title": "Category:CC-BY-SA-3.0-de"}]
    assert admits(page)
    page["categories"] = [{"title": "Category:CC-BY-SA-3.0-fr"}]
    assert not admits(page)
    page["categories"] = [{"title": "Category:CC-BY-NC-SA-3.0-de"}]
    assert not admits(page)


def test_openverse_has_no_ports() -> None:
    record = openverse_record("CC-BY-SA-3.0")
    record["license_version"] = "3.0-de"
    with pytest.raises(ToolError):
        c.openverse_candidate(record, CFG)
    record = openverse_record("CC-BY-SA-3.0")
    record["license_url"] = "https://creativecommons.org/licenses/by-sa/3.0/de/"
    with pytest.raises(ToolError):
        c.openverse_candidate(record, CFG)


# ---------------------------------------------------------------------------------------------
# R-204: one licence spelled differently across the rights fields.
# ---------------------------------------------------------------------------------------------

SPELLINGS = {
    "CC-BY-4.0": {
        "LicenseShortName": [
            "CC BY 4.0",
            "cc by 4.0",
            "CC-BY-4.0",
            "CC BY-4.0",
            "Attribution 4.0 International",
        ],
        "UsageTerms": [
            "Creative Commons Attribution 4.0",
            "Creative Commons Attribution 4.0 International",
            "creative commons attribution 4.0 international",
            "CC BY 4.0",
            "Attribution 4.0 International",
        ],
    },
    "CC-BY-SA-3.0": {
        "LicenseShortName": [
            "CC BY-SA 3.0",
            "CC-BY-SA-3.0",
            "cc by sa 3.0",
            "Attribution-ShareAlike 3.0 Unported",
        ],
        "UsageTerms": [
            "Creative Commons Attribution-Share Alike 3.0",
            "Creative Commons Attribution-ShareAlike 3.0 Unported",
            "Creative Commons Attribution Share Alike 3.0 Unported",
            "CC BY-SA 3.0",
        ],
    },
    "CC0-1.0": {
        "LicenseShortName": ["CC0", "cc0", "CC0 1.0", "CC0 1.0 Universal"],
        "UsageTerms": [
            "Creative Commons Zero, Public Domain Dedication",
            "Creative Commons Zero",
            "Creative Commons Zero, Public Domain Dedication 1.0",
            "creative commons zero, public domain dedication",
            "CC0 1.0 Universal",
        ],
    },
}


@pytest.mark.parametrize(
    ("code", "field", "text"),
    [
        (code, field, text)
        for code, fields in SPELLINGS.items()
        for field, texts in fields.items()
        for text in texts
    ],
)
def test_spellings_of_the_same_licence_are_admitted(code: str, field: str, text: str) -> None:
    assert (
        c.commons_candidate(set_fields(documented_page(code), **{field: text}), CFG).license == code
    )


@pytest.mark.parametrize("machine", ["CC-BY-4.0", " cc-by-4.0 ", "Cc-By-4.0"])
def test_machine_name_case_and_edge_spaces_are_a_spelling(machine: str) -> None:
    assert c.commons_candidate(set_fields(documented_page("CC-BY-4.0"), License=machine), CFG)


@pytest.mark.parametrize(
    ("code", "field", "text"),
    [
        # A different licence, version or an extra word is not a spelling.
        ("CC-BY-4.0", "LicenseShortName", "CC BY-SA 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY 3.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY-NC 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY-ND 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY-NC-SA 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY 4.0 license"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY 4.0 or later"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY 4.0 / GFDL"),
        ("CC-BY-4.0", "LicenseShortName", "Not CC BY 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "No CC BY 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY 4.0 (no commercial use)"),
        ("CC-BY-4.0", "LicenseShortName", ""),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons Attribution-NonCommercial 4.0 International"),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons Attribution-NoDerivatives 4.0 International"),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons Attribution-ShareAlike 4.0 International"),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons Attribution 3.0 Unported"),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons Attribution 4.0 International and 3.0"),
        (
            "CC-BY-4.0",
            "UsageTerms",
            "Creative Commons Attribution 4.0 International, all rights reserved",
        ),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons Attribution 4.0 Germany"),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons Attribution 4.0 International NC"),
        ("CC-BY-4.0", "UsageTerms", "Public domain"),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons CC0 Waiver"),
        ("CC-BY-SA-3.0", "UsageTerms", "Creative Commons Attribution 3.0 Unported"),
        ("CC-BY-SA-3.0", "UsageTerms", "Creative Commons Attribution-ShareAlike 2.5 Generic"),
        (
            "CC0-1.0",
            "UsageTerms",
            "Creative Commons Zero, Public Domain Dedication, no commercial use",
        ),
        ("CC0-1.0", "UsageTerms", "CC BY 4.0"),
        ("CC0-1.0", "LicenseShortName", "CC0 2.0"),
        # Unicode confusables, zero-width and fullwidth spellings are never a spelling.
        ("CC-BY-4.0", "LicenseShortName", "\uff23\uff23 BY 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC \u0412Y 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC\u200b BY 4.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY 4\u200b.0"),
        ("CC-BY-4.0", "LicenseShortName", "CC BY \u0664.0"),
        ("CC-BY-4.0", "UsageTerms", "Creative Commons Attribution 4.0\u2060"),
    ],
)
def test_other_licences_and_non_spellings_are_refused(code: str, field: str, text: str) -> None:
    assert not admits(set_fields(documented_page(code), **{field: text})), (field, text)


def test_unicode_whitespace_alone_is_a_spelling() -> None:
    page = set_fields(
        documented_page("CC-BY-4.0"), UsageTerms="Creative Commons Attribution\u00a04.0"
    )
    assert admits(page)


def test_machine_names_with_several_licences_or_versions_stay_refused() -> None:
    # CommonsMetadata never emits these (its parser returns null for multi-version strings), so
    # an API value of this shape is unverifiable and refused, never reduced to one version.
    for machine in (
        "cc-by-sa-3.0,2.5,2.0,1.0",
        "cc-by-sa-3.0 cc-by-4.0",
        "cc-by-3.0|cc-by-sa-3.0",
        "cc-by-4.0, cc0",
        "cc-by-sa-all",
        "cc-by-nc-4.0",
        "cc-by-nd-4.0",
        "cc-by-nc-sa-4.0",
        "gfdl",
        "pd",
        "cc-by-5.0",
        "cc-by-4",
        "",
    ):
        assert not admits(set_fields(documented_page("CC-BY-4.0"), License=machine)), machine


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("Restrictions", "no commercial use"),
        ("Restrictions", "personality"),
        ("Restrictions", "trademarked"),
        ("NonFree", "true"),
        ("NonFree", "True"),
    ],
)
def test_restrictions_and_non_free_stay_refused(key: str, value: str) -> None:
    assert not admits(set_fields(documented_page("CC-BY-4.0"), **{key: value}))


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"LicenseUrl": "https://creativecommons.org/licenses/by-nc/4.0/"}, "license_url_mismatch"),
        ({"LicenseUrl": "https://creativecommons.org/licenses/by/3.0/"}, "license_url_mismatch"),
        ({"LicenseShortName": "CC BY-SA 4.0"}, "license_metadata_mismatch"),
        ({"UsageTerms": "CC BY-SA 4.0"}, "usage_terms_mismatch"),
        ({"Copyrighted": "False"}, "rights_flag_mismatch"),
    ],
)
def test_conflicting_rights_fields_refuse_with_a_precise_reason(
    overrides: dict[str, str], reason: str
) -> None:
    assert str(refusal(set_fields(documented_page("CC-BY-4.0"), **overrides))) == reason


# ---------------------------------------------------------------------------------------------
# R-207: GFDL beside an allowlisted CC licence, only as an explicit alternative.
# ---------------------------------------------------------------------------------------------


def gfdl_page(code: str = "CC-BY-SA-3.0", *categories: str) -> dict[str, Any]:
    page = documented_page(code)
    own = "CC-Zero" if code == "CC0-1.0" else code
    page["categories"] = [{"title": f"Category:{name}"} for name in (own, "GFDL", *categories)]
    return page


@pytest.mark.parametrize("code", ["CC-BY-SA-3.0", "CC-BY-3.0", "CC-BY-SA-2.5", "CC-BY-4.0"])
def test_gfdl_offered_beside_the_selected_cc_licence_is_admitted_and_recorded(code: str) -> None:
    candidate = c.commons_candidate(gfdl_page(code), CFG)
    assert candidate.license == code
    assert candidate.license_alternatives == ["GFDL"]
    assert candidate.license_port is None


def test_gfdl_dual_licence_category_form_is_admitted() -> None:
    # Assumed category spelling, recorded from a Commons mirror; the metadata-only run confirms it.
    page = documented_page("CC-BY-SA-3.0")
    page["categories"] = [
        {"title": "Category:CC-BY-SA-3.0"},
        {
            "title": "Category:Files dual-licensed under CC-BY-SA-3.0 "
            "and GFDL-1.2 and later versions"
        },
    ]
    assert c.commons_candidate(page, CFG).license_alternatives == ["GFDL"]


def test_gfdl_offer_with_a_port() -> None:
    page = ported_page("CC-BY-SA-3.0", "de")
    page["categories"] = [{"title": "Category:CC-BY-SA-3.0-de"}, {"title": "Category:GFDL"}]
    candidate = c.commons_candidate(page, CFG)
    assert (candidate.license_port, candidate.license_alternatives) == ("de", ["GFDL"])


def test_gfdl_offer_collection_records_both(tmp_path: Any) -> None:
    report = c.collect(tmp_path, CFG, prompts(), ReplayClient(records=[gfdl_page()]))
    assert report["total_images"] == 1
    manifest = next(iter(c.cached_assets(tmp_path, tmp_path / CFG.output_directory, CFG).values()))
    assert manifest.license == "CC-BY-SA-3.0" and manifest.license_alternatives == ["GFDL"]


def test_gfdl_cannot_be_the_selected_licence() -> None:
    for machine in ("gfdl", "gfdl-1.2", "cc-by-sa-3.0,gfdl"):
        page = gfdl_page()
        set_fields(page, License=machine)
        assert not admits(page), machine
    with pytest.raises(ToolError):
        c.license_identity("GFDL", "https://www.gnu.org/licenses/fdl-1.3.html")


@pytest.mark.parametrize(
    "categories",
    [
        # GFDL beside no CC licence category of the selected licence: not an explicit offer.
        ["GFDL"],
        ["CC-BY-SA-2.5", "GFDL"],
        ["CC-BY-4.0", "GFDL"],
        # Other GFDL-family categories are not the exact offer category.
        ["CC-BY-SA-3.0", "GFDL", "GFDL-with-disclaimers"],
        ["CC-BY-SA-3.0", "GFDL-1.2-only"],
        ["CC-BY-SA-3.0", "GFDL-self"],
        ["CC-BY-SA-3.0", "GFDL", "GFDL licensed"],
        ["CC-BY-SA-3.0", "Files dual-licensed under CC-BY-SA-3.0 and GFDL-1.3"],
        ["CC-BY-SA-3.0", "Files dual-licensed under CC-BY-SA-2.5 and GFDL-1.2 and later versions"],
        # A non-allowlisted licence beside the pair.
        ["CC-BY-SA-3.0", "GFDL", "CC-BY-NC-3.0"],
        ["CC-BY-SA-3.0", "GFDL", "GPL"],
        ["CC-BY-SA-3.0", "GFDL", "PD-self"],
        # Spelled with confusable, zero-width or fullwidth characters.
        ["CC-BY-SA-3.0", "GFD\u04c0"],
        ["CC-BY-SA-3.0", "G\u200bFDL"],
        ["CC-BY-SA-3.0", "\uff27\uff26\uff24\uff2c"],
        ["CC-BY-SA-3.0", "GFDL\u2060"],
    ],
)
def test_gfdl_nearby_refused_shapes(categories: list[str]) -> None:
    page = documented_page("CC-BY-SA-3.0")
    page["categories"] = [{"title": f"Category:{name}"} for name in categories]
    assert not admits(page), categories


@pytest.mark.parametrize(
    "field",
    [
        "ImageDescription",
        "ObjectName",
        "Credit",
        "Artist",
        "Permission",
        "UsageTerms",
        "LicenseShortName",
    ],
)
def test_gfdl_in_any_other_field_still_refuses(field: str) -> None:
    page = gfdl_page()
    set_fields(page, **{field: "Dual licensed under CC BY-SA 3.0 and GFDL"})
    assert not admits(page), field


def test_gfdl_in_the_hidden_categories_extmetadata_matches_the_category_rule() -> None:
    page = gfdl_page()
    set_fields(page, Categories="CC-BY-SA-3.0|GFDL|Basenji dogs")
    assert admits(page)
    set_fields(page, Categories="CC-BY-SA-3.0|GFDL|GFDL-with-disclaimers")
    assert not admits(page)


def test_gfdl_offer_does_not_hide_a_second_restriction() -> None:
    page = gfdl_page()
    set_fields(page, ImageDescription="NC CC BY-SA 3.0")
    assert not admits(page)
    page = gfdl_page()
    set_fields(page, Restrictions="no commercial use")
    assert not admits(page)


def test_gfdl_negation_forms_refuse() -> None:
    for text in ("not GFDL", "no GFDL", "GFDL only", "GFDL-only", "without GFDL"):
        page = gfdl_page()
        set_fields(page, ImageDescription=text)
        assert not admits(page), text


# ---------------------------------------------------------------------------------------------
# R-209: Permission boilerplate (licence pointer, VRT ticket) and DeletionReason.
# ---------------------------------------------------------------------------------------------

VRT = (
    "This correspondence has been reviewed by a Volunteer Response Team (VRT) member and stored "
    "in our permission archive. The correspondence is available to trusted volunteers as ticket "
    "#2024010112345678."
)
ACCEPTED_PERMISSIONS = [
    "See below.",
    "see below",
    "See the below",
    "See licensing below",
    "See license below",
    "See the license section.",
    "See licence section",
    "<p>See below.</p>",
    '<div class="permission">See <b>below</b>.</div>',
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome">See licensing below</a>',
    '<a href="https://commons.wikimedia.org/wiki/Commons:Welcome" class="extiw" rel="nofollow">'
    "See below</a>",
    '<span lang="en" dir="ltr" id="perm-1">See below.</span>',
    VRT,
    f"<p>{VRT}</p>",
    VRT.replace("ticket #", "ticket#"),
    VRT.replace(
        "ticket #2024010112345678.",
        'ticket <a href="//ticket.wikimedia.org/otrs/index.pl?Action=AgentTicketZoom&amp;'
        'TicketNumber=2024010112345678">#2024010112345678</a>.',
    ),
    "  See below.  ",
    "See\n below.",
    "",
]


@pytest.mark.parametrize("permission", ACCEPTED_PERMISSIONS)
@pytest.mark.parametrize("code", ["CC-BY-4.0", "CC-BY-SA-3.0", "CC0-1.0"])
def test_permission_boilerplate_is_admitted_when_every_licence_field_agrees(
    code: str, permission: str
) -> None:
    page = set_fields(documented_page(code), Permission=permission)
    assert c.commons_candidate(page, CFG).license == code


def test_permission_boilerplate_with_a_port_and_a_gfdl_offer() -> None:
    page = ported_page("CC-BY-SA-3.0", "de", Permission=VRT)
    page["categories"] = [{"title": "Category:CC-BY-SA-3.0-de"}, {"title": "Category:GFDL"}]
    candidate = c.commons_candidate(page, CFG)
    assert (candidate.license_port, candidate.license_alternatives) == ("de", ["GFDL"])


REFUSED_PERMISSIONS = [
    # Any other text.
    "Own work",
    "Permission granted by the author",
    "Permission granted for use on Wikipedia only",
    "OTRS permission pending",
    "Released under GPL",
    "See below. Not for commercial use.",
    "See below. CC BY-NC 4.0",
    "See below, GFDL",
    "See below and CC BY 3.0",
    "Do not see below",
    "Never see below.",
    "See above.",
    "See below for restrictions on commercial use",
    "see licensing below, no derivatives",
    "See below.\n\nAll rights reserved.",
    # A VRT sentence with other words, another sentence or a wrong ticket shape.
    VRT + " Not for commercial use.",
    VRT.replace("trusted volunteers", "everyone"),
    VRT.replace("2024010112345678", "123"),
    VRT.replace("2024010112345678", "20240101123456ab"),
    "This correspondence has been reviewed by a volunteer for commercial use only "
    "#2024010112345678.",
    # Markup the audit cannot account for.
    "<!-- CC BY-NC -->See below.",
    "<script>alert(1)</script>See below.",
    "<style>x{}</style>See below.",
    '<img src="x" alt="NC">See below.',
    '<a href="javascript:alert(1)">See below</a>',
    '<a href="https://evil.example/">See below</a>',
    '<a href="//commons.wikimedia.org.evil.example/wiki/X">See below</a>',
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome" onclick="x()">See below</a>',
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome" title="CC BY-NC 4.0">See below</a>',
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome" title="NC">See below</a>',
    # A tooltip is human text the audit cannot account for, whatever it says.
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome" title="Welcome">See below</a>',
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome" title="Reuse needs consent">'
    "See below</a>",
    '<span class="Reuse needs consent! now">See below.</span>',
    '<span lang="english">See below.</span>',
    '<span dir="auto">See below.</span>',
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome" href="//evil.example/">See below</a>',
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome" class="nc">See below</a>',
    '<a href="//commons.wikimedia.org/wiki/Commons:Welcome" title="\u200bGFDL">See below</a>',
    "<!DOCTYPE html>See below.",
    "<?php echo 1; ?>See below.",
    "See below.<br/>NC",
    # Unicode forms: zero-width, confusables, fullwidth, bidi, entity-encoded.
    "See\u200b below.",
    "See below\u2060.",
    "S\u0435e below.",
    "\uff33ee below.",
    "See below.\u202e",
    "See below&#8203;.",
    "See &lt;b&gt;below&lt;/b&gt;.",
    "See below.&nbsp;NC",
    "See below\u00a9",
    # Oversize.
    "See below." + " " * 5000,
]


@pytest.mark.parametrize("permission", REFUSED_PERMISSIONS)
def test_other_permission_text_stays_refused(permission: str) -> None:
    page = set_fields(documented_page("CC-BY-4.0"), Permission=permission)
    error = refusal(page)
    assert isinstance(error, ToolError)


@pytest.mark.parametrize("permission", ["Own work", "NC", "All rights reserved", "<!-- x -->"])
def test_refused_permission_names_its_decision_site(permission: str) -> None:
    error = refusal(set_fields(documented_page("CC-BY-4.0"), Permission=permission))
    assert isinstance(error, c.RefusalError) and error.site == "permission"
    assert error.excerpt == permission[: c.EVIDENCE_TEXT]


def test_permission_boilerplate_does_not_excuse_a_different_licence_field() -> None:
    for overrides in (
        {"LicenseShortName": "CC BY-NC 4.0"},
        {"UsageTerms": "Creative Commons Attribution-NonCommercial 4.0"},
        {"LicenseUrl": "https://creativecommons.org/licenses/by-nc/4.0/"},
        {"License": "cc-by-nc-4.0"},
        {"Restrictions": "no commercial use"},
        {"NonFree": "true"},
    ):
        page = set_fields(documented_page("CC-BY-4.0"), Permission=VRT, **overrides)
        assert not admits(page), overrides


@pytest.mark.parametrize("deletion", ["Copyright violation", "See below.", VRT, "x", " "])
def test_any_deletion_reason_refuses(deletion: str) -> None:
    error = refusal(set_fields(documented_page("CC-BY-4.0"), DeletionReason=deletion))
    assert isinstance(error, c.RefusalError) and error.site == "deletion_reason"


def test_empty_deletion_reason_is_admitted() -> None:
    assert admits(set_fields(documented_page("CC-BY-4.0"), DeletionReason=""))


def test_permission_audit_is_not_an_allowlist_of_the_licence_pointer_words() -> None:
    # Boilerplate is exact: the pointer words may not be extended, reordered or negated.
    for text in (
        "See below to",
        "See also below",
        "Below",
        "see",
        "See licensing",
        "See the below section",
    ):
        assert not c.permission_is_boilerplate(text, "CC-BY-4.0", None), text


# ---------------------------------------------------------------------------------------------
# a7 residuals folded in: bracket rule, circled zeros, look-alike version digits.
# ---------------------------------------------------------------------------------------------

OWN = {"CC-BY-4.0": "CC BY 4.0", "CC-BY-SA-4.0": "CC BY-SA 4.0", "CC0-1.0": "CC0"}


def commons_text_admitted(code: str, text: str) -> bool:
    return admits(set_fields(documented_page(code), ImageDescription="Basenji. " + text))


def openverse_text_admitted(code: str, text: str) -> bool:
    record = openverse_record(code)
    record["title"] = "Basenji " + text
    try:
        c.openverse_candidate(record, CFG)
    except ToolError:
        return False
    return True


def refused_everywhere(code: str, form: str) -> bool:
    return not commons_text_admitted(code, form) and not openverse_text_admitted(code, form)


@pytest.mark.parametrize("code", sorted(OWN))
@pytest.mark.parametrize("zero", [0x24EA, 0x24FF, 0x1F10B, 0x1F10C])
def test_circled_and_squared_zeros_refuse(code: str, zero: int) -> None:
    assert c.is_licence_sign(chr(zero))
    assert refused_everywhere(code, f"CC{chr(zero)}")
    assert refused_everywhere(code, f"{OWN[code]} {chr(zero)}")
    assert refused_everywhere(code, f"CC {chr(zero)} 1.0")


@pytest.mark.parametrize("code", sorted(OWN))
@pytest.mark.parametrize("number", [0x2460, 0x2469, 0x2474, 0x24F5])
def test_circled_non_zero_numbers_are_still_ordinary(code: str, number: int) -> None:
    import unicodedata

    assert unicodedata.category(chr(number)) == "No" and unicodedata.numeric(chr(number)) != 0
    assert not c.is_licence_sign(chr(number))
    assert commons_text_admitted(code, f"Basenji {chr(number)}")


@pytest.mark.parametrize(
    ("digits", "label"),
    [
        ("\u0664.\u0660", "Arabic-Indic 4.0"),
        ("\u06f4.\u06f0", "Extended Arabic-Indic 4.0"),
        ("\u0968.\u0966", "Devanagari 2.0"),
        ("\uff14.\uff10", "fullwidth 4.0"),
        ("\u2779.0", "dingbat negative circled 4"),
        ("\u2463.0", "circled 4"),
        ("\U0001d7d0.0", "mathematical bold 2"),
        ("\U0001fbf4.0", "segmented 4"),
        ("\u13ce.0", "Cherokee 4"),
    ],
)
def test_lookalike_version_digits_are_read_as_the_version_they_render(
    digits: str, label: str
) -> None:
    # The image is CC BY 3.0 (own text "CC BY 3.0"); the other text names a version that is
    # written in non-ASCII digits. Folded to ASCII it is a foreign version and refuses.
    own = "CC-BY-3.0"
    assert not commons_text_admitted(own, f"CC BY {digits}"), label
    assert not openverse_text_admitted(own, f"CC BY {digits}"), label
    # The same digits in a bare version number refuse too.
    assert not commons_text_admitted(own, f"version {digits}"), label


def test_lookalike_digits_of_the_files_own_version_are_its_own_mention() -> None:
    assert commons_text_admitted("CC-BY-4.0", "CC BY \u0664.\u0660")
    assert commons_text_admitted("CC-BY-4.0", "CC BY \uff14.\uff10")


@pytest.mark.parametrize("code", sorted(OWN))
@pytest.mark.parametrize("letter", ["c", "C", "\u0254", "\u2184"])
@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("\ufd3e", "\ufd3f"),
        ("\ufd3f", "\ufd3e"),
        ("(", "\ufd3f"),
        ("\ufd3e", ")"),
        ("\u2768", "\u2768"),
        ("\u2769", "\u2768"),
        ("\u00bb", "\u00ab"),
        ("\u00ab", "\u00ab"),
        ("[", "["),
        ("\u201c", "\u201d"),
        ("\u2018", "\u2019"),
        ("\u2039", "\u203a"),
        (")", "("),
        ("}", "{"),
    ],
)
def test_any_bracket_category_on_either_side_of_a_c_is_a_copyright_sign(
    code: str, letter: str, left: str, right: str
) -> None:
    assert refused_everywhere(code, f"{left}{letter}{right}")
    assert refused_everywhere(code, f"{left} {letter} {right}")


def test_the_bracket_class_has_every_bracket_category_and_nothing_else() -> None:
    import unicodedata

    expected = {
        chr(cp)
        for cp in range(0x20000)
        if unicodedata.category(chr(cp)) in {"Ps", "Pe", "Pi", "Pf"}
    }
    members = {
        chr(cp) for cp in range(0x20000) if re.fullmatch(f"[{c.BRACKETS}]", chr(cp)) is not None
    }
    assert members == expected and {"\ufd3e", "\ufd3f"} <= members


def test_c_without_brackets_or_with_extra_letters_is_not_a_sign() -> None:
    for text in (
        "Basenji c",
        "Basenji (cats)",
        "Basenji [abc]",
        "Basenji (c",
        "Basenji c)",
        "(c-c)",
    ):
        assert commons_text_admitted("CC-BY-4.0", text), text


# ---------------------------------------------------------------------------------------------
# Hypothesis properties (ci and explore profiles): the normaliser and the admission invariant.
# ---------------------------------------------------------------------------------------------

IDENTITIES = [
    ("CC-BY-4.0", None),
    ("CC-BY-SA-4.0", None),
    ("CC0-1.0", None),
    ("CC-BY-3.0", None),
    ("CC-BY-SA-3.0", None),
    ("CC-BY-2.5", None),
    ("CC-BY-SA-2.0", None),
    ("CC-BY-1.0", None),
    ("CC-BY-3.0", "de"),
    ("CC-BY-SA-3.0", "de"),
    ("CC-BY-SA-3.0", "fr"),
    ("CC-BY-SA-2.5", "scotland"),
    ("CC-BY-2.0", "uk"),
]


def identity_fields(code: str, port: str | None) -> dict[str, str]:
    return ported_fields(code, port) if port else documented(code)


def identity_page(
    license_id: tuple[str, str | None],
    short: tuple[str, str | None],
    terms: tuple[str, str | None],
    deed: tuple[str, str | None],
) -> dict[str, Any]:
    fields = identity_fields(*license_id)
    return set_fields(
        documented_page(license_id[0]),
        **{
            "License": fields["License"] if license_id[1] else documented(license_id[0])["License"],
            "LicenseShortName": identity_fields(*short)["LicenseShortName"],
            "UsageTerms": identity_fields(*terms)["UsageTerms"],
            "LicenseUrl": identity_fields(*deed)["LicenseUrl"],
        },
    )


@given(*[st.sampled_from(IDENTITIES)] * 4)
def test_property_rights_fields_are_admitted_only_when_they_name_one_licence(
    license_id: Any, short: Any, terms: Any, deed: Any
) -> None:
    # Flags follow the machine licence, so only the four licence fields can disagree.
    page = identity_page(license_id, short, terms, deed)
    same = license_id == short == terms == deed
    assert admits(page) is same


def spelling_noise() -> st.SearchStrategy[str]:
    alphabet = string.ascii_letters + string.digits + " .,-_/()"
    return st.text(alphabet=alphabet + "\u200b\u2060\ufeff\u00a0\u0664\u0430", max_size=6)


@given(
    st.sampled_from(IDENTITIES),
    st.sampled_from(IDENTITIES),
    spelling_noise(),
    st.integers(0, 80),
    st.booleans(),
)
def test_property_a_spelling_is_admitted_only_for_the_licence_it_renders(
    named: Any, fielded: Any, noise: str, position: int, delete: bool
) -> None:
    # Edit a documented spelling of one licence; if the edited text still names licence
    # `fielded`, an independent oracle must agree on version, share-alike and region.
    base = identity_fields(*named)["UsageTerms"]
    index = position % (len(base) + 1)
    edited = base[:index] + ("" if delete else noise) + base[index + (1 if delete else 0) :]
    code, port = fielded
    if code == "CC0-1.0" or not c.names_licence(code, port, edited):
        return
    # Unicode whitespace separates words (it is dropped); every other character is ASCII.
    assert "".join(edited.split()).isascii()
    squashed = re.sub(r"[\s_,\-]+", "", edited.lower())
    family, version = code.rsplit("-", 1)
    assert re.findall(r"[0-9]+(?:\.[0-9]+)?", squashed) == [version]
    # The region word "scotland" contains "nd"; the element check is on the name without it.
    elements = squashed.removesuffix(port) if port else squashed
    assert "nc" not in elements and "nd" not in elements and "deriv" not in elements
    assert ("bysa" in squashed or "sharealike" in squashed) == (family == "CC-BY-SA")
    if port:
        assert squashed.endswith(port)


@pytest.mark.parametrize("first", IDENTITIES)
@pytest.mark.parametrize("second", IDENTITIES)
def test_name_forms_of_distinct_licences_never_overlap(first: Any, second: Any) -> None:
    if first == second:
        return
    assert c.name_forms(*first).isdisjoint(c.name_forms(*second))


FOREIGN_MARKERS = [
    "NC",
    "ND",
    "CC BY-NC 4.0",
    "CC BY-ND 3.0",
    "CC BY-NC-SA 2.0",
    "CC BY-SA 2.5",
    "CC BY 1.0",
    "CC0",
    "GPL",
    "LGPL",
    "GFDL",
    "public domain",
    "All rights reserved",
    "non-commercial",
    "noncommercial use only",
    "no derivatives",
    "https://creativecommons.org/licenses/by-nc/4.0/",
    "https://creativecommons.org/licenses/by-nd/2.0/",
    "\u00a9",
    "(c)",
]
ZERO_WIDTH = ["\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u00ad"]


def disguise(marker: str, mode: int, spacer: str) -> str:
    if mode == 0:
        return marker
    if mode == 1:
        return spacer.join(marker)
    if mode == 2:
        return f"<b>{marker}</b>"
    if mode == 3:
        return f'<span title="{marker}">x</span>'
    if mode == 4:
        return f"<!-- {marker} -->"
    if mode == 5:
        return "".join(f"&#{ord(ch)};" for ch in marker)
    if mode == 6:
        return marker.upper()
    return marker.lower()


FIELDS = [
    "ImageDescription",
    "ObjectName",
    "Credit",
    "Artist",
    "Categories",
    "DateTimeOriginal",
    "Make",
]


@given(
    st.sampled_from(sorted(OWN)),
    st.sampled_from(FOREIGN_MARKERS),
    st.integers(0, 7),
    st.sampled_from(ZERO_WIDTH),
    st.sampled_from(FIELDS),
    st.booleans(),
)
def test_property_a_foreign_licence_or_restriction_is_never_admitted(
    code: str, marker: str, mode: int, spacer: str, field: str, own_beside: bool
) -> None:
    # Skip the file's own licence when the marker is exactly its own name ("CC0" on a CC0 file).
    if marker == "CC0" and code == "CC0-1.0":
        return
    text = disguise(marker, mode, spacer)
    if own_beside:
        text = f"{OWN[code]} {text}"
    page = documented_page(code)
    if field == "Categories":
        page["categories"].append({"title": "Category:" + text})
    else:
        set_fields(page, **{field: text})
    assert not admits(page), (code, field, text)


@given(
    st.sampled_from(sorted(OWN)),
    st.sampled_from(["Permission", "DeletionReason", "Restrictions"]),
    st.text(min_size=1, max_size=40),
)
def test_property_unaccounted_rights_text_is_never_admitted(
    code: str, field: str, text: str
) -> None:
    # Only the two boilerplate shapes may stand in Permission; DeletionReason and Restrictions
    # must stay empty, whatever the text.
    page = set_fields(documented_page(code), **{field: text})
    if field == "Permission" and c.permission_is_boilerplate(text, code, None):
        return
    assert not admits(page)
