"""R3-COLLECTOR-YIELD a4: Openverse page size and per-source HTTP failures.

The live metadata run b ended three concepts `failed` with `permanent_http_error` after the
anonymous Openverse API refused `page_size=50`. These tests pin: a page size per source, bounded
by each API's documented anonymous limit; a failure detail of source, status and site only; and
one source's permanent refusal never discarding the other source's results.

Fixtures are a labelled double of the HTTP exchange (`Transport`); no network.
"""

from __future__ import annotations

import json
import socket
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_r3_e2e_collector import EXAMPLE, ReplayClient, commons, config, openverse, png, prompts
from test_r3_e2e_yield import REPORT

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import (
    COMMONS_MAX_PAGE_SIZE,
    OPENVERSE_ANONYMOUS_MAX_DEPTH,
    OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE,
    CollectorConfig,
    EvaluationConfig,
    ToolError,
)
from tests.support.reference_model import model_config, model_session

SECRET_QUERY = "SECRETQUERY zebra"
USER_AGENT_EMAIL = "fixture@example.org"
CAT_URL = "https://upload.wikimedia.org/wikipedia/commons/b/bc/cat.png"
Reply = tuple[int, bytes]


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in a4 tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def pages(*records: dict[str, Any]) -> bytes:
    return json.dumps({"query": {"pages": {str(n): row for n, row in enumerate(records)}}}).encode()


def results(*records: dict[str, Any], more: bool = False) -> bytes:
    return json.dumps({"results": list(records), "next": "more" if more else None}).encode()


class Transport:
    """Labelled double of the HTTP exchange: routes by host and records every request.

    Each route is a callable from the parsed query (or the URL, for images) to (status, body).
    """

    def __init__(
        self,
        wikimedia: Callable[[dict[str, list[str]]], Reply] | None = None,
        openverse: Callable[[dict[str, list[str]]], Reply] | None = None,
        images: Callable[[str], Reply] | None = None,
    ) -> None:
        self.wikimedia = wikimedia or (lambda params: (200, pages()))
        self.openverse = openverse or (lambda params: (200, results()))
        self.images = images or (lambda url: (200, png()))
        self.requests: list[tuple[str, dict[str, list[str]], str]] = []

    def __call__(
        self, url: str, maximum: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        parts = urlsplit(url)
        params = parse_qs(parts.query)
        if parts.hostname == "api.openverse.org":
            self.requests.append(("openverse", params, url))
            status, body = self.openverse(params)
        elif parts.hostname == "commons.wikimedia.org":
            self.requests.append(("wikimedia", params, url))
            status, body = self.wikimedia(params)
        else:
            self.requests.append(("image", params, url))
            status, body = self.images(url)
            return status, {"content-type": "image/png"}, body if status == 200 else b""
        return status, {}, body if status == 200 else b""

    def count(self, source: str) -> int:
        return sum(1 for name, _, _ in self.requests if name == source)


def client_for(cfg: CollectorConfig, transport: Transport) -> c.OfficialClient:
    return c.OfficialClient(
        cfg,
        exchange=transport,
        sleep=lambda _: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )


def two_slots(**collector: Any) -> CollectorConfig:
    """Room for two files per concept, so a second source is searched after one admission."""
    return config(per_concept_limit=2, total_limit=4, minimum_total=1, **collector).collector


def concept_prompts(count: int = 1, queries: list[str] | None = None) -> list[dict[str, Any]]:
    rows = prompts(count)
    for row in rows:
        row["reference_queries"] = list(queries or ["Basenji"])
    return rows


def test_wikimedia_and_openverse_pages_carry_their_own_size() -> None:
    cfg = config().collector.model_copy(update={"page_size": 31, "openverse_page_size": 7})
    transport = Transport()
    client = client_for(cfg, transport)
    client.search("wikimedia", "q", 1, {})
    client.search("openverse", "q", 2, {})
    (_, wikimedia, _), (_, ov, _) = transport.requests
    assert wikimedia["gsrlimit"] == ["31"] and "page_size" not in wikimedia
    assert ov["page_size"] == ["7"] and ov["page"] == ["2"] and "gsrlimit" not in ov


# ---------------------------------------------------------------------------------------------
# Configuration: the two page sizes are validated against each API's anonymous limit.
# ---------------------------------------------------------------------------------------------


def raw_config(**collector: Any) -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["collector"].update(collector)
    return raw


def test_the_documented_anonymous_limits_are_the_validation_bounds() -> None:
    # Openverse restricted_features.MAX_PAGE_SIZE.anonymous / MAX_RESULT_COUNT.anonymous (12 x 20);
    # Commons: ApiQueryImageInfo::TRANSFORM_LIMIT (thumbnails rendered per call).
    assert (OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE, OPENVERSE_ANONYMOUS_MAX_DEPTH) == (20, 240)
    assert OPENVERSE_ANONYMOUS_MAX_DEPTH == 12 * OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE
    assert COMMONS_MAX_PAGE_SIZE == 50


def test_example_profile_declares_both_sizes_within_their_limits() -> None:
    cfg = EvaluationConfig.model_validate(raw_config()).collector
    assert cfg.openverse_page_size == OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE == 20
    assert cfg.page_size == COMMONS_MAX_PAGE_SIZE == 50
    for name in ("page_size", "openverse_page_size"):
        assert CollectorConfig.model_fields[name].is_required()
        raw = raw_config()
        del raw["collector"][name]
        with pytest.raises(ValueError):
            EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize("value", [21, 50, 100, 0, -1, True, 7.5, "20", None, [20]])
def test_openverse_page_size_above_the_anonymous_limit_is_refused(value: Any) -> None:
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw_config(openverse_page_size=value))


@pytest.mark.parametrize("value", [51, 500, 0, -1, True, 25.5, "50", None])
def test_commons_page_size_above_its_limit_is_refused(value: Any) -> None:
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw_config(page_size=value))


@pytest.mark.parametrize(("commons_size", "openverse_size"), [(1, 1), (50, 20), (3, 11)])
def test_boundary_and_non_default_sizes_are_accepted(
    commons_size: int, openverse_size: int
) -> None:
    cfg = EvaluationConfig.model_validate(
        raw_config(page_size=commons_size, openverse_page_size=openverse_size)
    ).collector
    assert (cfg.page_size, cfg.openverse_page_size) == (commons_size, openverse_size)


def test_the_commons_size_does_not_bound_the_openverse_size() -> None:
    # The old shared key allowed 50 for both; the Commons value stays valid on its own.
    cfg = EvaluationConfig.model_validate(raw_config(page_size=50, openverse_page_size=1))
    assert cfg.collector.page_size == 50
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw_config(page_size=50, openverse_page_size=50))


# ---------------------------------------------------------------------------------------------
# Openverse anonymous pagination depth.
# ---------------------------------------------------------------------------------------------


def depth_run(tmp_path: Path, page_size: int, max_pages: int) -> list[int]:
    cfg = config(openverse_page_size=page_size, max_pages_per_query=max_pages).collector
    transport = Transport(openverse=lambda params: (200, results(more=True)))
    c.collect(
        tmp_path, cfg, concept_prompts(), client_for(cfg, transport), rights_model=model_session()
    )
    return [int(p["page"][0]) for name, p, _ in transport.requests if name == "openverse"]


@pytest.mark.parametrize(
    ("page_size", "max_pages", "expected"),
    [(20, 100, 12), (10, 100, 24), (7, 100, 34), (20, 5, 5), (20, 12, 12), (1, 100, 100)],
)
def test_openverse_is_never_asked_beyond_the_anonymous_depth(
    tmp_path: Path, page_size: int, max_pages: int, expected: int
) -> None:
    requested = depth_run(tmp_path, page_size, max_pages)
    assert requested == list(range(1, expected + 1))
    assert max(requested) * page_size <= OPENVERSE_ANONYMOUS_MAX_DEPTH


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
@given(st.integers(1, OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE), st.integers(1, 100))
def test_property_no_requested_page_exceeds_the_depth(
    tmp_path: Path, page_size: int, max_pages: int
) -> None:
    root = tmp_path / uuid.uuid4().hex
    root.mkdir()
    requested = depth_run(root, page_size, max_pages)
    assert len(requested) == min(max_pages, OPENVERSE_ANONYMOUS_MAX_DEPTH // page_size)
    assert all(page * page_size <= OPENVERSE_ANONYMOUS_MAX_DEPTH for page in requested)


# ---------------------------------------------------------------------------------------------
# The failure detail: source, numeric status, site; nothing else.
# ---------------------------------------------------------------------------------------------


def test_a_permanent_status_names_source_status_and_site_only() -> None:
    cfg = config().collector
    calls: list[str] = []

    def exchange(
        url: str, maximum: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        calls.append(url)
        return 401, {}, b"Authentication credentials were not provided. SECRETBODY"

    client = c.OfficialClient(
        cfg,
        exchange=exchange,
        sleep=lambda _: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    with pytest.raises(c.HttpFailureError) as caught:
        client.search("openverse", SECRET_QUERY, 1, {})
    error = caught.value
    assert isinstance(error, ToolError) and str(error) == "permanent_http_error"
    assert error.detail() == {"source": "openverse", "status": 401, "site": "search"}
    assert len(calls) == 1  # A permanent status is not retried.
    for text in (str(error), repr(error), repr(error.args), json.dumps(error.detail())):
        for leaked in ("SECRET", USER_AGENT_EMAIL, "api.openverse.org", "https", "Fixture/1.0"):
            assert leaked not in text


@pytest.mark.parametrize(("image", "site"), [(False, "search"), (True, "image")])
def test_the_site_follows_the_kind_of_request(image: bool, site: str) -> None:
    cfg = config().collector
    url = CAT_URL if image else cfg.commons_endpoint
    client = c.OfficialClient(
        cfg,
        exchange=lambda *a: (404, {}, b""),
        sleep=lambda _: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    with pytest.raises(c.HttpFailureError) as caught:
        client.get(url, image=image, source="wikimedia")
    assert caught.value.detail() == {"source": "wikimedia", "status": 404, "site": site}


def test_a_redirect_is_a_failure_with_its_own_reason_and_status() -> None:
    client = c.OfficialClient(
        config().collector,
        exchange=lambda *a: (302, {"location": "https://x"}, b""),
        sleep=lambda _: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    with pytest.raises(c.HttpFailureError, match="redirect_refused") as caught:
        client.search("wikimedia", "q", 1, {})
    assert caught.value.detail() == {"source": "wikimedia", "status": 302, "site": "search"}


# ---------------------------------------------------------------------------------------------
# One source refusing never discards the other source's results.
# ---------------------------------------------------------------------------------------------


def run(
    tmp_path: Path, transport: Transport, cfg: CollectorConfig, rows: list[dict[str, Any]]
) -> dict[str, Any]:
    return c.collect(tmp_path, cfg, rows, client_for(cfg, transport), rights_model=model_session())


@pytest.mark.parametrize("status", [401, 403])
def test_openverse_access_refusal_keeps_the_wikimedia_admissions(
    tmp_path: Path, status: int
) -> None:
    transport = Transport(
        wikimedia=lambda params: (200, pages(commons())),
        openverse=lambda params: (status, b"Authentication credentials were not provided."),
    )
    report = run(tmp_path, transport, two_slots(), concept_prompts(2))
    first, second = report["concepts"]
    assert first["status"] == "incomplete" and second["status"] == "incomplete"  # not "failed"
    assert report["total_images"] == 1 and first["count"] == second["count"] == 1
    assert report["rejections"] == []  # A failed request admits nothing.
    assert report["source_stops"] == {"openverse": "source_access_refused"}
    assert first["source_stops"] == second["source_stops"] == report["source_stops"]
    assert report["http_failures"] == [
        {
            "prompt_id": "e2e-0",
            "source": "openverse",
            "status": status,
            "site": "search",
            "query_index": 0,
            "effect": "source_access_refused",
        }
    ]
    assert first["http_failures"] == report["http_failures"] and "http_failures" not in second
    # The refusal stops the source for the run: one Openverse request in all, none per concept.
    assert transport.count("openverse") == 1
    assert report["status"] == "incomplete"


def test_wikimedia_access_refusal_keeps_the_openverse_results(tmp_path: Path) -> None:
    transport = Transport(
        wikimedia=lambda params: (403, b""),
        openverse=lambda params: (200, results(openverse())),
    )
    report = run(tmp_path, transport, two_slots(), concept_prompts())
    (concept,) = report["concepts"]
    assert concept["status"] == "incomplete" and concept["count"] == 1
    assert report["total_images"] == 1
    assert report["source_stops"] == {"wikimedia": "source_access_refused"}
    (failure,) = report["http_failures"]
    assert (failure["source"], failure["status"], failure["site"]) == ("wikimedia", 403, "search")
    assert transport.count("openverse") == 1


@pytest.mark.parametrize("status", [400, 404, 410, 422, 451])
def test_a_refused_query_skips_only_that_query(tmp_path: Path, status: int) -> None:
    def openverse_route(params: dict[str, list[str]]) -> Reply:
        if params["q"] == ["bad query"]:
            return status, b'{"detail": "SECRETBODY"}'
        return 200, results(openverse())

    transport = Transport(openverse=openverse_route)
    report = run(
        tmp_path,
        transport,
        config().collector,
        concept_prompts(queries=["bad query", "good query"]),
    )
    (concept,) = report["concepts"]
    assert concept["status"] == "complete" and concept["count"] == 1
    assert report["source_stops"] == {} and "source_stops" not in concept
    assert report["http_failures"] == [
        {
            "prompt_id": "e2e-0",
            "source": "openverse",
            "status": status,
            "site": "search",
            "query_index": 0,
            "effect": "query_refused",
        }
    ]
    asked = [p["q"][0] for name, p, _ in transport.requests if name == "openverse"]
    assert asked == ["bad query", "good query"]
    assert "SECRETBODY" not in json.dumps(report)


def test_a_refused_query_does_not_stop_the_later_queries_of_the_other_source(
    tmp_path: Path,
) -> None:
    transport = Transport(wikimedia=lambda params: (400, b""))
    report = run(
        tmp_path,
        transport,
        config().collector,
        concept_prompts(queries=["a", "b", "c"]),
    )
    assert [f["query_index"] for f in report["http_failures"] if f["source"] == "wikimedia"] == [
        0,
        1,
        2,
    ]
    assert transport.count("wikimedia") == 3 and transport.count("openverse") == 3
    assert report["source_stops"] == {}
    assert report["concepts"][0]["status"] == "incomplete"  # Count 0 of 1, never "failed".


def test_the_other_search_errors_still_fail_the_concept(tmp_path: Path) -> None:
    # Residual, pinned: only a permanent HTTP status is isolated; an exhausted retry budget,
    # an oversize or malformed payload still ends the concept as failed.
    transport = Transport(wikimedia=lambda params: (500, b""))
    cfg = config(retries=0).collector
    report = run(tmp_path, transport, cfg, concept_prompts())
    (concept,) = report["concepts"]
    assert concept["status"] == "failed" and concept["failure"] == "retries_exhausted"
    assert report["http_failures"] == []


# ---------------------------------------------------------------------------------------------
# A permanent status while fetching an image skips that file, never the concept.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", [401, 403, 404, 410])
def test_an_image_status_skips_the_file_and_keeps_the_concept(tmp_path: Path, status: int) -> None:
    other = commons(url=CAT_URL)
    transport = Transport(
        wikimedia=lambda params: (200, pages(commons(), other)),
        images=lambda url: (
            (status, b"") if url == commons()["imageinfo"][0]["url"] else (200, png())
        ),
    )
    report = run(tmp_path, transport, two_slots(), concept_prompts())
    (concept,) = report["concepts"]
    assert concept["status"] == "incomplete" and concept["count"] == 1  # Not "failed".
    assert report["total_images"] == 1
    (rejection,) = report["rejections"]
    assert rejection["reason"] == "permanent_http_error"
    assert rejection["http"] == {"source": "wikimedia", "status": status, "site": "image"}
    # An image host refusing one file says nothing about the API: no source stop, no failure event.
    assert report["source_stops"] == {} and report["http_failures"] == []
    assert transport.count("openverse") == 1  # The concept went on to the second source.


def test_an_image_redirect_is_a_skipped_file_with_its_status(tmp_path: Path) -> None:
    transport = Transport(
        wikimedia=lambda params: (200, pages(commons())), images=lambda url: (302, b"")
    )
    report = run(tmp_path, transport, config().collector, concept_prompts())
    (rejection,) = report["rejections"]
    assert rejection["reason"] == "redirect_refused"
    assert rejection["http"] == {"source": "wikimedia", "status": 302, "site": "image"}
    assert report["concepts"][0]["status"] == "incomplete"


# ---------------------------------------------------------------------------------------------
# The recorded detail never contains the query, a URL, the User-Agent or a body.
# ---------------------------------------------------------------------------------------------


def test_recorded_failures_never_contain_the_query_url_email_or_body(tmp_path: Path) -> None:
    transport = Transport(
        wikimedia=lambda params: (200, pages(commons())),
        openverse=lambda params: (401, b"Authentication credentials SECRETBODY"),
        images=lambda url: (404, b"SECRETBODY"),
    )
    report = run(tmp_path, transport, two_slots(), concept_prompts(queries=[SECRET_QUERY]))
    events = json.dumps(
        {
            "http_failures": report["http_failures"],
            "http": [r["http"] for r in report["rejections"]],
            "source_stops": report["source_stops"],
        }
    )
    assert report["http_failures"] and report["rejections"]
    for leaked in (
        "SECRET",
        "zebra",
        USER_AGENT_EMAIL,
        "example.org",
        "Fixture/1.0",
        "https",
        "wikimedia.org",
        "openverse.org",
        "?",
    ):
        assert leaked not in events
    for failure in report["http_failures"]:
        assert set(failure) == {"prompt_id", "source", "status", "site", "query_index", "effect"}
    for rejection in report["rejections"]:
        assert set(rejection["http"]) == {"source", "status", "site"}
    saved = (tmp_path / two_slots().output_directory / "collection-report.json").read_text(
        encoding="utf-8"
    )
    assert "SECRET" not in saved and USER_AGENT_EMAIL not in saved


def test_metadata_only_run_survives_an_openverse_refusal_and_reports_it(tmp_path: Path) -> None:
    transport = Transport(
        wikimedia=lambda params: (200, pages(commons())),
        openverse=lambda params: (401, b""),
    )
    cfg = two_slots()
    report = c.collect(
        tmp_path,
        cfg,
        concept_prompts(),
        client_for(cfg, transport),
        metadata_only=True,
        report_path=REPORT,
        rights_model=model_session(),
    )
    assert transport.count("image") == 0
    assert report["concepts"][0]["status"] == "incomplete" and report["total_images"] == 1
    saved = json.loads((tmp_path / REPORT).read_text(encoding="utf-8"))
    assert saved["http_failures"][0]["effect"] == "source_access_refused"
    assert saved["source_stops"] == {"openverse": "source_access_refused"}
    assert len(saved["admitted"]) == 1


def test_a_replay_double_raising_the_failure_is_handled_like_the_client(tmp_path: Path) -> None:
    class Refusing(ReplayClient):
        def search(self, api: str, query: str, page: int, cursor: dict[str, Any]) -> dict[str, Any]:
            if api == "openverse":
                raise c.HttpFailureError("permanent_http_error", "openverse", 401, "search")
            return super().search(api, query, page, cursor)

    report = c.collect(
        tmp_path, two_slots(), concept_prompts(), Refusing(), rights_model=model_session()
    )
    assert report["concepts"][0]["status"] == "incomplete" and report["total_images"] == 1
    assert report["source_stops"] == {"openverse": "source_access_refused"}
