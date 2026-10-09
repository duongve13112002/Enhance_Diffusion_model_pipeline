"""R3-COLLECTOR-YIELD a3: the English "by" (R-204), licence-template Permission (R-209), the
decision 226 licence list (R-179), duplicate admitted URLs, Commons upload URLs and the new
refusal evidence. Synthetic API replay and labelled doubles only; no network.

Provenance of the fixtures. The heads of the three template shapes below are verbatim from the
2026-10-09 live metadata report (it cut every Permission value at 300 characters); the tails are
SYNTHETIC (the sentences reconstructed from the CC deed text, an assumption the next live report
must confirm) and are labelled as such. The upload URLs carry the query observed on the report.
"""

from __future__ import annotations

import json
import re
import socket
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import assume, given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_r3_e2e_a4 import all_licences, documented, documented_page
from test_r3_e2e_a5 import (
    NEUTRAL_SEPARATORS,
    NEUTRAL_WORDS,
    commons_admits,
    openverse_admits,
    openverse_record,
    own_forms,
)
from test_r3_e2e_collector import EXAMPLE, ReplayClient, commons, config, png, prompts
from test_r3_e2e_yield import (
    ORIGINAL,
    REPORT,
    RenditionClient,
    oversize,
    sized_png,
)
from test_r3_e2e_yield_licences import set_fields

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import LICENSES, EvaluationConfig, ToolError

CFG = all_licences()
# User decision 226 (2026-10-09): CC0 and CC BY / CC BY-SA 2.0, 2.5, 3.0 and 4.0.
DECISION_226 = [
    "CC0-1.0",
    "CC-BY-2.0",
    "CC-BY-2.5",
    "CC-BY-3.0",
    "CC-BY-4.0",
    "CC-BY-SA-2.0",
    "CC-BY-SA-2.5",
    "CC-BY-SA-3.0",
    "CC-BY-SA-4.0",
]


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in a3 tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


# ---------------------------------------------------------------------------------------------
# Item 1: a bare English "by" is not a licence element run (153 refusals of the live report).
# ---------------------------------------------------------------------------------------------

SITES = ["description", "object_name", "artist", "credit", "attribution", "category", "title"]
OPENVERSE_SITES = ["title", "creator", "tag"]


def commons_text_admits(code: str, site: str, text: str) -> bool:
    fields = {
        "description": "ImageDescription",
        "object_name": "ObjectName",
        "artist": "Artist",
        "credit": "Credit",
        "attribution": "Attribution",
    }
    if site in fields:
        return commons_admits(code, text, fields[site])
    page = documented_page(code)
    if site == "category":
        page["categories"] = [{"title": "Category:Basenji dogs"}, {"title": f"Category:{text}"}]
    else:
        page["title"] = f"File:{text}.jpg"
    try:
        return c.commons_candidate(page, CFG).license == code
    except ToolError:
        return False


def openverse_text_admits(code: str, site: str, text: str) -> bool:
    if site in {"title", "creator"}:
        return openverse_admits(code, text, site)
    record = openverse_record(code)
    record["tags"] = [{"name": text, "accuracy": None, "unstable__provider": "wikimedia"}]
    try:
        return c.openverse_candidate(record, CFG).license == code
    except ToolError:
        return False


# Every sentence here is English prose a Commons title, description or credit really contains.
BY_PROSE = [
    "Photo by Ann Smith",
    "Photographs by Ann",
    "Painting by Rembrandt van Rijn",
    "Taken by the author",
    "Uploaded by Ann",
    "by Ann",
    "Photo by",
    "By",
    "Sand dunes; stand by",
    "transferred from en.wikipedia by Ann",
    "Photo BY Ann",
    "Photo by: Ann",
    "(by Ann)",
    "Photo_by_Ann",
    "Photo-by-Ann",
    # A small-capital spelling folds to the same word and is the same preposition.
    chr(0x0299) + chr(0x028F) + " Ann",
]


@pytest.mark.parametrize("code", DECISION_226)
@pytest.mark.parametrize("site", SITES)
@pytest.mark.parametrize("text", BY_PROSE)
def test_the_english_by_is_admitted_at_every_commons_scan_site(
    code: str, site: str, text: str
) -> None:
    assert commons_text_admits(code, site, text), (site, text)


@pytest.mark.parametrize("code", DECISION_226)
@pytest.mark.parametrize("site", OPENVERSE_SITES)
@pytest.mark.parametrize("text", BY_PROSE)
def test_the_english_by_is_admitted_at_every_openverse_scan_site(
    code: str, site: str, text: str
) -> None:
    assert openverse_text_admits(code, site, text), (site, text)


# The neighbours of "by" that still name a licence element or a version: all refused.
BY_NEIGHBOURS = [
    "Photo by NC",
    "Photo by ND",
    "Photo by nc",
    "by-nc",
    "BY-NC 2.0",
    "CC BY-NC 2.0",
    "Photo by CC BY-NC",
    "BY-ND",
    "by nd",
    "by-sa",
    "BY SA",
    "BYNC",
    "BYSA",
    "by4",
    "by2.5",
    "by 4.0",
    "by 2.0",
    "Photo by Ann 4.0",
    "CC Photo by Ann",
    "Photo by Ann CC0",
    "Photo by Ann, CC BY-NC-SA 3.0",
    "by NC 4.0",
    "by Attribution",
    "by NonCommercial",
    "by licence",
    "by GFDL",
    "by public domain",
]


@pytest.mark.parametrize("code", DECISION_226)
@pytest.mark.parametrize("site", SITES)
@pytest.mark.parametrize("text", BY_NEIGHBOURS)
def test_by_beside_an_element_or_a_version_is_still_refused(
    code: str, site: str, text: str
) -> None:
    if text == "Photo by Ann CC0" and code == "CC0-1.0":
        return  # The image's own CC0 mention.
    assert not commons_text_admits(code, site, text), (site, text)
    assert not openverse_text_admits(code, "title", text), text


# Sibling residuals (recorded in the task file): other element codes still refuse on their own,
# so plain prose that happens to spell one stays an over-refusal. Pinned so a change is seen.
SIBLING_RESIDUALS = ["sa", "SA", "nd", "ND", "nc", "NC", "zero", "2nd place", "cc", "pd"]


@pytest.mark.parametrize("code", DECISION_226)
@pytest.mark.parametrize("text", SIBLING_RESIDUALS)
def test_other_element_words_stay_refused(code: str, text: str) -> None:
    assert not commons_admits(code, "Basenji " + text), text


NEUTRAL_AROUND_BY = [*NEUTRAL_WORDS, "by", "By", "BY", "taken", "photo"]
FOREIGN_NEXT_TO_BY = [
    "NC",
    "ND",
    "BY-NC",
    "CC BY-NC 4.0",
    "CC BY-ND 2.0",
    "Creative Commons Attribution-NonCommercial",
    "by4",
    "GFDL",
    "all rights reserved",
]


@given(
    st.sampled_from(DECISION_226),
    st.data(),
    st.lists(st.sampled_from(NEUTRAL_AROUND_BY), max_size=6),
    st.integers(min_value=0, max_value=6),
    st.lists(st.sampled_from(NEUTRAL_SEPARATORS), min_size=8, max_size=8),
)
def test_property_by_and_neutral_words_around_the_own_licence_are_admitted(
    code: str, data: st.DataObject, words: list[str], position: int, separators: list[str]
) -> None:
    pieces = list(words)
    pieces.insert(min(position, len(pieces)), data.draw(st.sampled_from(own_forms(code))))
    text = pieces[0] + "".join(s + p for s, p in zip(separators, pieces[1:], strict=False))
    assert commons_admits(code, text), text
    assert openverse_admits(code, text), text


@given(
    st.sampled_from(DECISION_226),
    st.sampled_from(FOREIGN_NEXT_TO_BY),
    st.lists(st.sampled_from(NEUTRAL_AROUND_BY), max_size=5),
    st.integers(min_value=0, max_value=5),
    st.lists(st.sampled_from(NEUTRAL_SEPARATORS), min_size=8, max_size=8),
)
def test_property_a_foreign_claim_beside_by_is_never_admitted(
    code: str, claim: str, words: list[str], position: int, separators: list[str]
) -> None:
    pieces = [*words, "by"]
    pieces.insert(min(position, len(pieces)), claim)
    text = pieces[0] + "".join(s + p for s, p in zip(separators, pieces[1:], strict=False))
    assert not commons_admits(code, text), text
    assert not openverse_admits(code, text), text


# ---------------------------------------------------------------------------------------------
# Item 3: the decision 226 licence list is admitted only when it is configured.
# ---------------------------------------------------------------------------------------------


def test_the_example_profile_lists_exactly_decision_226() -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    listed = raw["collector"]["accepted_licenses"]
    assert listed == DECISION_226 and set(listed) <= set(LICENSES)
    assert EvaluationConfig.model_validate(raw).collector.accepted_licenses == DECISION_226


@pytest.mark.parametrize("code", DECISION_226)
def test_every_decision_226_licence_is_admitted_by_the_example_profile(code: str) -> None:
    only = config().collector
    assert code in only.accepted_licenses
    assert c.commons_candidate(documented_page(code), only).license == code


@pytest.mark.parametrize("code", DECISION_226)
def test_an_unlisted_licence_is_refused_with_field_and_context(code: str) -> None:
    others = [item for item in DECISION_226 if item != code]
    cfg = CFG.model_copy(update={"accepted_licenses": others})
    with pytest.raises(c.RefusalError) as caught:
        c.commons_candidate(documented_page(code), cfg)
    error = caught.value
    assert str(error) == "license_not_configured" and error.site == "license_allowlist"
    assert (error.excerpt, error.field) == (code, "extmetadata.License")
    assert error.context == f"{code} is not in collector.accepted_licenses"
    with pytest.raises(c.RefusalError) as caught_ov:
        c.openverse_candidate(openverse_record(code), cfg)
    assert str(caught_ov.value) == "license_not_configured"
    assert (caught_ov.value.field, caught_ov.value.excerpt) == ("license", code)


@pytest.mark.parametrize("code", DECISION_226)
def test_a_profile_listing_only_one_licence_admits_only_that_one(code: str) -> None:
    cfg = CFG.model_copy(update={"accepted_licenses": [code]})
    for other in DECISION_226:
        page = documented_page(other)
        if other == code:
            assert c.commons_candidate(page, cfg).license == code
        else:
            with pytest.raises(ToolError, match="license_not_configured"):
                c.commons_candidate(page, cfg)


@pytest.mark.parametrize(
    "value",
    ["CC-BY-NC-4.0", "CC-BY-ND-4.0", "CC-BY-NC-SA-3.0", "PDM-1.0", "pd", "CC-BY-5.0", "GFDL-1.2"],
)
def test_nc_nd_and_other_licences_cannot_be_configured(value: str) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["collector"]["accepted_licenses"] = [*DECISION_226, value]
    with pytest.raises(ValidationError):
        EvaluationConfig.model_validate(raw)


def test_the_rejection_report_names_the_unlisted_licence(tmp_path: Path) -> None:
    cfg = config(accepted_licenses=["CC0-1.0"]).collector
    page = documented_page("CC-BY-SA-2.5")
    report = c.collect(tmp_path, cfg, prompts(), ReplayClient(records=[page]))
    (entry,) = report["rejections"]
    assert entry["reason"] == "license_not_configured" and entry["site"] == "license_allowlist"
    assert (entry["excerpt"], entry["field"]) == ("CC-BY-SA-2.5", "extmetadata.License")
    assert entry["context"] == "CC-BY-SA-2.5 is not in collector.accepted_licenses"


# ---------------------------------------------------------------------------------------------
# Item 4: a URL appears once in a concept's admitted list.
# ---------------------------------------------------------------------------------------------


def test_metadata_only_counts_a_repeated_record_once(tmp_path: Path) -> None:
    base = "https://upload.wikimedia.org/wikipedia/commons/a/ab/"
    records = [commons(url=base + "one.png"), commons(url=base + "one.png")]
    records.append(commons(url=base + "two.png"))
    cfg = config(per_concept_limit=5, total_limit=5).collector
    client = ReplayClient(records=records)
    report = c.collect(tmp_path, cfg, prompts(), client, metadata_only=True, report_path=REPORT)
    (concept,) = report["concepts"]
    assert concept["admitted"] == [base + "one.png", base + "two.png"]
    assert (concept["count"], report["total_images"]) == (2, 2)
    assert len(report["admitted"]) == 2 and client.downloads == 0


def test_a_repeated_record_does_not_fill_the_concept_limit(tmp_path: Path) -> None:
    base = "https://upload.wikimedia.org/wikipedia/commons/a/ab/"
    records = [commons(url=base + "one.png")] * 3 + [commons(url=base + "two.png")]
    cfg = config(per_concept_limit=2, total_limit=5).collector
    report = c.collect(
        tmp_path,
        cfg,
        prompts(),
        ReplayClient(records=records),
        metadata_only=True,
        report_path=REPORT,
    )
    (concept,) = report["concepts"]
    assert concept["admitted"] == [base + "one.png", base + "two.png"]
    assert (concept["count"], concept["status"]) == (2, "complete")


def test_a_download_run_fetches_a_repeated_record_once(tmp_path: Path) -> None:
    client = ReplayClient(records=[commons(), commons()])
    report = c.collect(tmp_path, config().collector, prompts(), client)
    assert report["total_images"] == 1 and client.downloads == 1


def test_the_same_url_in_two_concepts_stays_in_both_lists(tmp_path: Path) -> None:
    cfg = config(per_concept_limit=3, total_limit=6).collector
    report = c.collect(
        tmp_path,
        cfg,
        prompts(2),
        ReplayClient(records=[commons()]),
        metadata_only=True,
        report_path=REPORT,
    )
    lists = [concept["admitted"] for concept in report["concepts"]]
    assert lists == [[commons()["imageinfo"][0]["url"]]] * 2
    assert len(report["admitted"]) == 1


# ---------------------------------------------------------------------------------------------
# Commons upload URLs: the referrer query and the thumbnail host (the 204 + 17 live refusals).
# ---------------------------------------------------------------------------------------------

UTM = "?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content="
LIVE_ORIGINAL = ORIGINAL + UTM + "original"


def live_thumb(width: int | str = 1536, content: str = "thumbnail", host: str = "thumb") -> str:
    return (
        f"https://{host}.wikimedia.org/wikipedia/commons/thumb/a/ab/Big.png/{width}px-Big.png"
        + UTM
        + content
    )


def live_page(**info: Any) -> dict[str, Any]:
    return oversize(**{"url": LIVE_ORIGINAL, "thumburl": live_thumb(), **info})


def test_an_oversize_original_with_the_live_urls_is_bound_to_its_rendition() -> None:
    candidate = c.commons_candidate(live_page(), config().collector)
    assert candidate.scaled and candidate.download_url == live_thumb()
    assert candidate.original_url == LIVE_ORIGINAL and candidate.rendition_width == 1536


def test_a_fitting_original_with_the_live_url_is_fetched_as_it_is() -> None:
    candidate = c.commons_candidate(commons(url=LIVE_ORIGINAL), config().collector)
    assert not candidate.scaled and candidate.download_url == LIVE_ORIGINAL


def test_live_urls_collect_end_to_end_and_reload(tmp_path: Path) -> None:
    data = sized_png(1536, 1152)
    client = RenditionClient([live_page()], {live_thumb(): data})
    cfg = config().collector
    report = c.collect(tmp_path, cfg, prompts(), client)
    assert report["total_images"] == 1 and report["rejections"] == []
    assert client.urls == [live_thumb()]
    (manifest,) = c.cached_assets(tmp_path, tmp_path / cfg.output_directory, cfg).values()
    assert manifest.download_url == live_thumb() and manifest.original_url == LIVE_ORIGINAL


def test_the_query_free_urls_of_earlier_attempts_stay_valid() -> None:
    assert c.commons_candidate(oversize(), config().collector).scaled


@pytest.mark.parametrize(
    ("page", "reason"),
    [
        # The query must be the referrer tag whose utm_content names the kind of URL.
        (
            oversize(url=LIVE_ORIGINAL, thumburl=live_thumb(content="original")),
            "invalid_rendition_url",
        ),
        (
            oversize(url=ORIGINAL + UTM + "thumbnail", thumburl=live_thumb()),
            "invalid_rendition_url",
        ),
        (oversize(url=LIVE_ORIGINAL, thumburl=live_thumb() + "&x=1"), "invalid_rendition_url"),
        (
            oversize(url=LIVE_ORIGINAL, thumburl=live_thumb().replace("utm_source", "x")),
            "invalid_rendition_url",
        ),
        (
            oversize(
                url=LIVE_ORIGINAL,
                thumburl=live_thumb().replace("commons.wikimedia.org&", "evil.test&"),
            ),
            "invalid_rendition_url",
        ),
        (oversize(url=ORIGINAL + "?download", thumburl=live_thumb()), "invalid_rendition_url"),
        (
            oversize(url=LIVE_ORIGINAL, thumburl=live_thumb() + "&utm_content=original"),
            "invalid_rendition_url",
        ),
        # Host: the original is served only by upload.wikimedia.org, the thumbnail by it or by
        # thumb.wikimedia.org, and nothing else.
        (
            oversize(
                url=LIVE_ORIGINAL.replace("upload.wikimedia.org", "thumb.wikimedia.org"),
                thumburl=live_thumb(),
            ),
            "unapproved_host",
        ),
        (oversize(url=LIVE_ORIGINAL, thumburl=live_thumb(host="commons")), "unapproved_host"),
        (oversize(url=LIVE_ORIGINAL, thumburl=live_thumb(host="evil")), "unapproved_host"),
        (
            oversize(
                url=LIVE_ORIGINAL,
                thumburl=live_thumb().replace(
                    "thumb.wikimedia.org", "thumb.wikimedia.org.evil.test"
                ),
            ),
            "unapproved_host",
        ),
        (
            oversize(
                url=LIVE_ORIGINAL,
                thumburl=live_thumb().replace("thumb.wikimedia.org", "127.0.0.1"),
            ),
            "unapproved_host",
        ),
        (
            oversize(url=LIVE_ORIGINAL, thumburl=live_thumb().replace("https:", "http:")),
            "unsafe_url",
        ),
    ],
)
def test_upload_url_refusals(page: dict[str, Any], reason: str) -> None:
    with pytest.raises(ToolError, match=reason):
        c.commons_candidate(page, config().collector)


def test_a_rendition_url_refusal_keeps_both_urls_as_evidence() -> None:
    page = live_page(thumburl=live_thumb(content="original"))
    with pytest.raises(c.RefusalError) as caught:
        c.commons_candidate(page, config().collector)
    error = caught.value
    assert (error.site, error.field) == ("rendition_url", "imageinfo[0].thumburl")
    assert error.excerpt == live_thumb(content="original") and error.context == LIVE_ORIGINAL[:300]


def test_a_thumbnail_host_is_not_a_fitting_originals_host() -> None:
    page = commons(url=live_thumb())
    with pytest.raises(ToolError, match="unapproved_host"):
        c.commons_candidate(page, config().collector)


def test_the_candidate_revalidates_its_hosts_for_cached_manifests() -> None:
    candidate = c.commons_candidate(live_page(), config().collector)
    dump = candidate.model_dump()
    c.Candidate.model_validate(dump)
    for change in (
        {"download_url": live_thumb(host="commons")},
        {"original_url": live_thumb()},
        {"scaled": False},
    ):
        with pytest.raises(ValueError):
            c.Candidate.model_validate({**dump, **change})
    fitting = c.commons_candidate(commons(url=LIVE_ORIGINAL), config().collector).model_dump()
    with pytest.raises(ValueError):
        c.Candidate.model_validate({**fitting, "download_url": live_thumb()})


def test_the_download_client_accepts_the_thumbnail_host_only_for_images() -> None:
    seen: list[str] = []

    def exchange(
        url: str, maximum: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        seen.append(url)
        return 200, {"content-type": "image/png"}, png()

    client = c.OfficialClient(config().collector, exchange=exchange, sleep=lambda s: None)
    assert client.get(live_thumb(), image=True)[1] == png()
    assert seen == [live_thumb()]
    with pytest.raises(ToolError, match="unapproved_host"):
        client.get(live_thumb(host="commons"), image=True)
    with pytest.raises(ToolError, match="unapproved_host"):
        client.get(live_thumb())  # An API call never goes to an image host.
    assert seen == [live_thumb()]


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz_=&.-0123456789", max_size=80))
def test_property_only_the_referrer_tag_is_a_valid_upload_query(query: str) -> None:
    url = f"https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Big.png/1536px-Big.png?{query}"
    try:
        width = c.rendition_width(ORIGINAL, url)
    except ToolError:
        return
    assert width == 1536
    # No query, or the referrer tag whose utm_content names a thumbnail; nothing else.
    assert query == "" or (
        c.UPLOAD_QUERY.fullmatch(query) and query.endswith("utm_content=thumbnail")
    )


# ---------------------------------------------------------------------------------------------
# Evidence: concept failures and validation details.
# ---------------------------------------------------------------------------------------------


class FailingClient(ReplayClient):
    """Labelled double: every search raises the given error."""

    def __init__(self, error: BaseException) -> None:
        super().__init__(records=[])
        self.error = error

    def search(self, api: str, query: str, page: int, cursor: dict[str, Any]) -> dict[str, Any]:
        raise self.error


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ToolError("permanent_http_error"), "permanent_http_error"),
        (KeyError("secret detail"), "KeyError"),
        (ValueError("secret detail"), "ValueError"),
    ],
)
def test_a_failed_concept_records_why_without_the_message(
    tmp_path: Path, error: BaseException, expected: str
) -> None:
    report = c.collect(tmp_path, config().collector, prompts(), FailingClient(error))
    (concept,) = report["concepts"]
    assert concept["status"] == "failed" and concept["failure"] == expected
    assert "secret" not in json.dumps(report)


def test_an_invalid_candidate_names_its_validation_rule(tmp_path: Path) -> None:
    page = documented_page("CC-BY-4.0")
    page["imageinfo"][0]["extmetadata"]["Attribution"] = {"value": ""}
    report = c.collect(tmp_path, CFG, prompts(), ReplayClient(records=[page]))
    (entry,) = report["rejections"]
    assert entry["reason"] == "invalid_candidate"
    assert entry["detail"] == "author_or_attribution:string_too_short"


def test_evidence_without_a_validation_error_has_no_detail(tmp_path: Path) -> None:
    page = documented_page("CC-BY-4.0")
    set_fields(page, Permission="Own work")
    report = c.collect(tmp_path, CFG, prompts(), ReplayClient(records=[page]))
    (entry,) = report["rejections"]
    assert "detail" not in entry


# ---------------------------------------------------------------------------------------------
# Item 2: licence-template HTML in Permission.
# ---------------------------------------------------------------------------------------------

# VERBATIM from the live report (first 300 characters of a CC BY-SA 3.0 nl file).
RESPONSIVE_HEAD = (
    '<div class="responsive-license-cc layouttemplate licensetpl" dir="ltr" lang="en">'
    '<div class="rlicense-icons"><span class="skin-invert" typeof="mw:File">'
    '<span title="w:en:Creative Commons"><img alt="w:en:Creative Commons" '
    'src="https://thumb.wikimedia.org/wikipedia/commons/thumb/7/79/CC_some_rights_re'
)
# VERBATIM from the live report (first 300 characters of a CC BY 2.0 Flickr review).
FLICKR_HEAD = (
    '<table id="FlickrReview" style="width:100%; margin:0.3em auto; text-align:start; '
    "background-color:var(--background-color-success-subtle,#d5fdf4); padding: 3px; "
    'border:1px solid var(--border-color-base,#a2a9b1); color:inherit;" dir="ltr" lang="en">'
    '\n\n<tbody><tr>\n<td><span typeof="mw:File"><span><img s'
)
# VERBATIM from the live report (first 300 characters of a CC0 file).
TABLE_HEAD = (
    '<table style="width:100%; clear:both; text-align:center; margin:0.5em auto; '
    "background-color:var(--background-color-neutral-subtle, #f8f9fa); "
    "border:var(--border-subtle, 2px solid #c8ccd1); padding: 0; border-spacing: 8px; "
    'color:var(--color-base, #202122);" dir="ltr" class="layouttemplate licensetpl'
)

# SYNTHETIC tails: the sentences are reconstructed from the CC deeds (assumption).
ICON_TAIL = (
    'served.svg/90px-CC_some_rights_reserved.svg.png" decoding="async" width="90" height="36" '
    'class="mw-file-element" data-file-width="744" data-file-height="300" /></span></span></div>'
)
FREE = "You are free:"
SHARE = "to share \u2013 to copy, distribute and transmit the work"
REMIX = "to remix \u2013 to adapt the work"
CONDITIONS = "Under the following conditions:"
ATTRIBUTION_OLD = (
    "attribution \u2013 You must attribute the work in the manner specified by the author or "
    "licensor (but not in any way that suggests that they endorse you or your use of the work)."
)
ATTRIBUTION_NEW = (
    "attribution \u2013 You must give appropriate credit, provide a link to the license, and "
    "indicate if changes were made. You may do so in any reasonable manner, but not in any way "
    "that suggests the licensor endorses you or your use."
)
SHARE_ALIKE_OLD = (
    "share alike \u2013 If you alter, transform, or build upon this work, you may distribute "
    "the resulting work only under the same or similar license to this one."
)
SHARE_ALIKE_NEW = (
    "share alike \u2013 If you remix, transform, or build upon the material, you must "
    "distribute your contributions under the same or compatible license as the original."
)


def deed_path(code: str) -> str:
    family, version = code.rsplit("-", 1)
    return f"{family[3:].lower()}/{version}"


def markers(code: str, *, short: str | None = None, long: str | None = None) -> str:
    fields = documented(code)
    link = fields["LicenseUrl"]
    short_name = short or fields["LicenseShortName"]
    long_name = long or fields["UsageTerms"]
    return (
        f'<span style="display:none" class="licensetpl_short">{short_name}</span>'
        f'<span style="display:none" class="licensetpl_long">{long_name}</span>'
        f'<span style="display:none" class="licensetpl_link">{link}</span>'
        '<span style="display:none" class="licensetpl_attr_req">true</span>'
        '<span style="display:none" class="licensetpl_link_req">true</span>'
    )


def responsive(code: str, *, extra: str = "", head_markers: str | None = None) -> str:
    """The responsive licence div for a CC BY or CC BY-SA file (verbatim head, synthetic tail)."""
    family, version = code.rsplit("-", 1)
    new = version == "4.0"
    sa = family == "CC-BY-SA"
    name = documented(code)["UsageTerms"].strip()
    deed = deed_path(code)
    lines = [
        f'This file is licensed under the <a href="//creativecommons.org/licenses/{deed}/deed.en">'
        f"{name} Unported</a> license.",
        FREE,
        f"<ul><li>{SHARE}</li><li>{REMIX}</li></ul>",
        CONDITIONS,
        f"<ul><li>{ATTRIBUTION_NEW if new else ATTRIBUTION_OLD}</li>",
    ]
    if sa:
        lines.append(f"<li>{SHARE_ALIKE_NEW if new else SHARE_ALIKE_OLD}</li>")
    lines.append("</ul>")
    return (
        RESPONSIVE_HEAD
        + ICON_TAIL
        + '<div class="rlicense-text">'
        + "".join(lines)
        + extra
        + (markers(code) if head_markers is None else head_markers)
        + "</div></div>"
    )


FLICKR_TAIL = (
    'rc="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/bb/Yes_check.svg/'
    "40px-Yes_check.svg.png"
    '" decoding="async" width="40" height="40" class="mw-file-element" /></span></span></td>\n<td>'
)


def flickr(code: str = "CC-BY-2.0", *, confirmed: str | None = None, extra: str = "") -> str:
    own = code.lower() if confirmed is None else confirmed
    return (
        FLICKR_HEAD + FLICKR_TAIL + "This image was originally posted to Flickr by "
        '<a href="https://www.flickr.com/photos/12345678@N00">Ann Smith</a> at '
        '<a href="https://www.flickr.com/photos/12345678@N00/987654">'
        "https://www.flickr.com/photos/12345678@N00/987654</a>. "
        "It was reviewed on <b>2 January 2020</b> by "
        '<a href="//commons.wikimedia.org/wiki/User:FlickreviewR_2">FlickreviewR 2</a> '
        f"and was confirmed to be licensed under the terms of the {own}.{extra}"
        "</td></tr></tbody></table>"
    )


def cc0_table(*, extra: str = "") -> str:
    return (
        TABLE_HEAD
        + '"><tbody><tr><td>'
        + '<span title="w:en:Creative Commons">CC0</span>'
        + extra
        + markers("CC0-1.0")
        + "</td></tr></tbody></table>"
    )


def permission_page(code: str, permission: str) -> dict[str, Any]:
    return set_fields(documented_page(code), Permission=permission)


def template_error(code: str, permission: str) -> c.RefusalError:
    with pytest.raises(c.RefusalError) as caught:
        c.commons_candidate(permission_page(code, permission), CFG)
    return caught.value


BY_CODES = [code for code in DECISION_226 if code != "CC0-1.0"]


@pytest.mark.parametrize("code", BY_CODES)
def test_a_responsive_licence_div_naming_the_own_licence_is_admitted(code: str) -> None:
    candidate = c.commons_candidate(permission_page(code, responsive(code)), CFG)
    assert candidate.license == code


@pytest.mark.parametrize("code", BY_CODES)
def test_two_units_of_the_same_licence_are_admitted(code: str) -> None:
    assert c.commons_candidate(permission_page(code, responsive(code) * 2), CFG).license == code


def test_a_cc0_table_naming_cc0_is_admitted() -> None:
    assert c.commons_candidate(permission_page("CC0-1.0", cc0_table()), CFG).license == "CC0-1.0"


@pytest.mark.parametrize("code", ["CC-BY-2.0", "CC-BY-SA-2.0", "CC-BY-3.0", "CC-BY-4.0"])
def test_a_passed_flickr_review_of_the_own_licence_is_admitted(code: str) -> None:
    assert c.commons_candidate(permission_page(code, flickr(code)), CFG).license == code


def test_a_responsive_div_and_a_flickr_review_together_are_admitted() -> None:
    value = "\n".join([flickr("CC-BY-2.0"), responsive("CC-BY-2.0")])
    assert c.commons_candidate(permission_page("CC-BY-2.0", value), CFG).license == "CC-BY-2.0"


def test_a_template_value_collects_end_to_end(tmp_path: Path) -> None:
    page = permission_page("CC-BY-SA-3.0", responsive("CC-BY-SA-3.0"))
    page["imageinfo"][0]["sha1"] = __import__("hashlib").sha1(png()).hexdigest()
    report = c.collect(tmp_path, CFG, prompts(), ReplayClient(records=[page]))
    assert report["total_images"] == 1 and report["rejections"] == []


# Each case is a template that is NOT verified as the file's own licence. The value is the
# admitted unit with one change; the reason names the part that failed.
OTHER = {"CC-BY-4.0": "CC-BY-SA-4.0", "CC-BY-SA-3.0": "CC-BY-3.0"}


def unit(code: str = "CC-BY-SA-3.0") -> str:
    return responsive(code)


def swapped_markers(code: str, other: str) -> str:
    return markers(other)


REFUSED_TEMPLATES: list[tuple[str, str, str]] = [
    # (label, code, value)
    (
        "marker names another licence",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", head_markers=markers("CC-BY-3.0")),
    ),
    (
        "marker names another version",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", head_markers=markers("CC-BY-SA-4.0")),
    ),
    (
        "short marker names NC",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", head_markers=markers("CC-BY-SA-3.0", short="CC BY-NC-SA 3.0")),
    ),
    (
        "long marker names NC",
        "CC-BY-SA-3.0",
        responsive(
            "CC-BY-SA-3.0",
            head_markers=markers(
                "CC-BY-SA-3.0", long="Creative Commons Attribution-NonCommercial 3.0"
            ),
        ),
    ),
    ("no identity marker", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0", head_markers="")),
    (
        "link marker names another deed",
        "CC-BY-SA-3.0",
        responsive(
            "CC-BY-SA-3.0",
            head_markers='<span class="licensetpl_link">'
            "https://creativecommons.org/licenses/by-nc-sa/3.0</span>",
        ),
    ),
    (
        "extra sentence NC",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra="<p>Not for commercial use.</p>"),
    ),
    (
        "extra sentence rights",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra="<p>All rights reserved.</p>"),
    ),
    (
        "extra neutral word",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra=" Permission granted."),
    ),
    (
        "a second licence in text",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra="<p>or CC BY-NC 3.0</p>"),
    ),
    (
        "GFDL text",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra="<p>GNU Free Documentation License</p>"),
    ),
    ("text outside the unit", "CC-BY-SA-3.0", "Own work " + responsive("CC-BY-SA-3.0")),
    ("text after the unit", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0") + " NC"),
    ("unlisted element", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0", extra="<script>x()</script>")),
    (
        "unlisted style element",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra="<style>a{}</style>"),
    ),
    ("comment", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0", extra="<!-- NC -->")),
    ("declaration", "CC-BY-SA-3.0", "<!DOCTYPE html>" + responsive("CC-BY-SA-3.0")),
    ("processing instruction", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0", extra="<?php x ?>")),
    (
        "unlisted attribute",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace('dir="ltr"', 'dir="ltr" onclick="x()"', 1),
    ),
    (
        "data attribute with text",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace('dir="ltr"', 'data-note="NC"', 1),
    ),
    (
        "title text",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace("w:en:Creative Commons", "non-commercial", 1),
    ),
    (
        "alt text",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace(
            'alt="w:en:Creative Commons"', 'alt="no derivatives"', 1
        ),
    ),
    (
        "class names a restriction",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace('class="skin-invert"', 'class="skin-nc"', 1),
    ),
    (
        "class names GFDL",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace('class="skin-invert"', 'class="gfdl"', 1),
    ),
    (
        "style loads a resource",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra='<span style="background:url(x)"></span>'),
    ),
    (
        "style generates content",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra='<span style="content:NC"></span>'),
    ),
    (
        "foreign link host",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace(
            "//creativecommons.org/licenses/by-sa/3.0/deed.en", "https://evil.example/x"
        ),
    ),
    (
        "link to another deed",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace(
            "licenses/by-sa/3.0/deed.en", "licenses/by-nc-sa/3.0/deed.en"
        ),
    ),
    (
        "page address names NC",
        "CC-BY-2.0",
        flickr("CC-BY-2.0").replace('photos/12345678@N00">', 'photos/by-nc-photos">', 1),
    ),
    (
        "link with a query",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace("deed.en", "deed.en?x=1"),
    ),
    (
        "image from another host",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace("thumb.wikimedia.org", "evil.example", 1),
    ),
    (
        "image with a user",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0").replace("https://thumb", "https://u:p@thumb", 1),
    ),
    ("unbalanced elements", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0") + "</div>"),
    ("unclosed element", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0")[:-6]),
    ("truncated at 300 characters (the report head)", "CC-BY-SA-3.0", RESPONSIVE_HEAD),
    ("oversize", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0", extra="<p>" + "x" * 17000 + "</p>")),
    (
        "deeply nested",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra="<span>" * 30 + "</span>" * 30),
    ),
    (
        "requirement marker not true or false",
        "CC-BY-SA-3.0",
        responsive(
            "CC-BY-SA-3.0",
            head_markers=markers("CC-BY-SA-3.0") + '<span class="licensetpl_attr_req">NC</span>',
        ),
    ),
    (
        "several markers on one element",
        "CC-BY-SA-3.0",
        responsive(
            "CC-BY-SA-3.0",
            head_markers='<span class="licensetpl_short licensetpl_long">CC BY-SA 3.0</span>',
        ),
    ),
    ("reserved word", "CC-BY-SA-3.0", responsive("CC-BY-SA-3.0", extra=" ownmention")),
    (
        "reserved word spelled with a lookalike",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra=" " + "own" + "m" + chr(0x0435) + "ntion"),
    ),
    (
        "zero-width glued claim",
        "CC-BY-SA-3.0",
        responsive("CC-BY-SA-3.0", extra="<p>N" + chr(0x200B) + "C</p>"),
    ),
    (
        "CC0 table prose",
        "CC0-1.0",
        cc0_table(
            extra="<p>To the extent possible under law, the person who associated CC0 with "
            "this work has waived all copyright.</p>"
        ),
    ),
    (
        "CC0 table naming CC BY",
        "CC0-1.0",
        cc0_table().replace('licensetpl_short">CC0', 'licensetpl_short">CC BY 4.0'),
    ),
    ("CC0 value on a CC BY file", "CC-BY-4.0", cc0_table()),
    ("by unit on a CC0 file", "CC0-1.0", responsive("CC-BY-4.0")),
    # Flickr reviews.
    (
        "flickr review failed",
        "CC-BY-2.0",
        flickr("CC-BY-2.0").replace("was confirmed", "was not confirmed"),
    ),
    (
        "flickr review of another licence",
        "CC-BY-2.0",
        flickr("CC-BY-2.0", confirmed="cc-by-sa-2.0"),
    ),
    ("flickr review of an NC licence", "CC-BY-2.0", flickr("CC-BY-2.0", confirmed="cc-by-nc-2.0")),
    (
        "flickr review without the licence",
        "CC-BY-2.0",
        flickr("CC-BY-2.0").replace(
            "was confirmed to be licensed under the terms of the cc-by-2.0.", "was reviewed."
        ),
    ),
    (
        "flickr review pending",
        "CC-BY-2.0",
        flickr("CC-BY-2.0", confirmed="cc-by-2.0, pending review"),
    ),
    ("flickr extra sentence", "CC-BY-2.0", flickr("CC-BY-2.0", extra=" Not for commercial use.")),
    ("flickr user named NC", "CC-BY-2.0", flickr("CC-BY-2.0").replace("Ann Smith", "NC")),
    (
        "flickr user named CC BY-NC",
        "CC-BY-2.0",
        flickr("CC-BY-2.0").replace("Ann Smith", "CC BY-NC 2.0"),
    ),
    (
        "flickr foreign address",
        "CC-BY-2.0",
        flickr("CC-BY-2.0").replace("www.flickr.com/photos", "evil.example/photos"),
    ),
    ("flickr reserved word", "CC-BY-2.0", flickr("CC-BY-2.0", extra=" nameslot")),
    ("flickr oversize", "CC-BY-2.0", flickr("CC-BY-2.0", extra=" " + "x" * 17000)),
    ("flickr truncated at 300 characters (the report head)", "CC-BY-2.0", FLICKR_HEAD),
    ("flickr table on a different licence file", "CC-BY-SA-2.0", flickr("CC-BY-2.0")),
]


# The part of the audit that must have refused each case (a wrong-reason refusal is a bug).
REASON_OF = {
    "marker names another licence": "marker names another licence: CC BY 3.0",
    "marker names another version": "marker names another licence: CC BY-SA 4.0",
    "short marker names NC": "marker names another licence: CC BY-NC-SA 3.0",
    "long marker names NC": "marker names another licence: Creative Commons Attribution-Non",
    "no identity marker": "no identity marker",
    "link marker names another deed": "marker links another licence",
    "extra sentence NC": "text outside the template sentences: not for commercial use",
    "extra sentence rights": "text outside the template sentences: all rights reserved",
    "extra neutral word": "text outside the template sentences: permission granted",
    "a second licence in text": "text outside the template sentences: or cc by nc 3 0",
    "GFDL text": "text outside the template sentences: gnu free documentation",
    "text outside the unit": "text outside a licence template",
    "text after the unit": "text outside a licence template",
    "unlisted element": "unlisted element <script>",
    "unlisted style element": "unlisted element <style>",
    "comment": "comment",
    "declaration": "declaration",
    "processing instruction": "processing instruction",
    "unlisted attribute": "unlisted attribute onclick",
    "data attribute with text": "unlisted attribute data-note",
    "title text": "attribute text non-commercial",
    "alt text": "attribute text no derivatives",
    "class names a restriction": "unlisted attribute class",
    "class names GFDL": "unlisted attribute class",
    "style loads a resource": "unlisted attribute style",
    "style generates content": "unlisted attribute style",
    "foreign link host": "unlisted attribute href",
    "link to another deed": "unlisted attribute href",
    "link with a query": "unlisted attribute href",
    "page address names NC": "unlisted attribute href",
    "image from another host": "unlisted attribute src",
    "image with a user": "unlisted attribute src",
    "unbalanced elements": "unbalanced elements",
    "unclosed element": "unclosed element",
    "truncated at 300 characters (the report head)": "unclosed element",
    "oversize": "oversize",
    "deeply nested": "nesting",
    "requirement marker not true or false": "requirement marker is not true or false",
    "several markers on one element": "several identity markers",
    "reserved word": "reserved word",
    "reserved word spelled with a lookalike": "reserved word",
    "zero-width glued claim": "text outside the template sentences: nc",
    "CC0 table prose": "text outside the template sentences: to the extent possible",
    "CC0 table naming CC BY": "marker names another licence: CC BY 4.0",
    "CC0 value on a CC BY file": "marker names another licence: CC0",
    "by unit on a CC0 file": "unlisted attribute href",
    "flickr review failed": "no passed review of this licence",
    "flickr review of another licence": "no passed review of this licence",
    "flickr review of an NC licence": "no passed review of this licence",
    "flickr review without the licence": "no passed review of this licence",
    "flickr review pending": "text outside the template sentences: pending review",
    "flickr extra sentence": "text outside the template sentences: not for commercial use",
    "flickr user named NC": "name or address names another licence",
    "flickr user named CC BY-NC": "name or address names another licence",
    "flickr foreign address": "unlisted attribute href",
    "flickr reserved word": "reserved word",
    "flickr oversize": "oversize",
    "flickr truncated at 300 characters (the report head)": "unclosed element",
    "flickr table on a different licence file": "no passed review of this licence",
}


def test_every_refused_template_case_has_a_reason() -> None:
    assert set(REASON_OF) == {label for label, _, _ in REFUSED_TEMPLATES}


@pytest.mark.parametrize(
    ("label", "code", "value"), REFUSED_TEMPLATES, ids=[r[0] for r in REFUSED_TEMPLATES]
)
def test_a_template_that_is_not_the_own_licence_is_refused(
    label: str, code: str, value: str
) -> None:
    error = template_error(code, value)
    assert str(error) == "unverified_rights_restriction"
    assert error.site == "permission_template" and error.field == "Permission", label
    assert REASON_OF[label] in error.excerpt, (label, error.excerpt)
    assert error.context == value[: c.PERMISSION_EVIDENCE]


@pytest.mark.parametrize(
    "value",
    [
        "You may select the license of your choice.",
        "I, the copyright holder of this work, hereby publish it under the following license:",
        "This work is in the public domain.",
        "Own work",
        'This image has been released as "CCBY" by Auckland Museum.',
        "GFDL i CC-BY 3.0",
        "<p>licensetpl is a class name</p>",
    ],
)
def test_plain_permission_sentences_keep_the_permission_site(value: str) -> None:
    # Only a value that carries the template markers is audited as a template.
    error = template_error("CC-BY-SA-3.0", value)
    expected = "permission_template" if "licensetpl" in value else "permission"
    assert error.site == expected
    assert error.excerpt == (c.permission_refusal(value, "CC-BY-SA-3.0", None) or ("", ""))[1]


def test_the_boilerplate_pointer_and_vrt_forms_are_unchanged() -> None:
    for value in ("See below.", "See below", "<p>See below.</p>"):
        c.commons_candidate(permission_page("CC-BY-4.0", value), CFG)


@pytest.mark.parametrize(
    "style",
    ["display:flex;justify-content:center", "width:100% !important", "align-content:start"],
)
def test_css_words_that_only_contain_a_denied_word_are_not_denied(style: str) -> None:
    value = responsive("CC-BY-4.0").replace(
        '<div class="rlicense-text">', f'<div class="rlicense-text" style="{style}">', 1
    )
    assert c.commons_candidate(permission_page("CC-BY-4.0", value), CFG).license == "CC-BY-4.0"


@pytest.mark.parametrize(
    "style", ["content:NC", "content : x", "background:url (x)", "x:expression(1)", "a\\b:c"]
)
def test_css_that_loads_or_generates_text_is_refused(style: str) -> None:
    value = responsive("CC-BY-4.0").replace(
        '<div class="rlicense-text">', f'<div class="rlicense-text" style="{style}">', 1
    )
    assert "unlisted attribute style" in template_error("CC-BY-4.0", value).excerpt


def test_a_template_refusal_reports_the_reason_and_the_whole_value() -> None:
    value = responsive("CC-BY-SA-3.0", head_markers=markers("CC-BY-3.0"))
    error = template_error("CC-BY-SA-3.0", value)
    assert error.excerpt.startswith("marker ") and "CC BY 3.0" in error.excerpt
    assert len(value) > c.EVIDENCE_TEXT and error.context == value[: c.PERMISSION_EVIDENCE]
    assert error.context == value  # Under the bound: kept whole, so a report can be re-tuned.


def test_template_refusal_evidence_reaches_the_report(tmp_path: Path) -> None:
    value = responsive("CC-BY-SA-3.0", head_markers=markers("CC-BY-3.0"))
    page = permission_page("CC-BY-SA-3.0", value)
    report = c.collect(tmp_path, CFG, prompts(), ReplayClient(records=[page]))
    (entry,) = report["rejections"]
    assert entry["site"] == "permission_template" and entry["field"] == "Permission"
    assert entry["rights"]["Permission"] == value and entry["context"] == value


@pytest.mark.parametrize("code", BY_CODES)
def test_a_template_never_excuses_a_different_licence_field(code: str) -> None:
    other = "CC-BY-NC-SA-3.0"
    for overrides in (
        {"LicenseShortName": "CC BY-NC 4.0"},
        {"UsageTerms": "Creative Commons Attribution-NonCommercial 4.0"},
        {"LicenseUrl": f"https://creativecommons.org/licenses/by-nc/{other[-3:]}/"},
        {"License": "cc-by-nc-4.0"},
        {"Restrictions": "no commercial use"},
    ):
        page = set_fields(documented_page(code), Permission=responsive(code), **overrides)
        with pytest.raises(ToolError):
            c.commons_candidate(page, CFG)


_INSERTION_ANCHORS = [FREE, CONDITIONS, "This file is licensed under the", "license.", "to share"]


@given(
    st.sampled_from(BY_CODES),
    st.sampled_from(_INSERTION_ANCHORS),
    st.text("abcdefghijklmnopqrstuvwxyz0123456789 -,.", min_size=1, max_size=24),
    st.booleans(),
)
def test_property_words_added_to_a_template_unit_are_never_admitted(
    code: str, anchor: str, words: str, before: bool
) -> None:
    value = responsive(code)
    assume(any(ch.isalnum() for ch in words) and anchor in value)
    # The only admissible additions are other whole template sentences ("attribution").
    spoken = " ".join(re.sub(r"[\W_]+", " ", words.lower()).split())
    assume(c.LICENCE_SENTENCES.sub(" ", spoken).strip() != "")
    mutated = value.replace(anchor, f"{words} {anchor}" if before else f"{anchor} {words}", 1)
    with pytest.raises(ToolError):
        c.commons_candidate(permission_page(code, mutated), CFG)


@given(
    st.sampled_from(BY_CODES),
    st.sampled_from(
        ["NC", "ND", "CC BY-NC 4.0", "GFDL", "all rights reserved", "copyright", chr(0x00A9)]
    ),
    st.sampled_from(_INSERTION_ANCHORS),
)
def test_property_a_restriction_added_to_a_template_unit_is_never_admitted(
    code: str, claim: str, anchor: str
) -> None:
    mutated = responsive(code).replace(anchor, f"{anchor} {claim}", 1)
    with pytest.raises(ToolError):
        c.commons_candidate(permission_page(code, mutated), CFG)
