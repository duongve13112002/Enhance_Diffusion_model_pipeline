"""R3-COLLECTOR-YIELD a1: scaled renditions (R-203), rejection evidence, --metadata-only and the
quarantine purge. Synthetic API replay and labelled transport doubles only; no network.

Sources for the protocol shapes (quoted where the rule is defined in
scripts/r3_e2e/collect_references.py): MediaWiki API:Imageinfo (iiurlwidth, iiurlheight, thumburl,
the 50-thumbnail limit), phab:T360589 (a thumbnail may be larger than requested) and the
upload.wikimedia.org thumb path layout, all read 2026-10-09.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import socket
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from test_r3_e2e_collector import (
    EXAMPLE,
    ClaudeDouble,
    ReplayClient,
    claude_resolved,
    commons,
    config,
    openverse,
    png,
    prompts,
)

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e import review_references as r
from scripts.r3_e2e.tool_config import CollectorConfig, EvaluationConfig, ToolError
from tests.support.reference_model import model_config, model_session

ORIGINAL = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Big.png"
REPORT = "data/private/r3-e2e/reports/metadata-report.json"
ORIGINAL_SHA1 = "1" * 40


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in yield tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def sized_png(width: int, height: int, color: str = "red") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, format="PNG")
    return out.getvalue()


def thumb(
    width: int | str, name: str = "Big.png", suffix: str = "", directory: str = "a/ab"
) -> str:
    return (
        f"https://upload.wikimedia.org/wikipedia/commons/thumb/{directory}/{name}/"
        f"{width}px-{name}{suffix}"
    )


def oversize(
    width: int = 4000, height: int = 3000, rendition: int = 1536, **info: Any
) -> dict[str, Any]:
    page = commons(url=ORIGINAL)
    entry = page["imageinfo"][0]
    entry.update(
        width=width,
        height=height,
        sha1=ORIGINAL_SHA1,
        thumburl=thumb(rendition),
        thumbwidth=rendition,
        thumbheight=max(1, round(height * rendition / width)),
    )
    entry.update(info)
    return page


def altered(**info: Any) -> dict[str, Any]:
    """The default oversize record with raw imageinfo values replaced, whatever their type."""
    page = oversize()
    page["imageinfo"][0].update(info)
    return page


# ---------------------------------------------------------------------------------------------
# R-203: rendition selection, grammar and binding.
# ---------------------------------------------------------------------------------------------


def test_oversize_original_is_bound_to_its_rendition() -> None:
    candidate = c.commons_candidate(oversize(), config().collector, rights_model=model_session())
    assert candidate.scaled is True
    assert candidate.download_url == thumb(1536) and candidate.original_url == ORIGINAL
    assert (candidate.original_width, candidate.original_height) == (4000, 3000)
    assert (candidate.rendition_width, candidate.rendition_height) == (1536, 1152)
    assert (candidate.api_thumb_width, candidate.api_thumb_height) == (1536, 1152)
    assert candidate.remote_sha1 == ORIGINAL_SHA1  # The original's API hash, never a rendition's.
    assert candidate.pageid == 12345 and candidate.file_timestamp == "2026-01-02T03:04:05Z"
    assert candidate.title == "File:Basenji.jpg"


def test_original_that_fits_is_fetched_as_it_is() -> None:
    candidate = c.commons_candidate(commons(), config().collector, rights_model=model_session())
    assert candidate.scaled is False
    assert candidate.download_url == candidate.original_url == commons()["imageinfo"][0]["url"]
    assert (candidate.rendition_width, candidate.rendition_height) == (8, 8)
    assert (candidate.api_thumb_width, candidate.api_thumb_height) == (None, None)


@pytest.mark.parametrize(
    ("width", "height", "rendition", "scaled"),
    [
        (1536, 1000, 1200, False),
        (1000, 1536, 900, False),
        (1537, 1000, 1536, True),
        (1000, 1537, 999, True),
    ],
)
def test_the_configured_long_side_is_the_boundary(
    width: int, height: int, rendition: int, scaled: bool
) -> None:
    page = oversize(width=width, height=height, rendition=rendition)
    candidate = c.commons_candidate(page, config().collector, rights_model=model_session())
    assert candidate.scaled is scaled
    assert candidate.download_url == (thumb(rendition) if scaled else ORIGINAL)


def test_a_non_default_long_side_moves_the_boundary() -> None:
    page = oversize(width=1000, height=800, rendition=600)
    assert (
        c.commons_candidate(page, config().collector, rights_model=model_session()).scaled is False
    )
    narrow = config(rendition_long_side=512, rendition_max_long_side=700).collector
    assert c.commons_candidate(page, narrow, rights_model=model_session()).scaled is True


@pytest.mark.parametrize("suffix", ["", ".png", ".jpg"])
def test_thumbnail_leaf_format_suffixes_are_accepted(suffix: str) -> None:
    page = oversize(thumburl=thumb(1536, suffix=suffix))
    assert c.commons_candidate(
        page, config().collector, rights_model=model_session()
    ).download_url == thumb(1536, suffix=suffix)


def test_the_url_width_decides_not_the_reported_thumbnail_size() -> None:
    # phab:T360589: Commons may serve a larger pregenerated size than requested and report a
    # size that is not the file's. The width comes from the URL, the height from the original.
    page = oversize(thumbwidth=1920, thumbheight=7)
    candidate = c.commons_candidate(page, config().collector, rights_model=model_session())
    assert (candidate.rendition_width, candidate.rendition_height) == (1536, 1152)
    assert (candidate.api_thumb_width, candidate.api_thumb_height) == (1920, 7)


def test_a_thumbnail_up_to_the_ceiling_is_accepted() -> None:
    page = oversize(rendition=1920, thumburl=thumb(1920), thumbwidth=1920)
    assert (
        c.commons_candidate(page, config().collector, rights_model=model_session()).rendition_width
        == 1920
    )


def drop(key: str) -> dict[str, Any]:
    page = oversize()
    del page["imageinfo"][0][key]
    return page


@pytest.mark.parametrize(
    ("page", "reason"),
    [
        (drop("thumburl"), "rendition_unavailable"),
        (oversize(thumburl=None), "rendition_unavailable"),
        (oversize(thumburl=5), "rendition_unavailable"),
        # The server did not downscale: the thumbnail is as wide as, or wider than, the file.
        (
            oversize(rendition=4000, thumburl=thumb(4000), thumbwidth=4000),
            "rendition_not_downscaled",
        ),
        (
            oversize(rendition=5000, thumburl=thumb(5000), thumbwidth=5000),
            "rendition_not_downscaled",
        ),
        (oversize(thumburl=ORIGINAL), "invalid_rendition_url"),
        # Above the delivered-size ceiling.
        (
            oversize(rendition=2000, thumburl=thumb(2000), thumbwidth=2000),
            "rendition_exceeds_ceiling",
        ),
        (oversize(width=1600, height=6000, rendition=1500), "rendition_exceeds_ceiling"),
        # Not a thumbnail of this file.
        (oversize(thumburl=thumb(1536, directory="b/bc")), "invalid_rendition_url"),
        (oversize(thumburl=thumb(1536, name="Other.png")), "invalid_rendition_url"),
        (
            oversize(thumburl=thumb(1536).replace("/1536px-Big.png", "/1536px-Other.png")),
            "invalid_rendition_url",
        ),
        (
            oversize(thumburl=thumb(1536).replace("/1536px-Big.png", "/page1-1536px-Big.png")),
            "invalid_rendition_url",
        ),
        (oversize(thumburl=thumb(123456)), "rendition_not_downscaled"),
        (oversize(thumburl=thumb("15x6")), "invalid_rendition_url"),
        (oversize(thumburl=thumb(1536, suffix=".gif")), "invalid_rendition_url"),
        (oversize(thumburl=thumb(1536, suffix=".png.png")), "invalid_rendition_url"),
        (oversize(thumburl=thumb(1536) + "?x=1"), "invalid_rendition_url"),
        (oversize(thumburl=thumb(1536) + "/"), "invalid_rendition_url"),
        (oversize(thumburl=thumb(1536).replace("/thumb/", "/")), "invalid_rendition_url"),
        (oversize(thumburl=thumb(1536).replace("/commons/", "/en/")), "invalid_rendition_url"),
        # URL safety is the original's: HTTPS, the upload host only, no userinfo, port or fragment.
        (oversize(thumburl=thumb(1536).replace("https:", "http:")), "unsafe_url"),
        (oversize(thumburl=thumb(1536) + "#x"), "unsafe_url"),
        (oversize(thumburl=thumb(1536).replace("//upload", "//user:pw@upload")), "unsafe_url"),
        (
            oversize(thumburl=thumb(1536).replace("wikimedia.org", "wikimedia.org:444")),
            "unsafe_url",
        ),
        (oversize(thumburl=thumb(1536).replace("Big.png/", "Big.png /")), "unsafe_url"),
        (
            oversize(
                thumburl=thumb(1536).replace(
                    "upload.wikimedia.org", "upload.wikimedia.org.evil.test"
                )
            ),
            "unapproved_host",
        ),
        (
            oversize(thumburl=thumb(1536).replace("upload.wikimedia.org", "commons.wikimedia.org")),
            "unapproved_host",
        ),
        (
            oversize(thumburl=thumb(1536).replace("upload.wikimedia.org", "127.0.0.1")),
            "unapproved_host",
        ),
        (oversize(url="https://evil.test/wikipedia/commons/a/ab/Big.png"), "unapproved_host"),
        # Dimensions must be real positive integers.
        (drop("width"), "missing_dimensions"),
        (drop("height"), "missing_dimensions"),
        (drop("thumbwidth"), "missing_dimensions"),
        (drop("thumbheight"), "missing_dimensions"),
        (altered(width=True), "missing_dimensions"),
        (altered(width="4000"), "missing_dimensions"),
        (altered(width=4000.0), "missing_dimensions"),
        (altered(width=0), "missing_dimensions"),
        (altered(height=-3), "missing_dimensions"),
        (altered(thumbwidth=0), "missing_dimensions"),
        (altered(thumbheight=False), "missing_dimensions"),
    ],
)
def test_rendition_refusals(page: dict[str, Any], reason: str) -> None:
    with pytest.raises(ToolError, match=reason):
        c.commons_candidate(page, config().collector, rights_model=model_session())


def test_a_refused_rendition_never_falls_back_to_the_original(tmp_path: Path) -> None:
    # The original is oversize and the thumbnail is bad: no candidate, so no download of either.
    client = RenditionClient([drop("thumburl")], {})
    report = c.collect(
        tmp_path, config().collector, prompts(), client, rights_model=model_session()
    )
    assert client.downloads == 0 and report["total_images"] == 0
    assert report["rejections"][0]["reason"] == "rendition_unavailable"


def test_a_fitting_original_ignores_a_bad_thumbnail_field() -> None:
    page = commons()
    page["imageinfo"][0].update(thumburl="https://evil.test/x.png", thumbwidth=0)
    assert (
        c.commons_candidate(page, config().collector, rights_model=model_session()).scaled is False
    )


@given(
    st.integers(2049, 9000),
    st.integers(2049, 9000),
    st.integers(10, 99999),
    st.sampled_from(["", ".png", ".jpg"]),
)
def test_property_rendition_height_is_derived_from_the_original(
    width: int, height: int, rendition: int, suffix: str
) -> None:
    cfg = config(rendition_long_side=2048, rendition_max_long_side=4096).collector
    page = oversize(width, height, rendition, thumburl=thumb(rendition, suffix=suffix))
    if (
        rendition < 10
        or rendition >= width
        or max(rendition, round(height * rendition / width)) > 4096
    ):
        with pytest.raises(ToolError):
            c.commons_candidate(page, cfg, rights_model=model_session())
        return
    candidate = c.commons_candidate(page, cfg, rights_model=model_session())
    assert candidate.rendition_width == rendition
    assert candidate.rendition_height == max(1, round(height * rendition / width))
    assert candidate.rendition_width < candidate.original_width


@given(st.text(alphabet="0123456789pxPX-._ABigng%/?#", max_size=24))
def test_property_only_the_documented_thumbnail_leaf_is_parsed(leaf: str) -> None:
    url = f"https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Big.png/{leaf}"
    try:
        width = c.rendition_width(ORIGINAL, url)
    except ToolError:
        return
    assert re.fullmatch(r"[0-9]{2,5}px-Big\.png(?:\.png|\.jpg)?", leaf)
    assert int(leaf.split("px-")[0]) == width


# --- collection through the replay client ---------------------------------------------------


class RenditionClient(ReplayClient):
    """Replays oversize records and serves only the bytes of the URL that was requested."""

    def __init__(self, records: list[dict[str, Any]], payloads: dict[str, bytes]) -> None:
        super().__init__(records=records)
        self.payloads = payloads
        self.urls: list[str] = []

    def get(
        self, url: str, *, image: bool = False, source: str | None = None
    ) -> tuple[dict[str, str], bytes]:
        self.urls.append(url)
        self.downloads += 1
        return {"content-type": "image/png"}, self.payloads[url]


def only_manifest(root: Path, cfg: CollectorConfig) -> c.ReferenceManifest:
    manifests = c.cached_assets(
        root, root / cfg.output_directory, cfg, rights_model=model_session()
    )
    assert len(manifests) == 1
    return next(iter(manifests.values()))


def test_collection_downloads_the_rendition_never_the_original(tmp_path: Path) -> None:
    data = sized_png(1536, 1152)
    client = RenditionClient([oversize()], {thumb(1536): data})
    cfg = config().collector
    report = c.collect(tmp_path, cfg, prompts(), client, rights_model=model_session())
    assert report["total_images"] == 1 and report["rejections"] == []
    assert client.urls == [thumb(1536)]
    manifest = only_manifest(tmp_path, cfg)
    stored = (tmp_path / cfg.output_directory / manifest.sha256 / "image.png").read_bytes()
    assert manifest.sha256 == hashlib.sha256(stored).hexdigest()
    assert manifest.download_sha256 == hashlib.sha256(data).hexdigest()
    assert (
        (manifest.width, manifest.height)
        == (1536, 1152)
        == (
            manifest.rendition_width,
            manifest.rendition_height,
        )
    )
    assert manifest.scaled and manifest.original_url == ORIGINAL
    assert manifest.download_url == thumb(1536) and manifest.remote_sha1 == ORIGINAL_SHA1
    assert manifest.origins == [
        c.Candidate.model_validate(manifest.model_dump(include=set(c.Candidate.model_fields)))
    ]


def test_the_original_hash_is_not_used_to_verify_a_rendition(tmp_path: Path) -> None:
    data = sized_png(1536, 1152)
    assert hashlib.sha1(data).hexdigest() != ORIGINAL_SHA1
    client = RenditionClient([oversize()], {thumb(1536): data})
    assert (
        c.collect(tmp_path, config().collector, prompts(), client, rights_model=model_session())[
            "total_images"
        ]
        == 1
    )


@pytest.mark.parametrize(
    ("size", "admitted"),
    [
        ((1536, 1152), True),
        ((1536, 1151), True),
        ((1536, 1153), True),
        ((1536, 1150), False),
        ((1536, 1154), False),
    ],
)
def test_the_decoded_height_may_differ_by_one_pixel_of_rounding(
    tmp_path: Path, size: tuple[int, int], admitted: bool
) -> None:
    client = RenditionClient([oversize()], {thumb(1536): sized_png(*size)})
    report = c.collect(
        tmp_path, config().collector, prompts(), client, rights_model=model_session()
    )
    assert (report["total_images"] == 1) is admitted
    if not admitted:
        assert report["rejections"][0]["reason"] == "rendition_mismatch"


@pytest.mark.parametrize("size", [(2000, 1500), (4000, 3000), (1535, 1152), (1920, 1440), (8, 8)])
def test_a_server_that_did_not_downscale_is_refused_and_nothing_is_stored(
    tmp_path: Path, size: tuple[int, int]
) -> None:
    cfg = config().collector
    client = RenditionClient([oversize()], {thumb(1536): sized_png(*size)})
    report = c.collect(tmp_path, cfg, prompts(), client, rights_model=model_session())
    assert report["total_images"] == 0
    assert report["rejections"][0]["reason"] == "rendition_mismatch"
    assert not list((tmp_path / cfg.output_directory).glob("*/*"))
    assert not list((tmp_path / cfg.output_directory).glob(".staging-*"))


def test_a_fitting_original_larger_than_reported_is_refused(tmp_path: Path) -> None:
    big = sized_png(2000, 2000)
    page = commons(data=big)  # The API says 8x8 and the matching SHA1; the bytes are 2000x2000.
    report = c.collect(
        tmp_path,
        config().collector,
        prompts(),
        ReplayClient(records=[page], data=big),
        rights_model=model_session(),
    )
    assert report["total_images"] == 0
    assert report["rejections"][0]["reason"] == "rendition_mismatch"


def test_a_fitting_original_keeps_its_api_hash_check(tmp_path: Path) -> None:
    page = commons()
    page["imageinfo"][0]["sha1"] = "0" * 40
    report = c.collect(
        tmp_path,
        config().collector,
        prompts(),
        ReplayClient(records=[page]),
        rights_model=model_session(),
    )
    assert report["rejections"][0]["reason"] == "remote_hash_mismatch"


def test_verify_decoded_size_enforces_the_delivered_ceiling() -> None:
    candidate = c.commons_candidate(
        oversize(rendition=1900, thumburl=thumb(1900), thumbwidth=1900),
        config().collector,
        rights_model=model_session(),
    )
    tight = config(rendition_max_long_side=1536).collector
    c.verify_decoded_size(candidate, (1900, candidate.rendition_height), config().collector)
    with pytest.raises(ToolError, match="rendition_exceeds_ceiling"):
        c.verify_decoded_size(candidate, (1900, candidate.rendition_height), tight)


def test_a_rendition_is_stored_once_for_two_concepts(tmp_path: Path) -> None:
    cfg = config(per_concept_limit=1).collector
    client = RenditionClient([oversize()], {thumb(1536): sized_png(1536, 1152)})
    report = c.collect(tmp_path, cfg, prompts(2), client, rights_model=model_session())
    assert report["total_images"] == 1 and client.urls == [thumb(1536)]
    assert only_manifest(tmp_path, cfg).prompt_ids_requested == ["e2e-0", "e2e-1"]


# --- Openverse: same rule through its official fields ----------------------------------------


class OpenverseReplay(ReplayClient):
    def __init__(self, records: list[dict[str, Any]], data: bytes | None = None) -> None:
        super().__init__(records=[], data=data)
        self.openverse_records = records

    def search(self, api: str, query: str, page: int, cursor: dict[str, Any]) -> dict[str, Any]:
        self.searches.append((api, query, page, cursor))
        if api == "wikimedia":
            return {"query": {"pages": {}}}
        return {"results": self.openverse_records, "next": None}


def test_openverse_original_that_fits_is_stored_unchanged(tmp_path: Path) -> None:
    client = OpenverseReplay([openverse()])
    report = c.collect(
        tmp_path, config().collector, prompts(), client, rights_model=model_session()
    )
    assert report["total_images"] == 1 and client.downloads == 1
    manifest = only_manifest(tmp_path, config().collector)
    assert (manifest.scaled, manifest.original_width, manifest.rendition_width) == (False, 8, 8)
    assert manifest.pageid is None and manifest.remote_sha1 is None


@pytest.mark.parametrize("size", [(4000, 3000), (3000, 4000), (1537, 10), (10, 1537)])
def test_openverse_oversize_is_refused_not_resized(tmp_path: Path, size: tuple[int, int]) -> None:
    record = {**openverse(), "width": size[0], "height": size[1]}
    client = OpenverseReplay([record])
    report = c.collect(
        tmp_path, config().collector, prompts(), client, rights_model=model_session()
    )
    assert report["total_images"] == 0 and client.downloads == 0
    entry = report["rejections"][0]
    assert entry["reason"] == "rendition_unavailable_oversize" and entry["site"] == "rendition"
    assert entry["excerpt"] == f"{size[0]}x{size[1]}"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda record: record.pop("width"),
        lambda record: record.pop("height"),
        lambda record: record.update(width=None),
        lambda record: record.update(width=True),
        lambda record: record.update(height="8"),
        lambda record: record.update(width=0),
    ],
)
def test_openverse_without_dimensions_is_refused(mutate: Any) -> None:
    record = openverse()
    mutate(record)
    with pytest.raises(ToolError, match="missing_dimensions"):
        c.openverse_candidate(record, config().collector, rights_model=model_session())


def test_openverse_original_larger_than_stated_is_refused(tmp_path: Path) -> None:
    # A fitting original is bound by the long side, not by its exact stated size (the stored
    # pixels are EXIF-oriented); an image beyond the long side is refused whatever it was stated.
    big = OpenverseReplay([openverse()], data=sized_png(2000, 2000))
    report = c.collect(tmp_path, config().collector, prompts(), big, rights_model=model_session())
    assert report["total_images"] == 0
    assert report["rejections"][0]["reason"] == "rendition_unavailable_oversize"


# --- binding of the stored record -------------------------------------------------------------


def dump(candidate: c.Candidate) -> dict[str, Any]:
    return json.loads(json.dumps(candidate.model_dump()))


@pytest.mark.parametrize(
    ("change", "rejected"),
    [
        ({}, False),
        ({"rendition_height": 1151}, True),
        ({"rendition_width": 1500}, True),
        ({"scaled": False}, True),
        ({"download_url": ORIGINAL}, True),
        ({"download_url": thumb(1536, directory="b/bc")}, True),
        ({"original_url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Other.png"}, True),
        ({"original_width": 1000}, True),
        ({"original_height": 2900}, True),
        ({"remote_sha1": None}, True),
        ({"pageid": None}, True),
        ({"pageid": 0}, True),
        ({"file_timestamp": "2026-01-02T03:04:05"}, True),
        ({"file_timestamp": None}, True),
        ({"file_timestamp": "yesterday"}, True),
        ({"api_thumb_width": None}, True),
        ({"api_thumb_height": None}, True),
        ({"api_thumb_width": 1920}, False),
    ],
)
def test_scaled_candidate_binding_is_validated(change: dict[str, Any], rejected: bool) -> None:
    good = dump(c.commons_candidate(oversize(), config().collector, rights_model=model_session()))
    if rejected:
        with pytest.raises(ValueError):
            c.Candidate.model_validate({**good, **change})
    else:
        assert c.Candidate.model_validate({**good, **change})


@pytest.mark.parametrize(
    "change",
    [
        {"api_thumb_width": 8, "api_thumb_height": 8},
        {"download_url": thumb(8)},
        {"rendition_width": 7},
        {"original_url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Other.png"},
        {"scaled": True},
    ],
)
def test_fitting_candidate_binding_is_validated(change: dict[str, Any]) -> None:
    good = dump(c.commons_candidate(commons(), config().collector, rights_model=model_session()))
    with pytest.raises(ValueError):
        c.Candidate.model_validate({**good, **change})


@pytest.mark.parametrize(
    "change",
    [
        {"pageid": 1},
        {"remote_sha1": "0" * 40},
        {"file_timestamp": "2026-01-02T03:04:05Z"},
        {"scaled": True, "download_url": thumb(8), "rendition_width": 4, "rendition_height": 4},
        {"original_width": 9, "rendition_width": 9},
        {"original_height": 9, "rendition_height": 9},
        {
            "original_url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Other.png",
            "download_url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Other.png",
        },
    ],
)
def test_openverse_candidate_binding_is_validated(change: dict[str, Any]) -> None:
    good = dump(
        c.openverse_candidate(openverse(), config().collector, rights_model=model_session())
    )
    with pytest.raises(ValueError):
        c.Candidate.model_validate({**good, **change})


def manifest_for(candidate: c.Candidate, **change: Any) -> c.ReferenceManifest:
    return c.ReferenceManifest(
        **{
            **candidate.model_dump(),
            "schema_version": c.SCHEMA,
            "retrieval_time": datetime.now(UTC).isoformat(),
            "sha256": "a" * 64,
            "download_sha256": "b" * 64,
            "size_bytes": 10,
            "width": candidate.rendition_width,
            "height": candidate.rendition_height,
            "prompt_ids_requested": ["e2e-0"],
            "status": "quarantined",
            "origins": [candidate],
            **change,
        }
    )


@pytest.mark.parametrize(
    ("size", "admitted"),
    [
        ((1536, 1152), True),
        ((1536, 1153), True),
        ((1536, 1154), False),
        ((1535, 1152), False),
        ((4000, 3000), False),
    ],
)
def test_manifest_pixels_must_match_the_rendition(size: tuple[int, int], admitted: bool) -> None:
    candidate = c.commons_candidate(oversize(), config().collector, rights_model=model_session())
    if admitted:
        assert manifest_for(candidate, width=size[0], height=size[1])
    else:
        with pytest.raises(ValueError, match="rendition_mismatch"):
            manifest_for(candidate, width=size[0], height=size[1])


# --- the official request and download transport ---------------------------------------------


def test_search_requests_the_configured_rendition_and_the_binding_fields() -> None:
    urls: list[str] = []

    def exchange(
        url: str, limit: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        urls.append(url)
        return 200, {}, b'{"results": []}'

    for cfg in (
        config().collector,
        config(rendition_long_side=1024, rendition_max_long_side=2048).collector,
    ):
        client = c.OfficialClient(
            cfg,
            exchange=exchange,
            sleep=lambda _: None,
            transfer_chunk_bytes=model_config().asset_chunk_bytes,
        )
        client.search("wikimedia", "dog", 1, {})
        query = parse_qs(urlsplit(urls[-1]).query)
        assert query["iiurlwidth"] == query["iiurlheight"] == [str(cfg.rendition_long_side)]
        assert set(query["iiprop"][0].split("|")) == {
            "url",
            "size",
            "sha1",
            "timestamp",
            "extmetadata",
        }
        assert query["prop"] == ["imageinfo|categories"]


def test_rendition_download_uses_the_original_transport_rules() -> None:
    cfg = config().collector
    seen: list[tuple[str, dict[str, str]]] = []

    def exchange(
        url: str, limit: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        seen.append((url, headers))
        return 200, {"content-type": "image/png"}, b"data"

    client = c.OfficialClient(
        cfg,
        exchange=exchange,
        sleep=lambda _: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    assert client.get(thumb(1536), image=True, source="wikimedia")[1] == b"data"
    assert seen[0][0] == thumb(1536) and seen[0][1]["User-Agent"] == cfg.user_agent
    for url in (
        thumb(1536).replace("upload.wikimedia.org", "commons.wikimedia.org"),
        thumb(1536).replace("https", "http"),
    ):
        with pytest.raises(ToolError):
            client.get(url, image=True, source="wikimedia")
    redirected = c.OfficialClient(
        cfg,
        exchange=lambda *a: (302, {"location": ORIGINAL}, b""),
        sleep=lambda _: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    with pytest.raises(ToolError, match="redirect_refused"):
        redirected.get(thumb(1536), image=True, source="wikimedia")


def test_truncated_rendition_payload_leaves_nothing_behind(tmp_path: Path) -> None:
    cfg = config().collector
    data = sized_png(1536, 1152)
    client = RenditionClient([oversize()], {thumb(1536): data[: len(data) // 2]})
    report = c.collect(tmp_path, cfg, prompts(), client, rights_model=model_session())
    assert report["total_images"] == 0
    assert report["rejections"][0]["reason"] == "invalid_image_payload"
    assert not list((tmp_path / cfg.output_directory).glob("*/*"))
    assert not list((tmp_path / cfg.output_directory).glob(".staging-*"))


# ---------------------------------------------------------------------------------------------
# Configuration: rendition_long_side and rendition_max_long_side (no hidden default).
# ---------------------------------------------------------------------------------------------


def raw_config(**collector: Any) -> dict[str, Any]:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["collector"].update(collector)
    return raw


def test_example_profile_carries_the_user_value_and_both_keys() -> None:
    cfg = EvaluationConfig.model_validate(raw_config()).collector
    assert (cfg.rendition_long_side, cfg.rendition_max_long_side) == (1536, 1920)
    for name in ("rendition_long_side", "rendition_max_long_side"):
        assert CollectorConfig.model_fields[name].is_required()
        raw = raw_config()
        del raw["collector"][name]
        with pytest.raises(ValueError):
            EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize("value", [0, -1, True, 1536.5, "1536", None, [1536]])
def test_rendition_long_side_refusals(value: Any) -> None:
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw_config(rendition_long_side=value))


@pytest.mark.parametrize("value", [511, 0, True, 1920.5, "1920", None])
def test_rendition_max_long_side_refusals(value: Any) -> None:
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw_config(rendition_max_long_side=value))


def test_rendition_sides_have_no_source_ceiling() -> None:
    """R3-CONFIG-CLEANUP A4 (decision 315): the former 2048 and 4096 ceilings are gone."""

    wide = EvaluationConfig.model_validate(
        raw_config(rendition_long_side=4096, rendition_max_long_side=8192)
    ).collector
    assert (wide.rendition_long_side, wide.rendition_max_long_side) == (4096, 8192)


@pytest.mark.parametrize(
    ("long_side", "max_side", "valid"),
    [
        (1536, 1536, True),
        (1536, 1535, False),
        (2048, 1920, False),
        (2048, 2048, True),
        (512, 512, True),
        (2048, 4096, True),
        (1024, 640, False),
    ],
)
def test_the_delivered_ceiling_cannot_be_below_the_requested_side(
    long_side: int, max_side: int, valid: bool
) -> None:
    raw = raw_config(rendition_long_side=long_side, rendition_max_long_side=max_side)
    if valid:
        cfg = EvaluationConfig.model_validate(raw).collector
        assert (cfg.rendition_long_side, cfg.rendition_max_long_side) == (long_side, max_side)
    else:
        with pytest.raises(ValueError, match="invalid_rendition_bounds"):
            EvaluationConfig.model_validate(raw)


# ---------------------------------------------------------------------------------------------
# Downstream: review, promote, label manifest and cached_assets accept renditions unchanged.
# ---------------------------------------------------------------------------------------------


def rendition_assets(root: Path) -> tuple[EvaluationConfig, dict[str, c.ReferenceManifest]]:
    base = config(rendition_long_side=512, rendition_max_long_side=640)
    raw = base.model_dump()
    raw["review"].update(batch_size=1, max_claude_calls=1)
    payload = json.dumps(prompts()).encode()
    (root / "fixture-prompts.json").write_bytes(payload)
    raw["prompt_set"] = {
        "file": "fixture-prompts.json",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "expected_count": 1,
    }
    cfg = EvaluationConfig.model_validate(raw)
    page = oversize(width=2000, height=1000, rendition=512)
    client = RenditionClient([page], {thumb(512): sized_png(512, 256)})
    report = c.collect(root, cfg.collector, prompts(), client, rights_model=model_session())
    assert report["total_images"] == 1, report["rejections"]
    assets = c.cached_assets(
        root, root / cfg.collector.output_directory, cfg.collector, rights_model=model_session()
    )
    assert all(manifest.scaled for manifest in assets.values())
    return cfg, assets


@pytest.mark.asyncio
async def test_review_and_promote_keep_the_rendition_binding(tmp_path: Path) -> None:
    cfg, assets = rendition_assets(tmp_path)
    digest = next(iter(assets))
    quarantined = tmp_path / cfg.review.quarantine_directory / digest
    manifest_bytes = (quarantined / "manifest.json").read_bytes()
    client = ClaudeDouble()
    await r.review(
        tmp_path,
        cfg,
        prompts(),
        claude_resolved(cfg),
        lambda _: client,
        lambda _: 1,
        rights_model=model_session(),
    )
    assert client.calls == 1
    assert r.promote(tmp_path, cfg, rights_model=model_session()) == [digest]
    approved = tmp_path / cfg.review.approved_directory
    promoted = c.cached_assets(
        tmp_path, approved, cfg.collector, require_approval=True, rights_model=model_session()
    )
    assert promoted == assets  # Every rendition field survives promotion unchanged.
    assert (approved / digest / "manifest.json").read_bytes() == manifest_bytes
    record = json.loads((approved / digest / "approval.json").read_text(encoding="utf-8"))
    assert record["decision"] == "approved" and record["sha256"] == digest
    assert record["manifest_sha256"] == hashlib.sha256(manifest_bytes).hexdigest()
    # A second collection sees the approved rendition and fetches nothing new.
    again = RenditionClient(
        [oversize(width=2000, height=1000, rendition=512)], {thumb(512): sized_png(512, 256)}
    )
    report = c.collect(
        tmp_path,
        cfg.collector,
        prompts(),
        again,
        cfg.review.approved_directory,
        rights_model=model_session(),
    )
    assert again.downloads == 0 and report["total_images"] == 1


def test_a_tampered_rendition_binding_is_refused_on_reload(tmp_path: Path) -> None:
    cfg, assets = rendition_assets(tmp_path)
    digest = next(iter(assets))
    path = tmp_path / cfg.review.quarantine_directory / digest / "manifest.json"
    original = json.loads(path.read_text(encoding="utf-8"))
    for field, value in (
        ("rendition_width", 400),
        ("original_width", 600),
        ("download_url", ORIGINAL),
        ("scaled", False),
    ):
        path.write_text(json.dumps({**original, field: value}), encoding="utf-8")
        with pytest.raises((ValueError, ToolError)):
            c.cached_assets(
                tmp_path,
                tmp_path / cfg.review.quarantine_directory,
                cfg.collector,
                rights_model=model_session(),
            )
    path.write_text(json.dumps(original), encoding="utf-8")
    assert (
        c.cached_assets(
            tmp_path,
            tmp_path / cfg.review.quarantine_directory,
            cfg.collector,
            rights_model=model_session(),
        )
        == assets
    )


def test_rendition_manifest_feeds_the_label_manifest_and_page(tmp_path: Path) -> None:
    from scripts.r3_e2e.generate_label_page import generate_label_page

    cfg, assets = rendition_assets(tmp_path)
    rows = r.needs_user_manifest(tmp_path, cfg, assets, {})
    assert [row["sha256"] for row in rows] == list(assets)
    input_path = tmp_path / "reference-labels.json"
    input_path.write_text(json.dumps(rows), encoding="utf-8")
    generate_label_page(
        input_path, 1, tmp_path / "public", "1.0", tmp_path, key_dir=tmp_path / "private"
    )
    assert (tmp_path / "public/index.html").exists()


def test_label_manifest_command_accepts_renditions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(r, "load_session", lambda *_: model_session())
    cfg, assets = rendition_assets(tmp_path)
    raw = cfg.model_dump()
    raw["collector"]["network_enabled"] = False
    cfg = EvaluationConfig.model_validate(raw)
    monkeypatch.setattr(r, "load_config", lambda *a: cfg)
    monkeypatch.setattr(
        r, "load_runtime_settings", lambda *a: pytest.fail("No provider profile needed")
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "reviewer",
            "label-manifest",
            "--project-root",
            str(tmp_path),
            "--config",
            "unused",
            "--rights-model-config",
            "fixture-model",
        ],
    )
    assert r.main() == 0
    path = tmp_path / cfg.review.quarantine_directory / "needs-user-label-manifest.json"
    assert len(json.loads(path.read_text(encoding="utf-8"))) == len(assets)


# ---------------------------------------------------------------------------------------------
# Rejection evidence.
# ---------------------------------------------------------------------------------------------


def rejected_page(**fields: str) -> dict[str, Any]:
    page = commons()
    for key, value in fields.items():
        page["imageinfo"][0]["extmetadata"][key] = {"value": value}
    return page


def test_a_refusal_without_a_site_has_none(tmp_path: Path) -> None:
    # a3: the not-listed refusal names its allowlist site, the field and the licence.
    cfg = config(accepted_licenses=["CC0-1.0"]).collector
    report = c.collect(
        tmp_path, cfg, prompts(), ReplayClient(records=[commons()]), rights_model=model_session()
    )
    (entry,) = report["rejections"]
    assert (entry["reason"], entry["site"], entry["excerpt"]) == (
        "license_not_configured",
        "license_allowlist",
        "CC-BY-4.0",
    )
    assert entry["field"] == "model.license_id"
    assert entry["context"] == "CC-BY-4.0 is not in collector.accepted_licenses"
    assert entry["rights"]["License"] == "cc-by-4.0"


def test_evidence_is_bounded(tmp_path: Path) -> None:
    page = rejected_page(Permission="y" * 9000, UsageTerms="x" * 5000)
    page["categories"] = [{"title": "z" * 500}] * 100
    session = model_session(policy_allowed=False)
    report = c.collect(
        tmp_path, config().collector, prompts(), ReplayClient(records=[page]), rights_model=session
    )
    (entry,) = report["rejections"]
    limits = session.config
    assert len(entry["rights"]["Permission"]) == limits.permission_evidence_characters
    assert len(entry["rights"]["UsageTerms"]) == limits.evidence_text_characters
    assert len(entry["categories"]) == limits.evidence_category_limit
    assert all(len(value) <= limits.evidence_text_characters for value in entry["categories"])
    assert report["total_images"] == 0 and report["human_review"] == [entry]


def test_a_malformed_record_is_reported_without_rights(tmp_path: Path) -> None:
    client = ReplayClient(records=[cast(Any, 5)])
    report = c.collect(
        tmp_path, config().collector, prompts(), client, rights_model=model_session()
    )
    (entry,) = report["rejections"]
    assert entry == {
        "prompt_id": "e2e-0",
        "api": "wikimedia",
        "reason": "invalid_candidate",
        "site": None,
        "excerpt": None,
        "field": None,
        "context": None,
    }


def test_download_time_rejections_carry_the_same_evidence(tmp_path: Path) -> None:
    page = commons()
    page["imageinfo"][0]["sha1"] = "0" * 40
    report = c.collect(
        tmp_path,
        config().collector,
        prompts(),
        ReplayClient(records=[page]),
        rights_model=model_session(),
    )
    (entry,) = report["rejections"]
    assert entry["reason"] == "remote_hash_mismatch" and entry["rights"]["License"] == "cc-by-4.0"


# ---------------------------------------------------------------------------------------------
# --metadata-only.
# ---------------------------------------------------------------------------------------------


def mixed_records() -> list[dict[str, Any]]:
    base = "https://upload.wikimedia.org/wikipedia/commons/a/ab/"
    return [
        commons(url=base + "one.png"),
        commons(url=base + "two.png", data=png("blue")),
        oversize(),
        drop("thumburl"),
    ]


def test_metadata_only_downloads_nothing_and_writes_only_the_report(tmp_path: Path) -> None:
    cfg = config(per_concept_limit=5, total_limit=5).collector
    client = RenditionClient(mixed_records(), {})
    report = c.collect(
        tmp_path,
        cfg,
        prompts(),
        client,
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
    assert client.downloads == 0 and client.urls == []
    assert [p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()] == [
        REPORT
    ]
    assert json.loads((tmp_path / REPORT).read_text(encoding="utf-8")) == json.loads(
        json.dumps(report)
    )
    assert (
        report["mode"] == "metadata_only" and report["total_images"] == len(report["admitted"]) == 3
    )
    assert {row["scaled"] for row in report["admitted"]} == {False, True}
    assert {e["reason"] for e in report["rejections"]} >= {"rendition_unavailable"}
    assert not (tmp_path / cfg.output_directory).exists()


def test_metadata_only_uses_the_same_admission_as_a_collection(tmp_path: Path) -> None:
    cfg = config(per_concept_limit=9, total_limit=9).collector
    metadata_root, collect_root = tmp_path / "meta", tmp_path / "full"
    metadata_root.mkdir()
    collect_root.mkdir()
    base = "https://upload.wikimedia.org/wikipedia/commons/a/ab/"
    payloads = {
        base + "one.png": png(),
        base + "two.png": png("blue"),
        thumb(1536): sized_png(1536, 1152),
    }
    meta = c.collect(
        metadata_root,
        cfg,
        prompts(),
        RenditionClient(mixed_records(), payloads),
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
    full = c.collect(
        collect_root,
        cfg,
        prompts(),
        RenditionClient(mixed_records(), payloads),
        rights_model=model_session(),
    )
    assert meta["total_images"] == full["total_images"] == 3

    def summary(report: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [(e["api"], e["reason"], e["site"], e["title"]) for e in report["rejections"]]

    assert summary(meta) == summary(full)


def test_metadata_only_applies_the_same_caps(tmp_path: Path) -> None:
    base = "https://upload.wikimedia.org/wikipedia/commons/a/ab/"
    records = [commons(url=f"{base}{n}.png") for n in range(5)]
    cfg = config(per_concept_limit=2, total_limit=3).collector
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
    assert report["total_images"] == 2 and len(report["admitted"]) == 2
    assert [(x["count"], x["status"]) for x in report["concepts"]] == [(2, "complete")]
    # The total limit stops the search before the next concept asks for anything.
    one = config(per_concept_limit=1, total_limit=1).collector
    client = ReplayClient(records=records)
    # A report is a new file: the second run writes another one.
    second = REPORT.replace(".json", "-2.json")
    report = c.collect(
        tmp_path,
        one,
        prompts(2),
        client,
        metadata_only=True,
        report_path=second,
        rights_model=model_session(),
    )
    assert report["total_images"] == 1
    assert [(x["count"], x["status"]) for x in report["concepts"]] == [
        (1, "complete"),
        (0, "incomplete"),
    ]
    assert len(client.searches) == 1


def test_metadata_only_leaves_existing_stores_untouched(tmp_path: Path) -> None:
    cfg = config().collector
    quarantine = tmp_path / cfg.output_directory
    quarantine.mkdir(parents=True)
    (quarantine / "stray.txt").write_text("keep", encoding="utf-8")
    junk = tmp_path / "data/private/r3-e2e/references/approved"
    junk.mkdir(parents=True)
    (junk / "junk.txt").write_text("not a reference", encoding="utf-8")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    c.collect(
        tmp_path,
        cfg,
        prompts(),
        ReplayClient(),
        "data/private/r3-e2e/references/approved",
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
    after = {
        p: p.read_bytes()
        for p in tmp_path.rglob("*")
        if p.is_file() and p.name != "metadata-report.json"
    }
    assert after == before and not (quarantine / ".collector.lock").exists()


def test_metadata_only_runs_beside_a_collector_holding_the_lock(tmp_path: Path) -> None:
    cfg = config().collector
    quarantine = tmp_path / cfg.output_directory
    quarantine.mkdir(parents=True)
    (quarantine / ".collector.lock").write_text("", encoding="utf-8")
    report = c.collect(
        tmp_path,
        cfg,
        prompts(),
        ReplayClient(),
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
    assert report["total_images"] == 1 and (quarantine / ".collector.lock").exists()


@pytest.mark.parametrize(
    ("metadata_only", "report_path", "message"),
    [
        (True, None, "report_file_requires_metadata_only"),
        (False, REPORT, "report_file_requires_metadata_only"),
        (
            True,
            "data/private/r3-e2e/references/quarantine/report.json",
            "report_file_in_reference_storage",
        ),
        (
            True,
            "data/private/r3-e2e/references/approved/report.json",
            "report_file_in_reference_storage",
        ),
        (True, "data/other/report.json", "outside_private_area"),
        (True, "../report.json", "unsafe_path"),
        (True, "data/private/r3-e2e/../../x.json", "unsafe_path"),
        (True, "data/private/r3-e2e/.secrets/x.json", "unsafe_path"),
        (True, "data/private/r3-e2e/report.json:stream", "unsafe_path"),
    ],
)
def test_metadata_only_report_path_is_validated_before_any_request(
    tmp_path: Path, metadata_only: bool, report_path: str | None, message: str
) -> None:
    client = ReplayClient()
    with pytest.raises(ToolError, match=message):
        c.collect(
            tmp_path,
            config().collector,
            prompts(),
            client,
            "data/private/r3-e2e/references/approved",
            metadata_only=metadata_only,
            report_path=report_path,
            rights_model=model_session(),
        )
    assert client.searches == [] and client.downloads == 0


def test_metadata_only_through_the_official_client_keeps_pacing_user_agent_and_hosts(
    tmp_path: Path,
) -> None:
    cfg = config(requests_per_second=0.5, per_concept_limit=2).collector
    calls: list[tuple[str, dict[str, str]]] = []
    page = json.dumps({"query": {"pages": {"1": commons()}}}).encode()

    def exchange(
        url: str, limit: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        calls.append((url, headers))
        host = urlsplit(url).hostname
        return (
            200,
            {},
            page if host == "commons.wikimedia.org" else b'{"results": [], "next": null}',
        )

    now = [0.0]
    sleeps: list[float] = []
    client = c.OfficialClient(
        cfg,
        exchange=exchange,
        sleep=sleeps.append,
        clock=lambda: now[0],
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    report = c.collect(
        tmp_path,
        cfg,
        prompts(),
        client,
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
    assert report["total_images"] == 1
    assert [urlsplit(url).hostname for url, _ in calls] == [
        "commons.wikimedia.org",
        "api.openverse.org",
    ]
    assert all(headers["User-Agent"] == cfg.user_agent for _, headers in calls)
    assert sleeps == [2.0]  # One request every 2 s at 0.5 requests per second.


def test_metadata_only_honours_throttling_and_records_the_stop(tmp_path: Path) -> None:
    cfg = config().collector
    now = [0.0]
    sleeps: list[float] = []

    def exchange(
        url: str, limit: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        if urlsplit(url).hostname == "commons.wikimedia.org":
            return 503, {"retry-after": "2"}, b""
        return 200, {}, b'{"results": [], "next": null}'

    client = c.OfficialClient(
        cfg,
        exchange=exchange,
        sleep=sleeps.append,
        clock=lambda: now[0],
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    report = c.collect(
        tmp_path,
        cfg,
        prompts(),
        client,
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
    assert report["source_stops"] == {"wikimedia": "consecutive_throttle_limit"}
    assert report["total_images"] == 0 and report["status"] == "incomplete"
    # Two Retry-After waits of the throttled source, then the one-second pacing of the next API.
    assert sleeps == [2.0, 2.0, 1.0]


# ---------------------------------------------------------------------------------------------
# Quarantine purge for a re-collection.
# ---------------------------------------------------------------------------------------------

RECORDS = "data/private/r3-e2e/review-records.json"


def legacy_entry(root: Path, cfg: CollectorConfig, color: str = "green", **manifest: Any) -> str:
    """A first-run entry: the old manifest shape, which the current schema no longer reads."""
    data = png(color)
    digest = hashlib.sha256(data).hexdigest()
    directory = root / cfg.output_directory / digest
    directory.mkdir(parents=True)
    (directory / "image.png").write_bytes(data)
    body = {
        "schema_version": c.SCHEMA,
        "api": "wikimedia",
        "sha256": digest,
        "size_bytes": len(data),
        "status": "quarantined",
        "download_url": ORIGINAL,
        **manifest,
    }
    (directory / "manifest.json").write_text(json.dumps(body), encoding="utf-8")
    return digest


def populated(root: Path) -> tuple[CollectorConfig, list[str]]:
    cfg = config(per_concept_limit=2).collector
    c.collect(root, cfg, prompts(), ReplayClient(records=[commons()]), rights_model=model_session())
    current = [
        p.name
        for p in (root / cfg.output_directory).iterdir()
        if re.fullmatch("[0-9a-f]{64}", p.name)
    ]
    return cfg, [*current, legacy_entry(root, cfg)]


def listing(root: Path, cfg: CollectorConfig) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in (root / cfg.output_directory).rglob("*"))


def test_purge_dry_run_lists_and_removes_nothing(tmp_path: Path) -> None:
    cfg, digests = populated(tmp_path)
    before = listing(tmp_path, cfg)
    summary = c.purge_quarantine(tmp_path, cfg, confirm=False)
    assert summary["mode"] == "purge_dry_run" and summary["removed"] == 0
    assert sorted(e["sha256"] for e in summary["entries"]) == sorted(digests)
    assert listing(tmp_path, cfg) == before


def test_purge_removes_only_the_entries_and_keeps_the_report(tmp_path: Path) -> None:
    cfg, digests = populated(tmp_path)
    summary = c.purge_quarantine(tmp_path, cfg, confirm=True)
    assert summary["removed"] == len(digests) == 2
    assert listing(tmp_path, cfg) == [f"{cfg.output_directory}/collection-report.json"]
    assert c.purge_quarantine(tmp_path, cfg, confirm=True)["removed"] == 0
    assert (
        c.collect(
            tmp_path,
            cfg,
            prompts(),
            ReplayClient(records=[commons()]),
            rights_model=model_session(),
        )["total_images"]
        == 1
    )


def test_purge_of_a_missing_directory_is_empty(tmp_path: Path) -> None:
    assert c.purge_quarantine(tmp_path, config().collector, confirm=True)["entries"] == []


def test_purge_marks_which_entries_carry_the_rendition_binding(tmp_path: Path) -> None:
    cfg, _ = populated(tmp_path)
    flags = sorted(
        e["rendition_bound"] for e in c.purge_quarantine(tmp_path, cfg, confirm=False)["entries"]
    )
    assert flags == [False, True]


def corrupt_manifest(path: Path, **change: Any) -> None:
    body = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**body, **change}), encoding="utf-8")


def flip_last_byte(path: Path) -> None:
    data = bytearray(path.read_bytes())
    data[-1] ^= 0x01
    path.write_bytes(bytes(data))


def add_file(directory: Path, name: str = "approval.json") -> None:
    (directory / name).write_text("{}", encoding="utf-8")


@pytest.mark.parametrize(
    ("label", "damage", "message"),
    [
        (
            "approval file",
            lambda root, cfg, bad: add_file(root / cfg.output_directory / bad),
            "unexpected_quarantine_content",
        ),
        (
            "extra image",
            lambda root, cfg, bad: add_file(root / cfg.output_directory / bad, "extra.png"),
            "unexpected_quarantine_content",
        ),
        (
            "missing manifest",
            lambda root, cfg, bad: (root / cfg.output_directory / bad / "manifest.json").unlink(),
            "unexpected_quarantine_content",
        ),
        (
            "subdirectory",
            lambda root, cfg, bad: (root / cfg.output_directory / bad / "nested").mkdir(),
            "unexpected_quarantine_content",
        ),
        (
            "sha256 differs",
            lambda root, cfg, bad: corrupt_manifest(
                root / cfg.output_directory / bad / "manifest.json", sha256="0" * 64
            ),
            "quarantine_entry_not_collector_bound",
        ),
        (
            "status approved",
            lambda root, cfg, bad: corrupt_manifest(
                root / cfg.output_directory / bad / "manifest.json", status="approved"
            ),
            "quarantine_entry_not_collector_bound",
        ),
        (
            "schema differs",
            lambda root, cfg, bad: corrupt_manifest(
                root / cfg.output_directory / bad / "manifest.json", schema_version="other"
            ),
            "quarantine_entry_not_collector_bound",
        ),
        (
            "size differs",
            lambda root, cfg, bad: corrupt_manifest(
                root / cfg.output_directory / bad / "manifest.json", size_bytes=1
            ),
            "quarantine_entry_not_collector_bound",
        ),
        (
            "size is a bool",
            lambda root, cfg, bad: corrupt_manifest(
                root / cfg.output_directory / bad / "manifest.json", size_bytes=True
            ),
            "quarantine_entry_not_collector_bound",
        ),
        (
            "image tampered",
            lambda root, cfg, bad: (root / cfg.output_directory / bad / "image.png").write_bytes(
                png("yellow")
            ),
            "quarantine_entry_not_collector_bound",
        ),
        (
            "image byte flipped, same size",
            lambda root, cfg, bad: flip_last_byte(root / cfg.output_directory / bad / "image.png"),
            "quarantine_entry_not_collector_bound",
        ),
        (
            "manifest is a list",
            lambda root, cfg, bad: (root / cfg.output_directory / bad / "manifest.json").write_text(
                "[]",
                encoding="utf-8",
            ),
            "quarantine_entry_not_collector_bound",
        ),
        (
            "duplicate keys",
            lambda root, cfg, bad: (root / cfg.output_directory / bad / "manifest.json").write_text(
                '{"status": "quarantined", "status": "approved"}',
                encoding="utf-8",
            ),
            "duplicate_json_key",
        ),
        (
            "oversize manifest",
            lambda root, cfg, bad: (root / cfg.output_directory / bad / "manifest.json").write_text(
                " " * (cfg.max_api_bytes + 1),
                encoding="utf-8",
            ),
            "input_too_large",
        ),
        (
            "non-hex directory",
            lambda root, cfg, bad: (root / cfg.output_directory / "not-a-digest").mkdir(),
            "unexpected_reference_artifact",
        ),
        (
            "uppercase digest",
            lambda root, cfg, bad: (root / cfg.output_directory / ("A" * 64)).mkdir(),
            "unexpected_reference_artifact",
        ),
        (
            "staging directory",
            lambda root, cfg, bad: (root / cfg.output_directory / ".staging-abc").mkdir(),
            "unexpected_reference_artifact",
        ),
        (
            "stray file",
            lambda root, cfg, bad: (root / cfg.output_directory / "notes.txt").write_text(
                "x", encoding="utf-8"
            ),
            "unexpected_reference_artifact",
        ),
        (
            "label manifest",
            lambda root, cfg, bad: (
                root / cfg.output_directory / "needs-user-label-manifest.json"
            ).write_text("[]", encoding="utf-8"),
            "unexpected_reference_artifact",
        ),
        (
            "digest-named file",
            lambda root, cfg, bad: (root / cfg.output_directory / ("a" * 64)).write_text(
                "x", encoding="utf-8"
            ),
            "unexpected_reference_artifact",
        ),
        (
            "collector running",
            lambda root, cfg, bad: (root / cfg.output_directory / ".collector.lock").write_text(
                "", encoding="utf-8"
            ),
            "collector_already_running_or_unclean_stop",
        ),
    ],
)
def test_purge_refuses_everything_when_one_entry_is_not_the_collectors(
    tmp_path: Path, label: str, damage: Any, message: str
) -> None:
    cfg = config().collector
    bad = legacy_entry(tmp_path, cfg, "blue")
    good = legacy_entry(tmp_path, cfg, "green")
    damage(tmp_path, cfg, bad)
    before = {
        p: p.read_bytes() for p in (tmp_path / cfg.output_directory).rglob("*") if p.is_file()
    }
    with pytest.raises(ToolError, match=message):
        c.purge_quarantine(tmp_path, cfg, confirm=True)
    assert {
        p: p.read_bytes() for p in (tmp_path / cfg.output_directory).rglob("*") if p.is_file()
    } == before, label
    assert (tmp_path / cfg.output_directory / good / "image.png").exists()


def test_purge_refuses_while_review_records_exist(tmp_path: Path) -> None:
    cfg = config().collector
    digest = legacy_entry(tmp_path, cfg)
    (tmp_path / RECORDS).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / RECORDS).write_text("[]", encoding="utf-8")
    with pytest.raises(ToolError, match="review_records_present"):
        c.purge_quarantine(tmp_path, cfg, confirm=True, review_records=RECORDS)
    assert (tmp_path / cfg.output_directory / digest / "image.png").exists()
    (tmp_path / RECORDS).unlink()
    assert c.purge_quarantine(tmp_path, cfg, confirm=True, review_records=RECORDS)["removed"] == 1


def test_purge_never_follows_a_link(tmp_path: Path) -> None:
    cfg = config().collector
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "image.png").write_bytes(b"keep")
    (outside / "manifest.json").write_text("{}", encoding="utf-8")
    digest = "c" * 64
    (tmp_path / cfg.output_directory).mkdir(parents=True)
    try:
        os.symlink(outside, tmp_path / cfg.output_directory / digest, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not permitted here")
    with pytest.raises(ToolError, match="linked_path"):
        c.purge_quarantine(tmp_path, cfg, confirm=True)
    assert (outside / "image.png").read_bytes() == b"keep"


def test_purge_refuses_an_entry_that_reports_as_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import stat
    from types import SimpleNamespace

    cfg = config().collector
    digest = legacy_entry(tmp_path, cfg)
    other = legacy_entry(tmp_path, cfg, "blue")
    original = Path.lstat

    def linked(self: Path) -> Any:
        if self.name == digest:
            return SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0)
        return original(self)

    monkeypatch.setattr(Path, "lstat", linked)
    with pytest.raises(ToolError, match="linked_path"):
        c.purge_quarantine(tmp_path, cfg, confirm=True)
    monkeypatch.undo()
    assert (tmp_path / cfg.output_directory / digest / "image.png").exists()
    assert (tmp_path / cfg.output_directory / other / "image.png").exists()


def test_purge_cannot_target_a_directory_outside_the_private_area(tmp_path: Path) -> None:
    cfg = config().collector.model_copy(update={"output_directory": "data/other/quarantine"})
    with pytest.raises(ToolError, match="outside_private_area"):
        c.purge_quarantine(tmp_path, cfg, confirm=True)


# --- command line -----------------------------------------------------------------------------


def run_main(
    monkeypatch: pytest.MonkeyPatch,
    root: Path,
    *flags: str,
    cfg: EvaluationConfig | None = None,
    client: Any = None,
) -> int:
    monkeypatch.setattr(c, "load_session", lambda *_: model_session())
    evaluation = cfg or config()
    monkeypatch.setattr(c, "load_config", lambda *a: evaluation)
    monkeypatch.setattr(c, "configured_prompts", lambda *a: prompts())
    if client is not None:

        def client_factory(_config, *, transfer_chunk_bytes):
            assert transfer_chunk_bytes == model_session().config.asset_chunk_bytes
            return client

        monkeypatch.setattr(c, "OfficialClient", client_factory)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "collector",
            "--project-root",
            str(root),
            "--config",
            "unused",
            *flags,
            "--rights-model-config",
            "fixture-model",
        ],
    )
    return c.main()


def test_cli_purge_is_a_dry_run_unless_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg, digests = populated(tmp_path)
    assert run_main(monkeypatch, tmp_path, "--purge-quarantine") == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "purge_dry_run"
    assert len(listing(tmp_path, cfg)) > 2
    assert run_main(monkeypatch, tmp_path, "--purge-quarantine", "--confirm-purge") == 0
    assert json.loads(capsys.readouterr().out)["removed"] == len(digests)
    assert listing(tmp_path, cfg) == [f"{cfg.output_directory}/collection-report.json"]


@pytest.mark.parametrize(
    "flags",
    [
        ("--confirm-purge",),
        ("--purge-quarantine", "--metadata-only"),
        ("--purge-quarantine", "--dry-run"),
        ("--purge-quarantine", "--report-file", REPORT),
        ("--metadata-only",),
        ("--report-file", REPORT),
    ],
)
def test_cli_refuses_inconsistent_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: tuple[str, ...],
) -> None:
    assert run_main(monkeypatch, tmp_path, *flags, client=ReplayClient()) == 2
    assert capsys.readouterr().out.startswith("collector refused: ToolError")
    assert not (tmp_path / "data").exists()


def test_cli_metadata_only_prints_a_summary_and_writes_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = ReplayClient(records=[commons(), rejected_page(ImageDescription="NC CC BY 4.0")])
    cfg = config(per_concept_limit=1)
    assert (
        run_main(
            monkeypatch,
            tmp_path,
            "--metadata-only",
            "--report-file",
            REPORT,
            cfg=cfg,
            client=client,
        )
        == 0
    )
    summary = json.loads(capsys.readouterr().out)
    assert (
        summary["mode"] == "metadata_only"
        and summary["total_images"] == 1
        and summary["rejections"] == 0
    )
    assert "admitted" not in summary and (tmp_path / REPORT).is_file() and client.downloads == 0


def test_cli_collection_prints_rejection_reasons_without_the_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = ReplayClient(records=[drop("thumburl"), commons()])
    cfg = config(per_concept_limit=1, total_limit=3)
    assert run_main(monkeypatch, tmp_path, cfg=cfg, client=client) == 0
    out = capsys.readouterr().out
    assert "LicenseShortName" not in out  # The evidence is in the report file, not on the console.
    summary = json.loads(out)
    assert summary["mode"] == "collect" and summary["rejection_reasons"] == {
        "rendition_unavailable": 1
    }


def test_cli_dry_run_shows_the_rendition_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(monkeypatch, tmp_path, "--dry-run") == 0
    shown = json.loads(capsys.readouterr().out)["config"]
    assert (shown["rendition_long_side"], shown["rendition_max_long_side"]) == (1536, 1920)
