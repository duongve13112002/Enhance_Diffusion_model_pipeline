"""Synthetic API replay and labelled Claude doubles; no network or provider calls."""

from __future__ import annotations

import hashlib
import io
import json
import socket
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from claude_fixtures import settings as claude_settings
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image, PngImagePlugin

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e import review_references as r
from scripts.r3_e2e.tool_config import (
    EvaluationConfig,
    ToolError,
    load_config,
    load_prompts,
    project_path,
)
from tests.support.reference_model import model_config, model_session

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "configs/evaluation/r3-e2e-collector.example.yaml"
REAL_EXCHANGE = c.OfficialClient._exchange


def config(**collector: Any) -> EvaluationConfig:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["collector"].update(
        {
            "network_enabled": True,
            "user_agent": "Fixture/1.0 (fixture@example.org)",
            "per_concept_limit": 1,
            "minimum_total": 1,
            "total_limit": 3,
            **collector,
        }
    )
    return EvaluationConfig.model_validate(raw)


def png(color: str = "red", *, metadata: bool = False) -> bytes:
    out = io.BytesIO()
    info = PngImagePlugin.PngInfo()
    if metadata:
        info.add_text("Private", "EXIF-like secret metadata")
    with Image.new("RGB", (8, 8), color) as image:
        image.save(out, format="PNG", pnginfo=info)
    return out.getvalue()


def commons(
    title: str = "File:Basenji.jpg",
    url: str = "https://upload.wikimedia.org/wikipedia/commons/a/ab/dog.png",
    data: bytes | None = None,
) -> dict[str, Any]:
    return {
        "title": title,
        "pageid": 12345,
        "categories": [{"title": "Category:Basenji dogs"}],
        "imageinfo": [
            {
                "url": url,
                # The original is the 8x8 fixture PNG, which fits any configured long side.
                "width": 8,
                "height": 8,
                "sha1": hashlib.sha1(png() if data is None else data).hexdigest(),
                "timestamp": "2026-01-02T03:04:05Z",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Dog.png",
                "extmetadata": {
                    "License": {"value": "cc-by-4.0"},
                    "Copyrighted": {"value": "True"},
                    "AttributionRequired": {"value": "true"},
                    "Restrictions": {"value": ""},
                    # Template:Cc-by-layout output (raw source read 2026-10-09).
                    "LicenseShortName": {"value": "CC BY 4.0"},
                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0"},
                    "Artist": {"value": "<a>Fixture author</a>"},
                    "Credit": {"value": "Fixture credit"},
                    "UsageTerms": {"value": "Creative Commons Attribution 4.0"},
                },
            }
        ],
    }


def openverse() -> dict[str, Any]:
    return {
        "license": "by",
        "license_version": "4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "creator": "Fixture author",
        "source": "wikimedia",
        "foreign_landing_url": "https://commons.wikimedia.org/wiki/File:Dog.png",
        "mature": False,
        "title": "Basenji",
        "url": commons()["imageinfo"][0]["url"],
        "width": 8,
        "height": 8,
    }


def prompts(count: int = 1) -> list[dict[str, Any]]:
    return [
        {
            "id": f"e2e-{n}",
            "prompt": "A generic dog.",
            "needs_reference": True,
            "reference_queries": ["Basenji"],
            "classes": [],
            "checkable_requirements": [],
        }
        for n in range(count)
    ]


class ReplayClient:
    """Labelled synthetic API/byte replay, never a network endpoint."""

    def __init__(
        self,
        records: list[dict[str, Any]] | None = None,
        data: bytes | None = None,
        looping: bool = False,
    ) -> None:
        self.records = records if records is not None else [commons()]
        self.data = png() if data is None else data
        self.searches: list[Any] = []
        self.downloads = 0
        self.looping = looping

    def search(self, api: str, query: str, page: int, cursor: dict[str, Any]) -> dict[str, Any]:
        self.searches.append((api, query, page, cursor))
        if api == "openverse":
            return {"results": [], "next": None}
        result: dict[str, Any] = {
            "query": {"pages": {str(n): row for n, row in enumerate(self.records)}}
        }
        if self.looping:
            result["continue"] = {"continue": "-||", "gsroffset": 1}
        return result

    def get(
        self, url: str, *, image: bool = False, source: str | None = None
    ) -> tuple[dict[str, str], bytes]:
        assert image
        self.downloads += 1
        return {"content-type": "image/png"}, self.data


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Live network is forbidden in fixture tests")

    monkeypatch.setattr(socket, "create_connection", refused)
    monkeypatch.setattr(c.OfficialClient, "_exchange", refused)


@pytest.mark.parametrize(
    "tag",
    [
        "",
        "CC-BY-NC-4.0",
        "CC-BY-ND-3.0",
        "CC-BY-NC-SA-4.0",
        "fair use",
        "public domain",
        "PD-old-100",
        "PD-US-expired",
        "CC-BY-4.0 OR CC0-1.0",
        "ＣＣ-BY-4.0",  # noqa: RUF001 - Unicode attack fixture
        "CC-BY-4.0\x00",
    ],
)
def test_reject_missing_nc_nd_unverified_license(tag: str) -> None:
    with pytest.raises(ToolError):
        c.license_identity(tag, "https://creativecommons.org/licenses/by/4.0/")


@pytest.mark.parametrize(
    "url",
    [
        "ftp://creativecommons.org/licenses/by/4.0/",
        "HTTPS://creativecommons.org/licenses/by/4.0",
        "https://www.creativecommons.org/licenses/by/4.0",
        "creativecommons.org/licenses/by/4.0",
        "https://creativecommons.org:443/licenses/by/4.0",
        "https://creativecommons.org/licenses/by/4.0/deed.en/",
        "https://creativecommons.org/licenses/by/4.0/legalcode.en",
        "https://creativecommons.org/licenses/by/4.0//",
        "https://creativecommons.org/licenses/by/4.0/de/deed.en",
        "https://creativecommons.org/licenses/by/4.0?",
        "https://creativecommons.org/licen\tses/by/4.0",
        "https://creativecommons.org/licenses/by/4.0.1",
        "https://creativecommons.org/licenses/by/4.0 ",
        "https://creativecommons.org/licenses/by-nc/4.0/",
        "https://creativecommons.org.evil.test/licenses/by/4.0/",
        "https://creativecommons.org/licenses/by/4.0/?other=nc",
        "https://creativecommons.org/licenses/by/4.0/#nc",
        "https://creativecommons.org/licenses/by/3.0/",
    ],
)
def test_reject_license_url_mismatch(url: str) -> None:
    with pytest.raises(ToolError):
        c.license_identity("CC-BY-4.0", url)


@given(st.text())
def test_license_parser_allowlist_invariant(tag: str) -> None:
    try:
        value = c.license_identity(tag, "https://creativecommons.org/licenses/by/4.0/")
    except ToolError:
        return
    assert value == "CC-BY-4.0"
    assert tag.strip().upper().replace(" ", "-") == "CC-BY-4.0"


@pytest.mark.parametrize(
    ("tag", "url"),
    [
        ("CC0-1.0", "https://creativecommons.org/publicdomain/zero/1.0/"),
        ("CC-BY-SA-3.0", "https://creativecommons.org/licenses/by-sa/3.0/deed.en"),
        # Documented template forms (a4): no trailing slash; CC0 http deed.en.
        ("CC-BY-SA-3.0", "https://creativecommons.org/licenses/by-sa/3.0"),
        ("CC0-1.0", "http://creativecommons.org/publicdomain/zero/1.0/deed.en"),
        # Assumed CC deed conventions (a4): scheme-relative, other deed languages, legalcode.
        ("CC-BY-SA-3.0", "//creativecommons.org/licenses/by-sa/3.0/"),
        ("CC-BY-SA-3.0", "http://creativecommons.org/licenses/by-sa/3.0/deed.pt_BR"),
        ("CC0-1.0", "https://creativecommons.org/publicdomain/zero/1.0/legalcode"),
    ],
)
def test_canonical_licenses(tag: str, url: str) -> None:
    assert c.license_identity(tag, url) in {"CC0-1.0", "CC-BY-SA-3.0"}


@pytest.mark.parametrize("field", ["Artist", "Credit"])
def test_missing_metadata_refused(field: str) -> None:
    raw = commons()
    del raw["imageinfo"][0]["extmetadata"][field]
    with pytest.raises((ToolError, KeyError)):
        c.commons_candidate(raw, config().collector, rights_model=model_session())


@pytest.mark.parametrize("creator", ["", " ", "<span></span>", None])
def test_reject_missing_attribution_fields(creator: Any) -> None:
    raw = openverse()
    raw["creator"] = creator
    with pytest.raises(ValueError):
        c.openverse_candidate(raw, config().collector, rights_model=model_session())


@pytest.mark.parametrize(
    "extra",
    [
        {"categories": [{"title": "Category:Portraits of dog owners"}]},
        {"tags": ["Honda logo"]},
        {"brand": "Schwinn"},
        {"categories": [{"title": "Category:Paintings under copyright"}]},
        {"description": "Watermarked scan"},
        {"source": "LAION"},
        {"tags": ["ＴＲＡＤＥＭＡＲＫ"]},  # noqa: RUF001 - Unicode attack fixture
    ],
)
def test_content_policy_model_refusals(extra: dict[str, Any]) -> None:
    raw = commons()
    raw.update(extra)
    with pytest.raises(ToolError, match="rights_model_review_required"):
        c.commons_candidate(
            raw, config().collector, rights_model=model_session(policy_allowed=False)
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data",
        "https://127.0.0.1/a",
        "https://upload.wikimedia.org.evil.test/a",
        "https://user:pass@upload.wikimedia.org/a",
        "https://upload.wikimedia.org:444/a",
    ],
)
def test_reject_ssrf_hosts(url: str) -> None:
    with pytest.raises(ToolError):
        c.public_url(url, c.DOWNLOAD_HOSTS)


def test_reject_ssrf_redirect_and_private_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    client = c.OfficialClient(
        config().collector,
        exchange=lambda *a: (302, {"location": "http://169.254.169.254"}, b""),
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    with pytest.raises(ToolError, match="redirect_refused"):
        client.get(
            c.COMMONS_API
            if hasattr(c, "COMMONS_API")
            else "https://commons.wikimedia.org/w/api.php"
        )
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
    )
    with pytest.raises(ToolError, match="private_dns"):
        REAL_EXCHANGE(client, "https://upload.wikimedia.org/a", 1000, {})


@pytest.mark.parametrize(
    ("mime", "data"),
    [
        ("image/png", b"<html>bad</html>"),
        ("image/svg+xml", b"<svg/>"),
        ("image/jpeg", png()),
        ("application/octet-stream", png()),
    ],
)
def test_reject_html_payload(mime: str, data: bytes) -> None:
    with pytest.raises(ToolError):
        c.clean_image(data, mime, config().collector)


def test_abort_oversized_download() -> None:
    cfg = config().collector.model_copy(update={"max_bytes": 4})
    client = c.OfficialClient(
        cfg,
        exchange=lambda *a: (200, {}, b"12345"),
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    with pytest.raises(ToolError, match="payload_too_large"):
        client.get(commons()["imageinfo"][0]["url"], image=True)
    with pytest.raises(ToolError):
        c.clean_image(png(), "image/png", cfg)
    with pytest.raises(ToolError):
        c.clean_image(png(), "image/png", config().collector.model_copy(update={"max_pixels": 1}))


def test_prevent_path_traversal_and_no_os_temp_pollution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tempfile

    monkeypatch.setattr(tempfile, "mkstemp", lambda *a, **k: pytest.fail("No OS temp permitted"))
    client = ReplayClient(records=[commons("../../../../evil.jpg")])
    report = c.collect(
        tmp_path, config().collector, prompts(), client, rights_model=model_session()
    )
    assert report["total_images"] == 1
    output = tmp_path / config().collector.output_directory
    assets = c.cached_assets(tmp_path, output, config().collector, rights_model=model_session())
    assert len(assets) == 1
    assert all(path.is_relative_to(output) for path in output.rglob("*"))
    assert not list(output.glob(".staging-*"))
    assert not (tmp_path / "evil.jpg").exists()


def test_sanitize_exif_metadata() -> None:
    original = png(metadata=True)
    cleaned, width, height = c.clean_image(original, "image/png", config().collector)
    assert (width, height) == (8, 8)
    with Image.open(io.BytesIO(cleaned)) as image:
        assert image.info == {}
        assert not image.getexif()
    exif = Image.Exif()
    exif[270] = "private metadata"
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, format="JPEG", exif=exif)
    clean, _, _ = c.clean_image(buffer.getvalue(), "image/jpeg", config().collector)
    with Image.open(io.BytesIO(clean)) as image:
        assert not image.getexif()


def test_handle_rate_limiting_and_user_agent() -> None:
    calls: list[dict[str, str]] = []
    waits: list[float] = []

    def exchange(url: str, maximum: int, headers: dict[str, str]):
        calls.append(headers)
        return 429, {"retry-after": "1"}, b""

    cfg = config().collector.model_copy(
        update={
            "retries": 2,
            "backoff_seconds": 2.0,
            "max_backoff_seconds": 3.0,
            "requests_per_second": 1.0,
            "max_consecutive_throttles": 5,
        }
    )
    with pytest.raises(ToolError, match="retries_exhausted"):
        c.OfficialClient(
            cfg,
            exchange=exchange,
            sleep=waits.append,
            clock=lambda: 0.0,
            transfer_chunk_bytes=model_config().asset_chunk_bytes,
        ).get("https://commons.wikimedia.org/w/api.php")
    assert len(calls) == 3 and waits == [1.0, 1.0]
    assert calls[0]["User-Agent"] == cfg.user_agent
    assert calls[0]["Accept-Encoding"] == "identity"


def test_a_retry_count_above_the_old_ceiling_does_not_overflow_the_backoff() -> None:
    """R3-CONFIG-CLEANUP A4: ``retries`` has no source ceiling, so 2**attempt must not overflow."""

    waits: list[float] = []
    calls: list[int] = []

    def exchange(url: str, maximum: int, headers: dict[str, str]):
        calls.append(1)
        return 503, {}, b""

    cfg = config().collector.model_copy(
        update={
            "retries": 1200,
            "backoff_seconds": 0.001,
            "max_backoff_seconds": 2.0,
            "requests_per_second": 1000.0,
            "max_consecutive_throttles": 5000,
        }
    )
    with pytest.raises(ToolError, match="retries_exhausted"):
        c.OfficialClient(
            cfg,
            exchange=exchange,
            sleep=waits.append,
            clock=lambda: 0.0,
            transfer_chunk_bytes=model_config().asset_chunk_bytes,
        ).get("https://commons.wikimedia.org/w/api.php")
    assert len(calls) == 1201
    assert max(waits) == 2.0 and all(0.0 < wait <= 2.0 for wait in waits)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_no_retry_on_4xx(status: int) -> None:
    calls = []

    def exchange(*args: Any):
        calls.append(args)
        return status, {}, b""

    with pytest.raises(ToolError, match="permanent_http_error"):
        c.OfficialClient(
            config().collector,
            exchange=exchange,
            transfer_chunk_bytes=model_config().asset_chunk_bytes,
        ).get("https://commons.wikimedia.org/w/api.php")
    assert len(calls) == 1


def test_bounded_pagination_and_isolated_concept_failure(tmp_path: Path) -> None:
    client = ReplayClient(records=[], looping=True)
    report = c.collect(
        tmp_path, config().collector, prompts(), client, rights_model=model_session()
    )
    assert len([a for a in client.searches if a[0] == "wikimedia"]) == 2
    assert report["status"] == "incomplete"

    class FailingConcept(ReplayClient):
        def search(self, api: str, query: str, page: int, cursor: dict[str, Any]):
            if query == "bad":
                raise ToolError("fixture_timeout")
            return super().search(api, query, page, cursor)

    rows = prompts(3)
    rows[1]["reference_queries"] = ["bad"]
    root = tmp_path / "second"
    root.mkdir()
    report = c.collect(
        root, config().collector, rows, FailingConcept(), rights_model=model_session()
    )
    assert [entry["status"] for entry in report["concepts"]] == ["complete", "failed", "complete"]


def test_idempotent_rerun_and_deduplicate_identical_images(tmp_path: Path) -> None:
    client = ReplayClient()
    first = c.collect(
        tmp_path, config().collector, prompts(2), client, rights_model=model_session()
    )
    snapshot = {
        p: p.read_bytes()
        for p in (tmp_path / config().collector.output_directory).rglob("manifest.json")
    }
    second = c.collect(
        tmp_path, config().collector, prompts(2), client, rights_model=model_session()
    )
    assert client.downloads == 1
    assert first["total_images"] == second["total_images"] == 1
    assert snapshot == {p: p.read_bytes() for p in snapshot}
    manifest = next(
        iter(
            c.cached_assets(
                tmp_path,
                tmp_path / config().collector.output_directory,
                config().collector,
                rights_model=model_session(),
            ).values()
        )
    )
    assert manifest.prompt_ids_requested == ["e2e-0", "e2e-1"]
    assert manifest.status == "quarantined"


def test_corrupt_payload_hash_mismatch(tmp_path: Path) -> None:
    raw = commons()
    raw["imageinfo"][0]["sha1"] = "0" * 40
    report = c.collect(
        tmp_path,
        config().collector,
        prompts(),
        ReplayClient(records=[raw]),
        rights_model=model_session(),
    )
    assert report["total_images"] == 0
    assert report["rejections"][0]["reason"] == "remote_hash_mismatch"
    c.verify_remote_sha1(png(), hashlib.sha1(png()).hexdigest())
    with pytest.raises(ToolError):
        c.verify_remote_sha1(png(), "invalid")


def test_atomic_manifest_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = Path.rename

    def fail_publish(self: Path, destination: Path):
        if self.name.startswith(".staging-"):
            raise OSError("simulated crash before directory publication")
        return original(self, destination)

    monkeypatch.setattr(Path, "rename", fail_publish)
    report = c.collect(
        tmp_path, config().collector, prompts(), ReplayClient(), rights_model=model_session()
    )
    assert report["total_images"] == 0
    assert not list((tmp_path / config().collector.output_directory).glob(".staging-*"))
    assert not list((tmp_path / config().collector.output_directory).glob("*/image.png"))


@pytest.mark.parametrize(
    "value",
    [
        "../outside",
        "data/private/../../other",
        "/var/tmp/refs",
        "C:relative",
        "data/private/r3-e2e/references.",
        "data/private/r3-e2e/image.png:stream",
    ],
)
def test_reject_external_output_dir(tmp_path: Path, value: str) -> None:
    with pytest.raises(ToolError):
        project_path(tmp_path, value, area=Path("data/private/r3-e2e"))


def test_network_disabled_and_contact_placeholder(tmp_path: Path) -> None:
    cfg = config().collector.model_copy(update={"network_enabled": False})
    with pytest.raises(ToolError, match="network_disabled"):
        c.collect(tmp_path, cfg, prompts(), ReplayClient(), rights_model=model_session())
    assert not (tmp_path / cfg.output_directory).exists()
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["collector"]["network_enabled"] = True
    with pytest.raises(ToolError, match="contact_placeholder"):
        c.OfficialClient(
            EvaluationConfig.model_validate(raw).collector,
            transfer_chunk_bytes=model_config().asset_chunk_bytes,
        ).get("https://commons.wikimedia.org/w/api.php")


# Each field has a non-default override (or a non-default refusal for official endpoints).
OVERRIDES: dict[str, dict[str, Any]] = {
    "collector": {
        "commons_endpoint": "https://evil.example/api",
        "openverse_endpoint": "http://api.openverse.org/v1/images/",
        "user_agent": "Other/2.0 (other@example.org)",
        "per_concept_limit": 15,
        "total_limit": 180,
        "minimum_total": 90,
        "max_pages_per_query": 3,
        "page_size": 25,
        "openverse_page_size": 10,
        "max_total_bytes": 100000000,
        "report_reserve_bytes": 5000000,
        "max_bytes": 1000000,
        "max_pixels": 2000000,
        "max_api_bytes": 2000000,
        "rendition_long_side": 1024,
        "rendition_max_long_side": 2048,
        "accepted_licenses": ["CC0-1.0"],
        "request_timeout": 7.0,
        "retries": 1,
        "backoff_seconds": 2.0,
        "max_backoff_seconds": 15.0,
        "requests_per_second": 0.5,
        "max_consecutive_throttles": 4,
        "output_directory": "data/private/r3-e2e/references/other",
        "network_enabled": True,
    },
    "generator": {
        "model_profile": "configs/other.yaml",
        "seeds": [1, 2],
        "steps": 8,
        "guidance": 2.0,
        "width": 1536,
        "height": 512,
        "device": "cpu",
        "output_directory": "data/private/r3-e2e/generated/other",
    },
    "review": {
        "model_profile": "configs/reviewer.yaml",
        "batch_size": 5,
        "max_claude_calls": 3,
        "max_ledger_successful_calls": 30,
        "max_ledger_api_errors": 10,
        "sample_size": 12,
        "sample_seed": 19,
        "selection_file": "data/private/r3-e2e/other-sample.json",
        "model_id": "claude-sonnet-5-5",  # A profile value (decision 315), not a pinned literal.
        "quarantine_directory": "data/private/r3-e2e/references/other",
        "approved_directory": "data/private/r3-e2e/references/accepted",
        "records_file": "data/private/r3-e2e/other-records.json",
    },
    "prompt_set": {"file": "prompts.json", "sha256": "1" * 64, "expected_count": 7},
    "hard_cases": {"classes": ["negation"], "minimum_requirements": 3, "references_per_prompt": 1},
    "add_review": {
        "manifest_file": "data/private/r3-e2e/other-add.json",
        "page_directory": "data/private/r3-e2e/other-add-page",
        "binding_directory": "data/private/r3-e2e/other-add-bindings",
        "export_file": "data/private/r3-e2e/other-add-export.json",
        "report_file": "data/private/r3-e2e/other-add-report.json",
    },
}


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        (section, key, value)
        for section, values in OVERRIDES.items()
        for key, value in values.items()
    ],
)
def test_every_configuration_override(tmp_path: Path, section: str, field: str, value: Any) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw[section][field] = value
    if field == "output_directory" and section == "collector":
        raw["review"]["quarantine_directory"] = value
    if field == "quarantine_directory":
        raw["collector"]["output_directory"] = value
    if field in {"commons_endpoint", "openverse_endpoint"}:
        with pytest.raises(ValueError):
            EvaluationConfig.model_validate(raw)
        return
    cfg = EvaluationConfig.model_validate(raw)
    cfg.validate_paths(tmp_path)
    assert getattr(getattr(cfg, section), field) == value


@pytest.mark.parametrize(
    ("section", "field"),
    [(section, field) for section, fields in OVERRIDES.items() for field in fields],
)
def test_every_configuration_refusal(section: str, field: str) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw[section][field] = None
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize("value", ["", " claude-haiku-5-5", "claude haiku", "-claude", 5])
def test_review_model_id_is_a_validated_profile_value(value: Any) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["review"]["model_id"] = value
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)


def test_review_model_id_is_required() -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    del raw["review"]["model_id"]
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)


def test_duplicate_yaml_and_prompt_validation(tmp_path: Path) -> None:
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/bad.yaml").write_text("collector: {}\ncollector: {}\n", encoding="utf-8")
    with pytest.raises(ToolError, match="duplicate"):
        load_config(tmp_path, "configs/bad.yaml")
    path = tmp_path / "prompts.json"
    path.write_text(json.dumps(prompts()), encoding="utf-8")
    assert load_prompts(tmp_path, "prompts.json") == prompts()
    path.write_text(json.dumps(prompts() * 2), encoding="utf-8")
    with pytest.raises(ToolError):
        load_prompts(tmp_path, "prompts.json")


@given(st.text().filter(lambda text: not __import__("re").fullmatch(r"[0-9a-f]{64}", text)))
def test_manifest_validation_digest_invariant(digest: str) -> None:
    candidate = c.commons_candidate(commons(), config().collector, rights_model=model_session())
    with pytest.raises(ValueError):
        c.ReferenceManifest(
            **candidate.model_dump(),
            schema_version=c.SCHEMA,
            retrieval_time=datetime.now(UTC).isoformat(),
            sha256=digest,
            download_sha256="0" * 64,
            size_bytes=1,
            width=1,
            height=1,
            prompt_ids_requested=["e2e-0"],
            status="quarantined",
            origins=[candidate],
        )


def reviewed_assets(
    root: Path, count: int = 1
) -> tuple[EvaluationConfig, dict[str, c.ReferenceManifest]]:
    cfg = config()
    raw = cfg.model_dump()
    raw["review"].update(batch_size=1, max_claude_calls=count)
    payload = json.dumps(prompts()).encode()
    (root / "fixture-prompts.json").write_bytes(payload)
    raw["prompt_set"] = {
        "file": "fixture-prompts.json",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "expected_count": 1,
    }
    cfg = EvaluationConfig.model_validate(raw)
    rows = [
        commons(
            url=f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{n}.png",
            data=png("red" if n == 0 else "blue"),
        )
        for n in range(count)
    ]

    class ColoredReplay(ReplayClient):
        def get(self, url: str, *, image: bool = False, source: str | None = None):
            return {"content-type": "image/png"}, png("red" if "/0.png" in url else "blue")

    collector = cfg.collector.model_copy(update={"per_concept_limit": count})
    c.collect(root, collector, prompts(), ColoredReplay(records=rows), rights_model=model_session())
    return cfg, c.cached_assets(
        root, root / cfg.collector.output_directory, cfg.collector, rights_model=model_session()
    )


class ClaudeDouble:
    """Labelled Claude stage boundary double, no credential or SDK work."""

    def __init__(self, *, flagged: bool = False, fail: bool = False):
        self.calls = 0
        self.prepared: list[Any] = []
        self.flagged, self.fail = flagged, fail

    def prepare(self, request: Any):
        self.prepared.append(request)

    async def complete(self, request: Any, validator: Any):
        self.calls += 1
        if self.fail:
            raise ToolError("fixture_failure")
        raw = {
            "images": [
                {
                    "sha256": image.sha256,
                    "identifiable_person": self.flagged,
                    "logo_or_trademark": False,
                    "matches_concept": True,
                    "decision": "approved",
                    "reason": "Labelled double assessment",
                }
                for image in request.images
            ]
        }
        return SimpleNamespace(value=validator(raw))


def claude_resolved(cfg: EvaluationConfig):
    return SimpleNamespace(
        settings=SimpleNamespace(
            claude=SimpleNamespace(
                model_id=cfg.review.model_id,
                response_format_mode="json_schema",
                max_images=20,
                max_total_image_bytes=16_000_000,
                attempts_per_call=1,
                ledger=SimpleNamespace(max_successful_calls=60, max_api_errors=20),
                roles=SimpleNamespace(allows=lambda role: role == "verification"),
            )
        )
    )


@pytest.mark.asyncio
async def test_quarantine_review_budget_and_promote(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path)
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
    assert client.calls == 1 and len(client.prepared) == 1
    assert r.promote(tmp_path, cfg, rights_model=model_session()) == list(assets)
    assert r.promote(tmp_path, cfg, rights_model=model_session()) == []
    directory = tmp_path / cfg.review.approved_directory / next(iter(assets))
    assert (directory / "image.png").is_file()
    assert (
        json.loads((directory / "approval.json").read_text(encoding="utf-8"))["decision"]
        == "approved"
    )


@pytest.mark.asyncio
async def test_flagged_or_uncertain_needs_user(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path)
    client = ClaudeDouble(flagged=True)
    records = await r.review(
        tmp_path,
        cfg,
        prompts(),
        claude_resolved(cfg),
        lambda _: client,
        lambda _: 1,
        rights_model=model_session(),
    )
    assert records[0].decision == "needs_user"
    assert not r.promote(tmp_path, cfg, rights_model=model_session())
    labels = json.loads(
        (tmp_path / cfg.review.quarantine_directory / "needs-user-label-manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert labels[0]["sha256"] in assets
    assert labels[0]["generation_image_path"] == labels[0]["corrected_image_path"]


@pytest.mark.asyncio
async def test_budget_refuses_before_client_creation_and_failure_stops(tmp_path: Path) -> None:
    cfg, _ = reviewed_assets(tmp_path, 2)
    client = ClaudeDouble(fail=True)
    with pytest.raises(ToolError, match="budget"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            claude_resolved(cfg),
            lambda _: pytest.fail("must not construct client"),
            lambda _: 1,
            rights_model=model_session(),
        )
    with pytest.raises(ToolError, match="fixture_failure"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            claude_resolved(cfg),
            lambda _: client,
            lambda _: 2,
            rights_model=model_session(),
        )
    assert client.calls == 1
    assert r.read_records(tmp_path, cfg) == {}


def test_promotion_refuses_tampered_hash(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path)
    digest = next(iter(assets))
    record = r.ReviewRecord(
        sha256=digest,
        manifest_sha256="0" * 64,
        context_sha256="0" * 64,
        concepts={},
        decision="approved",
        reviewer="user",
        reason="Manual approval",
        timestamp=datetime.now(UTC).isoformat(),
    )
    c.atomic_json(tmp_path, tmp_path / cfg.review.records_file, [record.model_dump()])
    (tmp_path / cfg.review.quarantine_directory / digest / "image.png").write_bytes(png("blue"))
    with pytest.raises(ToolError, match="hash_mismatch"):
        r.promote(tmp_path, cfg, rights_model=model_session())
    assert not (tmp_path / cfg.review.approved_directory).exists()


def test_review_schema_exact_binding_and_batch_override(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path, 2)
    raw = cfg.model_dump()
    raw["review"]["batch_size"] = 2
    changed = EvaluationConfig.model_validate(raw)
    assert (
        len(
            r.requests_for_review(
                tmp_path, changed, assets, {}, prompts(), max_total_image_bytes=10**9
            )
        )
        == 1
    )
    with pytest.raises(ToolError):
        r.check_budget(changed, 3, 5)
    with pytest.raises(ToolError):
        r.validate_answer(
            {
                "images": [
                    {
                        "sha256": "0" * 64,
                        "identifiable_person": None,
                        "logo_or_trademark": None,
                        "matches_concept": None,
                        "decision": "needs_user",
                        "reason": "Unknown",
                    }
                ]
            },
            set(assets),
        )


@pytest.mark.parametrize("chunk_bytes", [2, 11])
def test_pinned_dns_transfer_bounds_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, chunk_bytes: int
) -> None:
    addresses, headers_seen, reads = [], [], []

    class RawSocket:
        closed = False

        def close(self):
            self.closed = True

        def settimeout(self, seconds):
            assert seconds > 0

    raw = RawSocket()

    class Context:
        def wrap_socket(self, sock, *, server_hostname):
            assert sock is raw and server_hostname == "upload.wikimedia.org"
            return sock

    class Response:
        status = 200

        def getheaders(self):
            return [("Content-Type", "image/png")]

        def read1(self, maximum):
            reads.append(maximum)
            return b"x" * maximum

    class Connection:
        def __init__(self, host, **kwargs):
            self._context = Context()
            self.sock = None

        def request(self, method, target, *, headers):
            headers_seen.append(headers)

        def getresponse(self):
            return Response()

        def close(self):
            if self.sock:
                self.sock.close()

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))],
    )

    def connect(address, **kwargs):
        addresses.append(address)
        return raw

    monkeypatch.setattr(socket, "create_connection", connect)
    monkeypatch.setattr(c.http.client, "HTTPSConnection", Connection)
    client = c.OfficialClient(
        config().collector, clock=lambda: 0.0, transfer_chunk_bytes=chunk_bytes
    )
    with pytest.raises(ToolError, match="payload_too_large"):
        REAL_EXCHANGE(client, "https://upload.wikimedia.org/a", 4, {"User-Agent": "Fixture"})
    assert addresses == [("8.8.8.8", 443)] and raw.closed
    assert headers_seen == [{"User-Agent": "Fixture"}]
    assert reads == ([2, 2, 1] if chunk_bytes == 2 else [5])


def test_cached_hash_and_staging_crash_refusals(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path)
    digest = next(iter(assets))
    directory = tmp_path / cfg.collector.output_directory
    (directory / digest / "image.png").write_bytes(png("blue"))
    with pytest.raises(ToolError, match="hash_mismatch"):
        c.collect(tmp_path, cfg.collector, prompts(), ReplayClient(), rights_model=model_session())
    (directory / digest / "image.png").write_bytes(png())
    (directory / ".staging-interrupted").mkdir()
    with pytest.raises(ToolError, match="incomplete_staging"):
        c.cached_assets(tmp_path, directory, cfg.collector, rights_model=model_session())


@pytest.mark.asyncio
async def test_rerun_after_promotion_never_redownloads(tmp_path: Path) -> None:
    cfg, _ = reviewed_assets(tmp_path)
    await r.review(
        tmp_path,
        cfg,
        prompts(),
        claude_resolved(cfg),
        lambda _: ClaudeDouble(),
        lambda _: 1,
        rights_model=model_session(),
    )
    r.promote(tmp_path, cfg, rights_model=model_session())
    replay = ReplayClient()
    report = c.collect(
        tmp_path,
        cfg.collector,
        prompts(),
        replay,
        cfg.review.approved_directory,
        rights_model=model_session(),
    )
    assert report["status"] == "complete" and report["total_images"] == 1
    assert replay.downloads == 0 and replay.searches == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("person", "logo", "match"),
    [
        (None, False, True),
        (False, None, True),
        (False, False, None),
        (True, False, True),
        (False, True, True),
        (False, False, False),
    ],
)
async def test_every_flag_or_uncertainty_requires_user(
    tmp_path: Path, person: Any, logo: Any, match: Any
) -> None:
    cfg, _ = reviewed_assets(tmp_path)

    class Flags(ClaudeDouble):
        async def complete(self, request, validator):
            return SimpleNamespace(
                value=validator(
                    {
                        "images": [
                            {
                                "sha256": image.sha256,
                                "identifiable_person": person,
                                "logo_or_trademark": logo,
                                "matches_concept": match,
                                "decision": "approved",
                                "reason": "Fixture flag",
                            }
                            for image in request.images
                        ]
                    }
                )
            )

    records = await r.review(
        tmp_path,
        cfg,
        prompts(),
        claude_resolved(cfg),
        lambda _: Flags(),
        lambda _: 1,
        rights_model=model_session(),
    )
    assert records[0].decision == "needs_user"
    assert r.promote(tmp_path, cfg, rights_model=model_session()) == []


def test_budget_remaining_is_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3

    path = tmp_path / "ledger.sqlite3"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE claude_call_reservations (role TEXT, state TEXT)")
        connection.executemany(
            "INSERT INTO claude_call_reservations VALUES (?, ?)",
            [
                ("verification", "succeeded"),
                ("verification", "ambiguous"),
                ("planner", "dispatch_started"),
                ("planner", "api_error"),
                ("verification", "cancelled"),
            ],
        )
    before = path.read_bytes()
    # A real ledger block (driver policy, busy timeout) with the budget this test counts.
    ledger = claude_settings().ledger.model_copy(
        update={
            "max_successful_calls": 8,
            "role_limits": SimpleNamespace(verification=4),
            "max_api_errors": 4,
        }
    )
    runtime = SimpleNamespace(
        project_paths=None, settings=SimpleNamespace(claude=SimpleNamespace(ledger=ledger))
    )
    monkeypatch.setattr(r, "resolve_claude_storage", lambda *a: {"claude_call_ledger": path})
    assert r.budget_remaining(runtime) == 2
    assert before == path.read_bytes()
    path.unlink()
    assert r.budget_remaining(runtime) == 4
    assert not path.exists()


def test_manifest_and_profile_path_policy(tmp_path: Path) -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["review"]["records_file"] = raw["review"]["quarantine_directory"] + "/records.json"
    with pytest.raises(ToolError, match="overlap"):
        EvaluationConfig.model_validate(raw).validate_paths(tmp_path)
    candidate = c.commons_candidate(commons(), config().collector, rights_model=model_session())
    assert candidate.author_or_attribution == "Fixture author; Fixture credit"
    invalid = commons()
    invalid["imageinfo"][0]["extmetadata"]["UsageTerms"]["value"] = "All rights reserved"
    with pytest.raises(ToolError):
        c.commons_candidate(
            invalid, config().collector, rights_model=model_session(policy_allowed=False)
        )
    incomplete = commons()
    del incomplete["categories"]
    with pytest.raises(ToolError):
        c.commons_candidate(incomplete, config().collector, rights_model=model_session())


def test_needs_user_manifest_consumed_by_existing_label_page(tmp_path: Path) -> None:
    from scripts.r3_e2e.generate_label_page import generate_label_page

    cfg, assets = reviewed_assets(tmp_path)
    rows = r.needs_user_manifest(tmp_path, cfg, assets, {})
    input_path = tmp_path / "reference-labels.json"
    input_path.write_text(json.dumps(rows), encoding="utf-8")
    generate_label_page(
        input_path, 1, tmp_path / "public", "1.0", tmp_path, key_dir=tmp_path / "private"
    )
    assert (tmp_path / "public/index.html").exists()


def test_api_parameter_contract_and_retry_after_limits() -> None:
    urls = []

    def exchange(url, limit, headers):
        urls.append((url, limit, headers))
        return 200, {}, b'{"results": []}'

    cfg = config().collector.model_copy(
        update={
            "request_timeout": 8.0,
            "page_size": 3,
            "openverse_page_size": 7,
            "max_api_bytes": 99,
        }
    )
    client = c.OfficialClient(
        cfg,
        exchange=exchange,
        sleep=lambda _: None,
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    client.search("wikimedia", "test & query", 1, {})
    client.search("openverse", "test", 2, {})
    assert "prop=imageinfo%7Ccategories" in urls[0][0]
    assert "gsrlimit=3" in urls[0][0]
    # Each source gets its own page size: Commons gsrlimit 3, Openverse page_size 7.
    assert "page_size=7" in urls[1][0] and "page=2" in urls[1][0]
    assert "page_size" not in urls[0][0] and "gsrlimit=7" not in urls[0][0]
    assert all(limit == 99 for _, limit, _ in urls)
    for retry_after in ("999", "Wed, 01 Jan 2030 00:00:00 GMT"):
        with pytest.raises(ToolError, match="retry_after"):
            c.OfficialClient(
                cfg,
                exchange=lambda *a, retry_after=retry_after: (
                    429,
                    {"retry-after": retry_after},
                    b"",
                ),
                sleep=lambda _: pytest.fail("No sleep beyond policy"),
                transfer_chunk_bytes=model_config().asset_chunk_bytes,
            ).get("https://commons.wikimedia.org/w/api.php")


def test_rejected_review_remains_quarantined(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path)
    digest = next(iter(assets))
    record = r.ReviewRecord(
        sha256=digest,
        manifest_sha256="0" * 64,
        context_sha256="0" * 64,
        concepts={},
        decision="rejected",
        reviewer="user",
        reason="Wrong concept",
        timestamp=datetime.now(UTC).isoformat(),
    )
    c.atomic_json(tmp_path, tmp_path / cfg.review.records_file, [record.model_dump()])
    assert r.promote(tmp_path, cfg, rights_model=model_session()) == []
    assert (tmp_path / cfg.review.quarantine_directory / digest / "image.png").exists()


def test_links_are_refused_on_both_lexical_and_resolved_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import stat

    from scripts.r3_e2e import tool_config

    original = Path.lstat

    def linked(self):
        if self.name == "linked":
            return SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0)
        return original(self)

    monkeypatch.setattr(Path, "lstat", linked)
    with pytest.raises(ToolError, match="linked"):
        tool_config.project_path(tmp_path, "linked/image.png")


def test_offline_label_manifest_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    cfg, _ = reviewed_assets(tmp_path)
    raw = cfg.model_dump()
    raw["collector"]["network_enabled"] = False
    cfg = EvaluationConfig.model_validate(raw)
    monkeypatch.setattr(r, "load_config", lambda *a: cfg)
    monkeypatch.setattr(r, "load_session", lambda *a: model_session())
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
            "fixture",
        ],
    )
    assert r.main() == 0
    path = tmp_path / cfg.review.quarantine_directory / "needs-user-label-manifest.json"
    assert len(json.loads(path.read_text(encoding="utf-8"))) == 1


@pytest.mark.parametrize(
    "payload",
    [
        b'{"license":"by-nc", "license":"by"}',
        b'{"sha256":"wrong", "sha256":"approved"}',
        b'{"value": NaN}',
        b'{"value": Infinity}',
    ],
)
def test_duplicate_or_nonfinite_json_rights_and_binding_refused(payload: bytes) -> None:
    from scripts.r3_e2e.tool_config import strict_json

    with pytest.raises(ToolError):
        strict_json(payload)
    client = c.OfficialClient(
        config().collector,
        exchange=lambda *a: (200, {}, payload),
        transfer_chunk_bytes=model_config().asset_chunk_bytes,
    )
    with pytest.raises(ToolError):
        client.search("wikimedia", "dog", 1, {})
