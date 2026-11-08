"""Synthetic template fixtures and transport integrity; meaning comes from model fields."""

from __future__ import annotations

import socket
from itertools import pairwise
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_r3_e2e_collector import REAL_EXCHANGE, commons, config

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import CollectorConfig, ToolError
from tests.support.reference_model import LICENSES, model_config


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in a4 tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def all_licences() -> CollectorConfig:
    return config().collector.model_copy(update={"accepted_licenses": sorted(LICENSES)})


LONG = {
    "CC-BY": "Creative Commons Attribution",
    "CC-BY-SA": "Creative Commons Attribution-Share Alike",
}


def documented(code: str, *, country_space: bool = False) -> dict[str, str]:
    family, version = code.rsplit("-", 1)
    if family == "CC0":
        return {
            "License": "cc0",
            "LicenseShortName": "CC0",
            "LicenseUrl": "http://creativecommons.org/publicdomain/zero/1.0/deed.en",
            "UsageTerms": "Creative Commons Zero, Public Domain Dedication",
            # CommonsMetadata src/TemplateParser.php (master, read 2026-10-09) sets 'False'
            # only for UsageTerms === 'Public domain', so CC0 files carry 'True' (a5 F-1).
            "Copyrighted": "True",
            "AttributionRequired": "false",
            "Restrictions": "",
        }
    trailer = " " if country_space else ""
    return {
        "License": code.lower(),
        "LicenseShortName": f"{family.replace('-', ' ', 1)} {version}{trailer}",
        "LicenseUrl": f"https://creativecommons.org/licenses/{family[3:].lower()}/{version}",
        "UsageTerms": f"{LONG[family]} {version}{trailer}",
        "Copyrighted": "True",
        "AttributionRequired": "true",
        "Restrictions": "",
    }


def documented_page(code: str, url: str | None = None, **options: Any) -> dict[str, Any]:
    page = commons(url=url) if url else commons()
    ext = page["imageinfo"][0]["extmetadata"]
    for key, value in documented(code, **options).items():
        ext[key] = {"value": value, "source": "commons-desc-page", "hidden": ""}
    return page


@settings(max_examples=200, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(["http://", "https://", "//", "HTTPS://", "ftp://", "", "https:"]),
    st.sampled_from(["creativecommons.org", "www.creativecommons.org", "CreativeCommons.org"]),
    st.sampled_from(
        [
            "/licenses/by/4.0",
            "/licenses/by-nc/4.0",
            "/licenses/by-nd/4.0",
            "/licenses/by-sa/4.0",
            "/publicdomain/zero/1.0",
            "/publicdomain/mark/1.0",
            "/licenses/by/3.0",
        ]
    ),
    st.sampled_from(
        [
            "",
            "/",
            "/deed.en",
            "/deed.fr",
            "/legalcode",
            "/legalcode.en",
            "//",
            "/deed.en/",
            "/./",
            "/%2e/",
            "/de/deed.en",
            "?",
            "#x",
            ":443",
            "/deed.e\u0301n",
            "/deed.EN",
        ]
    ),
    st.sampled_from(["CC-BY-4.0", "CC0-1.0", "CC-BY-SA-4.0"]),
)
def test_deed_forms_never_cross_identity(
    scheme: str, host: str, path: str, suffix: str, tag: str
) -> None:
    deed = f"{scheme}{host}{path}{suffix}"
    try:
        value = c.license_identity(tag, deed)
    except ToolError:
        return
    expected = {
        "CC-BY-4.0": "/licenses/by/4.0",
        "CC-BY-SA-4.0": "/licenses/by-sa/4.0",
        "CC0-1.0": "/publicdomain/zero/1.0",
    }[tag]
    assert value == tag and path == expected and host == "creativecommons.org", deed
    assert scheme in {"http://", "https://", "//"}, deed
    assert suffix in {"", "/", "/deed.en", "/deed.fr", "/legalcode"}, deed


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize(
    ("url", "image", "location"),
    [
        ("https://commons.wikimedia.org/w/api.php", False, "https://evil.test/w/api.php"),
        ("https://api.openverse.org/v1/images/", False, "https://169.254.169.254/latest"),
        ("https://upload.wikimedia.org/a.png", True, "https://upload.wikimedia.org.evil.test/a"),
        ("https://upload.wikimedia.org/a.png", True, "https://commons.wikimedia.org/a.png"),
    ],
)
def test_cross_host_redirect_refused_without_follow(
    status: int, url: str, image: bool, location: str
) -> None:
    calls: list[str] = []

    def exchange(target: str, maximum: int, headers: dict[str, str]):
        calls.append(target)
        return status, {"location": location}, b""

    client = c.OfficialClient(
        config().collector,
        exchange=exchange,
        sleep=lambda _: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    with pytest.raises(ToolError, match="redirect_refused"):
        client.get(url, image=image)
    assert calls == [url]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_real_exchange_returns_redirect_without_second_request(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    requests: list[str] = []

    class RawSocket:
        closed = False

        def close(self) -> None:
            self.closed = True

        def settimeout(self, seconds: float) -> None:
            assert seconds > 0

    raw = RawSocket()

    class Context:
        def wrap_socket(self, sock: Any, *, server_hostname: str) -> Any:
            return sock

    class Response:
        def __init__(self) -> None:
            self.status = status

        def getheaders(self) -> list[tuple[str, str]]:
            return [("Location", "https://evil.test/x")]

        def read1(self, maximum: int) -> bytes:
            raise AssertionError("redirect body must not be read")

    class Connection:
        def __init__(self, host: str, **kwargs: Any) -> None:
            self._context = Context()
            self.sock: Any = None

        def request(self, method: str, target: str, *, headers: dict[str, str]) -> None:
            requests.append(target)

        def getresponse(self) -> Response:
            return Response()

        def close(self) -> None:
            if self.sock:
                self.sock.close()

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))],
    )
    monkeypatch.setattr(socket, "create_connection", lambda address, **kwargs: raw)
    monkeypatch.setattr(c.http.client, "HTTPSConnection", Connection)
    client = c.OfficialClient(
        config().collector, clock=lambda: 0.0, transfer_chunk_bytes=model_config().asset_chunk_bytes
    )
    returned = REAL_EXCHANGE(client, "https://upload.wikimedia.org/a.png", 4, {})
    assert returned == (status, {"location": "https://evil.test/x"}, b"")
    assert requests == ["/a.png"] and raw.closed
    client.exchange = lambda *args: REAL_EXCHANGE(client, *args)
    with pytest.raises(ToolError, match="redirect_refused"):
        client.get("https://upload.wikimedia.org/a.png", image=True)
    assert requests == ["/a.png", "/a.png"]


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.waits: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += seconds


@pytest.mark.parametrize("rate", [0.25, 1.0])
def test_openverse_to_commons_mix_keeps_configured_pacing(rate: float) -> None:
    clock = Clock()
    starts: list[tuple[str, float]] = []

    def exchange(url: str, maximum: int, headers: dict[str, str]):
        starts.append((url, clock.now))
        if url.startswith("https://api.openverse.org") and len(starts) == 1:
            return 429, {"retry-after": "9"}, b""
        return 200, {}, b"ok"

    raw = config().collector.model_dump()
    raw.update(requests_per_second=rate, retries=0, max_backoff_seconds=10.0)
    client = c.OfficialClient(
        CollectorConfig.model_validate(raw),
        exchange=exchange,
        clock=lambda: clock.now,
        sleep=clock.sleep,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    sequence = [
        ("https://api.openverse.org/v1/images/?q=a", False, "openverse"),
        ("https://commons.wikimedia.org/w/api.php?q=a", False, "wikimedia"),
        ("https://upload.wikimedia.org/a.png", True, "openverse"),
        ("https://upload.wikimedia.org/b.png", True, "wikimedia"),
        ("https://api.openverse.org/v1/images/?q=b", False, "openverse"),
        ("https://commons.wikimedia.org/w/api.php?q=b", False, "wikimedia"),
    ]
    for url, image, source in sequence:
        try:
            client.get(url, image=image, source=source)
        except ToolError as error:
            assert str(error) == "retries_exhausted" and url.endswith("q=a")
    interval = 1 / rate
    times = [time for _, time in starts]
    assert [url for url, _ in starts] == [url for url, _, _ in sequence]
    assert all(b - a >= interval for a, b in pairwise(times)), times
    # Openverse advice delays only the openverse source; Commons keeps configured pacing.
    assert times[1] == interval
    assert times[2] >= 9.0 and times[4] >= 9.0
    assert times[3] == times[2] + interval and times[5] == times[4] + interval


@pytest.mark.parametrize("code", sorted(LICENSES))
def test_explicit_model_identity_is_recorded(code: str) -> None:
    from tests.support.reference_model import licence_session

    candidate = c.commons_candidate(
        documented_page(code), all_licences(), rights_model=licence_session(code)
    )
    assert candidate.license == code
    assert candidate.rights_assessment.output.license_id == code
