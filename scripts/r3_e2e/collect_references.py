"""Licence-aware official-API reference collection. Fixtures are not live evidence."""

from __future__ import annotations

import argparse
import hashlib
import html
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
import time
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal, Self
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from PIL import Image, ImageOps
from pydantic import Field, StrictInt, StrictStr, model_validator

try:
    from .tool_config import (
        PRIVATE_AREA,
        CollectorConfig,
        StrictModel,
        ToolError,
        load_config,
        load_prompts,
        project_path,
        read_bounded,
        strict_json,
    )
except ImportError:
    from tool_config import (
        PRIVATE_AREA,
        CollectorConfig,
        StrictModel,
        ToolError,
        load_config,
        load_prompts,
        project_path,
        read_bounded,
        strict_json,
    )

# Protocol-bound licence grammar, raster formats and manifest schema.
VERSIONS = {"1.0", "2.0", "2.5", "3.0", "4.0"}
RASTER_TYPES = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
SCHEMA = "r3-e2e-reference-v1"
CHUNK_BYTES = 64 * 1024  # Bounded transfer buffer; safety-bound.
# Safety-bound: no arbitrary Openverse origin fetches, ports, proxies or redirects.
DOWNLOAD_HOSTS = frozenset({"upload.wikimedia.org"})
API_HOSTS = frozenset({"commons.wikimedia.org", "api.openverse.org"})
# These are rejection indicators, never proof of pixel safety. Positive review is separate.
POLICY_WORDS = re.compile(
    r"\b(?:people|person|persons|portrait\w*|face\w*|human\w*|logo\w*|trademark\w*|brand\w*"
    r"|emblem\w*|copyright\w*|watermark\w*|stock|alamy|getty|laion)\b"
    r"|no freedom of panorama|contemporary art"
)


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def plain(value: Any) -> str:
    if not isinstance(value, str):
        raise ToolError("missing_metadata")
    parser = _Text()
    parser.feed(value)
    return html.unescape(" ".join(parser.parts)).strip()


def license_identity(tag: str, deed: str) -> str:
    """Accept only explicit ASCII canonical identifiers reconciled with a CC deed."""
    if not isinstance(tag, str) or not isinstance(deed, str) or not tag.isascii():
        raise ToolError("invalid_license")
    normalized = tag.strip().upper().replace(" ", "-")
    if normalized == "CC0-1.0":
        kind, version, expected = "CC0", "1.0", "/publicdomain/zero/1.0/"
    elif normalized == "PDM-1.0":
        kind, version, expected = "PDM", "1.0", "/publicdomain/mark/1.0/"
    else:
        match = re.fullmatch(r"CC-(BY|BY-SA)-(1\.0|2\.0|2\.5|3\.0|4\.0)", normalized)
        if match is None:
            raise ToolError("invalid_license")
        kind, version = match.groups()
        expected = f"/licenses/{kind.lower()}/{version}/"
    url = urlsplit(deed)
    if (
        url.scheme != "https"
        or url.netloc != "creativecommons.org"
        or url.query
        or url.fragment
        or url.path not in {expected, expected + "deed.en"}
    ):
        raise ToolError("license_url_mismatch")
    return f"{kind if kind in {'CC0', 'PDM'} else 'CC-' + kind}-{version}"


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


class Candidate(StrictModel):
    api: Literal["wikimedia", "openverse"]
    source_url: StrictStr
    download_url: StrictStr
    license: StrictStr
    license_url: StrictStr
    author_or_attribution: StrictStr = Field(min_length=1)
    title: StrictStr = Field(min_length=1)
    remote_sha1: StrictStr | None

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if license_identity(self.license, self.license_url) != self.license:
            raise ToolError("invalid_license_identity")
        public_url(self.source_url)
        public_url(self.download_url, DOWNLOAD_HOSTS)
        if not self.author_or_attribution.strip() or not self.title.strip():
            raise ToolError("missing_attribution")
        return self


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
        if (
            Candidate.model_validate(self.model_dump(include=set(Candidate.model_fields)))
            not in self.origins
        ):
            raise ToolError("missing_primary_origin")
        return self


def policy_check(record: dict[str, Any]) -> None:
    # Scan all metadata, including extensions (e.g. explicit brand fields).
    text = unicodedata.normalize("NFKC", json.dumps(record, ensure_ascii=False)).casefold()
    if POLICY_WORDS.search(plain(text)):
        raise ToolError("prohibited_metadata")


def commons_candidate(page: dict[str, Any], config: CollectorConfig) -> Candidate:
    policy_check(page)
    if "categories" not in page or not isinstance(page["categories"], list):
        raise ToolError("missing_categories")
    info = page["imageinfo"][0]
    ext = info["extmetadata"]
    tag = plain(ext["LicenseShortName"]["value"])
    deed = plain(ext["LicenseUrl"]["value"])
    license_code = license_identity(tag, deed)
    if license_code not in config.accepted_licenses:
        raise ToolError("license_not_configured")
    # UsageTerms must be explicit and agree, rather than silently losing a restriction.
    terms = plain(ext["UsageTerms"]["value"])
    allowed_terms = {
        tag,
        license_code,
        "Creative Commons Attribution",
        "Creative Commons Attribution-Share Alike",
        "Creative Commons CC0 Waiver",
        "Public Domain Mark",
    }
    if (
        terms not in allowed_terms
        or ("Share Alike" in terms and "BY-SA" not in license_code)
        or (terms == "Creative Commons Attribution" and "BY-" not in license_code)
        or (terms == "Public Domain Mark" and license_code != "PDM-1.0")
        or (terms == "Creative Commons CC0 Waiver" and license_code != "CC0-1.0")
    ):
        raise ToolError("usage_terms_mismatch")
    author = plain(ext["Artist"]["value"])
    credit = plain(ext["Credit"]["value"])
    if not author:
        raise ToolError("missing_attribution")
    return Candidate(
        api="wikimedia",
        source_url=info["descriptionurl"],
        download_url=info["url"],
        license=license_code,
        license_url=deed,
        author_or_attribution="; ".join(filter(None, (author, credit))),
        title=plain(page["title"]),
        remote_sha1=info.get("sha1"),
    )


def openverse_candidate(record: dict[str, Any], config: CollectorConfig) -> Candidate:
    policy_check(record)
    if record.get("mature") is not False or record.get("source") != "wikimedia":
        raise ToolError("unverified_source_or_maturity")
    code = record["license"]
    if code not in {"cc0", "pdm", "by", "by-sa"} or record["license_version"] not in VERSIONS:
        raise ToolError("invalid_license")
    prefix = code.upper() if code in {"cc0", "pdm"} else "CC-" + code.upper()
    tag = f"{prefix}-{record['license_version']}"
    license_code = license_identity(tag, record["license_url"])
    if license_code not in config.accepted_licenses:
        raise ToolError("license_not_configured")
    return Candidate(
        api="openverse",
        source_url=record["foreign_landing_url"],
        download_url=record["url"],
        license=license_code,
        license_url=record["license_url"],
        author_or_attribution=plain(record["creator"]),
        title=plain(record["title"]),
        remote_sha1=None,
    )


class OfficialClient:
    """Anonymous HTTPS, pinned public DNS address, no proxy/redirect, bounded reads."""

    def __init__(
        self,
        config: CollectorConfig,
        *,
        exchange: Callable[..., tuple[int, dict[str, str], bytes]] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config, self.exchange = config, exchange or self._exchange
        self.sleep, self.clock, self.last_start = sleep, clock, None

    def _exchange(
        self, url: str, maximum: int, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        parsed = urlsplit(url)
        addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
        if not addresses or any(
            not ipaddress.ip_address(item[4][0]).is_global for item in addresses
        ):
            raise ToolError("private_dns")
        address = addresses[0][4][0]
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
                connection.sock = connection._context.wrap_socket(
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
                chunk = response.read1(min(CHUNK_BYTES, maximum + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > maximum:
                    raise ToolError("payload_too_large")
            return response.status, response_headers, bytes(data)
        finally:
            connection.close()

    def get(self, url: str, *, image: bool = False) -> tuple[dict[str, str], bytes]:
        if not self.config.network_enabled:
            raise ToolError("network_disabled")
        if (
            "REPLACE_WITH_CONTACT" in self.config.user_agent
            or "example.invalid" in self.config.user_agent
        ):
            raise ToolError("contact_placeholder")
        public_url(url, DOWNLOAD_HOSTS if image else API_HOSTS)
        for attempt in range(self.config.retries + 1):
            if self.last_start is not None:
                self.sleep(
                    max(0.0, 1 / self.config.requests_per_second - (self.clock() - self.last_start))
                )
            self.last_start = self.clock()
            try:
                status, headers, data = self.exchange(
                    url,
                    self.config.max_bytes if image else self.config.max_api_bytes,
                    {"User-Agent": self.config.user_agent, "Accept-Encoding": "identity"},
                )
            except (OSError, http.client.HTTPException):
                status, headers, data = 503, {}, b""
            if status == 200:
                if len(data) > (self.config.max_bytes if image else self.config.max_api_bytes):
                    raise ToolError("payload_too_large")
                return headers, data
            if status != 429 and not 500 <= status <= 599:
                raise ToolError(
                    "redirect_refused" if 300 <= status < 400 else "permanent_http_error"
                )
            if attempt == self.config.retries:
                raise ToolError("retries_exhausted")
            delay = min(self.config.max_backoff_seconds, self.config.backoff_seconds * 2**attempt)
            retry_after = headers.get("retry-after", "")
            if retry_after.isdecimal():
                if int(retry_after) > self.config.max_backoff_seconds:
                    raise ToolError("retry_after_exceeds_budget")
                delay = max(delay, float(retry_after))
            elif retry_after:
                # Refuse an unparsed HTTP-date rather than retrying earlier than instructed.
                raise ToolError("unsupported_retry_after")
            self.sleep(delay)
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
                "iiprop": "url|size|sha1|extmetadata",
                "cllimit": "max",
                **cursor,
            }
            endpoint = self.config.commons_endpoint
        else:
            params = {
                "q": query,
                "page": page,
                "page_size": self.config.page_size,
                "mature": "false",
            }
            endpoint = self.config.openverse_endpoint
        _, data = self.get(endpoint + "?" + urlencode(params))
        result = strict_json(data)
        if not isinstance(result, dict):
            raise ToolError("invalid_api_response")
        return result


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


def atomic_json(root: Path, path: Path, value: Any) -> None:
    path = project_path(root, path)
    temporary = project_path(root, path.with_name(path.name + "." + uuid4().hex + ".part"))
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=True, indent=2, allow_nan=False)
            handle.flush()
        temporary.replace(project_path(root, path))
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def output_lock(root: Path, output: Path):
    output = project_path(root, output)
    output.mkdir(parents=True, exist_ok=True)
    lock = project_path(root, output / ".collector.lock")
    try:
        handle = lock.open("x", encoding="ascii")
    except FileExistsError as error:
        raise ToolError("collector_already_running_or_unclean_stop") from error
    try:
        handle.write("r3-e2e-collector-v1")
        handle.close()
        yield
    finally:
        handle.close()
        lock.unlink(missing_ok=True)


def cached_assets(
    root: Path, output: Path, config: CollectorConfig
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
        manifest = ReferenceManifest.model_validate(
            strict_json(read_bounded(manifest_path, config.max_api_bytes))
        )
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
        result[manifest.sha256] = manifest
    return result


def collect(
    root: Path,
    config: CollectorConfig,
    prompts: list[dict[str, Any]],
    client: Any,
    approved_directory: str | None = None,
) -> dict[str, Any]:
    if not config.network_enabled:
        raise ToolError("network_disabled")
    output = project_path(root, config.output_directory, area=PRIVATE_AREA / "references")
    report: dict[str, Any] = {
        "schema_version": SCHEMA,
        "evidence_class": "unqualified_collection",
        "concepts": [],
        "rejections": [],
    }
    with output_lock(root, output):
        assets = cached_assets(root, output, config)
        previously_approved: dict[str, ReferenceManifest] = {}
        if approved_directory is not None:
            approved_path = project_path(root, approved_directory, area=PRIVATE_AREA / "references")
            if approved_path.exists():
                previously_approved = cached_assets(root, approved_path, config)
                for digest in previously_approved:
                    approval = strict_json(
                        read_bounded(
                            project_path(root, approved_path / digest / "approval.json"),
                            config.max_api_bytes,
                        )
                    )
                    if approval.get("decision") != "approved" or approval.get("sha256") != digest:
                        raise ToolError("invalid_approved_cache")
        if len(assets.keys() | previously_approved.keys()) > config.total_limit:
            raise ToolError("cached_total_exceeds_limit")
        for row in prompts:
            if not row["needs_reference"]:
                continue
            prompt_id = row["id"]
            count = sum(
                prompt_id in m.prompt_ids_requested
                for m in {**previously_approved, **assets}.values()
            )
            concept = {"prompt_id": prompt_id, "count": count, "status": "incomplete"}
            report["concepts"].append(concept)
            try:
                for query in row["reference_queries"]:
                    for api in ("wikimedia", "openverse"):
                        cursor: dict[str, Any] = {}
                        for page in range(1, config.max_pages_per_query + 1):
                            if (
                                count >= config.per_concept_limit
                                or len(assets.keys() | previously_approved.keys())
                                >= config.total_limit
                            ):
                                break
                            payload = client.search(api, query, page, cursor)
                            if api == "wikimedia":
                                # clcontinue means categories are incomplete; do not guess safety.
                                if "clcontinue" in payload.get("continue", {}):
                                    raise ToolError("incomplete_categories")
                                records = list(payload.get("query", {}).get("pages", {}).values())
                            else:
                                records = payload["results"]
                            for raw in records:
                                if (
                                    count >= config.per_concept_limit
                                    or len(assets.keys() | previously_approved.keys())
                                    >= config.total_limit
                                ):
                                    break
                                try:
                                    candidate = (
                                        commons_candidate(raw, config)
                                        if api == "wikimedia"
                                        else openverse_candidate(raw, config)
                                    )
                                    existing = next(
                                        (
                                            m
                                            for m in assets.values()
                                            if any(
                                                c.download_url == candidate.download_url
                                                for c in m.origins
                                            )
                                        ),
                                        None,
                                    )
                                    if existing is not None:
                                        manifest = existing
                                    else:
                                        headers, data = client.get(
                                            candidate.download_url, image=True
                                        )
                                        verify_remote_sha1(data, candidate.remote_sha1)
                                        clean, width, height = clean_image(
                                            data,
                                            headers.get("content-type", "").split(";")[0],
                                            config,
                                        )
                                        digest = hashlib.sha256(clean).hexdigest()
                                        manifest = assets.get(digest)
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
                                            staging = project_path(
                                                root, output / (".staging-" + uuid4().hex)
                                            )
                                            staging.mkdir()
                                            try:
                                                with (staging / "image.png").open("xb") as handle:
                                                    handle.write(clean)
                                                atomic_json(
                                                    root,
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
                                            count += 1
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
                                    if prompt_id not in manifest.prompt_ids_requested:
                                        count += 1
                                    if updated != manifest:
                                        atomic_json(
                                            root,
                                            output / manifest.sha256 / "manifest.json",
                                            updated.model_dump(mode="json"),
                                        )
                                        assets[manifest.sha256] = updated
                                except (
                                    KeyError,
                                    IndexError,
                                    TypeError,
                                    ValueError,
                                    OSError,
                                ) as error:
                                    reason = (
                                        str(error)
                                        if isinstance(error, ToolError)
                                        else "invalid_candidate"
                                    )
                                    report["rejections"].append(
                                        {"prompt_id": prompt_id, "api": api, "reason": reason}
                                    )
                            if api == "wikimedia":
                                continuation = payload.get("continue", {})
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
                    status="complete" if count >= config.per_concept_limit else "incomplete",
                )
            except (ToolError, KeyError, IndexError, TypeError, ValueError, OSError):
                concept.update(count=count, status="failed")
        report["total_images"] = len(assets.keys() | previously_approved.keys())
        report["status"] = (
            "complete"
            if config.minimum_total <= report["total_images"] <= config.total_limit
            and all(c["status"] == "complete" for c in report["concepts"])
            else "incomplete"
        )
        atomic_json(root, output / "collection-report.json", report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--prompts", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        root = Path(args.project_root).absolute()
        evaluation = load_config(root, args.config)
        config = evaluation.collector
        prompts = load_prompts(root, args.prompts)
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
        report = collect(
            root, config, prompts, OfficialClient(config), evaluation.review.approved_directory
        )
        print(json.dumps(report, indent=2))
        return 0 if report["status"] == "complete" else 2
    except (ValueError, OSError, KeyError) as error:
        print(f"collector refused: {type(error).__name__}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
