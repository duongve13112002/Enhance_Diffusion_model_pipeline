"""a4 regressions: documented Commons rights forms, supplementary licence claims, markup-borne
policy text, redirect refusal and mixed-source pacing. Synthetic records and labelled transport
doubles only; no network.
"""

from __future__ import annotations

import hashlib
import re
import socket
import unicodedata
from itertools import pairwise
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_r3_e2e_collector import REAL_EXCHANGE, ReplayClient, commons, config, openverse, prompts

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e.tool_config import LICENSES, CollectorConfig, ToolError


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in a4 tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def all_licences() -> CollectorConfig:
    return config().collector.model_copy(update={"accepted_licenses": sorted(LICENSES)})


# Exact licensetpl_* output of the Commons licence templates, raw wikitext read 2026-10-09:
# Template:Cc-by-layout, Template:Cc-by-sa-layout (link ends at the version, no trailing slash,
# short/long end with an empty country parameter) and Template:Cc-zero.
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


@pytest.mark.parametrize("country_space", [False, True])
@pytest.mark.parametrize("code", sorted(LICENSES))
def test_documented_commons_template_values_are_admitted(code: str, country_space: bool) -> None:
    candidate = c.commons_candidate(
        documented_page(code, country_space=country_space), all_licences()
    )
    assert candidate.license == code
    assert candidate.license_url == documented(code)["LicenseUrl"]


def test_documented_commons_collection_outcome(tmp_path: Any) -> None:
    cfg = all_licences().model_copy(update={"per_concept_limit": 3})
    from test_r3_e2e_collector import png

    colour_names = ["red", "green", "blue"]
    pages = [
        documented_page(code, f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{n}.png")
        for n, code in enumerate(["CC-BY-4.0", "CC-BY-SA-4.0", "CC0-1.0"])
    ]
    for page, colour in zip(pages, colour_names, strict=True):
        page["imageinfo"][0]["sha1"] = hashlib.sha1(png(colour)).hexdigest()
    colours = iter(colour_names)

    class Replay(ReplayClient):
        def get(self, url: str, *, image: bool = False, source: str | None = None):
            from test_r3_e2e_collector import png

            self.downloads += 1
            return {"content-type": "image/png"}, png(next(colours))

    client = Replay(records=pages)
    report = c.collect(tmp_path, cfg, prompts(), client)
    assert report["rejections"] == [] and report["total_images"] == 3 and client.downloads == 3


@pytest.mark.parametrize(
    "terms",
    [
        "Creative Commons CC0 Waiver",  # invented a3 form, not documented
        "CC BY 4.0",
    ],
)
def test_cc0_usage_terms_allowlist(terms: str) -> None:
    page = documented_page("CC0-1.0")
    page["imageinfo"][0]["extmetadata"]["UsageTerms"]["value"] = terms
    with pytest.raises(ToolError, match="usage_terms_mismatch"):
        c.commons_rights(page["imageinfo"][0]["extmetadata"])


@pytest.mark.parametrize(
    "terms",
    [
        "Creative Commons Zero,  Public Domain Dedication",
        "  Creative Commons Zero, Public Domain Dedication \n",
        "Creative\u00a0Commons Zero, Public\tDomain Dedication",
    ],
)
def test_usage_terms_whitespace_insensitive(terms: str) -> None:
    ext = documented_page("CC0-1.0")["imageinfo"][0]["extmetadata"]
    ext["UsageTerms"]["value"] = terms
    assert c.commons_rights(ext)[0] == "CC0-1.0"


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


# Second licence signs in a non-rights field, including obfuscated forms (finding 2).
FOREIGN_FORMS = [
    "CC0",
    "CC0 1.0",
    "cc-zero",
    "Creative Commons Zero, Public Domain Dedication",
    "released into the public domain",
    "PD-self",
    "CC BY-NC 4.0",
    "CC BY-ND 4.0",
    "CC BY-NC-SA 4.0",
    "CC-BY-NC-ND-4.0",
    "Attribution-NonCommercial 4.0 International",
    "NoDerivatives",
    "CC BY-SA 4.0",
    "CC BY 3.0",
    "CC BY",
    "Creative Commons Attribution-ShareAlike 4.0",
    "Creative Commons Attribution 3.0",
    "creativecommons.org/licenses/by-nc/4.0",
    "//creativecommons.org/licenses/by-sa/4.0",
    "https://creativecommons.org/licenses/by/3.0/",
    "https://creativecommons.org/",
    "CC BY-<b>NC</b> 4.0",
    "CC BY-&#78;C 4.0",
    "CC BY-N&#x43; 4.0",
    "CC&nbsp;BY-NC&nbsp;4.0",
    "CC BY-&amp;#78;C 4.0",
    "&lt;b&gt;CC0&lt;/b&gt;",
    "\uff23\uff23 \uff22\uff39-\uff2e\uff23 4.0",
    "CC BY-N\u200bC 4.0",
    "C\u200dC0",
    "<span title='CC BY-NC 4.0'>dog</span>",
    "<img alt='CC0'>",
    "<!-- CC BY-NC 4.0 -->",
    "dog<br>CC0",
    "-NCCC-BY-4.0",
    "C<b>C</b>0",
    "CC BY 4.0 N\u0301C",
    "CC BY 4.0 NC",
    "CC BY 4.0/ND",
    "CC BY-NC 4.0 &zz",
    "GNU Free Documentation License",
    "Free Art License",
    "dual-licensed",
]


class OpenverseReplay(ReplayClient):
    def __init__(self, record: dict[str, Any]) -> None:
        super().__init__(records=[])
        self.record = record

    def search(self, api: str, query: str, page: int, cursor: dict[str, Any]) -> dict[str, Any]:
        if api == "openverse":
            return {"results": [self.record], "next": None}
        return {"query": {"pages": {}}}


@pytest.mark.parametrize("form", FOREIGN_FORMS)
@pytest.mark.parametrize(
    "field", ["ImageDescription", "Credit", "Artist", "Attribution", "ObjectName", "category"]
)
def test_second_licence_in_non_rights_field_refuses_before_fetch(
    tmp_path: Any, field: str, form: str
) -> None:
    page = commons()
    if field == "category":
        page["categories"].append({"title": "Category:" + form})
    else:
        page["imageinfo"][0]["extmetadata"][field] = {"value": "Basenji. " + form}
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, config().collector, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0, report["rejections"]


@pytest.mark.parametrize("form", FOREIGN_FORMS)
@pytest.mark.parametrize("field", ["title", "creator", "tags", "attribution"])
def test_openverse_second_licence_refuses_before_fetch(
    tmp_path: Any, field: str, form: str
) -> None:
    record = openverse()
    record[field] = [{"name": form}] if field == "tags" else "Basenji. " + form
    client = OpenverseReplay(record)
    report = c.collect(tmp_path, config().collector, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0, report["rejections"]


OWN_FORMS = {
    "CC-BY-4.0": [
        "CC BY 4.0",
        "CC-BY-4.0",
        "cc by 4.0 International",
        "Creative Commons Attribution 4.0 International",
        "Creative Commons Attribution",
        "see https://creativecommons.org/licenses/by/4.0/.",
        "(https://creativecommons.org/licenses/by/4.0)",
        "<a href='https://creativecommons.org/licenses/by/4.0/deed.en'>CC BY 4.0</a>",
        "CC&nbsp;BY&nbsp;4.0",
        "\uff23\uff23 \uff22\uff39 4.0",
    ],
    "CC-BY-SA-4.0": [
        "CC BY-SA 4.0",
        "Creative Commons Attribution-Share Alike 4.0",
        "Creative Commons Attribution-ShareAlike 4.0 International",
        "//creativecommons.org/licenses/by-sa/4.0",
    ],
    "CC0-1.0": [
        "CC0",
        "CC0 1.0",
        "CC-Zero",
        "Creative Commons Zero, Public Domain Dedication",
        "http://creativecommons.org/publicdomain/zero/1.0/deed.en",
    ],
}


# Commons licence category names (Category:CC-BY-4.0, Category:CC-Zero) plus a control.
OWN_CATEGORIES = {
    "CC-BY-4.0": ["CC-BY-4.0", "Sand dunes"],
    "CC-BY-SA-4.0": ["CC-BY-SA-4.0"],
    "CC0-1.0": ["CC-Zero", "CC0"],
}


@pytest.mark.parametrize(
    ("code", "form", "field"),
    [(code, form, "ImageDescription") for code, forms in OWN_FORMS.items() for form in forms]
    + [(code, form, "category") for code, forms in OWN_CATEGORIES.items() for form in forms]
    + [(code, form, "Categories") for code, forms in OWN_CATEGORIES.items() for form in forms],
)
def test_own_licence_mention_is_not_a_second_claim(code: str, form: str, field: str) -> None:
    page = documented_page(code)
    if field == "category":
        page["categories"].append({"title": "Category:" + form})
    elif field == "Categories":
        page["imageinfo"][0]["extmetadata"]["Categories"] = {"value": "Dogs|" + form}
    else:
        page["imageinfo"][0]["extmetadata"][field] = {"value": "Basenji. " + form}
    assert c.commons_candidate(page, all_licences()).license == code


def test_cached_openverse_origin_revalidates_supplementary_claims() -> None:
    candidate = c.openverse_candidate(openverse(), config().collector)
    evidence = dict(candidate.license_evidence, title="Basenji (CC BY-NC 4.0)")
    with pytest.raises(ValueError, match="multiple_license_claims"):
        c.Candidate.model_validate({**candidate.model_dump(), "license_evidence": evidence})


def test_openverse_own_attribution_text_admitted() -> None:
    record = openverse()
    # openverse-attribution get_attribution_text for a non-public-domain licence (a5 research).
    record["attribution"] = (
        '"Basenji" by Fixture author is licensed under CC BY 4.0. To view a copy of this '
        "license, visit https://creativecommons.org/licenses/by/4.0/."
    )
    record["tags"] = [{"name": "dog"}, {"name": "sand"}]
    assert c.openverse_candidate(record, config().collector).license == "CC-BY-4.0"


OBFUSCATIONS = {
    "plain": lambda text: text,
    "tag": lambda text: text[:2] + "<b>" + text[2:5] + "</b>" + text[5:],
    "numeric": lambda text: "".join(f"&#{ord(ch)};" if ch.isalpha() else ch for ch in text),
    "hex": lambda text: "".join(f"&#x{ord(ch):x};" if ch.isalpha() else ch for ch in text),
    "nbsp": lambda text: text.replace(" ", "&nbsp;"),
    "double": lambda text: text.replace("N", "&amp;#78;"),
    "fullwidth": lambda text: "".join(
        chr(ord(ch) + 0xFEE0) if "!" <= ch <= "~" else ch for ch in text
    ),
    "zero_width": lambda text: "\u200b".join(text),
    "attribute": lambda text: f'<span title="{text}">dog</span>',
    "comment": lambda text: f"dog<!-- {text} -->",
}


@settings(max_examples=150, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(sorted(LICENSES)),
    st.sampled_from(["CC BY-NC 4.0", "CC BY-ND 3.0", "CC0", "CC BY-SA 2.0", "CC BY 1.0"]),
    st.sampled_from(sorted(OBFUSCATIONS)),
    st.sampled_from(["ImageDescription", "Credit", "Attribution"]),
)
def test_obfuscated_second_claim_property(code: str, claim: str, how: str, field: str) -> None:
    own = {"CC0-1.0": "CC0", "CC-BY-1.0": "CC BY 1.0", "CC-BY-SA-2.0": "CC BY-SA 2.0"}
    if own.get(code) == claim:
        return
    page = documented_page(code)
    page["imageinfo"][0]["extmetadata"][field] = {"value": OBFUSCATIONS[how](claim)}
    with pytest.raises(ToolError):
        c.commons_candidate(page, all_licences())


TOKENS = ["NC", "ND", "nc", "\uff2e\uff23", "N\u200bC", "<b>NC</b>", "&#78;C", "N&#67;"]
SEPARATORS = ["-", " ", "_", "\u2010", "/", ""]


def flattened(value: str) -> str:
    text = c.html.unescape(re.sub(r"<[^>]*>", "", value))
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"[^0-9a-z]", "", text)


@settings(max_examples=200, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(sorted(LICENSES)),
    st.sampled_from(["Categories", "category", "ImageDescription"]),
    st.sampled_from(TOKENS),
    st.sampled_from(SEPARATORS),
    st.integers(min_value=0, max_value=20),
)
def test_nc_nd_cannot_hide_in_supplementary_text(
    code: str, field: str, token: str, separator: str, position: int
) -> None:
    # S-08 explore escape: a glued category such as "-NCCC-BY-4.0" was admitted. The token is
    # injected at every licence-token boundary of the image's own code (start, around each
    # hyphen, between "CC" and "0", end); mid-token gibberish is not a licence sign.
    page = documented_page(code)
    ext = page["imageinfo"][0]["extmetadata"]
    base = code
    boundaries = sorted(
        {0, len(base)}
        | {i for i, ch in enumerate(base) if ch == "-"}
        | {i + 1 for i, ch in enumerate(base) if ch == "-"}
        | ({2} if base.startswith("CC0") else set())
    )
    position = boundaries[position % len(boundaries)]
    injected = base[:position] + separator + token + base[position:]
    if field == "Categories":
        ext["Categories"] = {"value": "Dogs|" + injected}
    elif field == "category":
        page["categories"].append({"title": "Category:" + injected})
    else:
        ext["ImageDescription"] = {"value": injected}
    try:
        c.commons_candidate(page, all_licences())
    except ToolError:
        return
    assert "nc" not in flattened(injected) and "nd" not in flattened(injected), injected


@pytest.mark.parametrize(
    "value",
    [
        "<img alt='person'>",
        "<span title='Logo'>dog</span>",
        "<a title='P&#101;rson'>dog</a>",
        "<a data-x='watermark'>dog</a>",
        "dog<!-- trademark -->",
        "<b>per</b><b>son</b>",
        "dog<br>person",
        "&lt;span title=&quot;portrait&quot;&gt;",
        "\uff50\uff45\uff52\uff53\uff4f\uff4e",
        "fa\u200bce",
    ],
)
@pytest.mark.parametrize("source", ["commons", "openverse"])
def test_policy_scans_markup_attribute_text(value: str, source: str) -> None:
    if source == "commons":
        page = commons()
        page["imageinfo"][0]["extmetadata"]["ImageDescription"] = {"value": value}
        with pytest.raises(ToolError, match="prohibited_metadata"):
            c.commons_candidate(page, config().collector)
    else:
        record = openverse()
        record["title"] = value
        with pytest.raises(ToolError, match="prohibited_metadata"):
            c.openverse_candidate(record, config().collector)


def test_policy_markup_control_admitted() -> None:
    page = commons()
    page["imageinfo"][0]["extmetadata"]["ImageDescription"] = {
        "value": "<a href='//commons.wikimedia.org/wiki/User:Ann' title='User:Ann'>Ann</a>"
    }
    assert c.commons_candidate(page, config().collector).license == "CC-BY-4.0"


@pytest.mark.parametrize("field", ["ImageDescription", "Artist"])
@pytest.mark.parametrize("value", ["<![foo[ x ]]>", "a&" + "amp;" * 6 + "#78;"])
def test_unparseable_or_deep_markup_is_a_candidate_refusal(
    tmp_path: Any, field: str, value: str
) -> None:
    page = commons()
    page["imageinfo"][0]["extmetadata"][field] = {"value": value}
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, config().collector, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0
    assert {row["reason"] for row in report["rejections"]} <= {
        "unparseable_markup",
        "unbounded_markup_encoding",
    }
    assert report["rejections"]


@pytest.mark.parametrize("value", ["<![foo[ x ]]>", "a <![CDATA[ x ]]> b", "&lt;![foo[ x ]]&gt;"])
def test_a_marked_section_opener_is_refused_whatever_the_parser_does(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    # CPython 3.12.10 raises from _markupbase; later 3.12 patch releases accept the opener as
    # a bogus comment (reasoned from CI run 38711146913, not reproduced locally). A parser that
    # reads it leniently is simulated, so the refusal cannot rest on the installed stdlib.
    monkeypatch.setattr(c._Views, "feed", lambda self, data: None)
    with pytest.raises(ToolError, match="unparseable_markup"):
        c.text_views(value)
    if "&lt;" not in value:
        with pytest.raises(ToolError, match="unparseable_markup"):
            c.plain(value)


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

    client = c.OfficialClient(config().collector, exchange=exchange, sleep=lambda _: None)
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
    client = c.OfficialClient(config().collector, clock=lambda: 0.0)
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
