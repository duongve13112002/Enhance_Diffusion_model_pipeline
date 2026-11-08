"""Licence-aware official-API reference collection. Fixtures are not live evidence."""

from __future__ import annotations

import argparse
import hashlib
import html
import http.client
import io
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal, Self, cast
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from PIL import Image, ImageOps
from pydantic import Field, StrictBool, StrictInt, StrictStr, ValidationError, model_validator

from image_correction.wait_limits import bounded_wait

if TYPE_CHECKING or __package__:
    from .licence_model import AssessmentError, RecordedAssessment, RightsSession, load_session
    from .tool_config import (
        OPENVERSE_ANONYMOUS_MAX_DEPTH,
        PRIVATE_AREA,
        CollectorConfig,
        HardCaseConfig,
        StrictModel,
        ToolError,
        configured_prompts,
        hard_case_selection,
        license_identity,
        load_config,
        project_path,
        read_bounded,
        strict_json,
    )
else:
    from licence_model import AssessmentError, RecordedAssessment, RightsSession, load_session
    from tool_config import (
        OPENVERSE_ANONYMOUS_MAX_DEPTH,
        PRIVATE_AREA,
        CollectorConfig,
        HardCaseConfig,
        StrictModel,
        ToolError,
        configured_prompts,
        hard_case_selection,
        license_identity,
        load_config,
        project_path,
        read_bounded,
        strict_json,
    )

# Protocol-bound licence grammar, raster formats and manifest schema.
RASTER_TYPES = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
SCHEMA: Literal["r3-e2e-reference-v1"] = "r3-e2e-reference-v1"
# Platform-bound: the largest n for which the float 2.0 ** n is finite (retry back-off doubling).
MAX_BACKOFF_EXPONENT = 1023
# Safety-bound: no arbitrary Openverse origin fetches, ports, proxies or redirects. Originals
# are served from upload.wikimedia.org; Commons serves thumbnails from thumb.wikimedia.org (seen
# in the src of the thumbnail images inside Commons Permission markup in the 2026-10-09 live
# metadata report) and, for pregenerated sizes, possibly from the upload host.
ORIGINAL_HOSTS = frozenset({"upload.wikimedia.org"})
THUMBNAIL_HOSTS = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
DOWNLOAD_HOSTS = ORIGINAL_HOSTS | THUMBNAIL_HOSTS
API_HOSTS = frozenset({"commons.wikimedia.org", "api.openverse.org"})


class RefusalError(ToolError):
    """A refusal that names the decision site, the matched text and the field it was found in
    with a bounded window of that field's text, for the rejection report."""

    def __init__(
        self,
        reason: str,
        site: str,
        excerpt: str = "",
        *,
        field: str | None = None,
        context: str = "",
    ) -> None:
        super().__init__(reason)
        self.site, self.excerpt = site, excerpt
        self.field, self.context = field, context


class _Views(HTMLParser):
    """Text data plus every markup-borne string (tag, attribute, comment, declaration)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.data: list[str] = []
        self.markup: list[str] = []

    def handle_data(self, data: str) -> None:
        self.data.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.markup.append(tag)
        for name, value in attrs:
            self.markup.extend((name, value or ""))

    def handle_comment(self, data: str) -> None:
        self.markup.append(data)

    def handle_decl(self, decl: str) -> None:
        self.markup.append(decl)

    def handle_pi(self, data: str) -> None:
        self.markup.append(data)

    def unknown_decl(self, data: str) -> None:
        self.markup.append(data)


def _parse(value: str) -> _Views:
    # Safety-bound: a marked-section opener is refused whatever the installed CPython does
    # with it (3.12.10 raises AssertionError from _markupbase; later 3.12 patch releases
    # accept it as a bogus comment), so the refusal never rests on a stdlib quirk.
    if "<![" in value:
        raise ToolError("unparseable_markup")
    parser = _Views()
    try:
        parser.feed(value)
        # close() flushes text held back behind an unterminated tag or entity.
        parser.close()
    except AssertionError as error:
        # CPython 3.12 _markupbase reports malformed declarations with AssertionError.
        raise ToolError("unparseable_markup") from error
    return parser


def plain(value: Any) -> str:
    if not isinstance(value, str):
        raise ToolError("missing_metadata")
    return html.unescape(" ".join(_parse(value).data)).strip()


def public_url(value: str, hosts: frozenset[str] | None = None) -> str:
    if not isinstance(value, str) or any(ord(ch) <= 32 or ord(ch) == 127 for ch in value):
        raise ToolError("unsafe_url")
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.port not in {None, 443}
        or url.fragment
    ):
        raise ToolError("unsafe_url")
    if not url.hostname.isascii() or (hosts is not None and url.hostname not in hosts):
        raise ToolError("unapproved_host")
    try:
        address = ipaddress.ip_address(url.hostname)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ToolError("private_address")
    return value


# Protocol-bound Wikimedia upload paths (R-203). An original is
# /wikipedia/commons/<h>/<hh>/<file>; the thumbnail MediaWiki derives from it is
# /wikipedia/commons/thumb/<h>/<hh>/<file>/<width>px-<file>, with the raster format appended to
# the leaf for converted files ("<width>px-<file>.png" or ".jpg"). Page-prefixed leaves
# (multi-page files) and every other form are refused.
ORIGINAL_PATH = re.compile(r"/wikipedia/commons/([0-9a-f])/([0-9a-f]{2})/([^/]+)")
THUMB_PATH = re.compile(
    r"/wikipedia/commons/thumb/([0-9a-f])/([0-9a-f]{2})/([^/]+)/([0-9]+)px-([^/]+)"
)
THUMB_FORMAT_SUFFIXES = ("", ".png", ".jpg")
# Protocol-bound referrer tag Commons appends to the upload URLs of API output. Observed on the
# "url" of every imageinfo record of the 2026-10-09 live metadata report:
# "?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original". The thumbnail
# form ("utm_content=thumbnail") is assumed from the same tag in Commons parser output (the
# thumbnail images of licence-template markup carry "utm_campaign=parser&utm_content=thumbnail").
# Only this exact shape is accepted, never any other query.
UPLOAD_QUERY = re.compile(
    r"utm_source=commons\.wikimedia\.org&utm_campaign=[a-z]{1,20}&utm_content=(original|thumbnail)"
)


def upload_query(url: str, content: str) -> bool:
    """True for no query, or for the referrer tag whose utm_content names this kind of URL."""
    query = urlsplit(url).query
    match = UPLOAD_QUERY.fullmatch(query)
    return not query or (match is not None and match.group(1) == content)


def rendition_width(original: str, thumbnail: str) -> int:
    """Width encoded in a thumbnail URL that provably derives from the original URL."""
    public_url(original, ORIGINAL_HOSTS)
    public_url(thumbnail, THUMBNAIL_HOSTS)
    source, derived = urlsplit(original), urlsplit(thumbnail)
    kept = ORIGINAL_PATH.fullmatch(source.path)
    thumb = THUMB_PATH.fullmatch(derived.path)
    if (
        not upload_query(original, "original")
        or not upload_query(thumbnail, "thumbnail")
        or kept is None
        or thumb is None
        or kept.groups() != thumb.groups()[:3]
        or thumb.group(5) not in {kept.group(3) + suffix for suffix in THUMB_FORMAT_SUFFIXES}
    ):
        raise ToolError("invalid_rendition_url")
    return int(thumb.group(4))


def scaled_height(original_width: int, original_height: int, width: int) -> int:
    """Height MediaWiki derives for a thumbnail of the given width (rounded, at least 1)."""
    return max(1, round(original_height * width / original_width))


class Candidate(StrictModel):
    api: Literal["wikimedia", "openverse"]
    source_url: StrictStr
    # The URL actually fetched: the scaled rendition, or the original when it already fits.
    download_url: StrictStr
    license: StrictStr
    license_url: StrictStr
    # Jurisdiction port of the licence (R-208) and other licences the file offers beside the
    # selected one (R-207); both are recorded, neither widens the accepted licence set.
    license_port: StrictStr | None
    license_alternatives: list[StrictStr]
    license_evidence: dict[StrictStr, Any]
    rights_assessment: RecordedAssessment
    author_or_attribution: StrictStr = Field(min_length=1)
    title: StrictStr = Field(min_length=1)
    # Original file as the source API reports it: page id, version timestamp, API SHA1 (of the
    # original, never of a rendition), URL and pixel size.
    pageid: StrictInt | None
    file_timestamp: StrictStr | None
    remote_sha1: StrictStr | None
    original_url: StrictStr
    original_width: StrictInt = Field(gt=0)
    original_height: StrictInt = Field(gt=0)
    # Rendition pixel size as derived before download (checked against the decoded image) and
    # the size the API reported for it, which Commons may report differently (T360589).
    scaled: StrictBool
    rendition_width: StrictInt = Field(gt=0)
    rendition_height: StrictInt = Field(gt=0)
    api_thumb_width: StrictInt | None
    api_thumb_height: StrictInt | None

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if license_identity(self.license, self.license_url, self.license_port) != self.license:
            raise ToolError("invalid_license_identity")
        self.rights_assessment.bind(self.license_evidence)
        rights = self.rights_assessment.output
        if (
            (rights.license_id, rights.license_url, rights.jurisdiction)
            != (self.license, self.license_url, self.license_port)
            or self.license_alternatives
            or not rights.policy_allowed
        ):
            raise ToolError("license_evidence_mismatch")
        public_url(self.source_url)
        public_url(self.download_url, THUMBNAIL_HOSTS if self.scaled else ORIGINAL_HOSTS)
        public_url(self.original_url, ORIGINAL_HOSTS)
        if not self.author_or_attribution.strip() or not self.title.strip():
            raise ToolError("missing_attribution")
        self.validate_binding()
        return self

    def validate_binding(self) -> None:
        """The rendition belongs to the original it claims, and Openverse has no rendition."""
        thumbnail = (self.api_thumb_width, self.api_thumb_height)
        if self.api == "wikimedia":
            stamp = datetime.fromisoformat(self.file_timestamp or "")
            if self.pageid is None or self.pageid <= 0 or stamp.tzinfo is None:
                raise ToolError("invalid_file_binding")
            if self.remote_sha1 is None:
                raise ToolError("invalid_file_binding")
        elif (
            (self.pageid, self.file_timestamp, self.remote_sha1) != (None, None, None)
            or self.license_evidence.get("url") != self.original_url
            or (self.license_evidence.get("width"), self.license_evidence.get("height"))
            != (self.original_width, self.original_height)
        ):
            raise ToolError("invalid_file_binding")
        if not self.scaled:
            if (
                self.download_url != self.original_url
                or thumbnail != (None, None)
                or (self.rendition_width, self.rendition_height)
                != (self.original_width, self.original_height)
            ):
                raise ToolError("invalid_rendition_binding")
            return
        if (
            self.api != "wikimedia"
            or self.download_url == self.original_url
            or None in thumbnail
            or rendition_width(self.original_url, self.download_url) != self.rendition_width
            or self.rendition_width >= self.original_width
            or self.rendition_height
            != scaled_height(self.original_width, self.original_height, self.rendition_width)
        ):
            raise ToolError("invalid_rendition_binding")


class ReferenceManifest(Candidate):
    schema_version: Literal["r3-e2e-reference-v1"]
    retrieval_time: StrictStr
    sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    download_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: StrictInt = Field(gt=0)
    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)
    prompt_ids_requested: list[StrictStr] = Field(min_length=1)
    status: Literal["quarantined"]
    origins: list[Candidate] = Field(min_length=1)

    @model_validator(mode="after")
    def validity(self) -> Self:
        stamp = datetime.fromisoformat(self.retrieval_time)
        if stamp.tzinfo is None or len(set(self.prompt_ids_requested)) != len(
            self.prompt_ids_requested
        ):
            raise ToolError("invalid_manifest")
        if any(not re.fullmatch(r"[A-Za-z0-9_-]+", item) for item in self.prompt_ids_requested):
            raise ToolError("invalid_manifest")
        # The stored pixels are the rendition the candidate claimed (height may differ by the
        # rounding of one pixel); an original that fits is bounded by its own size instead.
        if self.scaled and (
            self.width != self.rendition_width or abs(self.height - self.rendition_height) > 1
        ):
            raise ToolError("rendition_mismatch")
        if (
            Candidate.model_validate(self.model_dump(include=set(Candidate.model_fields)))
            not in self.origins
        ):
            raise ToolError("missing_primary_origin")
        return self


def not_configured(license_code: str, field: str) -> RefusalError:
    """A supported licence that collector.accepted_licenses does not list (decision 226 lists
    CC0 and CC BY / CC BY-SA 2.0-4.0 in the example profile); the report names the licence."""
    return RefusalError(
        "license_not_configured",
        "license_allowlist",
        license_code,
        field=field,
        context=f"{license_code} is not in collector.accepted_licenses",
    )


def commons_candidate(
    page: dict[str, Any], config: CollectorConfig, *, rights_model: RightsSession
) -> Candidate:
    if not isinstance(page.get("categories"), list):
        raise ToolError("missing_categories")
    assessment = rights_model.assess(page)
    rights = assessment.output
    if rights.license_id not in config.accepted_licenses:
        raise not_configured(rights.license_id, "model.license_id")
    info = page["imageinfo"][0]
    ext = info["extmetadata"]
    author = plain(ext["Artist"]["value"])
    credit = plain(ext["Credit"]["value"])
    if not author:
        raise ToolError("missing_attribution")
    return Candidate(
        api="wikimedia",
        source_url=info["descriptionurl"],
        license=rights.license_id,
        license_url=rights.license_url,
        license_port=rights.jurisdiction,
        license_alternatives=[],
        license_evidence=page,
        rights_assessment=assessment,
        author_or_attribution=plain(ext["Attribution"]["value"])
        if "Attribution" in ext
        else "; ".join(filter(None, (author, credit))),
        title=plain(page["title"]),
        pageid=page.get("pageid"),
        file_timestamp=info.get("timestamp"),
        remote_sha1=info.get("sha1"),
        **commons_rendition(info, config),
    )


def api_pixels(value: Any) -> int:
    """A pixel size from an API: a real positive integer, never a bool, float or string."""
    if type(value) is not int or value <= 0:
        raise ToolError("missing_dimensions")
    return value


def commons_rendition(info: dict[str, Any], config: CollectorConfig) -> dict[str, Any]:
    """Which URL to fetch and the pixel size it must decode to (R-203).

    An original whose long side fits the configured long side is fetched as it is, verified by
    its API SHA1. A larger original is fetched only as the thumbnail MediaWiki derived from it
    (imageinfo iiurlwidth/iiurlheight), whose width is read from the URL because Commons may
    round a request up and report another size in thumbwidth (T360589). The thumbnail must be
    smaller than the original and within the configured delivered ceiling; otherwise the
    candidate is refused, and the original is never fetched instead.
    """
    original = info.get("url")
    if not isinstance(original, str):
        raise ToolError("unsafe_url")
    width, height = api_pixels(info.get("width")), api_pixels(info.get("height"))
    public_url(original, ORIGINAL_HOSTS)
    fields: dict[str, Any] = {
        "original_url": original,
        "original_width": width,
        "original_height": height,
    }
    if max(width, height) <= config.rendition_long_side:
        return {
            **fields,
            "download_url": original,
            "scaled": False,
            "rendition_width": width,
            "rendition_height": height,
            "api_thumb_width": None,
            "api_thumb_height": None,
        }
    thumbnail = info.get("thumburl")
    if not isinstance(thumbnail, str):
        raise RefusalError(
            "rendition_unavailable", "rendition", "no thumburl for an oversize original"
        )
    try:
        thumb_width = rendition_width(original, thumbnail)
    except ToolError as error:
        # The refusal keeps the two URLs, so a report shows what Commons really served.
        raise RefusalError(
            str(error), "rendition_url", thumbnail, field="imageinfo[0].thumburl", context=original
        ) from error
    thumb_height = scaled_height(width, height, thumb_width)
    if thumb_width >= width:
        raise RefusalError("rendition_not_downscaled", "rendition", f"{thumb_width} of {width}")
    if max(thumb_width, thumb_height) > config.rendition_max_long_side:
        raise RefusalError(
            "rendition_exceeds_ceiling", "rendition", f"{thumb_width}x{thumb_height}"
        )
    return {
        **fields,
        "download_url": thumbnail,
        "scaled": True,
        "rendition_width": thumb_width,
        "rendition_height": thumb_height,
        "api_thumb_width": api_pixels(info.get("thumbwidth")),
        "api_thumb_height": api_pixels(info.get("thumbheight")),
    }


def openverse_source_policy(record: dict[str, Any], rights_model: RightsSession) -> None:
    """Source identity is a wire contract; its maturity policy is an explicit choice."""
    if record.get("source") != "wikimedia" or type(record.get("mature")) is not bool:
        raise ToolError("unverified_source_or_maturity")
    if rights_model.config.require_explicit_non_mature and record["mature"]:
        raise AssessmentError("rights_model_source_maturity_required")


def openverse_candidate(
    record: dict[str, Any], config: CollectorConfig, *, rights_model: RightsSession
) -> Candidate:
    openverse_source_policy(record, rights_model)
    assessment = rights_model.assess(record)
    rights = assessment.output
    if rights.license_id not in config.accepted_licenses:
        raise not_configured(rights.license_id, "model.license_id")
    width, height = api_pixels(record.get("width")), api_pixels(record.get("height"))
    if max(width, height) > config.rendition_long_side:
        raise RefusalError("rendition_unavailable_oversize", "rendition", f"{width}x{height}")
    return Candidate(
        api="openverse",
        source_url=record["foreign_landing_url"],
        download_url=record["url"],
        license=rights.license_id,
        license_url=rights.license_url,
        license_port=rights.jurisdiction,
        license_alternatives=[],
        license_evidence=record,
        rights_assessment=assessment,
        author_or_attribution=plain(record["creator"]),
        title=plain(record["title"]),
        pageid=None,
        file_timestamp=None,
        remote_sha1=None,
        original_url=record["url"],
        original_width=width,
        original_height=height,
        scaled=False,
        rendition_width=width,
        rendition_height=height,
        api_thumb_width=None,
        api_thumb_height=None,
    )


class SourceStoppedError(ToolError):
    """A source cannot be retried safely during this client/collection run."""

    def __init__(self, source: str, reason: str) -> None:
        super().__init__(reason)
        self.source = source


class HttpFailureError(ToolError):
    """A permanent HTTP status (4xx, or an unfollowed 3xx) from one source at one site.

    The detail is the source, the numeric status and the site only: never the URL, the query,
    the response body or the User-Agent (which carries the operator's contact address).
    """

    def __init__(self, reason: str, source: str, status: int, site: str) -> None:
        super().__init__(reason)
        self.source, self.status, self.site = source, status, site

    def detail(self) -> dict[str, Any]:
        return {"source": self.source, "status": self.status, "site": self.site}


# A refused credential (anonymous access) is a property of the source for the whole run; any
# other permanent status concerns the one request.
SOURCE_REFUSAL_STATUSES = frozenset({401, 403})


class OfficialClient:
    """Anonymous HTTPS, pinned public DNS address, no proxy/redirect, bounded reads."""

    def __init__(
        self,
        config: CollectorConfig,
        *,
        transfer_chunk_bytes: int,
        exchange: Callable[..., tuple[int, dict[str, str], bytes]] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        if type(transfer_chunk_bytes) is not int or transfer_chunk_bytes <= 0:
            raise ToolError("invalid_transfer_chunk_bytes")
        self.transfer_chunk_bytes = transfer_chunk_bytes
        self.config, self.exchange = config, exchange or self._exchange
        self.sleep, self.clock = sleep, clock
        self.wall_clock = wall_clock
        self.last_start: float | None = None
        self.consecutive_throttles = {"wikimedia": 0, "openverse": 0}
        self.stopped_sources: dict[str, str] = {}
        self.not_before = {"wikimedia": 0.0, "openverse": 0.0}
        # APIs can name the same binary host: changing API cannot bypass its advice.
        self.origin_not_before: dict[str, float] = {}
        self.stopped_origins: dict[str, str] = {}
        self._request_lock = Lock()

    def _exchange(
        self, url: str, maximum: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        parsed = urlsplit(url)
        if parsed.hostname is None:
            raise ToolError("unsafe_url")
        addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
        if not addresses or any(
            not ipaddress.ip_address(item[4][0]).is_global for item in addresses
        ):
            raise ToolError("private_dns")
        address = str(addresses[0][4][0])
        connection = http.client.HTTPSConnection(
            parsed.hostname,
            timeout=self.config.request_timeout,
            context=ssl.create_default_context(),
        )
        deadline = self.clock() + self.config.request_timeout
        try:
            # Bind the actual socket to the checked IP; SNI/certificate still names the host.
            raw = socket.create_connection((address, 443), timeout=self.config.request_timeout)
            try:
                connection.sock = cast(Any, connection)._context.wrap_socket(
                    raw, server_hostname=parsed.hostname
                )
                tls_socket = connection.sock
            except BaseException:
                raw.close()
                raise
            connection.request(
                "GET", parsed.path + ("?" + parsed.query if parsed.query else ""), headers=headers
            )
            response = connection.getresponse()
            response_headers = {k.lower(): v for k, v in response.getheaders()}
            if response.status != 200:
                return response.status, response_headers, b""
            if response_headers.get("content-encoding", "identity") != "identity":
                raise ToolError("encoded_response")
            data = bytearray()
            while True:
                remaining = deadline - self.clock()
                if remaining <= 0:
                    raise TimeoutError
                tls_socket.settimeout(remaining)
                chunk = response.read1(min(self.transfer_chunk_bytes, maximum + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > maximum:
                    raise ToolError("payload_too_large")
            return response.status, response_headers, bytes(data)
        finally:
            connection.close()

    def get(
        self, url: str, *, image: bool = False, source: str | None = None
    ) -> tuple[dict[str, str], bytes]:
        # Even independent callers share one serial request/pacing owner.
        if not self._request_lock.acquire(timeout=self.config.request_timeout):
            raise ToolError("request_queue_timeout")
        try:
            return self._get_serial(url, image=image, source=source)
        finally:
            self._request_lock.release()

    def _get_serial(
        self, url: str, *, image: bool, source: str | None
    ) -> tuple[dict[str, str], bytes]:
        if not self.config.network_enabled:
            raise ToolError("network_disabled")
        if (
            "REPLACE_WITH_CONTACT" in self.config.user_agent
            or "example.invalid" in self.config.user_agent
        ):
            raise ToolError("contact_placeholder")
        public_url(url, DOWNLOAD_HOSTS if image else API_HOSTS)
        hostname = str(urlsplit(url).hostname)
        host_source = "openverse" if hostname == "api.openverse.org" else "wikimedia"
        source = host_source if source is None else source
        if source not in self.consecutive_throttles or (not image and source != host_source):
            raise ToolError("invalid_acquisition_source")
        if source in self.stopped_sources:
            raise SourceStoppedError(source, self.stopped_sources[source])
        if hostname in self.stopped_origins:
            self.stopped_sources[source] = self.stopped_origins[hostname]
            raise SourceStoppedError(source, self.stopped_sources[source])
        for attempt in range(self.config.retries + 1):
            earliest = max(
                self.not_before[source],
                self.origin_not_before.get(hostname, 0.0),
                self.last_start + 1 / self.config.requests_per_second
                if self.last_start is not None
                else 0.0,
            )
            delay = max(0.0, earliest - self.clock())
            if delay:
                self.sleep(bounded_wait(delay))
            self.last_start = self.clock()
            try:
                status, headers, data = self.exchange(
                    url,
                    self.config.max_bytes if image else self.config.max_api_bytes,
                    {"User-Agent": self.config.user_agent, "Accept-Encoding": "identity"},
                )
            except (OSError, http.client.HTTPException):
                # A transport error is not an HTTP throttle response.
                status, headers, data = 0, {}, b""
            if status in {429, 503}:
                self.consecutive_throttles[source] += 1
                if self.consecutive_throttles[source] >= self.config.max_consecutive_throttles:
                    self.stopped_sources[source] = "consecutive_throttle_limit"
                    self.stopped_origins[hostname] = self.stopped_sources[source]
                    raise SourceStoppedError(source, self.stopped_sources[source])
            elif status:
                self.consecutive_throttles[source] = 0
            if status == 200:
                if len(data) > (self.config.max_bytes if image else self.config.max_api_bytes):
                    raise ToolError("payload_too_large")
                return headers, data
            if status not in {0, 429} and not 500 <= status <= 599:
                raise HttpFailureError(
                    "redirect_refused" if 300 <= status < 400 else "permanent_http_error",
                    source,
                    status,
                    "image" if image else "search",
                )
            # The retry count has no source ceiling, so the exponent is capped where a float
            # still holds 2.0**n (platform-bound); the product is capped by max_backoff_seconds.
            delay = min(
                self.config.max_backoff_seconds,
                self.config.backoff_seconds * 2.0 ** min(attempt, MAX_BACKOFF_EXPONENT),
            )
            if "retry-after" in headers:
                try:
                    delay = retry_after_delay(
                        headers["retry-after"], self.wall_clock(), self.config.max_backoff_seconds
                    )
                except ToolError as error:
                    self.stopped_sources[source] = str(error)
                    self.stopped_origins[hostname] = str(error)
                    raise SourceStoppedError(source, str(error)) from error
            # Retain advice even when this call's retry budget is exhausted.
            self.not_before[source] = self.clock() + delay
            self.origin_not_before[hostname] = self.not_before[source]
            if attempt == self.config.retries:
                raise ToolError("retries_exhausted")
        raise AssertionError("unreachable retry loop")

    def search(self, api: str, query: str, page: int, cursor: dict[str, Any]) -> dict[str, Any]:
        if api == "wikimedia":
            params = {
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": query,
                "gsrnamespace": 6,
                "gsrlimit": self.config.page_size,
                "prop": "imageinfo|categories",
                "iiprop": "url|size|sha1|timestamp|extmetadata",
                # MediaWiki scales to fit both bounds; the long side is the configured value.
                "iiurlwidth": self.config.rendition_long_side,
                "iiurlheight": self.config.rendition_long_side,
                "cllimit": "max",
                **cursor,
            }
            endpoint = self.config.commons_endpoint
        else:
            params = {
                "q": query,
                "page": page,
                "page_size": self.config.openverse_page_size,
                "mature": "false",
            }
            endpoint = self.config.openverse_endpoint
        _, data = self.get(endpoint + "?" + urlencode(params), source=api)
        result = strict_json(data)
        if not isinstance(result, dict):
            raise ToolError("invalid_api_response")
        return result


def retry_after_delay(value: str, now: float, maximum: float) -> float:
    """RFC 9110 delta-seconds or IMF-fixdate, bounded without shortening advice."""
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ToolError("unsupported_retry_after")
    if value.isascii() and value.isdecimal():
        delay = float(int(value))
    else:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None or format_datetime(parsed, usegmt=True) != value:
                raise ValueError("noncanonical_http_date")
            delay = max(0.0, parsed.timestamp() - now)
        except (ValueError, TypeError, OverflowError) as error:
            raise ToolError("unsupported_retry_after") from error
    if delay > maximum:
        raise ToolError("retry_after_exceeds_budget")
    return delay


def clean_image(data: bytes, mime: str, config: CollectorConfig) -> tuple[bytes, int, int]:
    if len(data) > config.max_bytes or mime not in RASTER_TYPES:
        raise ToolError("invalid_image_payload")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if (
                image.format != RASTER_TYPES[mime]
                or image.width * image.height > config.max_pixels
                or getattr(image, "n_frames", 1) != 1
            ):
                raise ToolError("invalid_image_geometry_or_format")
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            oriented = ImageOps.exif_transpose(image)
            # Fresh pixel allocation prevents EXIF, ICC, comments and text from leaking.
            clean = Image.new("RGB", oriented.size)
            clean.paste(oriented.convert("RGB"))
            buffer = io.BytesIO()
            clean.save(buffer, format="PNG")
            result = buffer.getvalue()
            if len(result) > config.max_bytes:
                raise ToolError("normalized_image_too_large")
            return result, clean.width, clean.height
    except (OSError, Image.DecompressionBombError, SyntaxError) as error:
        raise ToolError("invalid_image_payload") from error


def verify_remote_sha1(data: bytes, expected: str | None) -> None:
    if expected is None:
        return
    if re.fullmatch(r"[0-9a-f]{40}", expected):
        value = int(expected, 16)
    elif re.fullmatch(r"[0-9a-z]{31}", expected):
        value = int(expected, 36)  # MediaWiki protocol can use base36 SHA1.
    else:
        raise ToolError("invalid_remote_sha1")
    if int(hashlib.sha1(data).hexdigest(), 16) != value:
        raise ToolError("remote_hash_mismatch")


def verify_decoded_size(
    candidate: Candidate, size: tuple[int, int], config: CollectorConfig
) -> None:
    """Bind the decoded pixels to the candidate before anything is stored (R-203).

    An original (verified by its API SHA1 before decoding) must fit the configured long side. A
    rendition cannot be verified by that SHA1, which is the original's, so its decoded size must
    equal the size derived from its URL and stay within the delivered-size ceiling.
    """
    width, height = size
    if not candidate.scaled:
        if max(width, height) > config.rendition_long_side:
            raise ToolError(
                "rendition_unavailable_oversize"
                if candidate.api == "openverse"
                else "rendition_mismatch"
            )
        return
    if width != candidate.rendition_width or abs(height - candidate.rendition_height) > 1:
        raise ToolError("rendition_mismatch")
    if max(width, height) > config.rendition_max_long_side:
        raise ToolError("rendition_exceeds_ceiling")


def storage_bytes(root: Path, directories: list[Path]) -> int:
    """Physical stored bytes, including provenance, reports and transient files."""

    def size(path: Path) -> int:
        path = project_path(root, path)
        if not path.exists():
            return 0
        if path.is_dir():
            return sum(size(child) for child in path.iterdir())
        if not path.is_file():
            raise ToolError("unexpected_storage_artifact")
        return path.stat().st_size

    return sum(size(directory) for directory in directories)


def atomic_json(
    root: Path, path: Path, value: Any, *, before_write: Callable[[int], None] | None = None
) -> None:
    path = project_path(root, path)
    temporary = project_path(root, path.with_name(path.name + "." + uuid4().hex + ".part"))
    payload = json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False).encode("utf-8")
    try:
        if before_write is not None:
            before_write(len(payload))
        with temporary.open("xb") as handle:
            handle.write(payload)
            handle.flush()
        temporary.replace(project_path(root, path))
    finally:
        temporary.unlink(missing_ok=True)


def create_json(
    root: Path, path: Path, value: Any, *, before_write: Callable[[int], None] | None = None
) -> None:
    """Write a new file only: an existing file is never overwritten."""
    path = project_path(root, path)
    payload = json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False).encode("utf-8")
    if before_write is not None:
        before_write(len(payload))
    try:
        with path.open("xb") as handle:
            handle.write(payload)
    except FileExistsError as error:
        raise ToolError("report_file_exists") from error
    except BaseException:
        path.unlink(missing_ok=True)
        raise


@contextmanager
def output_lock(root: Path, output: Path) -> Iterator[None]:
    output = project_path(root, output)
    output.mkdir(parents=True, exist_ok=True)
    lock = project_path(root, output / ".collector.lock")
    try:
        handle = lock.open("x", encoding="ascii")
    except FileExistsError as error:
        raise ToolError("collector_already_running_or_unclean_stop") from error
    try:
        # Exclusive creation owns the lock; a payload would bypass tiny storage caps.
        handle.close()
        yield
    finally:
        handle.close()
        lock.unlink(missing_ok=True)


def cached_assets(
    root: Path,
    output: Path,
    config: CollectorConfig,
    *,
    require_approval: bool = False,
    rights_model: RightsSession | None = None,
    human_review: list[dict[str, Any]] | None = None,
) -> dict[str, ReferenceManifest]:
    result = {}
    for directory in output.iterdir():
        project_path(root, directory)
        if directory.name.startswith("."):
            # A interrupted staging directory is never admitted as a reference.
            if directory.name.startswith(".staging-"):
                raise ToolError("incomplete_staging_requires_review")
            continue
        if directory.name in {"collection-report.json", "needs-user-label-manifest.json"}:
            continue
        if not directory.is_dir() or not re.fullmatch(r"[0-9a-f]{64}", directory.name):
            raise ToolError("unexpected_reference_artifact")
        manifest_path = project_path(root, directory / "manifest.json")
        image_path = project_path(root, directory / "image.png")
        approval = project_path(root, directory / "approval.json")
        try:
            manifest = ReferenceManifest.model_validate(
                strict_json(read_bounded(manifest_path, config.max_api_bytes))
            )
        except ValidationError:
            if human_review is None or require_approval or approval.exists():
                raise
            human_review.append(
                {"sha256": directory.name, "reason": "cached_manifest_requires_model_review"}
            )
            continue
        if require_approval or approval.exists():
            if TYPE_CHECKING or __package__:
                from .review_references import ReviewRecord, concepts_bound
            else:
                from review_references import ReviewRecord, concepts_bound
            record = ReviewRecord.model_validate(
                strict_json(read_bounded(approval, config.max_api_bytes))
            )
            if (
                record.decision != "approved"
                or record.sha256 != manifest.sha256
                or record.manifest_sha256
                != hashlib.sha256(read_bounded(manifest_path, config.max_api_bytes)).hexdigest()
                or not concepts_bound(manifest, record)
            ):
                raise ToolError("stale_review_binding")
        if (
            manifest.license not in config.accepted_licenses
            or any(c.license not in config.accepted_licenses for c in manifest.origins)
            or manifest.width * manifest.height > config.max_pixels
        ):
            raise ToolError("cached_policy_mismatch")
        data = read_bounded(image_path, config.max_bytes)
        if (
            hashlib.sha256(data).hexdigest() != manifest.sha256
            or directory.name != manifest.sha256
            or len(data) != manifest.size_bytes
        ):
            raise ToolError("cached_hash_mismatch")
        with Image.open(io.BytesIO(data)) as image:
            if image.size != (manifest.width, manifest.height):
                raise ToolError("cached_dimensions_mismatch")
            image.verify()
        try:
            if rights_model is None:
                raise AssessmentError("rights_model_required")
            for origin in manifest.origins:
                if origin.api == "openverse":
                    openverse_source_policy(origin.license_evidence, rights_model)
                fresh = rights_model.assess(origin.license_evidence)
                if (
                    fresh.output.license_id,
                    fresh.output.license_url,
                    fresh.output.jurisdiction,
                ) != (origin.license, origin.license_url, origin.license_port):
                    raise AssessmentError("rights_model_cached_verdict_changed")
        except AssessmentError as error:
            if human_review is None:
                raise
            human_review.append({"sha256": manifest.sha256, "reason": str(error)})
            continue
        result[manifest.sha256] = manifest
    return result


RIGHTS_EVIDENCE_KEYS = ("license", "license_version", "license_url", "source", "mature")


def validation_detail(error: ValidationError, *, max_characters: int) -> str:
    """The first failing rule of a pydantic error: the wrapped ToolError reason, else the
    failing field and error type (never the input value)."""
    first = error.errors(include_input=False, include_url=False)[0]
    inner = first.get("ctx", {}).get("error")
    if isinstance(inner, ToolError):
        return str(inner)[:max_characters]
    return (".".join(str(part) for part in first["loc"]) + ":" + first["type"])[:max_characters]


def rejection_evidence(
    prompt_id: str, api: str, raw: Any, error: BaseException, *, limits: Any
) -> dict[str, Any]:
    """What decided a rejection: API, identity, decision site and the bounded raw rights fields."""
    entry: dict[str, Any] = {
        "prompt_id": prompt_id,
        "api": api,
        "reason": str(error) if isinstance(error, ToolError) else "invalid_candidate",
        "site": error.site if isinstance(error, RefusalError) else None,
        "excerpt": error.excerpt[: limits.evidence_text_characters]
        if isinstance(error, RefusalError)
        else None,
        "field": error.field if isinstance(error, RefusalError) else None,
        "context": (error.context[: limits.permission_evidence_characters] or None)
        if isinstance(error, RefusalError)
        else None,
    }
    if isinstance(error, HttpFailureError):
        entry["http"] = error.detail()
    if isinstance(error, ValidationError):
        # A validator's ToolError reaches here wrapped; name the rule or the failing field.
        entry["detail"] = validation_detail(error, max_characters=limits.evidence_text_characters)
    if not isinstance(raw, dict):
        return entry

    def scalar(value: Any, limit: int | None = None) -> Any:
        if isinstance(value, str):
            return value[: limits.evidence_text_characters if limit is None else limit]
        return value if isinstance(value, bool | int | float) or value is None else None

    def bounded(value: Any, limit: int | None = None) -> Any:
        # A list-valued field (Restrictions) is kept as a bounded list of bounded scalars.
        if isinstance(value, list):
            return [scalar(item, limit) for item in value[: limits.evidence_category_limit]]
        return scalar(value, limit)

    if api == "wikimedia":
        info = raw.get("imageinfo")
        ext = (
            info[0].get("extmetadata")
            if isinstance(info, list) and info and isinstance(info[0], dict)
            else None
        )
        rights: dict[str, Any] = {}
        if isinstance(ext, dict):
            for key in sorted(ext):
                if key != "Attribution":
                    cell = ext[key]
                    rights[key] = bounded(
                        cell.get("value") if isinstance(cell, dict) else cell,
                        limits.permission_evidence_characters
                        if key == "Permission"
                        else limits.evidence_text_characters,
                    )
        categories = raw.get("categories")
        entry.update(
            title=bounded(raw.get("title")),
            pageid=bounded(raw.get("pageid")),
            rights=rights,
            categories=[
                bounded(row.get("title"))
                for row in (categories if isinstance(categories, list) else [])[
                    : limits.evidence_category_limit
                ]
                if isinstance(row, dict)
            ],
        )
    else:
        entry.update(
            id=bounded(raw.get("id")),
            title=bounded(raw.get("title")),
            rights={key: bounded(raw.get(key)) for key in RIGHTS_EVIDENCE_KEYS if key in raw},
            width=bounded(raw.get("width")),
            height=bounded(raw.get("height")),
        )
    return entry


PURGE_FILES = frozenset({"image.png", "manifest.json"})


def purge_quarantine(
    root: Path, config: CollectorConfig, *, confirm: bool, review_records: str | None = None
) -> dict[str, Any]:
    """Remove the collector's own quarantine entries so a re-collection starts empty (R-203).

    Only directories named by their pixel SHA-256 that hold exactly image.png and manifest.json,
    whose manifest names the same SHA-256, status quarantined and the stored size, are removed.
    Anything else (approval or other files, staging, links, unknown names, review records) refuses
    the whole purge before any file is deleted. The report file stays. Dry run unless confirmed.
    """
    output = project_path(root, config.output_directory, area=PRIVATE_AREA / "references")
    summary: dict[str, Any] = {
        "mode": "purge" if confirm else "purge_dry_run",
        "directory": str(output.relative_to(root.resolve())),
        "entries": [],
        "removed": 0,
    }
    if not output.exists():
        return summary
    with output_lock(root, output):
        if (
            review_records is not None
            and project_path(root, review_records, area=PRIVATE_AREA).exists()
        ):
            raise ToolError("review_records_present")
        plan: list[Path] = []
        for directory in sorted(output.iterdir()):
            project_path(root, directory)
            name = directory.name
            if name == ".collector.lock" or (
                name == "collection-report.json" and directory.is_file()
            ):
                continue
            if not re.fullmatch(r"[0-9a-f]{64}", name) or not directory.is_dir():
                raise ToolError("unexpected_reference_artifact")
            if {child.name for child in directory.iterdir()} != PURGE_FILES:
                raise ToolError("unexpected_quarantine_content")
            manifest = strict_json(
                read_bounded(project_path(root, directory / "manifest.json"), config.max_api_bytes)
            )
            image = read_bounded(project_path(root, directory / "image.png"), config.max_bytes)
            if (
                not isinstance(manifest, dict)
                or manifest.get("schema_version") != SCHEMA
                or manifest.get("sha256") != name
                or manifest.get("status") != "quarantined"
                or type(manifest.get("size_bytes")) is not int
                or manifest["size_bytes"] != len(image)
                or hashlib.sha256(image).hexdigest() != name
            ):
                raise ToolError("quarantine_entry_not_collector_bound")
            plan.append(directory)
            summary["entries"].append(
                {
                    "sha256": name,
                    "api": manifest.get("api"),
                    "size_bytes": len(image),
                    "rendition_bound": "scaled" in manifest,
                }
            )
        if confirm:
            for directory in plan:
                for filename in sorted(PURGE_FILES):
                    project_path(root, directory / filename).unlink()
                project_path(root, directory).rmdir()
                summary["removed"] += 1
    return summary


def collect(
    root: Path,
    config: CollectorConfig,
    prompts: list[dict[str, Any]],
    client: Any,
    approved_directory: str | None = None,
    hard_cases: HardCaseConfig | None = None,
    selection_seed: int | None = None,
    review_files: list[str] | None = None,
    metadata_only: bool = False,
    report_path: str | None = None,
    *,
    rights_model: RightsSession,
) -> dict[str, Any]:
    """Collect references; with metadata_only run the same admission without any download.

    A metadata-only run uses the network, pacing, caps and User-Agent of a collection but fetches
    no image and writes nothing to the quarantine or the approved directory: its single output is
    the report at report_path (outside both reference stores), listing the admitted candidates
    and each rejection with its evidence. Existing stores are not read, so its totals are the
    yield of the queries alone.
    """
    if not config.network_enabled:
        raise ToolError("network_disabled")
    if metadata_only != (report_path is not None):
        raise ToolError("report_file_requires_metadata_only")
    output = project_path(root, config.output_directory, area=PRIVATE_AREA / "references")
    report: dict[str, Any] = {
        "schema_version": SCHEMA,
        "evidence_class": "unqualified_collection",
        "mode": "metadata_only" if metadata_only else "collect",
        "concepts": [],
        "rejections": [],
        "human_review": [],
        "rights_model": {
            "provider": rights_model.config.provider,
            "model": rights_model.config.model,
            "config_sha256": rights_model.config.digest(),
            "call_budget": rights_model.config.call_budget,
        },
        "source_stops": {},
        "http_failures": [],
    }
    admitted: dict[str, Candidate] = {}
    with nullcontext() if metadata_only else output_lock(root, output):
        assets = (
            {}
            if metadata_only
            else cached_assets(
                root, output, config, rights_model=rights_model, human_review=report["human_review"]
            )
        )
        previously_approved: dict[str, ReferenceManifest] = {}
        if approved_directory is not None and not metadata_only:
            approved_path = project_path(root, approved_directory, area=PRIVATE_AREA / "references")
            if approved_path.exists():
                previously_approved = cached_assets(
                    root,
                    approved_path,
                    config,
                    require_approval=True,
                    rights_model=rights_model,
                    human_review=report["human_review"],
                )
                for digest in previously_approved:
                    approval = strict_json(
                        read_bounded(
                            project_path(root, approved_path / digest / "approval.json"),
                            config.max_api_bytes,
                        )
                    )
                    if approval.get("decision") != "approved" or approval.get("sha256") != digest:
                        raise ToolError("invalid_approved_cache")
        storage_directories = [output]
        if approved_directory is not None:
            storage_directories.append(
                project_path(root, approved_directory, area=PRIVATE_AREA / "references")
            )
        storage_directories.extend(
            project_path(root, filename, area=PRIVATE_AREA) for filename in (review_files or [])
        )
        if len(set(storage_directories)) != len(storage_directories) or any(
            a.is_relative_to(b) or b.is_relative_to(a)
            for i, a in enumerate(storage_directories)
            for b in storage_directories[i + 1 :]
        ):
            raise ToolError("overlapping_reference_storage")

        def check_cap(extra: int, limit: int) -> None:
            if storage_bytes(root, storage_directories) + extra > limit:
                raise ToolError("total_byte_cap_exceeded")

        def before_write(extra: int) -> None:
            # Images and manifests stop short of the report reserve.
            check_cap(extra, config.max_total_bytes - config.report_reserve_bytes)

        def report_write(extra: int) -> None:
            check_cap(extra, config.max_total_bytes)

        def store_json(path: Path, value: Any) -> None:
            def readable_write(extra: int) -> None:
                # The complete model evidence must fit the configured cache reader envelope.
                if path.name == "manifest.json" and extra > config.max_api_bytes:
                    raise AssessmentError("rights_model_manifest_oversize")
                before_write(extra)

            atomic_json(root, path, value, before_write=readable_write)

        cap_reached = False

        def held() -> int:
            return (
                len(admitted) if metadata_only else len(assets.keys() | previously_approved.keys())
            )

        if metadata_only:
            target = project_path(root, cast(str, report_path), area=PRIVATE_AREA)
            if any(target.is_relative_to(directory) for directory in storage_directories):
                raise ToolError("report_file_in_reference_storage")
            reports = project_path(root, config.report_directory, area=PRIVATE_AREA)
            if target == reports or not target.is_relative_to(reports):
                raise ToolError("report_file_outside_report_directory")
            if os.path.lexists(target):
                raise ToolError("report_file_exists")
        else:
            # The start-up check uses the whole cap: a rerun over a quarantine inside the
            # reserve reuses its files and writes its report; only new admission is refused.
            report_write(0)
            if hard_cases is not None and selection_seed is None:
                raise ToolError("selection_seed_required")
        if assets.keys() & previously_approved.keys():
            raise ToolError("duplicate_quarantined_approved_asset")
        if held() > config.total_limit:
            raise ToolError("cached_total_exceeds_limit")
        if not metadata_only:
            # Every start-up check has passed: the previous run's report no longer describes
            # the quarantine, so it is removed rather than left looking current. A run that
            # then fails before writing its own report leaves no report at all.
            project_path(root, output / "collection-report.json").unlink(missing_ok=True)
        for row in prompts:
            if not row["needs_reference"]:
                continue
            prompt_id = row["id"]
            counted = {
                h
                for h, m in {**previously_approved, **assets}.items()
                if prompt_id in m.prompt_ids_requested
            }
            count = len(counted)
            concept = {"prompt_id": prompt_id, "count": count, "status": "incomplete"}
            report["concepts"].append(concept)
            if cap_reached:
                concept["stop_reason"] = "total_byte_cap_exceeded"
                continue
            try:
                for api in ("wikimedia", "openverse"):
                    if cap_reached:
                        break
                    if api in report["source_stops"]:
                        concept.setdefault("source_stops", {})[api] = report["source_stops"][api]
                        continue
                    for query_index, query in enumerate(row["reference_queries"]):
                        if cap_reached or api in report["source_stops"]:
                            break
                        cursor: dict[str, Any] = {}
                        for page in range(1, config.max_pages_per_query + 1):
                            if (
                                cap_reached
                                or count >= config.per_concept_limit
                                or held() >= config.total_limit
                            ):
                                break
                            if (
                                api == "openverse"
                                and page * config.openverse_page_size
                                > OPENVERSE_ANONYMOUS_MAX_DEPTH
                            ):
                                # Anonymous pagination depth: the API refuses a deeper page.
                                break
                            try:
                                payload = client.search(api, query, page, cursor)
                            except SourceStoppedError as error:
                                report["source_stops"][api] = str(error)
                                concept.setdefault("source_stops", {})[api] = str(error)
                                break
                            except HttpFailureError as error:
                                # One source's refusal never discards the files already
                                # admitted or the other source and queries: 401/403 stops this
                                # source for the run, any other status skips this query.
                                effect = (
                                    "source_access_refused"
                                    if error.status in SOURCE_REFUSAL_STATUSES
                                    else "query_refused"
                                )
                                failure = {
                                    "prompt_id": prompt_id,
                                    **error.detail(),
                                    "query_index": query_index,
                                    "effect": effect,
                                }
                                report["http_failures"].append(failure)
                                concept.setdefault("http_failures", []).append(failure)
                                if effect == "source_access_refused":
                                    report["source_stops"][api] = effect
                                    concept.setdefault("source_stops", {})[api] = effect
                                break
                            if api == "wikimedia":
                                records = list(payload.get("query", {}).get("pages", {}).values())
                            else:
                                records = payload["results"]
                            for raw in records:
                                if (
                                    count >= config.per_concept_limit
                                    or held() >= config.total_limit
                                ):
                                    break
                                try:
                                    if not isinstance(raw, dict):
                                        raise TypeError("invalid_candidate")
                                    # Batch-level truncation cannot establish safety for any
                                    # page in that batch. Reject conservatively; keep searching.
                                    if api == "wikimedia" and "clcontinue" in payload.get(
                                        "continue", {}
                                    ):
                                        raise ToolError("incomplete_categories")
                                    candidate = (
                                        commons_candidate(raw, config, rights_model=rights_model)
                                        if api == "wikimedia"
                                        else openverse_candidate(
                                            raw, config, rights_model=rights_model
                                        )
                                    )
                                    if metadata_only:
                                        # Another query or page may return the same file again:
                                        # it is listed and counted once per concept (a download
                                        # run reuses the stored manifest the same way).
                                        admitted.setdefault(candidate.download_url, candidate)
                                        if candidate.download_url not in counted:
                                            counted.add(candidate.download_url)
                                            concept.setdefault("admitted", []).append(
                                                candidate.download_url
                                            )
                                        count = len(counted)
                                        continue
                                    existing = next(
                                        (
                                            m
                                            for m in {**previously_approved, **assets}.values()
                                            if any(
                                                c.download_url == candidate.download_url
                                                for c in m.origins
                                            )
                                        ),
                                        None,
                                    )
                                    manifest: ReferenceManifest | None
                                    if existing is not None:
                                        manifest = existing
                                    else:
                                        headers, data = client.get(
                                            candidate.download_url, image=True, source=api
                                        )
                                        # An original is bound by its API SHA1 before it is
                                        # decoded; a rendition by its decoded size (R-203).
                                        if not candidate.scaled:
                                            verify_remote_sha1(data, candidate.remote_sha1)
                                        clean, width, height = clean_image(
                                            data,
                                            headers.get("content-type", "").split(";")[0],
                                            config,
                                        )
                                        verify_decoded_size(candidate, (width, height), config)
                                        digest = hashlib.sha256(clean).hexdigest()
                                        manifest = {**previously_approved, **assets}.get(digest)
                                        if manifest is None:
                                            manifest = ReferenceManifest(
                                                **candidate.model_dump(),
                                                schema_version=SCHEMA,
                                                retrieval_time=datetime.now(UTC).isoformat(),
                                                sha256=digest,
                                                download_sha256=hashlib.sha256(data).hexdigest(),
                                                size_bytes=len(clean),
                                                width=width,
                                                height=height,
                                                prompt_ids_requested=[prompt_id],
                                                status="quarantined",
                                                origins=[candidate],
                                            )
                                            # Preflight pixels and provenance together.
                                            before_write(
                                                len(clean)
                                                + len(
                                                    json.dumps(
                                                        manifest.model_dump(mode="json"),
                                                        ensure_ascii=True,
                                                        indent=2,
                                                    ).encode("utf-8")
                                                )
                                            )
                                            staging = project_path(
                                                root, output / (".staging-" + uuid4().hex)
                                            )
                                            staging.mkdir()
                                            try:
                                                before_write(len(clean))
                                                with (staging / "image.png").open("xb") as handle:
                                                    handle.write(clean)
                                                store_json(
                                                    staging / "manifest.json",
                                                    manifest.model_dump(mode="json"),
                                                )
                                                staging.rename(project_path(root, output / digest))
                                            finally:
                                                if staging.exists():
                                                    # Remove only staging files owned by this call.
                                                    for name in ("image.png", "manifest.json"):
                                                        project_path(root, staging / name).unlink(
                                                            missing_ok=True
                                                        )
                                                    staging.rmdir()
                                            assets[digest] = manifest
                                    if manifest.sha256 in previously_approved:
                                        counted.add(manifest.sha256)
                                        count = len(counted)
                                        # An existing pixel review cannot approve a new concept.
                                        # Keep approved provenance immutable; report this query hit.
                                        new_concept = prompt_id not in manifest.prompt_ids_requested
                                        concept.setdefault("approved_cache_matches", []).append(
                                            {
                                                "sha256": manifest.sha256,
                                                "origin": candidate.model_dump(),
                                                "requires_concept_review": new_concept,
                                            }
                                        )
                                        continue
                                    ids = sorted(set(manifest.prompt_ids_requested) | {prompt_id})
                                    origins = list(manifest.origins)
                                    if candidate not in origins:
                                        origins.append(candidate)
                                    updated = ReferenceManifest.model_validate(
                                        {
                                            **manifest.model_dump(),
                                            "prompt_ids_requested": ids,
                                            "origins": [c.model_dump() for c in origins],
                                        }
                                    )
                                    if updated != manifest:
                                        destination_root = output
                                        store_json(
                                            destination_root / manifest.sha256 / "manifest.json",
                                            updated.model_dump(mode="json"),
                                        )
                                        assets[manifest.sha256] = updated
                                    counted.add(manifest.sha256)
                                    count = len(counted)
                                except SourceStoppedError as error:
                                    report["source_stops"][api] = str(error)
                                    concept.setdefault("source_stops", {})[api] = str(error)
                                    break
                                except (
                                    KeyError,
                                    IndexError,
                                    TypeError,
                                    ValueError,
                                    OSError,
                                ) as error:
                                    rejection = rejection_evidence(
                                        prompt_id, api, raw, error, limits=rights_model.config
                                    )
                                    report["rejections"].append(rejection)
                                    if isinstance(error, AssessmentError):
                                        report["human_review"].append(rejection)
                                    if (
                                        isinstance(error, ToolError)
                                        and str(error) == "total_byte_cap_exceeded"
                                    ):
                                        # Later files would only fill the reserve: stop the run's
                                        # admission and keep the report.
                                        cap_reached = True
                                        concept["stop_reason"] = "total_byte_cap_exceeded"
                                        break
                            if api in report["source_stops"]:
                                break
                            if api == "wikimedia":
                                continuation = payload.get("continue", {})
                                if "clcontinue" in continuation:
                                    # A later query/source can still fill this concept.
                                    break
                                if not continuation:
                                    break
                                # Only the API's documented search cursor is forwarded; never a URL.
                                if (
                                    set(continuation) - {"continue", "gsroffset"}
                                    or type(continuation.get("gsroffset")) is not int
                                ):
                                    raise ToolError("invalid_continuation")
                                cursor = continuation
                            elif not payload.get("next"):
                                break
                concept.update(
                    count=count,
                    status="complete"
                    if count >= config.per_concept_limit and not concept.get("source_stops")
                    else "incomplete",
                )
            except (ToolError, KeyError, IndexError, TypeError, ValueError, OSError) as error:
                # The reason of a failed concept is kept (a fixed category or the exception
                # type, never its message), so a report can say why a source gave up.
                concept.update(
                    count=count,
                    status="failed",
                    failure=str(error) if isinstance(error, ToolError) else type(error).__name__,
                )
        report["total_images"] = held()
        report["rights_model"]["calls_used"] = rights_model.calls
        report["cap_reached"] = cap_reached
        report["status"] = (
            "complete"
            if not cap_reached
            and config.minimum_total <= report["total_images"] <= config.total_limit
            and all(c["status"] == "complete" for c in report["concepts"])
            else "incomplete"
        )
        # Hard-case selection reads the stores, which a metadata-only run does not touch: its
        # report has no hard cases rather than misleading empty ones.
        if hard_cases is not None and not metadata_only:
            # The seed was checked at start-up; a selection failure after the images are stored
            # is reported, never allowed to discard the report.
            try:
                report["hard_cases"] = hard_case_selection(
                    hard_cases,
                    prompts,
                    {**previously_approved, **assets},
                    cast(int, selection_seed),
                )
            except (ToolError, KeyError, IndexError, TypeError, ValueError) as error:
                report["hard_cases_failure"] = (
                    str(error) if isinstance(error, ToolError) else type(error).__name__
                )
                report["status"] = "incomplete"
        report["max_total_bytes"] = config.max_total_bytes
        if metadata_only:
            report["admitted"] = [
                {
                    "api": c.api,
                    "title": c.title,
                    "source_url": c.source_url,
                    "license": c.license,
                    "license_port": c.license_port,
                    "license_alternatives": c.license_alternatives,
                    "scaled": c.scaled,
                    "original_size": [c.original_width, c.original_height],
                    "rendition_size": [c.rendition_width, c.rendition_height],
                }
                for c in admitted.values()
            ]
            target.parent.mkdir(parents=True, exist_ok=True)

            def report_cap(extra: int) -> None:
                if extra > config.max_total_bytes:
                    raise ToolError("total_byte_cap_exceeded")

            create_json(root, target, report, before_write=report_cap)
        else:
            report["stored_bytes_before_report"] = storage_bytes(root, storage_directories)
            target_report = output / "collection-report.json"
            try:
                atomic_json(root, target_report, report, before_write=report_write)
            except ToolError as error:
                if str(error) != "total_byte_cap_exceeded":
                    raise
                # Even the reserve is too small for the full evidence: keep the totals and the
                # per-reason counts, and say so, rather than ending the run without a report.
                counts: dict[str, int] = {}
                for rejection in report["rejections"]:
                    counts[rejection["reason"]] = counts.get(rejection["reason"], 0) + 1
                report["rejections"] = []
                report["rejection_reasons"] = dict(sorted(counts.items()))
                report["http_failures"] = []
                report.pop("hard_cases", None)
                report["report_compacted"] = True
                report["status"] = "incomplete"
                atomic_json(root, target_report, report, before_write=report_write)
    return report


def rejection_summary(report: dict[str, Any]) -> tuple[int, dict[str, int]]:
    """Rejection total and per-reason counts; a compacted report keeps its own counts."""
    if report.get("report_compacted"):
        counts = dict(report["rejection_reasons"])
        return sum(counts.values()), counts
    counts = {}
    for rejection in report["rejections"]:
        counts[rejection["reason"]] = counts.get(rejection["reason"], 0) + 1
    return len(report["rejections"]), dict(sorted(counts.items()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--rights-model-config", required=True)
    parser.add_argument("--prompts", help="Optional exact configured prompt path assertion.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--metadata-only",
        action="store_true",
        help="Run the search and admission without downloading images or writing the quarantine.",
    )
    parser.add_argument(
        "--report-file",
        help="New JSON report file inside collector.report_directory; required with, and only"
        " valid for, --metadata-only.",
    )
    parser.add_argument(
        "--purge-quarantine",
        action="store_true",
        help="List the collector's quarantine entries a re-collection would remove (dry run).",
    )
    parser.add_argument(
        "--confirm-purge",
        action="store_true",
        help="With --purge-quarantine, delete the listed entries.",
    )
    args = parser.parse_args()
    try:
        if args.confirm_purge and not args.purge_quarantine:
            raise ToolError("confirm_purge_requires_purge_quarantine")
        if args.purge_quarantine and (args.metadata_only or args.report_file or args.dry_run):
            raise ToolError("purge_quarantine_is_exclusive")
        root = Path(args.project_root).absolute()
        # Standalone script execution still resolves only project-owned transport modules.
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        evaluation = load_config(root, args.config)
        config = evaluation.collector
        rights_model = load_session(root, args.rights_model_config, config.max_api_bytes)
        prompts = configured_prompts(root, evaluation.prompt_set, args.prompts)
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "network_enabled": config.network_enabled,
                        "concepts": [
                            {"id": r["id"], "queries": r["reference_queries"]}
                            for r in prompts
                            if r["needs_reference"]
                        ],
                        "config": config.model_dump(),
                    },
                    indent=2,
                )
            )
            return 0
        if args.purge_quarantine:
            print(
                json.dumps(
                    purge_quarantine(
                        root,
                        config,
                        confirm=args.confirm_purge,
                        review_records=evaluation.review.records_file,
                    ),
                    indent=2,
                )
            )
            return 0
        report = collect(
            root,
            config,
            prompts,
            OfficialClient(config, transfer_chunk_bytes=rights_model.config.asset_chunk_bytes),
            evaluation.review.approved_directory,
            evaluation.hard_cases,
            evaluation.review.sample_seed,
            [evaluation.review.selection_file, evaluation.review.records_file],
            metadata_only=args.metadata_only,
            report_path=args.report_file,
            rights_model=rights_model,
        )
        # The full report, with every rejection's evidence, is on disk; print the totals.
        rejection_total, reasons = rejection_summary(report)
        print(
            json.dumps(
                {
                    "mode": report["mode"],
                    "status": report["status"],
                    "total_images": report["total_images"],
                    "concepts": report["concepts"],
                    "rejections": rejection_total,
                    "rejection_reasons": reasons,
                    "source_stops": report["source_stops"],
                },
                indent=2,
            )
        )
        return 0 if report["status"] == "complete" else 2
    except (ValueError, OSError, KeyError) as error:
        detail = f": {error}" if isinstance(error, ToolError) else ""
        print(f"collector refused: {type(error).__name__}{detail}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
