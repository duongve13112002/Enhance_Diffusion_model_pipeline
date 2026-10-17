"""Reranker pool-member profile (R3-CONCEPT-RETRIEVAL; R3-SERVICE-RESOURCES B4; R-254, R-258).

The reranker is an in-process member of the knowledge host's concept pool (decision 411): the
profile holds identity, artifacts, bounds, deadlines and the shared ``resources`` block. No
model is loaded here. The resource-block rules shared with the restorer are in
``test_pool_member_resources.py``.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.qwen_reranker_artifacts import QWEN3_RERANKER_MANIFEST_SHA256
from image_correction.reranker import (
    RERANK_PROTOCOL_VERSION,
    RERANKER_REMOVED_KEYS,
    RerankerProfile,
    load_reranker_profile,
)
from tests.support.pool_member_profiles import set_vram_budget, to_cpu

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = Path("configs/services/reranker.example.yaml")
MODEL = "Qwen/Qwen3-Reranker-0.6B"


def raw_profile() -> dict[str, Any]:
    data = yaml.safe_load((ROOT / EXAMPLE).read_text(encoding="utf-8"))["reranker"]
    return copy.deepcopy(data)


def profile_with(**changes: Any) -> RerankerProfile:
    raw = raw_profile()
    raw["service"].update(changes)
    return RerankerProfile.model_validate(raw)


def test_committed_example_loads_with_its_stated_values() -> None:
    service = load_reranker_profile(ROOT, EXAMPLE).service
    assert service.identity.model == MODEL
    assert (service.identity.dtype, service.identity.allow_tf32) == ("float16", False)
    assert service.device_ids == ("cuda:0",) and service.attention_implementation == "sdpa"
    assert service.gpu_sharing is not None and service.vram_budget_bytes("cuda:0") > 0
    assert service.allow_download is False
    assert service.manifest_sha256 == QWEN3_RERANKER_MANIFEST_SHA256
    assert service.resource_probe_timeout_seconds == 10.0
    assert (service.resources.share, service.resources.cap) == ("time_shared", "none")


def test_every_missing_reranker_key_is_refused() -> None:
    for key in raw_profile()["service"]:
        raw = raw_profile()
        del raw["service"][key]
        with pytest.raises(ValidationError):
            RerankerProfile.model_validate(raw)
    for key in raw_profile()["service"]["identity"]:
        raw = raw_profile()
        del raw["service"]["identity"][key]
        with pytest.raises(ValidationError):
            RerankerProfile.model_validate(raw)


def test_identity_digest_binds_every_score_relevant_field() -> None:
    identity = load_reranker_profile(ROOT, EXAMPLE).service.identity
    changed = {
        "instruction": "Judge relevance.",
        "dtype": "bfloat16",
        "allow_tf32": True,
        "max_length_tokens": 512,
        "revision": "0" * 40,
    }
    digests = {identity.model_copy(update={k: v}).digest() for k, v in changed.items()}
    assert identity.digest() not in digests and len(digests) == len(changed)


def test_the_score_protocol_marker_stays_in_the_identity_digest() -> None:
    # Fitted thresholds are bound to this digest; dropping the client must not move it.
    assert RERANK_PROTOCOL_VERSION == "rerank-v1"
    identity = load_reranker_profile(ROOT, EXAMPLE).service.identity
    payload = {**identity.model_dump(mode="json"), "protocol": "rerank-v1"}
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert identity.digest() == hashlib.sha256(data.encode("utf-8")).hexdigest()


@pytest.mark.parametrize(
    "changes",
    [{"allow_tf32": "false"}, {"allow_tf32": 0}, {"dtype": "int8"}, {"max_length_tokens": 0}],
)
def test_invalid_identity_values_are_refused(changes: dict[str, Any]) -> None:
    raw = raw_profile()
    raw["service"]["identity"].update(changes)
    with pytest.raises(ValidationError):
        RerankerProfile.model_validate(raw)


def test_a_cpu_downloading_profile_is_accepted() -> None:
    raw = raw_profile()
    to_cpu(raw["service"])
    raw["service"].update(
        {
            "allow_download": True,
            "manifest_sha256": None,
            "attention_implementation": "eager",
            "resource_probe_timeout_seconds": 3.5,
        }
    )
    raw["service"]["identity"].update({"dtype": "float32", "allow_tf32": True})
    service = RerankerProfile.model_validate(raw).service
    assert service.device_ids == ("cpu",) and service.attention_implementation == "eager"
    assert service.resource_probe_timeout_seconds == 3.5 and service.identity.allow_tf32
    assert service.gpu_sharing is None


def test_non_default_service_values_are_accepted() -> None:
    raw = raw_profile()
    set_vram_budget(raw["service"], 2_000_000_000)
    raw["service"].update(
        {
            "manifest_sha256": "a" * 64,
            "max_batch_pairs": 3,
            "max_documents_per_request": 7,
            "max_query_characters": 11,
            "max_document_characters": 13,
            "request_timeout_seconds": 5.5,
            "load_timeout_seconds": 6.5,
            "close_timeout_seconds": 7.5,
        }
    )
    raw["service"]["identity"]["dtype"] = "bfloat16"
    raw["service"]["gpu_lease"]["lease_timeout_seconds"] = 5.0  # under the 6.5 s load deadline
    service = RerankerProfile.model_validate(raw).service
    assert service.vram_budget_bytes("cuda:0") == 2_000_000_000
    assert (service.max_batch_pairs, service.max_documents_per_request) == (3, 7)
    assert (service.max_query_characters, service.max_document_characters) == (11, 13)
    assert (service.request_timeout_seconds, service.close_timeout_seconds) == (5.5, 7.5)
    assert service.identity.dtype == "bfloat16" and service.manifest_sha256 == "a" * 64


@pytest.mark.parametrize(
    "changes",
    [
        {"manifest_sha256": None},
        {"allow_download": True},
        {"manifest_sha256": "A" * 64},
        {"attention_implementation": "flash_attention_2"},
        {"attention_implementation": None},
        {"resource_probe_timeout_seconds": 0.0},
        {"resource_probe_timeout_seconds": float("nan")},
        {"resource_probe_timeout_seconds": "10"},
        {"snapshot_path": "./models"},
        {"snapshot_path": "../models/x"},
        {"snapshot_path": "/models/x"},
        {"snapshot_path": "C:/models/x"},
        {"snapshot_path": "models/../data"},
        {"cache_path": ".tmp/reranker"},
        {"temp_path": ".cache/reranker"},
        {"request_timeout_seconds": float("inf")},
        {"request_timeout_seconds": 0.0},
        {"load_timeout_seconds": float("nan")},
        {"max_batch_pairs": 0},
        {"max_documents_per_request": 0},
        {"max_query_characters": 0},
        {"max_document_characters": 0},
        {"extra": 1},
    ],
)
def test_invalid_service_values_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        profile_with(**changes)


@pytest.mark.parametrize("key", sorted(RERANKER_REMOVED_KEYS))
def test_a_removed_service_key_is_refused_by_name_without_fallback(key: str) -> None:
    with pytest.raises(ValidationError, match=rf"no longer accepts.*{key}"):
        profile_with(**{key: 1})


def test_the_removed_keys_are_exactly_the_documented_set() -> None:
    assert set(RERANKER_REMOVED_KEYS) == {
        "device_ids",
        "max_ram_bytes",
        "max_vram_bytes_per_worker",
        "gpu_sharing",
        "unload_when_idle",
        "idle_timeout_seconds",
        "api",
        "max_concurrent_requests",
        "max_queue_requests",
    }


def test_the_client_block_is_refused_by_name() -> None:
    raw = raw_profile()
    raw["client"] = {"provider": "managed_local"}
    with pytest.raises(ValidationError, match="no longer accepts client"):
        RerankerProfile.model_validate(raw)


def write_profile(root: Path, text: str) -> Path:
    (root / "configs").mkdir()
    (root / "configs" / "r.yaml").write_text(text, encoding="utf-8")
    return Path("configs/r.yaml")


@pytest.mark.parametrize(
    "text",
    ["", "reranker: {}\nother: 1\n", "reranker: 1\nreranker: 2\n", "reranker: [\n", "- a\n"],
)
def test_bad_profile_files_are_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValueError):
        load_reranker_profile(tmp_path, write_profile(tmp_path, text))


def test_a_profile_outside_configs_is_refused(tmp_path: Path) -> None:
    (tmp_path / "r.yaml").write_text((ROOT / EXAMPLE).read_text(encoding="utf-8"), "utf-8")
    with pytest.raises(ValueError, match="under configs"):
        load_reranker_profile(tmp_path, Path("r.yaml"))
