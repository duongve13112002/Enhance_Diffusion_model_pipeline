"""The concept-pool profile block: null, overlay values, overrides, refusals (R3-ROUTE-A W1).

Decision 315 / CLAUDE.md section 5: every value is a validated profile value, each has a non-default
override that is stored, and a missing or invalid value is refused. The committed profiles keep the
route null, so their dumps and digests are those of the profiles before the route existed; the
experimental overlay carries the measured values.
"""

from __future__ import annotations

import copy
import math
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.concept_retrieval_contracts import MAX_WIRE_TEXT_CHARACTERS
from image_correction.config import (
    KNOWLEDGE_AUTO_BUNDLE_SCOPES,
    KnowledgeConceptPoolSettings,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_profile_payload,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "configs/overlays/concept-pool-route-a.example.yaml"
RETRIEVAL_OVERLAY = ROOT / "configs/overlays/concept-retrieval.example.yaml"
KNOWLEDGE_PROFILE = "configs/services/knowledge.example.yaml"


def _merged(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, item in overlay.items():
        if isinstance(item, dict) and isinstance(result.get(key), dict):
            result[key] = _merged(result[key], item)
        else:
            result[key] = copy.deepcopy(item)
    return result


def _raw(path: str | Path) -> dict[str, Any]:
    target = path if isinstance(path, Path) else ROOT / path
    loaded = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _block() -> dict[str, Any]:
    return copy.deepcopy(_raw(OVERLAY)["knowledge"]["concept_pool"])


def _payload(**updates: Any) -> dict[str, Any]:
    payload = _merged(_raw(KNOWLEDGE_PROFILE), _raw(OVERLAY))
    payload["knowledge"]["concept_pool"].update(updates)
    return payload


def _knowledge_profiles() -> list[str]:
    found = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        text = path.read_text(encoding="utf-8")
        if (
            re.search(r"^schema_version:", text, re.M)
            and re.search(r"^knowledge:", text, re.M)
            and re.search(r"^  auto_bundle:", text, re.M)
        ):
            found.append(path.relative_to(ROOT).as_posix())
    return found


KNOWLEDGE_PROFILES = _knowledge_profiles()

# Every key with a stored non-default value, and one value the key refuses.
OVERRIDES: dict[str, Any] = {
    "k": 3,
    "t": 0.5,
    "restoration": False,
    "restored_prompt_scoring": "original_only",
    "description_max_characters": 120,
    "model_pool_profile": None,
    "max_prompt_characters": 1_000,
    "pool_seconds": 20.0,
    "catalogue_build_seconds": 60.0,
    "catalogue_build_retries": 0,
    "catalogue_build_retry_delay_seconds": 2.5,
    "max_concurrent_requests": 1,
    "max_queue_requests": 0,
    "binding_ttl_seconds": 30.0,
    "binding_max_entries": 8,
    "restorer_priming_timeout_seconds": 45.0,
}
INVALID: list[tuple[str, Any]] = [
    ("k", 0),
    ("k", True),
    ("k", 1.0),
    ("t", 1.5),
    ("t", -1.5),
    ("t", float("nan")),
    ("t", float("inf")),
    ("t", "0.35"),
    ("restoration", "yes"),
    ("restored_prompt_scoring", "restored_only"),
    ("restored_prompt_scoring", None),
    ("description_max_characters", 0),
    ("description_max_characters", True),
    ("model_pool_profile", ""),
    ("model_pool_profile", "/abs/pool.yaml"),
    ("model_pool_profile", "../pool.yaml"),
    ("model_pool_profile", "C:/pool.yaml"),
    ("max_prompt_characters", 0),
    ("max_prompt_characters", MAX_WIRE_TEXT_CHARACTERS + 1),
    ("pool_seconds", 0.0),
    ("pool_seconds", -1.0),
    ("pool_seconds", float("nan")),
    ("pool_seconds", "60"),
    ("catalogue_build_seconds", 0.0),
    ("catalogue_build_seconds", float("inf")),
    ("catalogue_build_retries", -1),
    ("catalogue_build_retries", True),
    ("catalogue_build_retries", 1.0),
    ("catalogue_build_retries", None),
    ("catalogue_build_retry_delay_seconds", 0.0),
    ("catalogue_build_retry_delay_seconds", -1.0),
    ("catalogue_build_retry_delay_seconds", float("nan")),
    ("catalogue_build_retry_delay_seconds", float("inf")),
    ("catalogue_build_retry_delay_seconds", "30"),
    ("catalogue_build_retry_delay_seconds", None),
    ("max_concurrent_requests", 0),
    ("max_queue_requests", -1),
    ("binding_ttl_seconds", 0.0),
    ("binding_ttl_seconds", float("inf")),
    ("binding_max_entries", 0),
    ("binding_max_entries", True),
    ("restorer_priming_timeout_seconds", 0.0),
    ("restorer_priming_timeout_seconds", -1.0),
    ("restorer_priming_timeout_seconds", math.nan),
    ("restorer_priming_timeout_seconds", math.inf),
    ("restorer_priming_timeout_seconds", True),
    ("restorer_priming_timeout_seconds", "45"),
]


def test_the_discovery_finds_the_knowledge_profiles() -> None:
    assert len(KNOWLEDGE_PROFILES) == 13


@pytest.mark.parametrize("path", KNOWLEDGE_PROFILES)
def test_every_committed_knowledge_profile_declares_the_pool_as_null(path: str) -> None:
    raw = _raw(path)

    assert "concept_pool" in raw["knowledge"]
    assert raw["knowledge"]["concept_pool"] is None


@pytest.mark.parametrize("path", KNOWLEDGE_PROFILES)
def test_every_committed_knowledge_profile_loads_and_dumps_without_the_pool(path: str) -> None:
    settings = load_runtime_settings(path, ROOT).settings

    assert settings.knowledge is not None and settings.knowledge.concept_pool is None
    assert "concept_pool" not in runtime_settings_profile_payload(settings)["knowledge"]


def test_a_set_block_is_kept_in_the_digest_payload() -> None:
    enabled = RuntimeSettings.model_validate(_payload())

    kept = runtime_settings_profile_payload(enabled)["knowledge"]["concept_pool"]
    assert kept["k"] == 1 and kept["t"] == 0.35


def test_the_overlay_is_a_fragment_with_the_measured_values() -> None:
    fragment = _raw(OVERLAY)
    assert "schema_version" not in fragment and "profile" not in fragment

    settings = KnowledgeConceptPoolSettings.model_validate(_block())

    assert (settings.k, settings.t, settings.restoration) == (1, 0.35, True)
    assert settings.restored_prompt_scoring == "max_of_original_and_restored"
    assert settings.description_max_characters == 300


def test_the_overlay_validates_on_the_knowledge_service_profile() -> None:
    settings = RuntimeSettings.model_validate(_payload())

    assert settings.knowledge is not None and settings.knowledge.concept_pool is not None
    pool = settings.knowledge.concept_pool
    assert pool.pool_seconds < settings.knowledge.api.request_timeout_seconds
    principals = settings.knowledge.auto_bundle.principals
    holders = [name for name, item in principals.items() if "concepts:pool" in item.scopes]
    assert holders and all("auto_bundles:create" in principals[name].scopes for name in holders)


def test_the_overlay_pool_profile_is_the_one_the_retrieval_overlay_names() -> None:
    assert (
        _raw(OVERLAY)["knowledge"]["concept_pool"]["model_pool_profile"]
        == _raw(RETRIEVAL_OVERLAY)["knowledge"]["concept_retrieval"]["model_pool_profile"]
    )


def test_the_scope_is_a_known_auto_bundle_scope() -> None:
    assert "concepts:pool" in KNOWLEDGE_AUTO_BUNDLE_SCOPES


def test_every_key_has_an_override_row() -> None:
    assert set(OVERRIDES) == set(_block()) == set(KnowledgeConceptPoolSettings.model_fields)


@pytest.mark.parametrize("key", sorted(OVERRIDES))
def test_a_non_default_value_is_stored(key: str) -> None:
    block = _block()
    assert block[key] != OVERRIDES[key]
    updates = {key: OVERRIDES[key]}
    if key == "restoration":
        updates["model_pool_profile"] = None
    if key == "model_pool_profile":
        updates["restoration"] = False
    if updates.get("restoration") is False:
        updates["restored_prompt_scoring"] = None

    changed = KnowledgeConceptPoolSettings.model_validate({**block, **updates})

    for name, value in updates.items():
        assert getattr(changed, name) == value


@pytest.mark.parametrize("key", sorted(OVERRIDES))
def test_a_missing_key_is_refused(key: str) -> None:
    block = _block()
    del block[key]

    message = (
        "restored_prompt_scoring is required"
        if key == "restored_prompt_scoring"
        else "declare every setting explicitly"
    )
    with pytest.raises(ValidationError, match=message):
        KnowledgeConceptPoolSettings.model_validate(block)


@pytest.mark.parametrize(("key", "value"), INVALID)
def test_an_invalid_value_is_refused(key: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        KnowledgeConceptPoolSettings.model_validate({**_block(), key: value})


def test_an_unknown_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        KnowledgeConceptPoolSettings.model_validate({**_block(), "max_calls": 3})


def test_the_restorer_profile_is_set_exactly_when_restoration_is_on() -> None:
    block = _block()
    with pytest.raises(ValidationError, match="set exactly when restoration is on"):
        KnowledgeConceptPoolSettings.model_validate({**block, "model_pool_profile": None})
    block.pop("restored_prompt_scoring")
    with pytest.raises(ValidationError, match="set exactly when restoration is on"):
        KnowledgeConceptPoolSettings.model_validate({**block, "restoration": False})
    off = KnowledgeConceptPoolSettings.model_validate(
        {**block, "restoration": False, "model_pool_profile": None}
    )
    assert off.model_pool_profile is None
    assert off.restored_prompt_scoring is None


def test_a_priming_deadline_needs_a_restorer_and_every_committed_overlay_keeps_it_off() -> None:
    block = {**_block(), "restoration": False, "model_pool_profile": None}
    block.pop("restored_prompt_scoring")
    with pytest.raises(ValidationError, match="needs restoration on"):
        KnowledgeConceptPoolSettings.model_validate(
            {**block, "restorer_priming_timeout_seconds": 45.0}
        )
    for name in ("concept-pool-route-a.example", "demo-8gb-edit-flow", "demo-8gb-generation-flow"):
        committed = _raw(f"configs/overlays/{name}.yaml")["knowledge"]["concept_pool"]
        assert committed["restorer_priming_timeout_seconds"] is None


def test_the_prompt_ceiling_is_the_pool_wire_limit() -> None:
    # protocol-bound: config cannot import the contracts module, so the literal is pinned here.
    field = KnowledgeConceptPoolSettings.model_fields["max_prompt_characters"]
    assert [item.le for item in field.metadata if hasattr(item, "le")] == [MAX_WIRE_TEXT_CHARACTERS]
    KnowledgeConceptPoolSettings.model_validate(
        {**_block(), "max_prompt_characters": MAX_WIRE_TEXT_CHARACTERS}
    )


def test_a_profile_with_the_route_on_and_a_missing_field_is_refused() -> None:
    payload = _payload()
    del payload["knowledge"]["concept_pool"]["t"]

    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


# Cross-field rules.


def test_the_route_needs_the_enabled_service_and_a_scope_holder() -> None:
    RuntimeSettings.model_validate(_payload())

    no_holder = _payload()
    for principal in no_holder["knowledge"]["auto_bundle"]["principals"].values():
        principal["scopes"] = [item for item in principal["scopes"] if item != "concepts:pool"]
    with pytest.raises(ValueError, match="principal holding concepts:pool"):
        RuntimeSettings.model_validate(no_holder)

    disabled = _payload()
    auto = disabled["knowledge"]["auto_bundle"]
    auto["enabled"] = False
    for principal in auto["principals"].values():
        principal["api_key_file"] = None
    with pytest.raises(ValueError, match="needs the enabled auto_bundle service"):
        RuntimeSettings.model_validate(disabled)


def test_a_scope_holder_without_the_route_is_refused() -> None:
    payload = _payload()
    payload["knowledge"]["concept_pool"] = None

    with pytest.raises(ValueError, match="holds concepts:pool but"):
        RuntimeSettings.model_validate(payload)


def test_a_pool_holder_must_hold_the_freeze_scope() -> None:
    payload = _payload()
    holder = next(
        item
        for item in payload["knowledge"]["auto_bundle"]["principals"].values()
        if "concepts:pool" in item["scopes"]
    )
    holder["scopes"] = [item for item in holder["scopes"] if item != "auto_bundles:create"]

    with pytest.raises(ValueError, match="must hold auto_bundles:create"):
        RuntimeSettings.model_validate(payload)


def test_the_pool_deadline_must_be_below_the_api_deadline() -> None:
    api = _payload()["knowledge"]["api"]["request_timeout_seconds"]

    RuntimeSettings.model_validate(_payload(pool_seconds=api - 0.5))
    for value in (api, api + 1.0):
        with pytest.raises(ValueError, match="below the knowledge API request deadline"):
            RuntimeSettings.model_validate(_payload(pool_seconds=value))


def test_the_admission_must_fit_the_api_concurrency() -> None:
    api = _payload()["knowledge"]["api"]["max_concurrent_requests"]

    RuntimeSettings.model_validate(_payload(max_concurrent_requests=api))
    with pytest.raises(ValueError, match="exceeds the knowledge API concurrency"):
        RuntimeSettings.model_validate(_payload(max_concurrent_requests=api + 1))


def test_the_prompt_bound_must_fit_the_request_bytes_and_one_embedding_input() -> None:
    bytes_payload = _payload(max_prompt_characters=2_000)
    api = bytes_payload["knowledge"]["api"]
    api["public_max_payload_bytes"] = 1_024
    api["curation_limits"]["max_conflict_payload_bytes"] = 1_024
    api["max_request_bytes"] = 7_999
    with pytest.raises(ValueError, match="exceeds the API request bound"):
        RuntimeSettings.model_validate(bytes_payload)
    api["max_request_bytes"] = 8_000
    RuntimeSettings.model_validate(bytes_payload)

    embedding_payload = _payload(max_prompt_characters=2_000)
    embedding_payload["knowledge"]["embedding"]["max_input_characters"] = 1_999
    with pytest.raises(ValueError, match="exceeds one embedding input"):
        RuntimeSettings.model_validate(embedding_payload)

    index_payload = _payload(max_prompt_characters=2_000)
    index_payload["knowledge"]["index"]["max_query_characters"] = 1_999
    with pytest.raises(ValueError, match="exceeds the index query bound"):
        RuntimeSettings.model_validate(index_payload)


@pytest.mark.parametrize("key", ["max_batch_inputs", "max_total_characters"])
def test_the_two_query_mode_requires_one_embedding_batch(key: str) -> None:
    payload = _payload()
    knowledge = payload["knowledge"]
    embedding = knowledge["embedding"]
    if key == "max_batch_inputs":
        embedding[key] = 1
        knowledge["auto_bundle"]["max_keywords"] = 1
    else:
        embedding[key] = (
            embedding["max_input_characters"]
            + knowledge["concept_pool"]["max_prompt_characters"]
            - 1
        )
        knowledge["auto_bundle"]["max_keywords"] = 1

    with pytest.raises(ValueError, match="must fit one embedding batch"):
        RuntimeSettings.model_validate(payload)

    knowledge["concept_pool"]["restored_prompt_scoring"] = "original_only"
    RuntimeSettings.model_validate(payload)


def test_the_two_routes_share_one_model_pool_profile() -> None:
    both = _merged(
        _payload(),
        {
            "knowledge": {
                "concept_retrieval": _raw(RETRIEVAL_OVERLAY)["knowledge"]["concept_retrieval"]
            }
        },
    )
    both["knowledge"]["auto_bundle"]["principals"]["correction_retrieval"]["scopes"].append(
        "concepts:retrieve"
    )
    RuntimeSettings.model_validate(both)

    both["knowledge"]["concept_pool"]["model_pool_profile"] = (
        "configs/services/concept-models.h200.example.yaml"
    )
    with pytest.raises(ValueError, match="share one model pool profile"):
        RuntimeSettings.model_validate(both)


def test_embedding_retries_must_fit_the_pool_deadline() -> None:
    payload = _payload()
    knowledge = payload["knowledge"]
    timeout = knowledge["embedding"]["request_timeout_seconds"]
    knowledge["concept_pool"]["pool_seconds"] = 2 * timeout + 0.5
    knowledge["embedding"]["transport_retries"] = 1
    RuntimeSettings.model_validate(payload)
    knowledge["embedding"]["transport_retries"] = 2
    with pytest.raises(ValueError, match="exceeds the enclosing knowledge deadline"):
        RuntimeSettings.model_validate(payload)
