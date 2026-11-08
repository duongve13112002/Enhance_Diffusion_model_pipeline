"""Attempt-2 regressions; synthetic API replay and provider doubles only."""

from __future__ import annotations

import io
import json
import random
from pathlib import Path

import pytest
from test_r3_e2e_collector import (
    ClaudeDouble,
    ReplayClient,
    claude_resolved,
    commons,
    config,
    prompts,
    reviewed_assets,
)

from scripts.r3_e2e import collect_references as c
from scripts.r3_e2e import review_references as r
from tests.support.reference_model import licence_session, model_config, model_session


def test_total_stored_cap_before_write(tmp_path: Path) -> None:
    from PIL import Image

    buffer = io.BytesIO()
    Image.frombytes("RGB", (64, 64), random.Random(1).randbytes(64 * 64 * 3)).save(
        buffer, format="PNG"
    )
    cfg = config().collector.model_copy(update={"max_total_bytes": 4000})
    # The API SHA1 of the fixture names these exact bytes, so the cap is the deciding check.
    client = ReplayClient(records=[commons(data=buffer.getvalue())], data=buffer.getvalue())
    report = c.collect(tmp_path, cfg, prompts(), client, rights_model=model_session())
    assert report["total_images"] == 0
    assert any(x["reason"] == "total_byte_cap_exceeded" for x in report["rejections"])
    assert not list((tmp_path / cfg.output_directory).glob("*/image.png"))


def test_sample_budget_only_selected(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path, 2)
    cfg = cfg.model_copy(
        update={
            "review": cfg.review.model_copy(
                update={"sample_size": 1, "sample_seed": 7, "max_claude_calls": 1}
            )
        }
    )
    requests = r.requests_for_review(
        tmp_path, cfg, assets, {}, prompts(), max_total_image_bytes=10**9
    )
    r.check_budget(cfg, len(requests), 1)
    assert sum(len(q.images) for q in requests) == 1


@pytest.mark.asyncio
async def test_failed_review_is_resumable_without_synthetic_records(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path, 2)
    client = ClaudeDouble(fail=True)
    with pytest.raises(ValueError, match="fixture_failure"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            claude_resolved(cfg),
            lambda _: client,
            lambda _: 2,
            rights_model=model_session(),
        )
    assert r.read_records(tmp_path, cfg) == {}
    assert (
        len(
            r.requests_for_review(tmp_path, cfg, assets, {}, prompts(), max_total_image_bytes=10**9)
        )
        == 2
    )


def test_incomplete_categories_do_not_fail_concept(tmp_path: Path) -> None:
    class IncompleteReplay(ReplayClient):
        def search(self, api, query, page, cursor):
            if api == "wikimedia" and query == "bad":
                return {"continue": {"clcontinue": "partial"}, "query": {"pages": {"1": commons()}}}
            return super().search(api, query, page, cursor)

    rows = prompts()
    rows[0]["reference_queries"] = ["bad", "good"]
    report = c.collect(
        tmp_path, config().collector, rows, IncompleteReplay(), rights_model=model_session()
    )
    assert report["concepts"][0]["status"] == "complete"
    assert any(x["reason"] == "incomplete_categories" for x in report["rejections"])


@pytest.mark.asyncio
async def test_approved_asset_new_concept_no_redownload(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path)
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
    rows = prompts()
    rows[0]["id"] = "new-concept"
    replay = ReplayClient(
        records=[commons(url="https://upload.wikimedia.org/wikipedia/commons/a/ab/0.png")]
    )
    report = c.collect(
        tmp_path,
        cfg.collector,
        rows,
        replay,
        cfg.review.approved_directory,
        rights_model=model_session(),
    )
    assert report["concepts"][0]["status"] == "complete"
    assert replay.downloads == 0
    assert not list((tmp_path / cfg.collector.output_directory).glob("*/image.png"))
    assert len(assets) == report["total_images"] == 1


def test_committed_licenses_exclude_pdm() -> None:
    assert "PDM-1.0" not in config().collector.accepted_licenses


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_total_bytes", 0),
        ("max_total_bytes", True),
        ("report_reserve_bytes", 0),
        ("report_reserve_bytes", False),
    ],
)
def test_storage_ceiling_refusal(field, value):
    from scripts.r3_e2e.tool_config import EvaluationConfig

    raw = config().model_dump()
    raw["collector"][field] = value
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)


def test_storage_budget_has_no_source_ceiling():
    """R3-CONFIG-CLEANUP A4 (decision 315): the byte budgets are profile values."""

    from scripts.r3_e2e.tool_config import EvaluationConfig

    raw = config().model_dump()
    raw["collector"]["max_total_bytes"] = 6_000_000_000
    raw["collector"]["report_reserve_bytes"] = 500_000_000
    wide = EvaluationConfig.model_validate(raw).collector
    assert (wide.max_total_bytes, wide.report_reserve_bytes) == (6_000_000_000, 500_000_000)
    raw["collector"]["report_reserve_bytes"] = 6_000_000_000
    with pytest.raises(ValueError, match="invalid_report_reserve"):
        EvaluationConfig.model_validate(raw)


def test_normalized_bytes_not_download_bytes(tmp_path: Path) -> None:
    from PIL import Image

    image = Image.frombytes("RGB", (64, 64), random.Random(1).randbytes(64 * 64 * 3))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=25)
    data = buffer.getvalue()
    cfg = config().collector.model_copy(update={"max_total_bytes": 6000})
    assert len(data) < cfg.max_total_bytes
    normalized, _, _ = c.clean_image(data, "image/jpeg", cfg)
    assert len(normalized) > cfg.max_total_bytes

    class JpegReplay(ReplayClient):
        def get(self, url, *, image=False, source=None):
            return {"content-type": "image/jpeg"}, data

    report = c.collect(tmp_path, cfg, prompts(), JpegReplay(), rights_model=model_session())
    assert report["total_images"] == 0
    assert c.storage_bytes(tmp_path, [tmp_path / cfg.output_directory]) <= cfg.max_total_bytes


def test_storage_includes_approved_and_existing_reports(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path)
    directory = tmp_path / cfg.collector.output_directory
    stored = c.storage_bytes(tmp_path, [directory])
    assert stored > sum(m.size_bytes for m in assets.values())
    small = cfg.collector.model_copy(update={"max_total_bytes": stored - 1})
    replay = ReplayClient()
    with pytest.raises(ValueError, match="total_byte_cap"):
        c.collect(tmp_path, small, prompts(), replay, rights_model=model_session())
    assert not replay.searches


def test_metadata_write_and_atomic_peak_refuse(tmp_path: Path) -> None:
    target = tmp_path / "record.json"
    target.write_bytes(b"old")

    def guard(extra):
        if c.storage_bytes(tmp_path, [target]) + extra > 4:
            raise ValueError("cap")

    with pytest.raises(ValueError, match="cap"):
        c.atomic_json(tmp_path, target, {"large": "new"}, before_write=guard)
    assert target.read_bytes() == b"old"
    assert not list(tmp_path.glob("*.part"))


def test_openverse_client_side_source_filter_and_unverified_query(monkeypatch):
    from test_r3_e2e_collector import openverse

    raw = openverse()
    raw["source"] = "flickr"
    with pytest.raises(ValueError, match="source"):
        c.openverse_candidate(raw, config().collector, rights_model=licence_session("PDM-1.0"))
    seen = []
    client = c.OfficialClient(
        config().collector, transfer_chunk_bytes=model_config().asset_chunk_bytes
    )

    def get(url, *, source=None):
        seen.append(url)
        return {}, b'{"results": []}'

    monkeypatch.setattr(client, "get", get)
    client.search("openverse", "dog", 1, {})
    from urllib.parse import parse_qs, urlsplit

    assert "source" not in parse_qs(urlsplit(seen[0]).query)


def test_commons_all_queries_before_openverse(tmp_path):
    rows = prompts()
    rows[0]["reference_queries"] = ["first", "second"]
    replay = ReplayClient(records=[])
    c.collect(tmp_path, config().collector, rows, replay, rights_model=model_session())
    assert [(s[0], s[1]) for s in replay.searches] == [
        ("wikimedia", "first"),
        ("wikimedia", "second"),
        ("openverse", "first"),
        ("openverse", "second"),
    ]


@pytest.mark.asyncio
async def test_approved_pixel_alias_not_stored_twice(tmp_path):
    cfg, assets = reviewed_assets(tmp_path)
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
    rows = prompts()
    rows[0]["id"] = "other-concept"
    replay = ReplayClient()  # Different URL, same decoded pixels.
    report = c.collect(
        tmp_path,
        cfg.collector,
        rows,
        replay,
        cfg.review.approved_directory,
        rights_model=model_session(),
    )
    assert replay.downloads == 1
    assert report["total_images"] == 1
    assert not list((tmp_path / cfg.collector.output_directory).glob("*/image.png"))
    manifest = json.loads(
        (tmp_path / cfg.review.approved_directory / next(iter(assets)) / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert "other-concept" not in manifest["prompt_ids_requested"]
    assert report["concepts"][0]["approved_cache_matches"][0]["requires_concept_review"] is True


def test_pdm_rejected_in_schema_and_both_sources():
    from test_r3_e2e_collector import openverse

    from scripts.r3_e2e.tool_config import EvaluationConfig

    raw = config().model_dump()
    raw["collector"]["accepted_licenses"].append("PDM-1.0")
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)
    with pytest.raises(ValueError):
        c.license_identity("PDM-1.0", "https://creativecommons.org/publicdomain/mark/1.0/")
    raw = openverse()
    raw.update(
        license="pdm",
        license_version="1.0",
        license_url="https://creativecommons.org/publicdomain/mark/1.0/",
    )
    with pytest.raises(ValueError):
        c.openverse_candidate(raw, config().collector, rights_model=licence_session("PDM-1.0"))


def test_stratified_sample_full_pool_deterministic(tmp_path):
    import hashlib

    cfg, assets = reviewed_assets(tmp_path)
    template = next(iter(assets.values()))
    pool = {}
    rows = prompts(12)
    for n in range(300):
        h = hashlib.sha256(str(n).encode()).hexdigest()
        pool[h] = template.model_copy(
            update={"sha256": h, "prompt_ids_requested": [rows[n % 12]["id"]]}
        )
    plan = r.review_selection(cfg, pool, rows)
    assert len(plan["selected_sha256s"]) == 50
    assert len(plan["pending_user_sha256s"]) == 250
    assert all(len(group) >= 4 for group in plan["strata"].values())
    assert plan == r.review_selection(cfg, dict(reversed(list(pool.items()))), list(reversed(rows)))
    changed = cfg.model_copy(
        update={"review": cfg.review.model_copy(update={"sample_size": 12, "sample_seed": 13})}
    )
    other = r.review_selection(changed, pool, rows)
    assert len(other["selected_sha256s"]) == 12
    assert other["selected_sha256s"] != plan["selected_sha256s"][:12]


@pytest.mark.asyncio
async def test_sample_is_not_replenished_on_resume(tmp_path):
    cfg, assets = reviewed_assets(tmp_path, 2)
    cfg = cfg.model_copy(
        update={"review": cfg.review.model_copy(update={"sample_size": 1, "max_claude_calls": 1})}
    )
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
    assert len(r.read_records(tmp_path, cfg)) == 1
    assert len(r.needs_user_manifest(tmp_path, cfg, assets, r.read_records(tmp_path, cfg))) == 1
    await r.review(
        tmp_path,
        cfg,
        prompts(),
        claude_resolved(cfg),
        lambda _: pytest.fail("new sample"),
        lambda _: 1,
        rights_model=model_session(),
    )
    assert client.calls == 1
    selected = json.loads((tmp_path / cfg.review.selection_file).read_text(encoding="utf-8"))
    selected["sample_seed"] += 1
    (tmp_path / cfg.review.selection_file).write_text(json.dumps(selected), encoding="utf-8")
    with pytest.raises(ValueError, match="selection_mismatch"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            claude_resolved(cfg),
            lambda _: pytest.fail("client"),
            lambda _: 1,
            rights_model=model_session(),
        )


@pytest.mark.asyncio
async def test_partial_failure_only_records_evaluated_images(tmp_path):
    cfg, assets = reviewed_assets(tmp_path, 2)

    class PartialDouble(ClaudeDouble):
        async def complete(self, request, validator):
            if self.calls:
                raise ValueError("second_batch_failed")
            return await super().complete(request, validator)

    with pytest.raises(ValueError, match="second_batch"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            claude_resolved(cfg),
            lambda _: PartialDouble(),
            lambda _: 2,
            rights_model=model_session(),
        )
    assert len(r.read_records(tmp_path, cfg)) == 1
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
    assert client.calls == 1 and len(r.read_records(tmp_path, cfg)) == len(assets)


@pytest.mark.parametrize("setting,value", [("max_successful_calls", 61), ("max_api_errors", 21)])
@pytest.mark.asyncio
async def test_review_profile_budget_ceiling_refusal(tmp_path, setting, value):
    cfg, _ = reviewed_assets(tmp_path)
    assert (cfg.review.max_ledger_successful_calls, cfg.review.max_ledger_api_errors) == (60, 20)
    resolved = claude_resolved(cfg)
    setattr(resolved.settings.claude.ledger, setting, value)
    with pytest.raises(ValueError, match="profile"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            resolved,
            lambda _: pytest.fail("client"),
            lambda _: 1,
            rights_model=model_session(),
        )


@pytest.mark.parametrize(
    "setting,key",
    [
        ("max_successful_calls", "max_ledger_successful_calls"),
        ("max_api_errors", "max_ledger_api_errors"),
    ],
)
@pytest.mark.asyncio
async def test_review_profile_budget_ceiling_follows_the_config(tmp_path, setting, key):
    """R3-CONFIG-CLEANUP A4: the ledger ceilings are review config values, not 60 and 20."""

    cfg, _ = reviewed_assets(tmp_path)
    resolved = claude_resolved(cfg)
    setattr(resolved.settings.claude.ledger, setting, 61)
    raised = cfg.model_copy(update={"review": cfg.review.model_copy(update={key: 61})})
    with pytest.raises(pytest.fail.Exception):
        await r.review(
            tmp_path,
            raised,
            prompts(),
            resolved,
            lambda _: pytest.fail("client"),
            lambda _: 1,
            rights_model=model_session(),
        )


def test_configured_prompts_hash_count_and_path(tmp_path):
    import hashlib

    from scripts.r3_e2e.tool_config import PromptSetConfig, configured_prompts

    path = tmp_path / "prompts.json"
    path.write_text(json.dumps(prompts(3)), encoding="utf-8")
    spec = PromptSetConfig(
        file="prompts.json", sha256=hashlib.sha256(path.read_bytes()).hexdigest(), expected_count=3
    )
    assert len(configured_prompts(tmp_path, spec)) == 3
    with pytest.raises(ValueError, match="count"):
        configured_prompts(tmp_path, spec.model_copy(update={"expected_count": 4}))
    with pytest.raises(ValueError, match="file_mismatch"):
        configured_prompts(tmp_path, spec, "other.json")
    path.write_text(json.dumps(prompts(2)), encoding="utf-8")
    with pytest.raises(ValueError, match="hash"):
        configured_prompts(tmp_path, spec)


def test_hard_case_rule_and_reference_override(tmp_path):
    from scripts.r3_e2e.tool_config import HardCaseConfig, hard_case_selection

    _cfg, assets = reviewed_assets(tmp_path, 2)
    rows = prompts()
    rows[0].update(classes=["count"], checkable_requirements=["one"])
    rule = HardCaseConfig(classes=["count"], minimum_requirements=3, references_per_prompt=1)
    chosen = hard_case_selection(rule, rows, assets, 2)
    assert len(chosen["prompts"][rows[0]["id"]]["reference_sha256s"]) == 1
    other = hard_case_selection(
        rule.model_copy(update={"references_per_prompt": 2}), rows, assets, 2
    )
    assert len(other["prompts"][rows[0]["id"]]["reference_sha256s"]) == 2
    assert not hard_case_selection(
        rule.model_copy(update={"classes": ["negation"]}), rows, assets, 2
    )["prompts"]


def test_review_storage_cap_guard(tmp_path):
    cfg, _assets = reviewed_assets(tmp_path)
    cfg = cfg.model_copy(
        update={"collector": cfg.collector.model_copy(update={"max_total_bytes": 1})}
    )
    with pytest.raises(ValueError, match="total_byte_cap"):
        r.write_review_json(tmp_path, cfg, tmp_path / cfg.review.records_file, [])


@pytest.mark.parametrize(
    "section,field,value",
    [
        ("review", "sample_size", 0),
        ("review", "sample_seed", -1),
        ("review", "sample_seed", True),
        ("review", "max_claude_calls", -1),
        ("review", "max_claude_calls", True),
        ("review", "max_ledger_successful_calls", 0),
        ("review", "max_ledger_successful_calls", True),
        ("review", "max_ledger_api_errors", -1),
        ("review", "max_ledger_api_errors", 1.5),
        ("prompt_set", "expected_count", 0),
        ("prompt_set", "expected_count", True),
        ("prompt_set", "sha256", "invalid"),
        ("hard_cases", "classes", ["unknown"]),
        ("hard_cases", "classes", ["count", "count"]),
        ("hard_cases", "minimum_requirements", 0),
        ("hard_cases", "references_per_prompt", 0),
    ],
)
def test_new_config_boundary_refusals(section, field, value):
    from scripts.r3_e2e.tool_config import EvaluationConfig

    raw = config().model_dump()
    raw[section][field] = value
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize(
    "section,field,value",
    [
        ("review", "sample_size", 301),
        ("review", "max_claude_calls", 61),
        ("review", "max_ledger_successful_calls", 600),
        ("review", "max_ledger_api_errors", 200),
        ("hard_cases", "references_per_prompt", 301),
        ("collector", "per_concept_limit", 301),
        ("collector", "max_pages_per_query", 101),
        ("collector", "retries", 11),
        ("collector", "requests_per_second", 5.0),
    ],
)
def test_counts_and_budgets_have_no_source_ceiling(section, field, value):
    """R3-CONFIG-CLEANUP A4 (decision 315): the former 300/60/10/100/1.0 ceilings are gone."""

    from scripts.r3_e2e.tool_config import EvaluationConfig

    raw = config().model_dump()
    raw[section][field] = value
    if field == "per_concept_limit":
        raw[section]["total_limit"] = raw[section]["minimum_total"] = value
    parsed = getattr(EvaluationConfig.model_validate(raw), section)
    assert getattr(parsed, field) == value


@pytest.mark.parametrize(
    "key", ["max_ledger_successful_calls", "max_ledger_api_errors", "max_claude_calls"]
)
def test_review_budgets_are_required(key):
    from scripts.r3_e2e.tool_config import EvaluationConfig

    raw = config().model_dump()
    del raw["review"][key]
    with pytest.raises(ValueError, match=key):
        EvaluationConfig.model_validate(raw)


@pytest.mark.parametrize(
    "section,field",
    [
        ("prompt_set", "file"),
        ("review", "selection_file"),
        ("add_review", "manifest_file"),
        ("add_review", "page_directory"),
        ("add_review", "export_file"),
        ("add_review", "report_file"),
    ],
)
def test_new_path_containment_refusals(tmp_path, section, field):
    from scripts.r3_e2e.tool_config import EvaluationConfig

    raw = config().model_dump()
    raw[section][field] = "../outside"
    cfg = EvaluationConfig.model_validate(raw)
    with pytest.raises(ValueError):
        cfg.validate_paths(tmp_path)


@pytest.mark.asyncio
async def test_review_network_opt_in_before_client(tmp_path):
    cfg, _ = reviewed_assets(tmp_path)
    cfg = cfg.model_copy(
        update={"collector": cfg.collector.model_copy(update={"network_enabled": False})}
    )
    with pytest.raises(ValueError, match="network_disabled"):
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            claude_resolved(cfg),
            lambda _: pytest.fail("client"),
            lambda _: 1,
            rights_model=model_session(),
        )


@pytest.mark.asyncio
async def test_preexisting_approved_quarantine_duplicate_refuses(tmp_path):
    import shutil

    cfg, assets = reviewed_assets(tmp_path)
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
    digest = next(iter(assets))
    shutil.copytree(
        tmp_path / cfg.review.approved_directory / digest,
        tmp_path / cfg.review.quarantine_directory / digest,
    )
    with pytest.raises(ValueError, match="duplicate_quarantined"):
        c.collect(
            tmp_path,
            cfg.collector,
            prompts(),
            ReplayClient(),
            cfg.review.approved_directory,
            rights_model=model_session(),
        )


@pytest.mark.parametrize("cancel", [False, True])
@pytest.mark.asyncio
async def test_review_preserves_original_failure_when_export_fails(tmp_path, monkeypatch, cancel):
    import asyncio

    cfg, _ = reviewed_assets(tmp_path)
    original = (
        asyncio.CancelledError("synthetic cancellation")
        if cancel
        else ValueError("synthetic provider failure")
    )

    class FailingDouble(ClaudeDouble):
        async def complete(self, request, validator):
            self.calls += 1
            raise original

    write = r.write_review_json

    def failed_export(root, config, path, value):
        if path == root / config.review.records_file:
            raise ValueError("synthetic storage failure")
        return write(root, config, path, value)

    monkeypatch.setattr(r, "write_review_json", failed_export)
    client = FailingDouble()
    with pytest.raises(type(original)) as caught:
        await r.review(
            tmp_path,
            cfg,
            prompts(),
            claude_resolved(cfg),
            lambda _: client,
            lambda _: 1,
            rights_model=model_session(),
        )
    assert caught.value is original
    assert "review_outputs_not_persisted" in original.__notes__
    assert client.calls == 1 and r.read_records(tmp_path, cfg) == {}
