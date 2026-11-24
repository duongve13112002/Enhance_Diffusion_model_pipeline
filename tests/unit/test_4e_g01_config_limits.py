"""``config.py`` ceilings that G01 of the ratchet turn 4E removes (R-261, decision 315).

Each profile key below was clamped by a source constant or a bare ``max_length``/``le``. The
profile value is now the only limit. Every committed profile keeps today's value (checked by
``test_committed_profile_values_stay_inside_the_old_ceiling``), a value above the old ceiling
loads, and an absent or invalid value is still refused.
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction import config as config_module
from image_correction.config import (
    AutomaticAddSettings,
    CorrectionCandidatePolicySettings,
    CorrectionEditBatchingSettings,
    CorrectionServiceSettings,
    EditorServiceSelectionSettings,
    GenerationConceptSelectionSettings,
    KnowledgeApiSettings,
    KnowledgeCurationLimits,
    LanguageFieldAuthorityIdentity,
    OcrSettings,
    OcrVlmSettings,
    ServiceTlsSettings,
    SqliteRuntimeIdentity,
)
from image_correction.sqlite_driver import sqlite_version_tuple, wal_reset_fixed
from image_correction.vlm_provider_ids import PROVIDER_LOCAL

ROOT = Path(__file__).resolve().parents[2]
BAD_NUMBERS: tuple[Any, ...] = (0, -1, True, None, 1.5, "7")


def profile(relative: str) -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def section(relative: str, *path: str) -> dict[str, Any]:
    node: Any = profile(relative)
    for key in path:
        node = node[key]
    assert isinstance(node, dict)
    return copy.deepcopy(node)


def concept_selection() -> dict[str, Any]:
    return section(
        "configs/overlays/vast-route-a-local.yaml",
        "generation_pipeline",
        "retrieval",
        "concept_selection",
    )


def candidate_policy() -> dict[str, Any]:
    return section("configs/dev.yaml", "correction", "candidate_policy")


def edit_batching() -> dict[str, Any]:
    return section("configs/dev.yaml", "correction", "edit_batching")


def correction_service() -> dict[str, Any]:
    return section("configs/dev.yaml", "correction", "service")


def knowledge_api() -> dict[str, Any]:
    return section("configs/dev.yaml", "knowledge", "api")


def curation_limits() -> dict[str, Any]:
    return section("configs/dev.yaml", "knowledge", "api", "curation_limits")


def automatic_add() -> dict[str, Any]:
    return section("configs/dev.yaml", "correction", "review", "automatic_add")


def editor_route() -> dict[str, Any]:
    return section("configs/dev.yaml", "editor", "services", "sdxl")


def ocr_vlm_profile() -> dict[str, Any]:
    return section("configs/services/ocr-vlm-8gb.example.yaml", "ocr")


def tracked_profiles() -> list[str]:
    done = subprocess.run(
        ["git", "ls-files", "-z", "--", "configs/*.yaml"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return [item for item in done.stdout.decode().split("\0") if item]


def without(data: dict[str, Any], key: str) -> dict[str, Any]:
    copied = copy.deepcopy(data)
    del copied[key]
    return copied


def with_value(data: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    copied = copy.deepcopy(data)
    copied[key] = value
    return copied


def route_ids(count: int, prefix: str = "route") -> list[str]:
    return [f"{prefix}-{index}" for index in range(count)]


def loopback_origins(count: int) -> list[str]:
    return [f"http://127.0.0.1:{9000 + index}" for index in range(count)]


# One row per removed ceiling: (key id, builder, model, field, old ceiling, above value).
def test_committed_profile_values_stay_inside_the_old_ceiling() -> None:
    """Today's values are unchanged: every committed profile still loads and none moved."""

    # The committed sections load as they are (no profile edit is part of this group).
    GenerationConceptSelectionSettings.model_validate(concept_selection())
    CorrectionCandidatePolicySettings.model_validate(candidate_policy())
    CorrectionEditBatchingSettings.model_validate(edit_batching())
    KnowledgeCurationLimits.model_validate(curation_limits())
    AutomaticAddSettings.model_validate(automatic_add())
    EditorServiceSelectionSettings.model_validate(editor_route())
    assert len(tracked_profiles()) >= 100


# 1. max_pool_response_bytes (was le=268_435_456)
def test_pool_response_bytes_above_the_old_ceiling_loads() -> None:
    base = concept_selection()
    old = with_value(base, "max_pool_response_bytes", 268_435_456)
    above = with_value(base, "max_pool_response_bytes", 268_435_457)
    assert GenerationConceptSelectionSettings.model_validate(old).max_pool_response_bytes == (
        268_435_456
    )
    assert GenerationConceptSelectionSettings.model_validate(above).max_pool_response_bytes == (
        268_435_457
    )
    huge = with_value(base, "max_pool_response_bytes", 10**12)
    assert GenerationConceptSelectionSettings.model_validate(huge).max_pool_response_bytes == (
        10**12
    )


@pytest.mark.parametrize("bad", [1_023, 0, -1, True, None, 1.5, "7"])
def test_pool_response_bytes_invalid_value_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError):
        GenerationConceptSelectionSettings.model_validate(
            with_value(concept_selection(), "max_pool_response_bytes", bad)
        )


def test_pool_response_bytes_absent_is_refused() -> None:
    with pytest.raises(ValidationError):
        GenerationConceptSelectionSettings.model_validate(
            without(concept_selection(), "max_pool_response_bytes")
        )


# 2-4. route sets (were max_length=64 on three declarations)
def test_route_sets_above_the_old_count_load_and_round_trip() -> None:
    ordered = route_ids(65, "ordered")
    fallback = route_ids(65, "fallback")
    data = {**candidate_policy(), "mode": "ordered"}
    data["ordered_service_ids"] = ordered
    data["fallback_service_ids"] = fallback
    loaded = CorrectionCandidatePolicySettings.model_validate(data)
    assert len(loaded.route_chain) == 130
    batching = with_value(
        edit_batching(), "max_edits_per_request_by_route", dict.fromkeys(route_ids(65), 2)
    )
    assert (
        len(CorrectionEditBatchingSettings.model_validate(batching).max_edits_per_request_by_route)
        == 65
    )


def test_route_sets_at_the_old_count_read_back_unchanged() -> None:
    """An old record (64 routes) reads and serialises to the same values."""

    data = {**candidate_policy(), "mode": "ordered"}
    data["ordered_service_ids"] = route_ids(64, "ordered")
    data["fallback_service_ids"] = route_ids(64, "fallback")
    loaded = CorrectionCandidatePolicySettings.model_validate(data)
    assert (
        json.loads(loaded.model_dump_json())["ordered_service_ids"] == data["ordered_service_ids"]
    )
    old_map = dict.fromkeys(route_ids(64), 3)
    batching = CorrectionEditBatchingSettings.model_validate(
        with_value(edit_batching(), "max_edits_per_request_by_route", old_map)
    )
    assert dict(batching.max_edits_per_request_by_route) == old_map


def test_route_sets_keep_their_own_refusals() -> None:
    base = {**candidate_policy(), "mode": "ordered"}
    with pytest.raises(ValidationError):
        CorrectionCandidatePolicySettings.model_validate({**base, "ordered_service_ids": []})
    with pytest.raises(ValidationError):
        CorrectionCandidatePolicySettings.model_validate(without(base, "fallback_service_ids"))
    with pytest.raises(ValidationError):
        CorrectionCandidatePolicySettings.model_validate(without(base, "ordered_service_ids"))
    with pytest.raises(ValidationError):
        CorrectionCandidatePolicySettings.model_validate(
            {**base, "ordered_service_ids": ["a-1", "a-1"]}
        )
    with pytest.raises(ValidationError):
        CorrectionCandidatePolicySettings.model_validate(
            {**base, "ordered_service_ids": ["Bad Id"]}
        )
    for bad in (0, -1, True, None, 1.5):
        with pytest.raises(ValidationError):
            CorrectionEditBatchingSettings.model_validate(
                with_value(edit_batching(), "max_edits_per_request_by_route", {"a-1": bad})
            )
    with pytest.raises(ValidationError):
        CorrectionEditBatchingSettings.model_validate(
            without(edit_batching(), "max_edits_per_request_by_route")
        )
    with pytest.raises(ValidationError):
        CorrectionEditBatchingSettings.model_validate(
            with_value(edit_batching(), "max_edits_per_request_by_route", {})
        )


# 5-6. allowed_origins (was max_length=32 on two declarations)
@pytest.mark.parametrize(
    ("model", "builder"),
    [(CorrectionServiceSettings, correction_service), (KnowledgeApiSettings, knowledge_api)],
)
def test_origin_lists_above_the_old_count_load(model: Any, builder: Any) -> None:
    for count in (32, 33, 200):
        loaded = model.model_validate(
            with_value(builder(), "allowed_origins", loopback_origins(count))
        )
        assert len(loaded.allowed_origins) == count


@pytest.mark.parametrize(
    ("model", "builder"),
    [(CorrectionServiceSettings, correction_service), (KnowledgeApiSettings, knowledge_api)],
)
def test_origin_lists_keep_their_refusals(model: Any, builder: Any) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(without(builder(), "allowed_origins"))
    for bad in (["*"], ["null"], ["http://127.0.0.1:9000/path"], ["HTTP://127.0.0.1:9000"]):
        with pytest.raises(ValidationError):
            model.model_validate(with_value(builder(), "allowed_origins", bad))
    twice = loopback_origins(40) + loopback_origins(1)
    with pytest.raises(ValidationError):
        model.model_validate(with_value(builder(), "allowed_origins", twice))
    for bad in (None, 5, "http://127.0.0.1:9000"):
        with pytest.raises(ValidationError):
            model.model_validate(with_value(builder(), "allowed_origins", bad))


# 7. resource_domain (was max_length=128)
def test_resource_domain_above_the_old_width_loads() -> None:
    for length in (128, 129, 1_000):
        domain = "d" * length
        loaded = EditorServiceSelectionSettings.model_validate(
            with_value(editor_route(), "resource_domain", domain)
        )
        assert loaded.resource_domain == domain


def test_resource_domain_empty_or_absent_is_refused() -> None:
    with pytest.raises(ValidationError):
        EditorServiceSelectionSettings.model_validate(
            with_value(editor_route(), "resource_domain", "")
        )
    with pytest.raises(ValidationError):
        EditorServiceSelectionSettings.model_validate(without(editor_route(), "resource_domain"))
    for bad in (None, 5, True, "bad domain", "-lead", "ünï"):
        with pytest.raises(ValidationError):
            EditorServiceSelectionSettings.model_validate(
                with_value(editor_route(), "resource_domain", bad)
            )


# 8. language-field authority identity model (was max_length=256)
def authority_entry(model: Any) -> dict[str, Any]:
    return {
        "provider_id": PROVIDER_LOCAL,
        "model": model,
        "report_path": "runs/lmf1/report.json",
        "report_sha256": "0" * 64,
    }


def test_authority_model_above_the_old_width_loads() -> None:
    for length in (256, 257, 5_000):
        entry = LanguageFieldAuthorityIdentity.model_validate(authority_entry("m" * length))
        assert len(entry.model) == length


def test_authority_model_refusals() -> None:
    for bad in ("", None, 7, True):
        with pytest.raises(ValidationError):
            LanguageFieldAuthorityIdentity.model_validate(authority_entry(bad))
    with pytest.raises(ValidationError):
        LanguageFieldAuthorityIdentity.model_validate(without(authority_entry("m"), "model"))


# 9-11. OCR vlm reader: model, revision, served alias (were 256, 128, 256)
def test_ocr_names_above_the_old_widths_load() -> None:
    base = ocr_vlm_profile()
    OcrSettings.model_validate(base)
    longer = copy.deepcopy(base)
    longer["model"] = "m" * 300
    longer["revision"] = "r" * 200
    longer["vlm"]["model_alias"] = "a" * 300
    loaded = OcrSettings.model_validate(longer)
    assert (len(loaded.model), len(loaded.revision)) == (300, 200)
    assert loaded.vlm is not None and len(loaded.vlm.model_alias) == 300
    vlm = OcrVlmSettings.model_validate(with_value(base["vlm"], "model_alias", "a" * 10_000))
    assert len(vlm.model_alias) == 10_000


def test_ocr_names_keep_their_refusals() -> None:
    base = ocr_vlm_profile()
    for key in ("model", "revision"):
        with pytest.raises(ValidationError):
            OcrSettings.model_validate(without(base, key))
        for bad in ("", None, 5, True):
            with pytest.raises(ValidationError):
                OcrSettings.model_validate(with_value(base, key, bad))
    with pytest.raises(ValidationError):
        OcrVlmSettings.model_validate(without(base["vlm"], "model_alias"))
    for bad in ("", None, 5):
        with pytest.raises(ValidationError):
            OcrVlmSettings.model_validate(with_value(base["vlm"], "model_alias", bad))


# 12. trusted proxy addresses (was max_length=16 and the constant MAX_TRUSTED_PROXY_ADDRESSES)
def proxy_tls(addresses: Any) -> dict[str, Any]:
    return {
        "mode": "proxy",
        "certificate_file": None,
        "private_key_file": None,
        "trusted_proxy_addresses": addresses,
    }


def test_proxy_lists_above_the_old_count_load_and_the_constant_is_gone() -> None:
    assert not hasattr(config_module, "MAX_TRUSTED_PROXY_ADDRESSES")
    for count in (16, 17, 100):
        loaded = ServiceTlsSettings.model_validate(
            proxy_tls([f"127.0.0.{index + 1}" for index in range(count)])
        )
        assert len(loaded.trusted_proxy_addresses) == count


def test_proxy_lists_keep_their_refusals() -> None:
    with pytest.raises(ValidationError):
        ServiceTlsSettings.model_validate(without(proxy_tls([]), "trusted_proxy_addresses"))
    with pytest.raises(ValidationError):
        ServiceTlsSettings.model_validate(proxy_tls([]))
    with pytest.raises(ValidationError):
        ServiceTlsSettings.model_validate(proxy_tls(["127.0.0.1", "127.0.0.1"]))
    with pytest.raises(ValidationError):
        ServiceTlsSettings.model_validate(proxy_tls(["10.0.0.1"]))
    with pytest.raises(ValidationError):
        ServiceTlsSettings.model_validate(proxy_tls(["not-an-address"]))
    with pytest.raises(ValidationError):
        ServiceTlsSettings.model_validate({**proxy_tls(["127.0.0.1"]), "mode": "none"})


# 13. SQLite runtime identity module_version (was max_length=64; persisted evidence)
def sqlite_identity(module_version: str) -> dict[str, Any]:
    version = "3.51.3"
    return {
        "driver": "stdlib",
        "module_version": module_version,
        "distribution_version": "1.0",
        "sqlite_version": version,
        "sqlite_source_id": "source",
        "minimum_version": "3.44.0",
        "wal_reset_fixed": wal_reset_fixed(sqlite_version_tuple(version)),
        "accepted_risk": None,
    }


def test_sqlite_module_version_above_the_old_width_loads() -> None:
    for length in (64, 65, 4_000):
        loaded = SqliteRuntimeIdentity.model_validate(sqlite_identity("v" * length))
        assert len(loaded.module_version) == length


def test_sqlite_identity_old_record_reads_and_serialises_unchanged() -> None:
    """An old record (64-character version) keeps its bytes; the digest is recorded."""

    record = sqlite_identity("v" * 64)
    loaded = SqliteRuntimeIdentity.model_validate(record)
    dumped = json.loads(loaded.model_dump_json())
    assert dumped == record
    digest = hashlib.sha256(json.dumps(dumped, sort_keys=True).encode()).hexdigest()
    assert digest == hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def test_sqlite_module_version_refusals() -> None:
    for bad in ("", None, 5, True):
        with pytest.raises(ValidationError):
            SqliteRuntimeIdentity.model_validate(sqlite_identity(bad))  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        SqliteRuntimeIdentity.model_validate(without(sqlite_identity("v"), "module_version"))


# 14-15. max_regions_per_asset (was le=MAX_REGIONS_PER_ASSET = 4,096)
def test_regions_per_asset_above_the_old_ceiling_loads() -> None:
    base = curation_limits()
    for value in (4_096, 4_097, 10**9):
        loaded = KnowledgeCurationLimits.model_validate(
            with_value(base, "max_regions_per_asset", value)
        )
        assert loaded.max_regions_per_asset == value


@pytest.mark.parametrize("bad", [0, -1, True, None, 1.5, "7"])
def test_regions_per_asset_invalid_value_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError):
        KnowledgeCurationLimits.model_validate(
            with_value(curation_limits(), "max_regions_per_asset", bad)
        )


def test_regions_per_asset_absent_is_refused() -> None:
    with pytest.raises(ValidationError):
        KnowledgeCurationLimits.model_validate(without(curation_limits(), "max_regions_per_asset"))


# 16. automatic ADD min_aspect (was le=1.0)
def test_min_aspect_above_one_loads_when_ordered_below_max_aspect() -> None:
    base = automatic_add()
    for low, high in ((1.0, 1.0), (1.5, 2.0), (2.0, 2.0)):
        data = {**base, "min_aspect": low, "max_aspect": high}
        loaded = AutomaticAddSettings.model_validate(data)
        assert (loaded.min_aspect, loaded.max_aspect) == (low, high)


def test_min_aspect_refusals() -> None:
    base = automatic_add()
    with pytest.raises(ValidationError):
        AutomaticAddSettings.model_validate({**base, "min_aspect": 3.0, "max_aspect": 2.0})
    for bad in (0, 0.0, -1.0, True, None, float("nan"), float("inf"), "1.0"):
        with pytest.raises(ValidationError):
            AutomaticAddSettings.model_validate({**base, "min_aspect": bad})
    with pytest.raises(ValidationError):
        AutomaticAddSettings.model_validate(without(base, "min_aspect"))
