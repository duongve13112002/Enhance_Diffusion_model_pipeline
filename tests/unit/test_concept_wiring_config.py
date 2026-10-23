"""The concept-wiring profile keys: committed values, overrides, refusals (R3-CONCEPT-WIRING C3).

Decision 315 / CLAUDE.md section 5: every key is a validated profile value, each has a non-default
override that is stored (and, for the stack's keys, reaches the stack), and a missing or invalid
value is refused. The committed profiles keep both blocks null (``mode`` stays off until M5); the
two overlay fragments carry the enabled A0 values.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml
from pydantic import ValidationError

from image_correction import concept_mentions, concept_pool_stack, concept_window_stage, config
from image_correction.concept_retrieval_service import stack_settings
from image_correction.config import (
    KnowledgeConceptRetrievalSettings,
    MergedConceptClientSettings,
    MergedVlmSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
    runtime_settings_profile_payload,
)
from image_correction.paths import ProjectPathError
from tests.support.tracked_configs import tracked_configs
from tests.unit.merged_vlm_service_doubles import CONCEPTS_CLIENT
from tests.unit.test_merged_vlm_config import BASE, COMMITTED

ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_OVERLAY = ROOT / "configs/overlays/concept-retrieval.example.yaml"
CLIENT_OVERLAY = ROOT / "configs/overlays/merged-concepts.example.yaml"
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


def _overlaid(profile: str, overlay: Path) -> dict[str, Any]:
    return _merged(_raw(profile), _raw(overlay))


def _concept_block() -> dict[str, Any]:
    return copy.deepcopy(_raw(KNOWLEDGE_OVERLAY)["knowledge"]["concept_retrieval"])


def _knowledge_payload(**concept_updates: Any) -> dict[str, Any]:
    payload = _overlaid(KNOWLEDGE_PROFILE, KNOWLEDGE_OVERLAY)
    payload["knowledge"]["concept_retrieval"].update(concept_updates)
    return payload


def _knowledge_profiles() -> list[str]:
    found = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        text = path.read_text(encoding="utf-8")
        # Overlay fragments carry no schema_version; they are not profiles.
        if (
            re.search(r"^schema_version:", text, re.M)
            and re.search(r"^knowledge:", text, re.M)
            and re.search(r"^  auto_bundle:", text, re.M)
        ):
            found.append(path.relative_to(ROOT).as_posix())
    return found


KNOWLEDGE_PROFILES = _knowledge_profiles()


# Committed profiles.


def test_the_discovery_finds_the_knowledge_profiles() -> None:
    assert len(KNOWLEDGE_PROFILES) == 13
    assert {"configs/dev.yaml", KNOWLEDGE_PROFILE} <= set(KNOWLEDGE_PROFILES)


@pytest.mark.parametrize("path", KNOWLEDGE_PROFILES)
def test_every_committed_knowledge_profile_declares_the_route_as_null(path: str) -> None:
    raw = _raw(path)

    assert "concept_retrieval" in raw["knowledge"]
    assert raw["knowledge"]["concept_retrieval"] is None


@pytest.mark.parametrize("path", COMMITTED)
def test_every_committed_merged_profile_declares_the_concept_client_as_null(path: str) -> None:
    raw = _raw(path)

    assert "concepts" in raw["merged_vlm"]
    assert raw["merged_vlm"]["concepts"] is None
    assert raw["merged_vlm"]["mode"] == "off"


def test_a_null_block_is_left_out_of_the_digest_payload_and_a_set_one_is_kept() -> None:
    dev = load_runtime_settings("configs/dev.yaml", ROOT).settings
    knowledge = runtime_settings_profile_payload(dev)["knowledge"]
    assert "concept_retrieval" not in knowledge

    enabled = RuntimeSettings.model_validate(_knowledge_payload())
    kept = runtime_settings_profile_payload(enabled)["knowledge"]
    assert kept["concept_retrieval"]["sent_concepts"] == 5

    on = RuntimeSettings.model_validate(_overlaid("configs/dev.yaml", CLIENT_OVERLAY))
    assert on.merged_vlm is not None and on.merged_vlm.concepts is not None
    assert runtime_settings_profile_payload(on)["merged_vlm"]["concepts"]["retrieval_seconds"] == (
        150.0
    )


# The overlay fragments.


def test_the_overlays_are_fragments_not_profiles() -> None:
    for overlay in (KNOWLEDGE_OVERLAY, CLIENT_OVERLAY):
        fragment = _raw(overlay)
        assert "schema_version" not in fragment and "profile" not in fragment


def test_the_knowledge_overlay_validates_on_the_knowledge_service_profile() -> None:
    settings = RuntimeSettings.model_validate(_overlaid(KNOWLEDGE_PROFILE, KNOWLEDGE_OVERLAY))

    assert settings.knowledge is not None
    concept = settings.knowledge.concept_retrieval
    assert concept is not None
    assert concept.sent_concepts == 5 and concept.pool.documents == 75
    assert concept.retrieval_seconds < settings.knowledge.api.request_timeout_seconds
    holders = [
        name
        for name, principal in settings.knowledge.auto_bundle.principals.items()
        if "concepts:retrieve" in principal.scopes
    ]
    assert holders == ["correction_retrieval"]


def test_the_client_overlay_turns_the_merged_step_on_over_the_committed_dev_profile() -> None:
    settings = RuntimeSettings.model_validate(_overlaid("configs/dev.yaml", CLIENT_OVERLAY))

    assert settings.merged_vlm is not None and settings.merged_vlm.mode == "on"
    client = settings.merged_vlm.concepts
    assert client is not None and client.api_key_file == ".secrets/knowledge-correction.api-key"


def test_the_overlay_key_file_is_the_principal_that_holds_the_scope() -> None:
    knowledge = _raw(KNOWLEDGE_OVERLAY)["knowledge"]["auto_bundle"]["principals"]
    holder = next(item for item in knowledge.values() if "concepts:retrieve" in item["scopes"])

    assert _raw(CLIENT_OVERLAY)["merged_vlm"]["concepts"]["api_key_file"] == holder["api_key_file"]


# Route block: values.

OVERRIDES: dict[str, tuple[Any, ...]] = {
    "windows.max_words": ("windows", "max_words", 3),
    "windows.max_unspaced_characters": ("windows", "max_unspaced_characters", 5),
    "windows.max_windows": ("windows", "max_windows", 64),
    "windows.include_whole_prompt": ("windows", "include_whole_prompt", False),
    "windows.negation_scope": ("windows", "negation_scope", "clause"),
    "windows.unaccented_cue_spans": ("windows", "unaccented_cue_spans", "exclude"),
    "windows.uncovered_script_negation": ("windows", "uncovered_script_negation", "exclude"),
    "channels.lexical_input": ("channels", "lexical_input", "windows"),
    "channels.per_channel_limit": ("channels", "per_channel_limit", 25),
    "channels.rrf_k": ("channels", "rrf_k", 30),
    "channels.dense_weight": ("channels", "dense_weight", 0.75),
    "channels.lexical_weight": ("channels", "lexical_weight", 0.25),
    "pool.fused_pool_size": ("pool", "fused_pool_size", 40),
    "pool.flagged_pool_size": ("pool", "flagged_pool_size", 5),
    "pool.whole_prompt_pool_size": ("pool", "whole_prompt_pool_size", 2),
    "pool.restored_pool_size": ("pool", "restored_pool_size", 7),
    "pool.restored_prompt_scoring": ("pool", "restored_prompt_scoring", "original_only"),
    "pool.flagged_check": ("pool", "flagged_check", "none"),
    "pool.whole_check": ("pool", "whole_check", "restored_check_v1"),
    "pool.restored_check": ("pool", "restored_check", "none"),
}
# The stack-bound keys reach ``StackSettings`` unchanged.
STACK_READERS: dict[str, Callable[[Any], Any]] = {
    "windows.max_words": lambda stack: stack.windows.max_words,
    "windows.max_unspaced_characters": lambda stack: stack.windows.max_unspaced_characters,
    "windows.max_windows": lambda stack: stack.windows.max_windows,
    "windows.include_whole_prompt": lambda stack: stack.windows.include_whole_prompt,
    "windows.negation_scope": lambda stack: stack.windows.negation_scope,
    "windows.unaccented_cue_spans": lambda stack: stack.windows.unaccented_cue_spans,
    "windows.uncovered_script_negation": lambda stack: stack.uncovered_script_negation,
    "channels.lexical_input": lambda stack: stack.lexical_input,
    "channels.per_channel_limit": lambda stack: stack.per_channel_limit,
    "channels.rrf_k": lambda stack: stack.rrf_k,
    "channels.dense_weight": lambda stack: stack.channel_weights["dense"],
    "channels.lexical_weight": lambda stack: stack.channel_weights["lexical"],
    "pool.fused_pool_size": lambda stack: stack.fused_pool_size,
    "pool.flagged_pool_size": lambda stack: stack.pool_sizes["flagged_only"],
    "pool.whole_prompt_pool_size": lambda stack: stack.pool_sizes["whole_only"],
    "pool.restored_pool_size": lambda stack: stack.pool_sizes["restored_only"],
    "pool.restored_prompt_scoring": lambda stack: stack.restored_prompt_scoring,
    "pool.flagged_check": lambda stack: stack.added_candidate_checks["flagged_only"],
    "pool.whole_check": lambda stack: stack.added_candidate_checks["whole_only"],
    "pool.restored_check": lambda stack: stack.added_candidate_checks["restored_only"],
}
TOP_OVERRIDES: dict[str, Any] = {
    "sent_concepts": 3,
    "model_pool_profile": "configs/services/concept-models.h200.example.yaml",
    "catalogue_directory": "data/knowledge/other-catalogue",
    "max_prompt_characters": 1_000,
    "retrieval_seconds": 20.0,
    "catalogue_build_seconds": 60.0,
    "max_concurrent_requests": 1,
    "max_queue_requests": 0,
}


def _with(section: str, key: str, value: Any) -> dict[str, Any]:
    block = _concept_block()
    block[section][key] = value
    return block


def test_the_overlay_block_is_the_a0_fit() -> None:
    settings = KnowledgeConceptRetrievalSettings.model_validate(_concept_block())

    assert settings.windows.max_words == 4 and settings.windows.negation_scope == "phrase_v1"
    assert settings.channels.rrf_k == 60 and settings.channels.dense_weight == 1.0
    assert settings.channels.lexical_weight == 0.5
    assert (
        settings.pool.fused_pool_size,
        settings.pool.flagged_pool_size,
        settings.pool.whole_prompt_pool_size,
        settings.pool.restored_pool_size,
    ) == (50, 10, 5, 10)
    assert settings.sent_concepts == 5


@pytest.mark.parametrize("name", sorted(OVERRIDES))
def test_a_non_default_nested_value_is_stored_and_reaches_the_stack(name: str) -> None:
    section, key, value = OVERRIDES[name]
    base = KnowledgeConceptRetrievalSettings.model_validate(_concept_block())

    changed = KnowledgeConceptRetrievalSettings.model_validate(_with(section, key, value))

    assert getattr(getattr(changed, section), key) == value
    before = STACK_READERS[name](
        stack_settings(base, reranker_timeout_seconds=1.0, restorer_timeout_seconds=1.0)
    )
    after = STACK_READERS[name](
        stack_settings(changed, reranker_timeout_seconds=1.0, restorer_timeout_seconds=1.0)
    )
    assert after == value and before != value


def test_every_nested_key_has_an_override_row_and_a_stack_reader() -> None:
    block = _concept_block()
    names = {
        f"{section}.{key}" for section in ("windows", "channels", "pool") for key in block[section]
    }

    assert names == set(OVERRIDES) == set(STACK_READERS)


@pytest.mark.parametrize("key", sorted(TOP_OVERRIDES))
def test_a_non_default_top_level_value_is_stored(key: str) -> None:
    block = _concept_block()
    assert block[key] != TOP_OVERRIDES[key]

    changed = KnowledgeConceptRetrievalSettings.model_validate({**block, key: TOP_OVERRIDES[key]})

    assert getattr(changed, key) == TOP_OVERRIDES[key]
    assert set(TOP_OVERRIDES) | {"windows", "channels", "pool"} == set(block)


def test_sent_concepts_reaches_the_stack() -> None:
    changed = KnowledgeConceptRetrievalSettings.model_validate(
        {**_concept_block(), "sent_concepts": 3}
    )

    stack = stack_settings(changed, reranker_timeout_seconds=1.0, restorer_timeout_seconds=1.0)

    assert stack.sent_concepts == 3


# Route block: refusals.


@pytest.mark.parametrize("key", ["windows", "channels", "pool", *sorted(TOP_OVERRIDES)])
def test_a_missing_top_level_key_is_refused(key: str) -> None:
    block = _concept_block()
    del block[key]

    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        KnowledgeConceptRetrievalSettings.model_validate(block)


@pytest.mark.parametrize("name", sorted(OVERRIDES))
def test_a_missing_nested_key_is_refused(name: str) -> None:
    section, key, _ = OVERRIDES[name]
    block = _concept_block()
    del block[section][key]

    with pytest.raises(ValidationError):
        KnowledgeConceptRetrievalSettings.model_validate(block)


INVALID_NESTED: list[tuple[str, str, Any]] = [
    ("windows", "max_words", 0),
    ("windows", "max_words", True),
    ("windows", "max_unspaced_characters", 0),
    ("windows", "max_windows", 0),
    ("windows", "include_whole_prompt", "yes"),
    ("windows", "negation_scope", "sentence"),
    ("windows", "unaccented_cue_spans", "drop"),
    ("windows", "uncovered_script_negation", "keep"),
    ("channels", "lexical_input", "dense"),
    ("channels", "per_channel_limit", 0),
    ("channels", "rrf_k", 0),
    ("channels", "dense_weight", -0.1),
    ("channels", "dense_weight", float("nan")),
    ("channels", "lexical_weight", float("inf")),
    ("pool", "fused_pool_size", 0),
    ("pool", "flagged_pool_size", -1),
    ("pool", "whole_prompt_pool_size", -1),
    ("pool", "restored_pool_size", -1),
    ("pool", "restored_prompt_scoring", "restored_only"),
    ("pool", "flagged_check", "bogus"),
    # Safety-bound: the structural check reads the original prompt only.
    ("pool", "flagged_check", "structural_check_v1"),
    ("pool", "restored_check", "structural_check_v1"),
]


@pytest.mark.parametrize(("section", "key", "value"), INVALID_NESTED)
def test_an_invalid_nested_value_is_refused(section: str, key: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        KnowledgeConceptRetrievalSettings.model_validate(_with(section, key, value))


def test_both_channel_weights_zero_is_refused() -> None:
    block = _concept_block()
    block["channels"].update(dense_weight=0.0, lexical_weight=0.0)

    with pytest.raises(ValidationError, match="channel weight must be positive"):
        KnowledgeConceptRetrievalSettings.model_validate(block)


INVALID_TOP: list[tuple[str, Any]] = [
    ("sent_concepts", 0),
    ("sent_concepts", True),
    ("sent_concepts", 76),
    ("sent_concepts", 5.0),
    ("model_pool_profile", ""),
    ("model_pool_profile", "/abs/pool.yaml"),
    ("model_pool_profile", "../pool.yaml"),
    ("model_pool_profile", "C:/pool.yaml"),
    ("catalogue_directory", ""),
    ("catalogue_directory", "/abs/catalogue"),
    ("catalogue_directory", "a/../../b"),
    ("catalogue_directory", "D:\\catalogue"),
    ("max_prompt_characters", 0),
    # Protocol-bound: the wire text limit of the route.
    ("max_prompt_characters", 65_537),
    ("retrieval_seconds", 0.0),
    ("retrieval_seconds", -1.0),
    ("retrieval_seconds", float("nan")),
    ("retrieval_seconds", "150"),
    ("catalogue_build_seconds", 0.0),
    ("catalogue_build_seconds", float("inf")),
    ("max_concurrent_requests", 0),
    ("max_queue_requests", -1),
]


@pytest.mark.parametrize(("key", "value"), INVALID_TOP)
def test_an_invalid_top_level_value_is_refused(key: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        KnowledgeConceptRetrievalSettings.model_validate({**_concept_block(), key: value})


def test_an_unknown_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        KnowledgeConceptRetrievalSettings.model_validate({**_concept_block(), "max_calls": 3})


def test_sent_concepts_may_equal_the_pool() -> None:
    block = {**_concept_block(), "sent_concepts": 75}

    assert KnowledgeConceptRetrievalSettings.model_validate(block).sent_concepts == 75


# Route block: cross-field rules.


def test_the_route_needs_the_enabled_service_and_a_scope_holder() -> None:
    RuntimeSettings.model_validate(_knowledge_payload())

    no_holder = _knowledge_payload()
    no_holder["knowledge"]["auto_bundle"]["principals"]["correction_retrieval"]["scopes"] = [
        "auto_bundles:create",
        "auto_bundles:read",
        "auto_bundles:blobs:read",
    ]
    with pytest.raises(ValueError, match="principal holding concepts:retrieve"):
        RuntimeSettings.model_validate(no_holder)

    disabled = _knowledge_payload()
    auto = disabled["knowledge"]["auto_bundle"]
    auto["enabled"] = False
    for principal in auto["principals"].values():
        principal["api_key_file"] = None
    with pytest.raises(ValueError, match="needs the enabled auto_bundle service"):
        RuntimeSettings.model_validate(disabled)


def test_a_scope_holder_without_the_route_is_refused() -> None:
    payload = _knowledge_payload()
    payload["knowledge"]["concept_retrieval"] = None

    with pytest.raises(ValueError, match="holds concepts:retrieve but"):
        RuntimeSettings.model_validate(payload)


def test_the_retrieval_deadline_must_be_below_the_api_deadline() -> None:
    api = _knowledge_payload()["knowledge"]["api"]["request_timeout_seconds"]

    RuntimeSettings.model_validate(_knowledge_payload(retrieval_seconds=api - 0.5))
    for value in (api, api + 1.0):
        with pytest.raises(ValueError, match="below the knowledge API request deadline"):
            RuntimeSettings.model_validate(_knowledge_payload(retrieval_seconds=value))


def test_the_admission_must_fit_the_api_concurrency() -> None:
    api = _knowledge_payload()["knowledge"]["api"]["max_concurrent_requests"]

    RuntimeSettings.model_validate(_knowledge_payload(max_concurrent_requests=api))
    with pytest.raises(ValueError, match="exceeds the knowledge API concurrency"):
        RuntimeSettings.model_validate(_knowledge_payload(max_concurrent_requests=api + 1))


def test_embedding_retries_must_fit_the_concept_retrieval_deadline() -> None:
    payload = _knowledge_payload()
    knowledge = payload["knowledge"]
    timeout = knowledge["embedding"]["request_timeout_seconds"]
    seconds = knowledge["concept_retrieval"]["retrieval_seconds"]
    api = knowledge["api"]["request_timeout_seconds"]
    # Three attempts fit the API deadline but not the tighter route deadline, so the route binds.
    assert 3 * timeout <= api and 3 * timeout > seconds >= 2 * timeout

    knowledge["embedding"]["transport_retries"] = 1
    RuntimeSettings.model_validate(payload)
    knowledge["embedding"]["transport_retries"] = 2
    with pytest.raises(ValueError, match="exceeds the enclosing knowledge deadline"):
        RuntimeSettings.model_validate(payload)
    knowledge["embedding"]["request_timeout_seconds"] = seconds / 3
    RuntimeSettings.model_validate(payload)


def test_the_prompt_character_ceiling_is_the_concept_wire_limit() -> None:
    # protocol-bound: config cannot import the contracts module, so the literal is pinned here.
    from image_correction.concept_retrieval_contracts import MAX_WIRE_TEXT_CHARACTERS

    field = KnowledgeConceptRetrievalSettings.model_fields["max_prompt_characters"]
    ceilings = [item.le for item in field.metadata if hasattr(item, "le")]
    assert ceilings == [MAX_WIRE_TEXT_CHARACTERS]
    block = _concept_block()
    KnowledgeConceptRetrievalSettings.model_validate(
        {**block, "max_prompt_characters": MAX_WIRE_TEXT_CHARACTERS}
    )
    with pytest.raises(ValidationError):
        KnowledgeConceptRetrievalSettings.model_validate(
            {**block, "max_prompt_characters": MAX_WIRE_TEXT_CHARACTERS + 1}
        )


def test_the_prompt_bound_must_fit_the_request_bytes_and_one_embedding_input() -> None:
    bytes_payload = _knowledge_payload(max_prompt_characters=2_000)
    api = bytes_payload["knowledge"]["api"]
    # The transport bound sits above the public payload limits; lower those first.
    api["public_max_payload_bytes"] = 1_024
    api["curation_limits"]["max_conflict_payload_bytes"] = 1_024
    api["max_request_bytes"] = 7_999
    with pytest.raises(ValueError, match="exceeds the API request bound"):
        RuntimeSettings.model_validate(bytes_payload)
    api["max_request_bytes"] = 8_000
    RuntimeSettings.model_validate(bytes_payload)

    embedding_payload = _knowledge_payload(max_prompt_characters=2_000)
    embedding_payload["knowledge"]["embedding"]["max_input_characters"] = 1_999
    with pytest.raises(ValueError, match="exceeds one embedding input"):
        RuntimeSettings.model_validate(embedding_payload)


def test_the_catalogue_directory_must_resolve_under_data(project_tmp: Path) -> None:
    ok = RuntimeSettings.model_validate(_knowledge_payload())
    resolved = resolve_runtime_settings(ok, project_tmp)
    catalogue = resolved.component_paths["knowledge_concept_catalogue"]
    assert resolved.project_paths.root in catalogue.parents
    assert catalogue.name == "concept-catalogue"

    for outside in (".cache/concept-catalogue", "runs/concept-catalogue", "models/catalogue"):
        refused = RuntimeSettings.model_validate(_knowledge_payload(catalogue_directory=outside))
        with pytest.raises(ProjectPathError, match="approved project directory"):
            resolve_runtime_settings(refused, project_tmp)


# Caller block.

CLIENT_OVERRIDES: dict[str, Any] = {
    "base_url": "http://127.0.0.1:9100",
    "allow_remote_endpoint": True,
    "api_key_file": ".secrets/other-concepts.api-key",
    "tls_ca_bundle_file": "tls/ca.pem",
    "connect_timeout_seconds": 1.5,
    "retrieval_seconds": 33.0,
    "max_response_bytes": 4_096,
}


def _client(**updates: Any) -> dict[str, Any]:
    return {**CONCEPTS_CLIENT, **updates}


@pytest.mark.parametrize("key", sorted(CLIENT_OVERRIDES))
def test_a_non_default_client_value_is_stored_and_the_rest_stay(key: str) -> None:
    updates: dict[str, Any] = {key: CLIENT_OVERRIDES[key]}
    if key == "tls_ca_bundle_file":
        # A CA bundle only means something for an https endpoint.
        updates["base_url"] = "https://knowledge.internal.example:8443"
        updates["allow_remote_endpoint"] = True

    block = MergedConceptClientSettings.model_validate(_client(**updates))

    assert getattr(block, key) == updates[key]
    for other in CONCEPTS_CLIENT.keys() - updates.keys():
        assert getattr(block, other) == CONCEPTS_CLIENT[other]


def test_every_client_key_has_an_override_row() -> None:
    assert (
        set(CLIENT_OVERRIDES)
        == set(CONCEPTS_CLIENT)
        == set(MergedConceptClientSettings.model_fields)
    )


@pytest.mark.parametrize("key", sorted(CONCEPTS_CLIENT))
def test_a_missing_client_key_is_refused(key: str) -> None:
    value = {name: item for name, item in CONCEPTS_CLIENT.items() if name != key}

    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        MergedConceptClientSettings.model_validate(value)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("base_url", ""),
        ("base_url", "http://127.0.0.1:8070/"),
        ("base_url", "ftp://127.0.0.1:8070"),
        # A non-loopback host needs the explicit remote switch (and https).
        ("base_url", "http://knowledge.internal.example:8070"),
        ("allow_remote_endpoint", "yes"),
        ("api_key_file", ""),
        ("api_key_file", "knowledge.key"),
        ("api_key_file", ".secrets/a/b.key"),
        ("api_key_file", "../.secrets/x.key"),
        ("api_key_file", "/abs/.secrets/x.key"),
        ("tls_ca_bundle_file", "tls/ca.pem"),
        ("connect_timeout_seconds", 0.0),
        ("connect_timeout_seconds", float("nan")),
        # The connection is part of the retrieval deadline.
        ("connect_timeout_seconds", 21.0),
        ("retrieval_seconds", 0.0),
        ("retrieval_seconds", -2.0),
        ("retrieval_seconds", float("inf")),
        ("retrieval_seconds", "20"),
        ("max_response_bytes", 1_023),
        ("max_response_bytes", True),
    ],
)
def test_an_invalid_client_value_is_refused(key: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        MergedConceptClientSettings.model_validate(_client(**{key: value}))


def test_the_client_refuses_an_unknown_key() -> None:
    with pytest.raises(ValidationError):
        MergedConceptClientSettings.model_validate(_client(retries=2))


def test_the_client_block_exactly_when_mode_is_on() -> None:
    on = MergedVlmSettings.model_validate({**BASE, "mode": "on", "concepts": CONCEPTS_CLIENT})
    assert on.concepts is not None

    with pytest.raises(ValidationError, match="required when mode is on"):
        MergedVlmSettings.model_validate({**BASE, "mode": "on", "concepts": None})
    with pytest.raises(ValidationError, match="required when mode is on"):
        MergedVlmSettings.model_validate({**BASE, "mode": "on"})
    with pytest.raises(ValidationError, match="must be null when it is off"):
        MergedVlmSettings.model_validate({**BASE, "concepts": CONCEPTS_CLIENT})
    assert MergedVlmSettings.model_validate({**BASE, "concepts": None}).concepts is None


# Deadlines.


def _dev_on(retrieval_seconds: float, **merged: Any) -> dict[str, Any]:
    payload = _overlaid("configs/dev.yaml", CLIENT_OVERLAY)
    payload["merged_vlm"]["concepts"]["retrieval_seconds"] = retrieval_seconds
    payload["merged_vlm"].update(merged)
    return payload


def test_the_retrieval_deadline_and_the_stage_budget_fit_the_pipeline_planning_deadline() -> None:
    base = _raw("configs/dev.yaml")
    planning = float(base["generation_pipeline"]["deadlines"]["planning_seconds"])
    cleanup = float(base["requirement_planner"]["cleanup_timeout_seconds"])
    stage = 1 * 60.0 + 30.0 + cleanup
    exact = planning - stage

    RuntimeSettings.model_validate(_dev_on(exact))
    with pytest.raises(ValueError, match=r"generation_pipeline\.deadlines\.planning_seconds"):
        RuntimeSettings.model_validate(_dev_on(exact + 0.5))


def test_the_retrieval_deadline_is_bound_by_the_correction_planning_deadline_too() -> None:
    payload = _dev_on(20.0)
    payload["generation_pipeline"]["deadlines"].update(planning_seconds=1_500, job_seconds=14_400)
    ceiling = float(payload["correction"]["service"]["planning_timeout_seconds"])
    stage = 60.0 + 30.0 + float(payload["requirement_planner"]["cleanup_timeout_seconds"])
    payload["merged_vlm"]["concepts"]["retrieval_seconds"] = ceiling - stage

    RuntimeSettings.model_validate(payload)
    payload["merged_vlm"]["concepts"]["retrieval_seconds"] = ceiling - stage + 0.5
    with pytest.raises(ValueError, match=r"correction\.service\.planning_timeout_seconds"):
        RuntimeSettings.model_validate(payload)


# R3-CONCEPT-BUDGET: the concept sub-budget summed with the merged stage, on real profile files.

H200_CLIENT_OVERLAY = ROOT / "configs/overlays/merged-concepts.h200.example.yaml"
H200_KNOWLEDGE_OVERLAY = ROOT / "configs/overlays/concept-retrieval.h200.example.yaml"
H200_POOL = Path("configs/services/concept-models.h200.example.yaml")

# (profile, caller overlay, retrieval seconds, stage seconds, planning deadline, edit deadline)
BUDGETS = [
    pytest.param(
        "configs/linux-h200.yaml",
        H200_CLIENT_OVERLAY,
        20.0,
        1 * 6.0 + 9.0 + 25.0,
        120.0,
        600.0,
        id="h200",
    ),
    pytest.param(
        "configs/dev.yaml",
        CLIENT_OVERLAY,
        150.0,
        1 * 60.0 + 30.0 + 25.0,
        300.0,
        720.0,
        id="8gb",
    ),
]


@pytest.mark.parametrize(("profile", "overlay", "retrieval", "stage", "planning", "edit"), BUDGETS)
def test_the_committed_sum_of_retrieval_and_stage_fits_both_planning_deadlines(
    profile: str, overlay: Path, retrieval: float, stage: float, planning: float, edit: float
) -> None:
    raw = _raw(profile)
    merged = raw["merged_vlm"]
    assert (
        merged["local_attempts"] * merged["local_timeout_seconds"]
        + merged["escalation_timeout_seconds"]
        + raw["requirement_planner"]["cleanup_timeout_seconds"]
        == stage
    )
    assert raw["generation_pipeline"]["deadlines"]["planning_seconds"] == planning
    assert raw["correction"]["service"]["planning_timeout_seconds"] == edit
    assert _raw(overlay)["merged_vlm"]["concepts"]["retrieval_seconds"] == retrieval

    settings = RuntimeSettings.model_validate(_overlaid(profile, overlay))

    assert settings.merged_vlm is not None and settings.merged_vlm.concepts is not None
    assert settings.merged_vlm.concepts.retrieval_seconds == retrieval
    assert retrieval + stage <= planning and retrieval + stage <= edit
    # The slack the table in tasks/R3_CONCEPT_BUDGET_TASK.md states.
    assert (
        planning - (retrieval + stage)
        == {"h200": 60.0, "8gb": 35.0}["h200" if "h200" in profile else "8gb"]
    )


def test_the_h200_sum_equals_the_hard_limit_and_exceeds_the_target_by_design() -> None:
    """The caps are failure deadlines: 20.0 + 40.0 = 60.0 s, the R-261 hard limit with no margin."""

    retrieval = _raw(H200_CLIENT_OVERLAY)["merged_vlm"]["concepts"]["retrieval_seconds"]
    stage = _raw("configs/linux-h200.yaml")["merged_vlm"]
    total = (
        retrieval
        + stage["local_attempts"] * stage["local_timeout_seconds"]
        + stage["escalation_timeout_seconds"]
        + _raw("configs/linux-h200.yaml")["requirement_planner"]["cleanup_timeout_seconds"]
    )
    assert total == 60.0 and total > 40.0


def test_the_8gb_caller_overlay_is_refused_on_the_h200_profile() -> None:
    payload = _overlaid("configs/linux-h200.yaml", CLIENT_OVERLAY)

    with pytest.raises(ValueError, match=r"generation_pipeline\.deadlines\.planning_seconds"):
        RuntimeSettings.model_validate(payload)


def test_the_h200_caller_overlay_fits_to_the_second_and_one_more_is_refused() -> None:
    payload = _overlaid("configs/linux-h200.yaml", H200_CLIENT_OVERLAY)
    payload["merged_vlm"]["concepts"]["retrieval_seconds"] = 80.0  # 80.0 + 40.0 = 120 exactly
    RuntimeSettings.model_validate(payload)
    payload["merged_vlm"]["concepts"]["retrieval_seconds"] = 80.5
    with pytest.raises(ValueError, match=r"generation_pipeline\.deadlines\.planning_seconds"):
        RuntimeSettings.model_validate(payload)


def test_the_h200_knowledge_overlay_sits_one_second_below_the_caller_and_loads_the_warm_pool() -> (
    None
):
    from image_correction.concept_model_pool import load_concept_model_pool

    settings = RuntimeSettings.model_validate(_overlaid(KNOWLEDGE_PROFILE, H200_KNOWLEDGE_OVERLAY))
    assert settings.knowledge is not None and settings.knowledge.concept_retrieval is not None
    concept = settings.knowledge.concept_retrieval
    caller = _raw(H200_CLIENT_OVERLAY)["merged_vlm"]["concepts"]["retrieval_seconds"]
    assert concept.retrieval_seconds == caller - 1.0
    assert concept.retrieval_seconds < settings.knowledge.api.request_timeout_seconds
    assert concept.model_pool_profile == str(H200_POOL).replace("\\", "/")
    pool, _ = load_concept_model_pool(ROOT, H200_POOL)
    assert pool.warm and pool.idle_grace_seconds == 900.0
    # The 8 GB service overlay names the on-demand pool instead.
    assert _raw(KNOWLEDGE_OVERLAY)["knowledge"]["concept_retrieval"]["model_pool_profile"].endswith(
        "concept-models.dev-8gb.example.yaml"
    )


def test_the_h200_overlays_are_fragments_that_agree_on_the_scope_and_key() -> None:
    for overlay in (H200_CLIENT_OVERLAY, H200_KNOWLEDGE_OVERLAY):
        fragment = _raw(overlay)
        assert "schema_version" not in fragment and "profile" not in fragment
    principals = _raw(H200_KNOWLEDGE_OVERLAY)["knowledge"]["auto_bundle"]["principals"]
    holder = next(item for item in principals.values() if "concepts:retrieve" in item["scopes"])
    assert (
        _raw(H200_CLIENT_OVERLAY)["merged_vlm"]["concepts"]["api_key_file"]
        == holder["api_key_file"]
    )


# Vocabulary drift.


def test_the_config_vocabularies_equal_the_stack_vocabularies() -> None:
    assert set(get_args(config.ConceptNegationScope)) == set(
        get_args(concept_mentions.NegationScope)
    )
    assert set(get_args(config.ConceptCueSpans)) == set(
        get_args(concept_mentions.UnaccentedCueSpans)
    )
    assert set(get_args(config.ConceptCueSpans)) == set(
        get_args(concept_mentions.UncoveredScriptNegation)
    )
    assert set(get_args(config.ConceptLexicalInput)) == set(concept_window_stage.LEXICAL_INPUTS)
    assert set(get_args(config.ConceptRestoredScoring)) == set(
        concept_pool_stack.RESTORED_PROMPT_SCORING
    )
    assert set(get_args(config.ConceptAddedCheck)) == set(concept_pool_stack.CHECK_NAMES)


def test_the_config_refuses_the_structural_check_exactly_where_the_stack_does() -> None:
    origins = {
        "flagged_check": "flagged_only",
        "whole_check": "whole_only",
        "restored_check": "restored_only",
    }
    for name, origin in origins.items():
        block = _with("pool", name, "structural_check_v1")
        stack_refuses = origin not in concept_pool_stack.STRUCTURAL_ORIGINS
        if stack_refuses:
            with pytest.raises(ValidationError):
                KnowledgeConceptRetrievalSettings.model_validate(block)
            with pytest.raises(ValueError):
                concept_pool_stack.validate_added_check(origin, "structural_check_v1")
        else:
            KnowledgeConceptRetrievalSettings.model_validate(block)
            assert concept_pool_stack.validate_added_check(origin, "structural_check_v1")
