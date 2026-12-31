"""GEN-RETRIEVAL configuration: principals, generation retrieval and client settings.

Every new setting is validated, appears in the tracked profiles, and has a non-default
override test and a refusal test (R-219, R-225, R-227, R-232). Profiles are loaded
through the real loader; all keys named here are paths only, never key contents.
"""

from __future__ import annotations

import copy
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    KNOWLEDGE_SERVICE_PRINCIPAL_IDS,
    GenerationPipelineSettings,
    GenerationRetrievalKnowledgeSettings,
    GenerationRetrievalSettings,
    KnowledgeAutoBundleSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from tests.support.generation_polarity import with_edit_judge, with_generation_admission
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import QWEN4_LMF691_OVERLAY
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_auto_reference_config import _client, _references
from tests.unit.test_generation_retrieval import (
    KNOWLEDGE,
    REFERENCE_VERIFICATION,
    SECOND_LOOK_OFF,
    UNTRUSTED_LEDGER,
    retrieval_settings,
)

ALL_SCOPES = ["auto_bundles:create", "auto_bundles:read", "auto_bundles:blobs:read"]
ROOT = Path(__file__).resolve().parents[2]
PROFILES_WITH_KNOWLEDGE = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/external-knowledge.example.yaml",
    "configs/services/knowledge.example.yaml",
)


def _auto(**updates: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "enabled": False,
        "min_dense_cosine": 0.75,
        "per_keyword_max_references": 2,
        "max_keywords": 8,
        "max_age_seconds": 3600,
        "min_rights_validity_seconds": 3600,
        "deadline_margin_seconds": 600,
        "principals": {
            "correction_retrieval": {"api_key_file": None, "scopes": ALL_SCOPES},
            "generation_retrieval": {"api_key_file": None, "scopes": ALL_SCOPES},
        },
        "blobs": {"max_blob_bytes": 4096, "allowed_media_types": ["image/png"]},
    }
    values.update(updates)
    return values


def _enabled(correction: str | None, generation: str | None) -> dict[str, Any]:
    return _auto(
        enabled=True,
        principals={
            "correction_retrieval": {"api_key_file": correction, "scopes": ALL_SCOPES},
            "generation_retrieval": {"api_key_file": generation, "scopes": ALL_SCOPES},
        },
    )


def test_the_protocol_principals_are_exactly_correction_and_generation() -> None:
    assert KNOWLEDGE_SERVICE_PRINCIPAL_IDS == ("correction_retrieval", "generation_retrieval")


def test_each_principal_keeps_its_own_key_and_a_non_default_scope_set() -> None:
    settings = KnowledgeAutoBundleSettings.model_validate(
        _auto(
            enabled=True,
            principals={
                "correction_retrieval": {
                    "api_key_file": ".secrets/correction-retrieval.key",
                    "scopes": ALL_SCOPES,
                },
                "generation_retrieval": {
                    "api_key_file": ".secrets/generation-retrieval.key",
                    "scopes": ["auto_bundles:create", "auto_bundles:read"],
                },
            },
        )
    )
    generation = settings.principals["generation_retrieval"]
    assert generation.api_key_file == ".secrets/generation-retrieval.key"
    assert generation.scopes == ("auto_bundles:create", "auto_bundles:read")
    assert settings.principals["correction_retrieval"].scopes == tuple(ALL_SCOPES)


def test_the_generation_principal_is_optional_and_correction_is_required() -> None:
    only_correction = _auto(
        principals={"correction_retrieval": {"api_key_file": None, "scopes": ALL_SCOPES}}
    )
    assert set(KnowledgeAutoBundleSettings.model_validate(only_correction).principals) == {
        "correction_retrieval"
    }
    only_generation = _auto(
        principals={"generation_retrieval": {"api_key_file": None, "scopes": ALL_SCOPES}}
    )
    with pytest.raises(ValidationError, match="must declare correction_retrieval"):
        KnowledgeAutoBundleSettings.model_validate(only_generation)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"service_principal": {"api_key_file": None, "scopes": ALL_SCOPES}}, "was replaced by"),
        (
            {
                "principals": {
                    "correction_retrieval": {"api_key_file": None, "scopes": ALL_SCOPES},
                    "someone_else": {"api_key_file": None, "scopes": ALL_SCOPES},
                }
            },
            "not a protocol principal",
        ),
        (
            {
                "principals": {
                    "correction_retrieval": {"api_key_file": None, "scopes": ["curator:write"]}
                }
            },
            "not a protocol scope",
        ),
        (
            {
                "principals": {
                    "correction_retrieval": {
                        "api_key_file": None,
                        "scopes": ["auto_bundles:read", "auto_bundles:read"],
                    }
                }
            },
            "must be unique",
        ),
        (
            {"principals": {"correction_retrieval": {"api_key_file": None, "scopes": []}}},
            "at least 1 item",
        ),
        (
            {"principals": {"correction_retrieval": {"api_key_file": None}}},
            "declare every setting",
        ),
        (
            {
                "principals": {
                    "correction_retrieval": {"api_key_file": "../x.key", "scopes": ALL_SCOPES}
                }
            },
            "direct",
        ),
        (
            {
                "principals": {
                    "generation_retrieval": {
                        "api_key_file": ".secrets/a/b.key",
                        "scopes": ALL_SCOPES,
                    },
                    "correction_retrieval": {"api_key_file": None, "scopes": ALL_SCOPES},
                }
            },
            "direct",
        ),
    ],
)
def test_principals_refuse_unsafe_shapes(updates: dict[str, Any], message: str) -> None:
    values = _auto()
    if "principals" in updates or "service_principal" in updates:
        values.pop("principals")
    values.update(updates)
    with pytest.raises(ValidationError, match=message):
        KnowledgeAutoBundleSettings.model_validate(values)


def test_an_enabled_route_needs_every_declared_principal_key_and_a_disabled_one_none() -> None:
    with pytest.raises(ValidationError, match="requires a service key file"):
        KnowledgeAutoBundleSettings.model_validate(_enabled(".secrets/c.key", None))
    with pytest.raises(ValidationError, match="requires a service key file"):
        KnowledgeAutoBundleSettings.model_validate(_enabled(None, ".secrets/g.key"))
    with pytest.raises(ValidationError, match="cannot claim a service key"):
        KnowledgeAutoBundleSettings.model_validate(
            _auto(
                principals={
                    "correction_retrieval": {"api_key_file": None, "scopes": ALL_SCOPES},
                    "generation_retrieval": {
                        "api_key_file": ".secrets/g.key",
                        "scopes": ALL_SCOPES,
                    },
                }
            )
        )
    assert KnowledgeAutoBundleSettings.model_validate(_enabled(".secrets/c.key", ".secrets/g.key"))


# A backslash separates path parts only on Windows; on POSIX ``.secrets\c.key`` is a single
# part, so the direct-child rule refuses it before the duplicate check can run.
_BACKSLASH_REFUSAL = "cannot share one key file" if os.name == "nt" else "direct child of .secrets"


@pytest.mark.parametrize(
    ("second", "message"),
    [
        (".secrets/c.key", "cannot share one key file"),
        ("./.secrets/c.key", "cannot share one key file"),
        (".secrets/C.KEY", "cannot share one key file"),
        (".secrets\\c.key", _BACKSLASH_REFUSAL),
    ],
)
def test_two_principals_cannot_share_one_key_file(second: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        KnowledgeAutoBundleSettings.model_validate(_enabled(".secrets/c.key", second))


# GenerationRetrievalSettings: every field, override and refusal.


def test_a_non_default_value_of_every_field_flows_through() -> None:
    settings = retrieval_settings(
        max_keywords=7,
        per_keyword_max_references=3,
        total_reference_limit=11,
        keyword_source="original_plus_caller_enhanced",
        enhanced_keyword_budget_calls=2,
        pre_check="reference_audit_text",
    )
    assert (
        settings.mode,
        settings.max_keywords,
        settings.per_keyword_max_references,
        settings.total_reference_limit,
        settings.keyword_source,
        settings.enhanced_keyword_budget_calls,
        settings.pre_check,
    ) == (
        "auto",
        7,
        3,
        11,
        "original_plus_caller_enhanced",
        2,
        "reference_audit_text",
    )
    assert settings.knowledge is not None
    assert settings.knowledge.api_key_file == ".secrets/generation-retrieval.key"


def _off(**updates: Any) -> Callable[[], Any]:
    def build() -> Any:
        values: dict[str, Any] = {
            "mode": "off",
            "max_keywords": 4,
            "per_keyword_max_references": 1,
            "total_reference_limit": 4,
            "keyword_source": "original",
            "enhanced_keyword_budget_calls": 0,
            "pre_check": "off",
            "max_keyword_characters": 128,
            "entity_span_rows": True,
            "catalogue_required": False,
            "knowledge": None,
            "reference_verification": dict(REFERENCE_VERIFICATION),
            "untrusted_ledger": UNTRUSTED_LEDGER,
        }
        values.update(updates)
        return GenerationRetrievalSettings.model_validate(values)

    return build


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"mode": "on"}, "Input should be"),
        ({"max_keywords": 0}, "greater than or equal to 1"),
        ({"max_keywords": -1}, "greater than or equal to 1"),
        ({"max_keywords": True}, "valid integer"),
        ({"max_keywords": 4.0}, "valid integer"),
        ({"per_keyword_max_references": 0}, "greater than or equal to 1"),
        ({"per_keyword_max_references": None}, "valid integer"),
        ({"total_reference_limit": 0}, "greater than or equal to 1"),
        ({"total_reference_limit": None}, "valid integer"),
        ({"per_keyword_max_references": 5, "total_reference_limit": 4}, "exceeds the total"),
        ({"keyword_source": "vlm"}, "Input should be"),
        ({"keyword_source": "original", "enhanced_keyword_budget_calls": 1}, "requires a zero"),
        (
            {"keyword_source": "original_plus_caller_enhanced", "enhanced_keyword_budget_calls": 0},
            "at least one planner call",
        ),
        (
            {
                "keyword_source": "original_plus_caller_enhanced",
                "enhanced_keyword_budget_calls": -1,
            },
            "greater than or equal to 0",
        ),
        ({"pre_check": "full"}, "Input should be"),
        ({"max_keyword_characters": 0}, "greater than or equal to 1"),
        ({"max_keyword_characters": 4097}, "less than or equal to 4096"),
        ({"max_keyword_characters": True}, "valid integer"),
        ({"max_keyword_characters": "128"}, "valid integer"),
        ({"keyword_scripts": ()}, "keyword_scripts is retired"),
        ({"keyword_scripts": ("latin", "latin")}, "keyword_scripts is retired"),
        ({"keyword_scripts": ("invented_script",)}, "keyword_scripts is retired"),
        ({"keyword_scripts": (" latin ",)}, "keyword_scripts is retired"),
        ({"keyword_scripts": "latin"}, "keyword_scripts is retired"),
        # The retired ``name_numerals`` key is an unknown field now (decision 576).
        ({"name_numerals": "record_match"}, "Extra inputs"),
        ({"knowledge": KNOWLEDGE}, "mode off cannot claim a knowledge client"),
        ({"unexpected": 1}, "Extra inputs"),
    ],
)
def test_generation_retrieval_refuses_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _off(**updates)()


@pytest.mark.parametrize(
    "updates",
    [
        {"max_keywords": 257},
        {"per_keyword_max_references": 17, "total_reference_limit": 17},
        {"total_reference_limit": 65},
        {
            "max_keywords": 10**6,
            "per_keyword_max_references": 10**6,
            "total_reference_limit": 10**6,
        },
        {
            "keyword_source": "original_plus_caller_enhanced",
            "enhanced_keyword_budget_calls": 3,
        },
    ],
)
def test_generation_retrieval_counts_have_no_source_ceiling(updates: dict[str, Any]) -> None:
    # Decision 315: keyword, reference and planner-call counts are profile values; the floors,
    # types and the per-keyword <= total relation stay refused in the table above.
    parsed = _off(**updates)()
    assert {key: getattr(parsed, key) for key in updates} == updates


def test_auto_mode_needs_the_knowledge_client_and_every_field_is_explicit() -> None:
    with pytest.raises(ValidationError, match="requires the knowledge client block"):
        _off(mode="auto")()
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationRetrievalSettings.model_validate({"mode": "off"})
    with pytest.raises(ValidationError, match="declare every section explicitly"):
        GenerationPipelineSettings.model_validate({"part_instruction": None})
    pipeline = GenerationPipelineSettings.model_validate(
        {"retrieval": retrieval_settings().model_dump(mode="python")} | _off_enhancement()
    )
    assert pipeline.retrieval.mode == "auto"
    for field in ("max_keyword_characters",):
        values = retrieval_settings().model_dump(mode="python")
        del values[field]
        with pytest.raises(ValidationError, match="declare every setting explicitly"):
            GenerationRetrievalSettings.model_validate(values)


def test_the_keyword_gate_limits_flow_through_with_non_default_values() -> None:
    settings = _off(max_keyword_characters=7)()
    assert settings.max_keyword_characters == 7
    assert "keyword_scripts" not in settings.model_dump(mode="json")


def test_the_generation_client_names_itself_in_every_refusal() -> None:
    values = dict(KNOWLEDGE)
    del values["max_attempts"]
    with pytest.raises(ValidationError, match="generation knowledge client must declare"):
        GenerationRetrievalKnowledgeSettings.model_validate(values)
    with pytest.raises(ValidationError, match="generation knowledge client API key file"):
        GenerationRetrievalKnowledgeSettings.model_validate(
            {**KNOWLEDGE, "api_key_file": "keys/generation.key"}
        )
    with pytest.raises(ValidationError, match="generation knowledge client media types"):
        GenerationRetrievalKnowledgeSettings.model_validate(
            {**KNOWLEDGE, "allowed_media_types": ("image/png", "image/png")}
        )
    with pytest.raises(ValidationError, match="generation knowledge client total blob budget"):
        GenerationRetrievalKnowledgeSettings.model_validate(
            {**KNOWLEDGE, "max_blob_bytes": 4096, "max_total_blob_bytes": 1024}
        )
    # The remote-endpoint rule is the shared one: a non-loopback host needs HTTPS.
    with pytest.raises(ValidationError):
        GenerationRetrievalKnowledgeSettings.model_validate(
            {
                **KNOWLEDGE,
                "base_url": "http://knowledge.example.org:8092",
                "allow_remote_endpoint": True,
            }
        )
    remote = GenerationRetrievalKnowledgeSettings.model_validate(
        {
            **KNOWLEDGE,
            "base_url": "https://knowledge.example.org:8443",
            "allow_remote_endpoint": True,
            "max_attempts": 3,
            "retry_backoff_seconds": 0.5,
        }
    )
    assert remote.base_url == "https://knowledge.example.org:8443" and remote.max_attempts == 3


# Tracked profiles and the combined-profile validator.


def _payload(profile: str) -> dict[str, Any]:
    return load_runtime_settings(profile, ROOT).settings.model_dump(mode="python")


def _with_bindings(payload: dict[str, Any]) -> dict[str, Any]:
    """Decision 1011: bind the roles the stand-ins turn on, derived on a copy whose keys are valid.

    Several tests here set a deliberately refused key file, which would stop ``bind_used_roles``
    at that refusal; the bindings come from a copy with the key files made distinct and valid.
    """

    sibling = copy.deepcopy(payload)
    knowledge = sibling.get("knowledge") or {}
    principals = (knowledge.get("auto_bundle") or {}).get("principals") or {}
    for name, entry in principals.items():
        entry["api_key_file"] = f".secrets/{name}-bind.key" if entry["api_key_file"] else None
    retrieval = (sibling.get("generation_pipeline") or {}).get("retrieval") or {}
    client = retrieval.get("knowledge")
    if client is not None:
        client["api_key_file"] = ".secrets/generation-retrieval-bind.key"
    references = ((sibling.get("correction") or {}).get("references") or {}).get("knowledge")
    if references is not None:
        references["api_key_file"] = ".secrets/correction-retrieval-bind.key"
    bind_used_roles(sibling)
    payload["vlm_backends"] = sibling["vlm_backends"]
    payload["vlm_role_backends"] = sibling["vlm_role_backends"]
    return payload


def _off_enhancement() -> dict[str, Any]:
    """Every committed dev section except ``retrieval``: the off ``enhancement`` section
    (ENHANCE-WIRING) and the generator registry (GEN-CONFIG); every section is required."""

    pipeline = load_runtime_settings("configs/dev.yaml", ROOT).settings.generation_pipeline
    assert pipeline is not None and pipeline.enhancement.mode == "off"
    sections = pipeline.model_dump(mode="python")
    del sections["retrieval"]
    return sections


@pytest.mark.parametrize("profile", PROFILES_WITH_KNOWLEDGE)
def test_every_tracked_knowledge_profile_declares_correction_and_stays_keyless_while_off(
    profile: str,
) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    assert settings.knowledge is not None
    principals = settings.knowledge.auto_bundle.principals
    assert "service_principal" not in settings.knowledge.auto_bundle.model_dump()
    assert tuple(principals) == KNOWLEDGE_SERVICE_PRINCIPAL_IDS or set(principals) <= set(
        KNOWLEDGE_SERVICE_PRINCIPAL_IDS
    )
    assert "correction_retrieval" in principals
    if not settings.knowledge.auto_bundle.enabled:
        assert all(item.api_key_file is None for item in principals.values())


@pytest.mark.parametrize("profile", ["configs/dev.yaml", "configs/linux-h200.yaml"])
def test_the_tracked_profiles_keep_generation_retrieval_off_and_out_of_the_dump(
    profile: str,
) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    assert settings.generation_pipeline is not None
    retrieval = settings.generation_pipeline.retrieval
    assert retrieval.mode == "off" and retrieval.knowledge is None
    assert retrieval.keyword_source == "original" and retrieval.enhanced_keyword_budget_calls == 0
    assert retrieval.max_keyword_characters == 128
    assert "keyword_scripts" not in retrieval.model_dump(mode="json")
    # The declared block (with the generator registry) is part of the digest; retrieval off.
    assert settings.model_dump(mode="json")["generation_pipeline"]["retrieval"]["mode"] == "off"
    assert (
        settings.model_dump(mode="python")["generation_pipeline"]["retrieval"]["knowledge"] is None
    )


def test_an_enabled_generation_block_is_part_of_the_dump_and_round_trips() -> None:
    payload = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    settings = RuntimeSettings.model_validate(payload)
    dump = settings.model_dump(mode="json")
    assert dump["generation_pipeline"]["retrieval"]["mode"] == "auto"
    assert dump["generation_pipeline"]["retrieval"]["max_keywords"] == 4
    assert RuntimeSettings.model_validate(dump) == settings


def _combined_payload(*, generation_key: str | None, enabled: bool = True) -> dict[str, Any]:
    payload = _payload("configs/dev.yaml")
    knowledge = payload["knowledge"]
    api = knowledge["api"]
    client = dict(KNOWLEDGE, base_url=f"http://{api['bind_host']}:{api['port']}")
    auto = knowledge["auto_bundle"]
    auto["enabled"] = enabled
    auto["principals"] = {
        "correction_retrieval": {
            "api_key_file": ".secrets/correction-retrieval.key" if enabled else None,
            "scopes": ALL_SCOPES,
        },
        "generation_retrieval": {"api_key_file": generation_key, "scopes": ALL_SCOPES},
    }
    payload["generation_pipeline"] = {
        "retrieval": retrieval_settings(max_keywords=4, per_keyword_max_references=1).model_dump(
            mode="python"
        )
        | {"knowledge": client}
    } | _off_enhancement()
    # C11 e1: ``auto`` retrieval must be able to admit a keyword; labelled test-only stand-in.
    return _with_bindings(with_generation_admission(payload))


def test_a_combined_profile_needs_the_generation_principal_key_on_its_own_service() -> None:
    ok = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    assert RuntimeSettings.model_validate(ok).generation_pipeline is not None
    for payload in (
        _combined_payload(generation_key=None, enabled=False),
        _combined_payload(generation_key=".secrets/generation-retrieval.key", enabled=False),
    ):
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(payload)
    missing = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    del missing["knowledge"]["auto_bundle"]["principals"]["generation_retrieval"]
    with pytest.raises(ValidationError, match="generation_retrieval principal key"):
        RuntimeSettings.model_validate(missing)


def test_a_combined_profile_refuses_limits_above_the_service_bounds() -> None:
    too_many = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    too_many["generation_pipeline"]["retrieval"]["max_keywords"] = (
        too_many["knowledge"]["auto_bundle"]["max_keywords"] + 1
    )
    with pytest.raises(ValidationError, match="exceed the knowledge auto-bundle limits"):
        RuntimeSettings.model_validate(too_many)
    too_deep = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    bound = too_deep["knowledge"]["auto_bundle"]["per_keyword_max_references"]
    too_deep["generation_pipeline"]["retrieval"]["per_keyword_max_references"] = bound + 1
    too_deep["generation_pipeline"]["retrieval"]["total_reference_limit"] = bound + 4
    with pytest.raises(ValidationError, match="exceed the knowledge auto-bundle limits"):
        RuntimeSettings.model_validate(too_deep)


def _two_clients_payload(
    *, url: str, correction_key: str, generation_key: str, remote: bool
) -> dict[str, Any]:
    """Correction and generation clients that both target a knowledge service of their own."""

    payload = _payload("configs/dev.yaml")
    shared: dict[str, Any] = {"base_url": url, "allow_remote_endpoint": remote}
    payload["correction"]["references"] = _references(
        knowledge=_client(**shared, api_key_file=correction_key)
    )
    payload["generation_pipeline"] = {
        "retrieval": retrieval_settings(max_keywords=4, per_keyword_max_references=1).model_dump(
            mode="python"
        )
        | {"knowledge": dict(KNOWLEDGE, **shared, api_key_file=generation_key)}
    } | _off_enhancement()
    # C11 e1: ``auto`` retrieval must be able to admit a keyword; labelled test-only stand-in.
    # Decision 706: the edit references list no authority under ``ledger``, so they use the
    # ``vlm`` judge (dev keeps merged_vlm off) while generation keeps its listed stand-in.
    return _with_bindings(with_generation_admission(with_edit_judge(payload)))


_SEPARATE_LISTENERS = [
    pytest.param("http://127.0.0.1:8195", False, id="separate-loopback-listener"),
    pytest.param("https://knowledge.example.org:8443", True, id="remote-listener"),
]


@pytest.mark.parametrize(("url", "remote"), _SEPARATE_LISTENERS)
@pytest.mark.parametrize(
    "shared", [".secrets/correction-retrieval.key", ".secrets/generation-retrieval.key"]
)
def test_two_clients_of_one_separate_service_cannot_share_a_key_file_either_way(
    url: str, remote: bool, shared: str
) -> None:
    # F2: each client owns its principal's credential role whatever the listener, so a key
    # file shared by the correction and the generation client is refused in both directions
    # (the shared file is the correction principal's, then the generation principal's).
    payload = _two_clients_payload(
        url=url, correction_key=shared, generation_key=shared, remote=remote
    )
    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(payload)
    payload["generation_pipeline"]["retrieval"]["knowledge"]["api_key_file"] = (
        ".secrets/generation-key-other.key"
        if shared.endswith("correction-retrieval.key")
        else ".secrets/correction-key-other.key"
    )
    # Distinct files for distinct principals are accepted.
    assert RuntimeSettings.model_validate(payload).generation_pipeline is not None


@pytest.mark.parametrize(("url", "remote"), _SEPARATE_LISTENERS)
def test_the_shared_client_key_check_survives_a_case_variant(url: str, remote: bool) -> None:
    payload = _two_clients_payload(
        url=url,
        correction_key=".secrets/shared.key",
        generation_key=".secrets/SHARED.key",
        remote=remote,
    )
    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(payload)


def test_a_client_key_stays_distinct_from_another_service_binding_on_the_same_listener() -> None:
    # The outbound role names the principal, so a correction client cannot reuse the key of
    # the generation client even when both address the same host and port.
    payload = _two_clients_payload(
        url="http://127.0.0.1:8195",
        correction_key=".secrets/correction-retrieval.key",
        generation_key=".secrets/generation-retrieval.key",
        remote=False,
    )
    assert RuntimeSettings.model_validate(payload).correction is not None


def test_the_generation_client_cannot_send_the_correction_principal_key() -> None:
    # The generation client owns the generation principal's credential role, so reusing the
    # correction principal's key file is a cross-role share and is refused.
    payload = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    payload["generation_pipeline"]["retrieval"]["knowledge"]["api_key_file"] = (
        ".secrets/correction-retrieval.key"
    )
    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(payload)
    # Its own principal's key is accepted.
    payload["generation_pipeline"]["retrieval"]["knowledge"]["api_key_file"] = (
        ".secrets/generation-retrieval.key"
    )
    assert RuntimeSettings.model_validate(payload).generation_pipeline is not None


# R3-REF-VERIFY (R-250): reference verification settings.

PROFILES_WITH_GENERATION = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/qwen-image-2-1.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)


def _verification(**updates: Any) -> GenerationRetrievalSettings:
    return _off(reference_verification={**REFERENCE_VERIFICATION, **updates})()


def test_every_reference_verification_field_flows_through_with_non_default_values() -> None:
    settings = _verification(
        mode="off",
        vlm_stage="audit",
        template_id="generation_reference_verify_v01",
        timeout_seconds=17,
        max_references_per_call=5,
        max_image_pixels=640 * 480,
        max_image_bytes=1234,
        reply_excerpt_bytes=2048,
        provider_id="claude",
        max_refills_per_concept=3,
        max_calls_per_job=7,
        second_look={**SECOND_LOOK_OFF, "max_rows_per_call": 4, "max_calls_per_job": 5},
    ).reference_verification
    assert settings.model_dump(mode="json") == {
        "mode": "off",
        "vlm_stage": "audit",
        "template_id": "generation_reference_verify_v01",
        "timeout_seconds": 17,
        "max_references_per_call": 5,
        "max_image_pixels": 640 * 480,
        "max_image_bytes": 1234,
        "reply_excerpt_bytes": 2048,
        "provider_id": "claude",
        "max_refills_per_concept": 3,
        "max_calls_per_job": 7,
        "second_look": {**SECOND_LOOK_OFF, "max_rows_per_call": 4, "max_calls_per_job": 5},
    }


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"provider_id": "maybe"}, "provider"),
        ({"provider_id": "LOCAL"}, "provider"),
        ({"provider_id": ""}, "provider|at least 1"),
        ({"provider_id": None}, "provider|valid string"),
        ({"max_refills_per_concept": -1}, "greater than or equal to 0"),
        ({"max_refills_per_concept": 1.0}, "valid integer"),
        ({"max_refills_per_concept": True}, "valid integer"),
        ({"max_refills_per_concept": None}, "valid integer"),
        # Decision 555 (1B): a limit is an integer of at least one or an explicit null; a bool,
        # a float, a string and zero are never unlimited.
        ({"max_calls_per_job": 0}, "greater than or equal to 1"),
        ({"max_calls_per_job": -1}, "greater than or equal to 1"),
        ({"max_calls_per_job": True}, "valid integer"),
        ({"max_calls_per_job": 1.0}, "valid integer"),
        ({"max_calls_per_job": "None"}, "valid integer"),
        ({"mode": "maybe"}, "Input should be"),
        ({"mode": True}, "Input should be"),
        ({"vlm_stage": "planner"}, "Input should be"),
        ({"timeout_seconds": 0}, "greater than or equal to 1"),
        ({"timeout_seconds": -1}, "greater than or equal to 1"),
        ({"timeout_seconds": 30.0}, "valid integer"),
        ({"max_references_per_call": 0}, "greater than or equal to 1"),
        ({"max_references_per_call": None}, "valid integer"),
        ({"max_image_pixels": 0}, "greater than or equal to 1"),
        ({"max_image_pixels": None}, "valid integer"),
        ({"max_image_bytes": 0}, "greater than or equal to 1"),
        ({"max_image_bytes": None}, "valid integer"),
        ({"reply_excerpt_bytes": -1}, "greater than or equal to 0"),
        ({"reply_excerpt_bytes": 512.0}, "valid integer"),
        ({"reply_excerpt_bytes": True}, "valid integer"),
        ({"unexpected": 1}, "Extra inputs"),
    ],
)
def test_reference_verification_refuses_invalid_values(
    updates: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        _verification(**updates)


@pytest.mark.parametrize(
    "updates",
    [
        {"timeout_seconds": 86_401},
        {"max_references_per_call": 65},
        {"max_image_pixels": 32_768 * 32_768 + 1},
        {"max_image_bytes": 134_217_729},
        {"max_image_pixels": 10**15, "max_image_bytes": 10**12, "timeout_seconds": 10**9},
    ],
)
def test_reference_verification_limits_have_no_source_ceiling(updates: dict[str, Any]) -> None:
    # Decision 315: the deadline, the per-call reference count and the image bounds are profile
    # values (the runtime check binds the actual values); the floors stay refused above.
    parsed = _verification(**updates).reference_verification
    assert {key: getattr(parsed, key) for key in updates} == updates


@pytest.mark.parametrize("field", sorted(REFERENCE_VERIFICATION))
def test_reference_verification_declares_every_setting(field: str) -> None:
    values = {key: value for key, value in REFERENCE_VERIFICATION.items() if key != field}
    with pytest.raises(ValidationError, match="must declare every setting"):
        _off(reference_verification=values)()
    retrieval = retrieval_settings().model_dump(mode="python")
    del retrieval["reference_verification"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationRetrievalSettings.model_validate(retrieval)


def _dev_with_verification(**updates: Any) -> dict[str, Any]:
    payload = _payload("configs/dev.yaml")
    verification = payload["generation_pipeline"]["retrieval"]["reference_verification"]
    verification.update(updates)
    return payload


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        # dev vision: 16 MiB per image, 64 MiB total, 1024 image tokens, 16384 / 2 per slot.
        ({"max_image_bytes": 16_777_217}, "image bytes exceed"),
        ({"max_references_per_call": 5}, "image bytes exceed"),
        ({"max_references_per_call": 8, "max_image_bytes": 1024}, "per-slot context"),
    ],
)
def test_reference_verification_must_fit_its_vlm_connection(
    updates: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(_dev_with_verification(**updates))
    # The same values are not checked while the stage is off.
    off = _dev_with_verification(**updates, mode="off")
    assert RuntimeSettings.model_validate(off).generation_pipeline is not None


def test_reference_limits_follow_the_bound_backend_independently_of_prompt_stage() -> None:
    """A configured role's capacity follows its transport, even on the audit prompt stage."""

    payload = _dev_with_verification(vlm_stage="verification")
    limit = payload["generation_pipeline"]["retrieval"]["reference_verification"]["max_image_bytes"]
    side = yaml.safe_load(
        (ROOT / "configs/external-qwen.example.yaml").read_text(encoding="utf-8")
    )["vision"]
    side["max_image_bytes"] = limit - 1
    side["image_transfer"]["max_transfer_bytes"] = limit - 1  # the bound cannot exceed the budget
    payload["vlm"]["connections"] = {"side": side}
    payload["vlm"]["providers"]["side"] = {
        **payload["vlm"]["providers"]["qwen-requirement-planner"],
        "provider_id": "side",
        "connection": "side",
        "endpoint_mode": "external",
    }
    payload["vlm_backends"]["small_reference"] = {
        **payload["vlm_backends"]["local_vlm"],
        "connection": "side",
    }
    payload["vlm_role_backends"]["reference_verifier"] = "local_vlm"
    RuntimeSettings.model_validate(copy.deepcopy(payload))
    payload["generation_pipeline"]["retrieval"]["reference_verification"]["vlm_stage"] = "audit"
    RuntimeSettings.model_validate(copy.deepcopy(payload))
    payload["vlm_role_backends"]["reference_verifier"] = "small_reference"
    with pytest.raises(ValidationError, match="image bytes exceed"):
        RuntimeSettings.model_validate(payload)


def test_reference_verification_counts_against_the_job_deadline() -> None:
    payload = _payload("configs/dev.yaml")
    pipeline = payload["generation_pipeline"]
    job_seconds = pipeline["deadlines"]["job_seconds"]
    pipeline["retrieval"]["reference_verification"]["timeout_seconds"] = job_seconds
    with pytest.raises(ValidationError, match=r"reference_verification\.timeout_seconds"):
        GenerationPipelineSettings.model_validate(pipeline)
    pipeline["retrieval"]["reference_verification"]["mode"] = "off"
    assert GenerationPipelineSettings.model_validate(pipeline).retrieval is not None


@pytest.mark.parametrize("profile", PROFILES_WITH_GENERATION)
def test_every_tracked_generation_profile_turns_reference_verification_on(profile: str) -> None:
    """The user's default (R-250): on in every profile, off only by override."""

    settings = load_runtime_settings(profile, ROOT).settings
    assert settings.generation_pipeline is not None
    verification = settings.generation_pipeline.retrieval.reference_verification
    assert verification.mode == "on"
    dump = settings.model_dump(mode="json")["generation_pipeline"]["retrieval"]
    assert dump["reference_verification"]["mode"] == "on"


# T-RETRIEVAL-UNTRUSTED (decisions 531, 532): the untrusted-ledger block.


def _untrusted(**updates: Any) -> GenerationRetrievalSettings:
    return _off(untrusted_ledger={**UNTRUSTED_LEDGER, **updates})()


def test_every_untrusted_ledger_field_flows_through_with_non_default_values() -> None:
    windows = {**UNTRUSTED_LEDGER["windows"], "max_windows": 77}
    judge = {"timeout_seconds": 11, "unknown_policy": "retrieve_unverified"}
    parsed = _untrusted(
        mode="off", max_keywords=3, windows=windows, negation_judge=judge
    ).untrusted_ledger
    assert parsed.model_dump(mode="json") == {
        "mode": "off",
        "max_keywords": 3,
        "windows": windows,
        "negation_judge": judge,
    }


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"mode": "maybe"}, "Input should be"),
        ({"mode": True}, "Input should be"),
        ({"max_keywords": 0}, "greater than or equal to 1"),
        ({"max_keywords": 2.0}, "valid integer"),
        ({"max_keywords": None}, "valid integer"),
        ({"max_keywords": 5}, "exceeds retrieval max_keywords"),
        (
            {"negation_judge": {"timeout_seconds": 0, "unknown_policy": "exclude"}},
            "at least 1|greater than or equal to 1",
        ),
        ({"negation_judge": {"timeout_seconds": 5, "unknown_policy": "guess"}}, "Input should be"),
        ({"negation_judge": {"timeout_seconds": 5}}, "must declare every setting"),
        ({"negation_judge": {"unknown_policy": "exclude"}}, "must declare every setting"),
        # The retired cue-table keys are refused as unknown keys (decisions 576, 577).
        (
            {"windows": {**UNTRUSTED_LEDGER["windows"], "negation_scope": "phrase_v1"}},
            "Extra inputs",
        ),
        (
            {"windows": {**UNTRUSTED_LEDGER["windows"], "uncovered_script_negation": "exclude"}},
            "Extra inputs",
        ),
        ({"unexpected": 1}, "Extra inputs"),
    ],
)
def test_untrusted_ledger_refuses_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _untrusted(**updates)


@pytest.mark.parametrize("field", sorted(UNTRUSTED_LEDGER))
def test_untrusted_ledger_declares_every_setting(field: str) -> None:
    values = {key: value for key, value in UNTRUSTED_LEDGER.items() if key != field}
    with pytest.raises(ValidationError, match="must declare every setting"):
        _off(untrusted_ledger=values)()
    retrieval = retrieval_settings().model_dump(mode="python")
    del retrieval["untrusted_ledger"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationRetrievalSettings.model_validate(retrieval)


@pytest.mark.parametrize(
    "updates",
    [
        {"max_keywords": 4},
        {"negation_judge": {"timeout_seconds": 10**6, "unknown_policy": "exclude"}},
        {"windows": {**UNTRUSTED_LEDGER["windows"], "max_windows": 10**7}},
    ],
)
def test_untrusted_ledger_limits_have_no_source_ceiling(updates: dict[str, Any]) -> None:
    # Decision 315: a budget is a profile value; only the cross-field fit below is checked.
    parsed = _untrusted(**updates).untrusted_ledger
    assert {key: parsed.model_dump(mode="json")[key] for key in updates} == updates


def test_the_negation_judge_must_fit_the_retrieval_stage_deadline() -> None:
    payload = _payload("configs/dev.yaml")
    pipeline = payload["generation_pipeline"]
    stage = pipeline["deadlines"]["retrieval_seconds"]
    pipeline["retrieval"]["untrusted_ledger"]["negation_judge"]["timeout_seconds"] = stage
    with pytest.raises(ValidationError, match=r"negation_judge\.timeout_seconds"):
        GenerationPipelineSettings.model_validate(pipeline)
    # A switched-off block is inert, so its judge limit is not compared with the stage.
    pipeline["retrieval"]["untrusted_ledger"]["mode"] = "off"
    assert GenerationPipelineSettings.model_validate(pipeline).retrieval is not None


@pytest.mark.parametrize("profile", PROFILES_WITH_GENERATION)
def test_no_overlay_merged_onto_a_profile_with_retrieval_on_drops_the_untrusted_block(
    profile: str,
) -> None:
    """An overlay that nulls or replaces ``untrusted_ledger`` would silently turn the untrusted
    path off (or leave a block the loader refuses) for that composition: caught here, not only
    when that one composition is loaded."""

    import yaml

    from image_correction.vast_flow_profile import merge_overlay

    base = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
    overlays = tracked_configs(ROOT, "*.yaml", subdir="configs/overlays", recursive=False)
    assert len(overlays) > 10, "the overlay directory is enumerated, not empty"
    checked = 0
    for path in overlays:
        merged = copy.deepcopy(base)
        merge_overlay(merged, yaml.safe_load(path.read_text(encoding="utf-8")))
        if path.name == QWEN4_LMF691_OVERLAY:
            assert merged["generation_pipeline"] is None
            continue
        retrieval = merged["generation_pipeline"]["retrieval"]
        if retrieval["mode"] != "auto":
            continue
        checked += 1
        block = retrieval.get("untrusted_ledger")
        assert isinstance(block, dict) and block["mode"] == "on", path.name
    assert checked, "the base profile has retrieval on, so at least one composition is checked"


@pytest.mark.parametrize("profile", PROFILES_WITH_GENERATION)
def test_every_tracked_generation_profile_turns_the_untrusted_retrieval_on(profile: str) -> None:
    """Decision 531 (S25, S09): on in every committed profile, off only by override."""

    settings = load_runtime_settings(profile, ROOT).settings
    assert settings.generation_pipeline is not None
    block = settings.generation_pipeline.retrieval.untrusted_ledger
    assert block.mode == "on" and block.negation_judge.unknown_policy == "exclude"
    dump = settings.model_dump(mode="json")["generation_pipeline"]["retrieval"]
    assert dump["untrusted_ledger"]["mode"] == "on"


# Decision 740 (pre-mortem item 18): the generation client's blob bound and media types link to
# the service of the same profile, as the correction check does; a remote client keeps its own.
def _blob_pair(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    return (
        payload["knowledge"]["auto_bundle"]["blobs"],
        payload["generation_pipeline"]["retrieval"]["knowledge"],
    )


def test_a_combined_profile_refuses_a_client_blob_bound_above_the_service() -> None:
    payload = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    server, client = _blob_pair(payload)
    client["max_blob_bytes"] = server["max_blob_bytes"] + 1
    client["max_total_blob_bytes"] = max(client["max_total_blob_bytes"], client["max_blob_bytes"])
    with pytest.raises(ValidationError, match="generation blob bound exceeds"):
        RuntimeSettings.model_validate(payload)


def test_a_combined_profile_accepts_a_smaller_client_blob_bound_and_the_exact_bound() -> None:
    for delta in (0, -1):
        payload = _combined_payload(generation_key=".secrets/generation-retrieval.key")
        server, client = _blob_pair(payload)
        client["max_blob_bytes"] = server["max_blob_bytes"] + delta
        client["max_total_blob_bytes"] = max(
            client["max_total_blob_bytes"], client["max_blob_bytes"]
        )
        settings = RuntimeSettings.model_validate(payload)
        assert settings.generation_pipeline is not None
        knowledge = settings.generation_pipeline.retrieval.knowledge
        assert (
            knowledge is not None and knowledge.max_blob_bytes == server["max_blob_bytes"] + delta
        )


def test_a_combined_profile_refuses_client_media_types_the_service_does_not_serve() -> None:
    payload = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    server, client = _blob_pair(payload)
    served = list(server["allowed_media_types"])
    assert len(served) >= 2, "the dev profile must serve at least two media types"
    # The client keeps its full set while the service narrows to one: the link refuses.
    client["allowed_media_types"] = served
    server["allowed_media_types"] = served[:1]
    with pytest.raises((ValidationError, ValueError)) as refused:
        RuntimeSettings.model_validate(payload)
    assert "media types" in str(refused.value)


def test_a_combined_profile_accepts_a_narrower_client_media_set() -> None:
    payload = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    server, client = _blob_pair(payload)
    served = list(server["allowed_media_types"])
    assert len(served) >= 2
    client["allowed_media_types"] = served[:1]
    assert RuntimeSettings.model_validate(payload).generation_pipeline is not None


def test_a_client_of_another_service_does_not_inherit_the_local_blob_limits() -> None:
    payload = _combined_payload(generation_key=".secrets/generation-retrieval.key")
    server, client = _blob_pair(payload)
    client["max_blob_bytes"] = server["max_blob_bytes"] + 1
    client["max_total_blob_bytes"] = max(client["max_total_blob_bytes"], client["max_blob_bytes"])
    own_port = payload["knowledge"]["api"]["port"]
    # A different port is not this profile's own listener: the link does not apply.
    client["base_url"] = client["base_url"].replace(f":{own_port}", f":{own_port + 1}")
    client["api_key_file"] = ".secrets/generation-other-service.key"
    settings = RuntimeSettings.model_validate(payload)
    assert settings.generation_pipeline is not None
