"""PM readiness policy: synthetic API evidence and transports, never live acquisition."""

from __future__ import annotations

import copy
import json
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.utils import format_datetime
from threading import Event, Lock
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_r3_e2e_collector import ReplayClient, commons, config, openverse, prompts

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import LICENSES, CollectorConfig, EvaluationConfig


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("No live transport in readiness tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def rights_page(code: str) -> dict[str, Any]:
    page = commons()
    ext = page["imageinfo"][0]["extmetadata"]
    family, version = code.rsplit("-", 1)
    zero = family == "CC0"
    # Documented Template:Cc-zero / Cc-by-layout / Cc-by-sa-layout output (a4 research).
    long_name = {
        "CC-BY": "Creative Commons Attribution",
        "CC-BY-SA": "Creative Commons Attribution-Share Alike",
    }
    for key, value in {
        "License": "cc0" if zero else code.lower(),
        "LicenseShortName": "CC0" if zero else f"{family.replace('-', ' ', 1)} {version}",
        "LicenseUrl": "http://creativecommons.org/publicdomain/zero/1.0/deed.en"
        if zero
        else f"https://creativecommons.org/licenses/{family[3:].lower()}/{version}",
        "UsageTerms": "Creative Commons Zero, Public Domain Dedication"
        if zero
        else f"{long_name[family]} {version}",
        # CommonsMetadata TemplateParser.php: 'False' only for UsageTerms 'Public domain' (a5).
        "Copyrighted": "True",
        "AttributionRequired": "false" if zero else "true",
        "Restrictions": "",
    }.items():
        ext[key] = {"value": value, "source": "synthetic-api"}
    return page


@pytest.mark.parametrize("code", sorted(LICENSES))
def test_all_single_rights_identities(code):
    cfg = config().collector.model_copy(update={"accepted_licenses": sorted(LICENSES)})
    page = rights_page(code)
    candidate = c.commons_candidate(page, cfg)
    assert candidate.license == code
    assert candidate.license_evidence == {
        "extmetadata": page["imageinfo"][0]["extmetadata"],
        "categories": page["categories"],
    }


@settings(max_examples=80, derandomize=True, database=None)
@given(
    st.sampled_from(sorted(LICENSES)),
    st.sampled_from(sorted(LICENSES)),
    st.sampled_from(["License", "LicenseShortName", "LicenseUrl", "UsageTerms"]),
)
def test_rights_reconciliation_property(code, other, field):
    page = rights_page(code)
    page["imageinfo"][0]["extmetadata"][field] = rights_page(other)["imageinfo"][0]["extmetadata"][
        field
    ]
    cfg = config().collector.model_copy(update={"accepted_licenses": sorted(LICENSES)})
    if code == other:
        assert c.commons_candidate(page, cfg).license == code
    else:
        with pytest.raises(ValueError):
            c.commons_candidate(page, cfg)


@pytest.mark.parametrize(
    "raw", [None, {}, {"value": None}, {"value": " "}, {"value": ["trademark"]}, {"value": False}]
)
def test_restrictions_missing_or_ambiguous_before_fetch(tmp_path, raw):
    page = commons()
    ext = page["imageinfo"][0]["extmetadata"]
    if raw is None:
        del ext["Restrictions"]
    else:
        ext["Restrictions"] = raw
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, config().collector, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0


@pytest.mark.parametrize("empty", ["", []])
def test_explicit_empty_restrictions(empty):
    page = commons()
    page["imageinfo"][0]["extmetadata"]["Restrictions"]["value"] = empty
    assert c.commons_candidate(page, config().collector).license == "CC-BY-4.0"


@pytest.mark.parametrize(
    "signal",
    [
        "machine",
        "short",
        "terms",
        "category",
        "ext_category",
        "description",
        "html",
        "flag",
        "migration",
        "gfdl",
    ],
)
def test_multilicensing_signals_before_fetch(tmp_path, signal):
    page = commons()
    ext = page["imageinfo"][0]["extmetadata"]
    if signal in {"machine", "short", "terms"}:
        key = {"machine": "License", "short": "LicenseShortName", "terms": "UsageTerms"}[signal]
        ext[key]["value"] += "|CC-BY-SA-4.0"
    elif signal == "category":
        page["categories"].append({"title": "Category:CC-BY-SA-4.0"})
    elif signal == "ext_category":
        ext["Categories"] = {"value": "CC-BY-4.0|CC-BY-SA-4.0"}
    elif signal == "html":
        ext["ImageDescription"] = {
            "value": '<a href="https://creativecommons.org/licenses/by-sa/4.0/">other terms</a>'
        }
    elif signal == "flag":
        ext["MultiLicense"] = {"value": "true"}
    elif signal == "migration":
        page["categories"].append({"title": "Category:License migration completed"})
    else:
        ext["ImageDescription"] = {
            "value": "dual licensed" if signal == "description" else "also under GFDL"
        }
    client = ReplayClient(records=[page])
    assert c.collect(tmp_path, config().collector, prompts(), client)["total_images"] == 0
    assert client.downloads == 0


def test_raw_rights_and_attribution_persist_verbatim(tmp_path):
    page = commons()
    ext = page["imageinfo"][0]["extmetadata"]
    ext["Attribution"] = {"value": "<b>Custom author</b>", "source": "commons-desc-page"}
    ext["NonFree"] = {"value": "false", "hidden": ""}
    ext["Categories"] = {"value": "Basenji dogs|CC-BY-4.0"}
    original = copy.deepcopy(ext)
    report = c.collect(tmp_path, config().collector, prompts(), ReplayClient(records=[page]))
    assert report["total_images"] == 1
    asset = next(
        iter(
            c.cached_assets(
                tmp_path, tmp_path / config().collector.output_directory, config().collector
            ).values()
        )
    )
    assert asset.license_evidence["extmetadata"] == original
    assert asset.author_or_attribution == "Custom author"
    assert asset.status == "quarantined"


@pytest.mark.parametrize(
    "field", ["ImageDescription", "Credit", "Artist", "Attribution", "category"]
)
def test_unrecognized_supplementary_licence_refuses_before_fetch(tmp_path, field):
    page = commons()
    if field == "category":
        page["categories"].append({"title": "Category:MIT license"})
    else:
        page["imageinfo"][0]["extmetadata"][field] = {"value": "Also <b>licensed</b> under MIT"}
    client = ReplayClient(records=[page])
    assert c.collect(tmp_path, config().collector, prompts(), client)["total_images"] == 0
    assert client.downloads == 0


@pytest.mark.parametrize("code,version", [("cc0", "1.0"), ("by", "4.0"), ("by-sa", "4.0")])
@pytest.mark.parametrize("url", ["missing", "canonical", "deed.en", "nested"])
def test_openverse_optional_deed_raw_evidence(code, version, url):
    record = openverse()
    record.update(license=code, license_version=version)
    deed = (
        "https://creativecommons.org/publicdomain/zero/1.0/"
        if code == "cc0"
        else f"https://creativecommons.org/licenses/{code}/{version}/"
    )
    if url in {"missing", "nested"}:
        del record["license_url"]
        if url == "nested":
            record["meta_data"] = {"license_url": deed + "deed.en"}
    else:
        record["license_url"] = deed + ("deed.en" if url == "deed.en" else "")
    candidate = c.openverse_candidate(record, config().collector)
    assert candidate.license_url == deed and candidate.license_evidence == record
    assert ("license_url" in candidate.license_evidence) == (url not in {"missing", "nested"})


@pytest.mark.parametrize(
    "field,value",
    [
        ("license", "pdm"),
        ("license", "by|by-sa"),
        ("license_version", "4.0,3.0"),
        ("license_url", None),
        ("license_url", []),
        ("license_url", "https://creativecommons.org/licenses/by-sa/4.0/"),
        ("license_url", ""),
        ("source", "wikimedia-other"),
        ("source", "WIKIMEDIA"),
    ],
)
def test_openverse_rights_and_source_refusals(field, value):
    record = openverse()
    record[field] = value
    with pytest.raises((ValueError, TypeError)):
        c.openverse_candidate(record, config().collector)


class ClockDouble:
    def __init__(self):
        self.now = 0.0
        self.waits = []

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


def configured(**changes):
    raw = config().collector.model_dump()
    raw.update(changes)
    return CollectorConfig.model_validate(raw)


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "3"])
def test_throttle_threshold_refusals(value):
    with pytest.raises(ValueError):
        configured(max_consecutive_throttles=value)


@pytest.mark.parametrize("value", [0.0, -1.0, float("inf"), float("nan"), True])
def test_pacing_refusals(value):
    with pytest.raises(ValueError):
        configured(requests_per_second=value)


def test_pacing_has_no_source_ceiling():
    """Decision 315: the client rate is the profile's choice; the wait sink is capped instead."""

    assert configured(requests_per_second=1.01).requests_per_second == 1.01
    assert configured(requests_per_second=250.0).requests_per_second == 250.0


@pytest.mark.parametrize("key", ["max_consecutive_throttles", "requests_per_second"])
def test_required_transport_configuration(key):
    raw = config().model_dump()
    del raw["collector"][key]
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize(
    "advice,expected", [(None, [2.0, 4.0]), ("3", [3.0, 3.0]), ("date", [5.0, 1.0])]
)
def test_retry_after_and_exponential_pacing(status, advice, expected):
    clock = ClockDouble()
    wall = datetime(2026, 10, 9, tzinfo=UTC).timestamp()
    seen = []

    def exchange(*args):
        seen.append(clock.now)
        value = (
            format_datetime(datetime.fromtimestamp(wall + 5, UTC), usegmt=True)
            if advice == "date"
            else advice
        )
        return (
            (status, {"retry-after": value} if value is not None else {}, b"")
            if len(seen) < 3
            else (200, {}, b"ok")
        )

    client = c.OfficialClient(
        configured(backoff_seconds=2.0),
        exchange=exchange,
        clock=lambda: clock.now,
        sleep=clock.sleep,
        wall_clock=lambda: wall + clock.now,
    )
    assert client.get("https://commons.wikimedia.org/w/api.php")[1] == b"ok"
    assert clock.waits == expected and len(seen) == 3
    assert client.consecutive_throttles["wikimedia"] == 0


@pytest.mark.parametrize(
    "advice",
    ["999", "garbage", "-1", "1.5", "", "\uff11\uff12", "Fri, 09 Oct 2026 00:00:03 GMT trailing"],
)
def test_unsafe_retry_after_stops_source(advice):
    seen = []

    def exchange(*args):
        seen.append(args)
        return 503, {"retry-after": advice}, b""

    client = c.OfficialClient(
        configured(), exchange=exchange, sleep=lambda _: pytest.fail("unsafe wait")
    )
    for _ in range(2):
        with pytest.raises(c.SourceStoppedError, match="retry_after"):
            client.get("https://commons.wikimedia.org/w/api.php")
    assert len(seen) == 1


def test_source_threshold_across_calls_and_isolation():
    clock = ClockDouble()
    seen = []

    def exchange(url, *args):
        seen.append(url)
        return (429, {}, b"") if "commons.wikimedia" in url else (200, {}, b"ok")

    client = c.OfficialClient(
        configured(retries=0, max_consecutive_throttles=2, requests_per_second=0.5),
        exchange=exchange,
        clock=lambda: clock.now,
        sleep=clock.sleep,
    )
    with pytest.raises(ValueError, match="retries_exhausted"):
        client.get("https://commons.wikimedia.org/w/api.php")
    assert client.get("https://api.openverse.org/v1/images/")[1] == b"ok"
    for _ in range(2):
        with pytest.raises(c.SourceStoppedError, match="consecutive_throttle"):
            client.get("https://commons.wikimedia.org/w/api.php")
    assert len(seen) == 3 and clock.waits == [2.0, 2.0]
    assert client.consecutive_throttles == {"wikimedia": 2, "openverse": 0}


def test_retry_advice_survives_exhausted_call():
    clock = ClockDouble()
    sequence = iter([(503, {"retry-after": "7"}, b""), (200, {}, b"ok")])
    client = c.OfficialClient(
        configured(retries=0),
        exchange=lambda *args: next(sequence),
        clock=lambda: clock.now,
        sleep=clock.sleep,
    )
    with pytest.raises(ValueError, match="retries_exhausted"):
        client.get("https://commons.wikimedia.org/w/api.php")
    client.get("https://commons.wikimedia.org/w/api.php")
    assert clock.waits == [7.0]


@pytest.mark.parametrize("limit", [1, 3])
def test_shared_binary_origin_cannot_bypass_stop_or_advice(limit):
    clock = ClockDouble()
    calls = []

    def exchange(url, *args):
        calls.append((url, clock.now))
        if len(calls) == 1:
            return 429, {"retry-after": "7"}, b""
        return 200, {}, b"ok"

    client = c.OfficialClient(
        configured(retries=0, max_consecutive_throttles=limit),
        exchange=exchange,
        clock=lambda: clock.now,
        sleep=clock.sleep,
    )
    url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/asset.png"
    with pytest.raises(ValueError):
        client.get(url, image=True, source="wikimedia")
    client.get("https://api.openverse.org/v1/images/")
    if limit == 1:
        with pytest.raises(c.SourceStoppedError, match="consecutive_throttle"):
            client.get(url, image=True, source="openverse")
        assert len(calls) == 2
    else:
        client.get(url, image=True, source="openverse")
        assert calls[-1][1] == 7.0 and clock.waits == [1.0, 6.0]


def test_non_throttle_response_resets_consecutive_count():
    clock = ClockDouble()
    statuses = iter([503, 200, 429, 200])
    client = c.OfficialClient(
        configured(retries=0, max_consecutive_throttles=2),
        exchange=lambda *args: (next(statuses), {}, b"ok"),
        clock=lambda: clock.now,
        sleep=clock.sleep,
    )
    for _ in range(2):
        with pytest.raises(ValueError, match="retries_exhausted"):
            client.get("https://commons.wikimedia.org/w/api.php")
        assert client.consecutive_throttles["wikimedia"] == 1
        client.get("https://commons.wikimedia.org/w/api.php")
        assert client.consecutive_throttles["wikimedia"] == 0


@pytest.mark.parametrize("phase", ["search", "image"])
def test_stopped_source_incomplete_and_secondary_continues(tmp_path, phase):
    clock = ClockDouble()
    calls = []

    def exchange(url, maximum, headers):
        calls.append(url)
        if "commons.wikimedia.org/w/api" in url:
            if phase == "search":
                return 429, {}, b""
            return 200, {}, json.dumps({"query": {"pages": {"1": commons()}}}).encode()
        if "api.openverse.org" in url:
            return 200, {}, b'{"results": [], "next": null}'
        return 503, {}, b""

    cfg = configured(max_consecutive_throttles=2)
    client = c.OfficialClient(cfg, exchange=exchange, clock=lambda: clock.now, sleep=clock.sleep)
    report = c.collect(tmp_path, cfg, prompts(2), client)
    assert report["source_stops"] == {"wikimedia": "consecutive_throttle_limit"}
    assert report["status"] == "incomplete"
    assert all(
        row["status"] == "incomplete" and row["source_stops"] == report["source_stops"]
        for row in report["concepts"]
    )
    assert sum("api.openverse.org" in url for url in calls) == 2
    assert sum("upload.wikimedia.org" in url for url in calls) == (2 if phase == "image" else 0)
    saved = json.loads(
        (tmp_path / cfg.output_directory / "collection-report.json").read_text(encoding="utf-8")
    )
    assert saved["source_stops"] == report["source_stops"]


def test_filled_quota_does_not_hide_a_source_stop(tmp_path):
    class SourceReplay(ReplayClient):
        def search(self, api, query, page, cursor):
            if api == "wikimedia":
                raise c.SourceStoppedError(api, "consecutive_throttle_limit")
            return {"results": [openverse()], "next": None}

    report = c.collect(tmp_path, configured(), prompts(), SourceReplay())
    assert report["total_images"] == 1 and report["concepts"][0]["count"] == 1
    assert report["concepts"][0]["status"] == "incomplete" and report["status"] == "incomplete"


def test_serial_requests_and_pacing_under_concurrent_callers():
    entered, release, second_queued = Event(), Event(), Event()
    guard = Lock()
    active = maximum_active = calls = 0
    clock = ClockDouble()

    def exchange(*args):
        nonlocal active, maximum_active, calls
        with guard:
            active += 1
            calls += 1
            maximum_active = max(maximum_active, active)
        entered.set()
        assert release.wait(30)
        with guard:
            active -= 1
        return 200, {}, b"ok"

    client = c.OfficialClient(
        configured(request_timeout=30.0),
        exchange=exchange,
        clock=lambda: clock.now,
        sleep=clock.sleep,
    )

    class ObservedLock:
        def __init__(self):
            self.inner = Lock()

        def acquire(self, *, timeout):
            if self.inner.locked():
                second_queued.set()
            return self.inner.acquire(timeout=timeout)

        def release(self):
            self.inner.release()

    # Labelled admission observer.
    client._request_lock = ObservedLock()  # type: ignore[assignment]

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.get, "https://commons.wikimedia.org/w/api.php")
        try:
            assert entered.wait(30)
            other = pool.submit(client.get, "https://api.openverse.org/v1/images/")
            assert second_queued.wait(30)
            assert calls == 1 and active == 1
        finally:
            release.set()
        assert first.result(timeout=30)[1] == b"ok" and other.result(timeout=30)[1] == b"ok"
    assert calls == 2 and maximum_active == 1 and clock.waits == [1.0]
