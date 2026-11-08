"""Collector wire identity, deduplication, rendition and evidence regressions; CPU doubles."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_r3_e2e_a4 import all_licences, documented_page
from test_r3_e2e_a5 import openverse_record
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
from scripts.r3_e2e.tool_config import EvaluationConfig, ToolError
from tests.support.reference_model import LICENSES, licence_session, model_config, model_session

CFG = all_licences()
DECISION_226 = list(config().collector.accepted_licenses)


def test_the_example_profile_lists_exactly_decision_226() -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    listed = raw["collector"]["accepted_licenses"]
    assert listed and set(listed) <= set(LICENSES)
    assert EvaluationConfig.model_validate(raw).collector.accepted_licenses == listed


@pytest.mark.parametrize("code", DECISION_226)
def test_every_decision_226_licence_is_admitted_by_the_example_profile(code: str) -> None:
    only = config().collector
    assert code in only.accepted_licenses
    assert (
        c.commons_candidate(documented_page(code), only, rights_model=licence_session(code)).license
        == code
    )


@pytest.mark.parametrize("code", DECISION_226)
def test_an_unlisted_licence_is_refused_with_field_and_context(code: str) -> None:
    others = [item for item in DECISION_226 if item != code]
    cfg = CFG.model_copy(update={"accepted_licenses": others})
    with pytest.raises(c.RefusalError) as caught:
        c.commons_candidate(documented_page(code), cfg, rights_model=licence_session(code))
    error = caught.value
    assert str(error) == "license_not_configured" and error.site == "license_allowlist"
    assert (error.excerpt, error.field) == (code, "model.license_id")
    assert error.context == f"{code} is not in collector.accepted_licenses"
    with pytest.raises(c.RefusalError) as caught_ov:
        c.openverse_candidate(openverse_record(code), cfg, rights_model=licence_session(code))
    assert str(caught_ov.value) == "license_not_configured"
    assert (caught_ov.value.field, caught_ov.value.excerpt) == ("model.license_id", code)


@pytest.mark.parametrize("code", DECISION_226)
def test_a_profile_listing_only_one_licence_admits_only_that_one(code: str) -> None:
    cfg = CFG.model_copy(update={"accepted_licenses": [code]})
    for other in DECISION_226:
        page = documented_page(other)
        if other == code:
            assert (
                c.commons_candidate(page, cfg, rights_model=licence_session(code)).license == code
            )
        else:
            with pytest.raises(ToolError, match="license_not_configured"):
                c.commons_candidate(page, cfg, rights_model=licence_session(other))


@pytest.mark.parametrize(
    "value",
    ["PDM-1.0", "pd", "GFDL-1.2", " CC-BY-4.0", "CC-BY-four", "CC-BY-4.0/extra"],
)
def test_malformed_or_unsupported_identifier_syntax_cannot_be_configured(value: str) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["collector"]["accepted_licenses"] = [*DECISION_226, value]
    with pytest.raises(ValidationError):
        EvaluationConfig.model_validate(raw)


def test_the_rejection_report_names_the_unlisted_licence(tmp_path: Path) -> None:
    cfg = config(accepted_licenses=["CC0-1.0"]).collector
    page = documented_page("CC-BY-SA-2.5")
    report = c.collect(
        tmp_path,
        cfg,
        prompts(),
        ReplayClient(records=[page]),
        rights_model=licence_session("CC-BY-SA-2.5"),
    )
    (entry,) = report["rejections"]
    assert entry["reason"] == "license_not_configured" and entry["site"] == "license_allowlist"
    assert (entry["excerpt"], entry["field"]) == ("CC-BY-SA-2.5", "model.license_id")
    assert entry["context"] == "CC-BY-SA-2.5 is not in collector.accepted_licenses"


def test_metadata_only_counts_a_repeated_record_once(tmp_path: Path) -> None:
    base = "https://upload.wikimedia.org/wikipedia/commons/a/ab/"
    records = [commons(url=base + "one.png"), commons(url=base + "one.png")]
    records.append(commons(url=base + "two.png"))
    cfg = config(per_concept_limit=5, total_limit=5).collector
    client = ReplayClient(records=records)
    report = c.collect(
        tmp_path,
        cfg,
        prompts(),
        client,
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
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
        rights_model=model_session(),
    )
    (concept,) = report["concepts"]
    assert concept["admitted"] == [base + "one.png", base + "two.png"]
    assert (concept["count"], concept["status"]) == (2, "complete")


def test_a_download_run_fetches_a_repeated_record_once(tmp_path: Path) -> None:
    client = ReplayClient(records=[commons(), commons()])
    report = c.collect(
        tmp_path, config().collector, prompts(), client, rights_model=model_session()
    )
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
        rights_model=model_session(),
    )
    lists = [concept["admitted"] for concept in report["concepts"]]
    assert lists == [[commons()["imageinfo"][0]["url"]]] * 2
    assert len(report["admitted"]) == 1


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
    candidate = c.commons_candidate(live_page(), config().collector, rights_model=model_session())
    assert candidate.scaled and candidate.download_url == live_thumb()
    assert candidate.original_url == LIVE_ORIGINAL and candidate.rendition_width == 1536


def test_a_fitting_original_with_the_live_url_is_fetched_as_it_is() -> None:
    candidate = c.commons_candidate(
        commons(url=LIVE_ORIGINAL), config().collector, rights_model=model_session()
    )
    assert not candidate.scaled and candidate.download_url == LIVE_ORIGINAL


def test_live_urls_collect_end_to_end_and_reload(tmp_path: Path) -> None:
    data = sized_png(1536, 1152)
    client = RenditionClient([live_page()], {live_thumb(): data})
    cfg = config().collector
    report = c.collect(tmp_path, cfg, prompts(), client, rights_model=model_session())
    assert report["total_images"] == 1 and report["rejections"] == []
    assert client.urls == [live_thumb()]
    (manifest,) = c.cached_assets(
        tmp_path, tmp_path / cfg.output_directory, cfg, rights_model=model_session()
    ).values()
    assert manifest.download_url == live_thumb() and manifest.original_url == LIVE_ORIGINAL


def test_the_query_free_urls_of_earlier_attempts_stay_valid() -> None:
    assert c.commons_candidate(oversize(), config().collector, rights_model=model_session()).scaled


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
        c.commons_candidate(page, config().collector, rights_model=model_session())


def test_a_rendition_url_refusal_keeps_both_urls_as_evidence() -> None:
    page = live_page(thumburl=live_thumb(content="original"))
    with pytest.raises(c.RefusalError) as caught:
        c.commons_candidate(page, config().collector, rights_model=model_session())
    error = caught.value
    assert (error.site, error.field) == ("rendition_url", "imageinfo[0].thumburl")
    assert error.excerpt == live_thumb(content="original") and error.context == LIVE_ORIGINAL[:300]


def test_a_thumbnail_host_is_not_a_fitting_originals_host() -> None:
    page = commons(url=live_thumb())
    with pytest.raises(ToolError, match="unapproved_host"):
        c.commons_candidate(page, config().collector, rights_model=model_session())


def test_the_candidate_revalidates_its_hosts_for_cached_manifests() -> None:
    candidate = c.commons_candidate(live_page(), config().collector, rights_model=model_session())
    dump = candidate.model_dump()
    c.Candidate.model_validate(dump)
    for change in (
        {"download_url": live_thumb(host="commons")},
        {"original_url": live_thumb()},
        {"scaled": False},
    ):
        with pytest.raises(ValueError):
            c.Candidate.model_validate({**dump, **change})
    fitting = c.commons_candidate(
        commons(url=LIVE_ORIGINAL), config().collector, rights_model=model_session()
    ).model_dump()
    with pytest.raises(ValueError):
        c.Candidate.model_validate({**fitting, "download_url": live_thumb()})


def test_the_download_client_accepts_the_thumbnail_host_only_for_images() -> None:
    seen: list[str] = []

    def exchange(
        url: str, maximum: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        seen.append(url)
        return 200, {"content-type": "image/png"}, png()

    client = c.OfficialClient(
        config().collector,
        exchange=exchange,
        sleep=lambda s: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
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
    report = c.collect(
        tmp_path, config().collector, prompts(), FailingClient(error), rights_model=model_session()
    )
    (concept,) = report["concepts"]
    assert concept["status"] == "failed" and concept["failure"] == expected
    assert "secret" not in json.dumps(report)


def test_an_invalid_candidate_names_its_validation_rule(tmp_path: Path) -> None:
    page = documented_page("CC-BY-4.0")
    page["imageinfo"][0]["sha1"] = "x"
    report = c.collect(
        tmp_path, CFG, prompts(), ReplayClient(records=[page]), rights_model=model_session()
    )
    (entry,) = report["rejections"]
    assert entry["reason"] == "invalid_remote_sha1"
    assert "detail" not in entry


def test_evidence_without_a_validation_error_has_no_detail(tmp_path: Path) -> None:
    page = documented_page("CC-BY-4.0")
    set_fields(page, Permission="opaque permission fixture")
    report = c.collect(
        tmp_path,
        CFG,
        prompts(),
        ReplayClient(records=[page]),
        rights_model=model_session(policy_allowed=False),
    )
    (entry,) = report["rejections"]
    assert entry["reason"] == "rights_model_review_required"
    assert "detail" not in entry


RESPONSIVE_HEAD = (
    '<div class="responsive-license-cc layouttemplate licensetpl" dir="ltr" lang="en">'
    '<div class="rlicense-icons"><span class="skin-invert" typeof="mw:File">'
    '<span title="w:en:Creative Commons"><img alt="w:en:Creative Commons" '
    'src="https://thumb.wikimedia.org/wikipedia/commons/thumb/7/79/CC_some_rights_re'
)
