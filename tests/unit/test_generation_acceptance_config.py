"""GEN-SELECT-ACCEPT configuration: ``generation_pipeline.acceptance`` and its DINO client.

Every setting is explicit, validated, present in the tracked profiles, and has a non-default
override test and a refusal test (CLAUDE.md section 5 configuration audit). Key paths are
dummy test paths; no key content is read.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import (
    GenerationAcceptanceSettings,
    GenerationDinoClientSettings,
    GenerationPipelineSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from tests.config_factories import (
    endpoint_dispatch_payload,
    generation_acceptance_payload,
    generation_dino_client_payload,
)
from tests.unit.test_generation_retrieval_config import _two_clients_payload

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ("configs/dev.yaml", "configs/linux-h200.yaml")


def _acceptance(**overrides: object) -> GenerationAcceptanceSettings:
    return GenerationAcceptanceSettings.model_validate(generation_acceptance_payload(**overrides))


def _dino(**overrides: object) -> GenerationDinoClientSettings:
    return GenerationDinoClientSettings.model_validate(generation_dino_client_payload(**overrides))


# --- non-default overrides flow through --------------------------------------------------


def test_the_factory_block_is_the_committed_baseline() -> None:
    settings = _acceptance()
    assert (settings.identity_metric, settings.selection) == ("report", "automatic")
    assert settings.selection_deadline_seconds == 3_600 and settings.dino is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("identity_metric", "off"),
        ("predicate_negatives", "predicate"),
        ("selection", "manual"),
        ("selection_deadline_seconds", 120),
        ("selection_deadline_seconds", 604_800),
        ("selection_deadline_seconds", 1),
    ],
)
def test_each_acceptance_field_takes_a_non_default_value(field: str, value: object) -> None:
    settings = _acceptance(**{field: value})
    assert getattr(settings, field) == value
    assert settings != _acceptance()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("model", "facebook/dinov3-vits16-pretrain-lvd1689m"),
        ("connect_timeout_seconds", 5.0),
        ("read_timeout_seconds", 90.0),
        ("total_deadline_seconds", 300.0),
        ("retry_backoff_seconds", 2.0),
        ("max_response_bytes", 4_194_304),
        ("api_key_file", ".secrets/other-dino.key"),
    ],
)
def test_each_dino_client_field_takes_a_non_default_value(field: str, value: object) -> None:
    client = _dino(**{field: value})
    assert getattr(client, field) == value
    settings = _acceptance(dino=generation_dino_client_payload(**{field: value}))
    assert settings.dino is not None and getattr(settings.dino, field) == value
    assert settings != _acceptance()


def test_the_dino_endpoint_and_attempt_total_take_non_default_values() -> None:
    url = "https://dino.example.org:9443"
    client = _dino(base_url=url, allow_remote_endpoint=True, max_attempts=9)
    assert client.base_url == url and client.dispatch.max_endpoint_attempts == 9
    settings = _acceptance(
        dino=generation_dino_client_payload(base_url=url, allow_remote_endpoint=True)
    )
    assert settings.dino is not None and settings.dino.base_url == url
    assert settings != _acceptance()


def test_the_dino_client_takes_several_endpoints_and_a_removed_key_is_refused_by_name() -> None:
    payload = generation_dino_client_payload()
    payload["endpoints"] = [{"url": "http://127.0.0.1:8095"}, {"url": "http://127.0.0.1:8096"}]
    payload["dispatch"] = endpoint_dispatch_payload(readings="service_signals", idempotent=True)
    client = GenerationDinoClientSettings.model_validate(payload)
    assert [entry.url for entry in client.endpoints] == [
        "http://127.0.0.1:8095",
        "http://127.0.0.1:8096",
    ]
    removed = generation_dino_client_payload()
    removed["max_attempts"] = 3
    with pytest.raises(ValidationError, match="max_attempts was removed"):
        GenerationDinoClientSettings.model_validate(removed)


def test_a_remote_dino_service_with_a_ca_bundle_is_accepted() -> None:
    client = _dino(
        base_url="https://dino.example.org:9443",
        allow_remote_endpoint=True,
        tls_ca_bundle_file="./.cache/dino-ca.pem",
    )
    assert client.tls_ca_bundle_file == "./.cache/dino-ca.pem"


def _dev_pipeline() -> dict[str, Any]:
    pipeline = load_runtime_settings("configs/dev.yaml", ROOT).settings.generation_pipeline
    assert pipeline is not None
    return pipeline.model_dump(mode="python")


def test_the_pipeline_block_carries_the_acceptance_section() -> None:
    values = _dev_pipeline()
    values["acceptance"] = generation_acceptance_payload(selection="manual")
    assert GenerationPipelineSettings.model_validate(values).acceptance.selection == "manual"
    del values["acceptance"]
    with pytest.raises(ValidationError, match="declare every section explicitly"):
        GenerationPipelineSettings.model_validate(values)


# --- refusals ----------------------------------------------------------------------------


def test_dino01_gate_is_refused_until_a_calibrated_artifact_exists() -> None:
    with pytest.raises(ValidationError, match="requires a calibrated threshold artifact"):
        _acceptance(identity_metric="gate")
    with pytest.raises(ValidationError, match="requires a calibrated threshold artifact"):
        _acceptance(identity_metric="gate", dino=generation_dino_client_payload())


def test_a_configured_dino_client_is_not_silently_ignored_when_the_metric_is_off() -> None:
    with pytest.raises(ValidationError, match="ignored while identity_metric is off"):
        _acceptance(identity_metric="off", dino=generation_dino_client_payload())
    assert _acceptance(identity_metric="report", dino=generation_dino_client_payload()).dino


@pytest.mark.parametrize(
    "field",
    ["identity_metric", "predicate_negatives", "selection", "selection_deadline_seconds", "dino"],
)
def test_every_acceptance_field_must_be_declared(field: str) -> None:
    payload = generation_acceptance_payload()
    del payload[field]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationAcceptanceSettings.model_validate(payload)


@pytest.mark.parametrize(
    "field",
    [
        "endpoints",
        "dispatch",
        "allow_remote_endpoint",
        "api_key_file",
        "tls_ca_bundle_file",
        "model",
        "connect_timeout_seconds",
        "read_timeout_seconds",
        "total_deadline_seconds",
        "retry_backoff_seconds",
        "max_response_bytes",
    ],
)
def test_every_dino_client_field_must_be_declared_and_names_the_client(field: str) -> None:
    payload = generation_dino_client_payload()
    del payload[field]
    with pytest.raises(ValidationError, match="generation DINO client must declare every setting"):
        GenerationDinoClientSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"identity_metric": "calibrated"}, "identity_metric"),
        ({"predicate_negatives": "unknown"}, "predicate_negatives"),
        ({"identity_metric": None}, "identity_metric"),
        ({"selection": "ask"}, "selection"),
        ({"selection_deadline_seconds": 0}, "greater than or equal to 1"),
        ({"selection_deadline_seconds": -1}, "greater than or equal to 1"),
        ({"selection_deadline_seconds": True}, "selection_deadline_seconds"),
        ({"selection_deadline_seconds": 60.0}, "selection_deadline_seconds"),
        ({"selection_deadline_seconds": "60"}, "selection_deadline_seconds"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_acceptance_refuses_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        GenerationAcceptanceSettings.model_validate(generation_acceptance_payload(**updates))


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        (
            {"base_url": "http://dino.example.org:8095", "allow_remote_endpoint": True},
            "generation DINO client",
        ),
        ({"base_url": "https://dino.example.org:9443"}, "generation DINO client"),
        (
            {"base_url": "http://127.0.0.1:8095/", "allow_remote_endpoint": False},
            "generation DINO client",
        ),
        ({"base_url": "ftp://127.0.0.1:8095"}, "generation DINO client"),
        ({"base_url": "http://localhost:8095"}, "generation DINO client"),
        ({"base_url": "http://user:pass@127.0.0.1:8095"}, "generation DINO client"),
        ({"api_key_file": "keys/dino.key"}, "generation DINO client API key file"),
        ({"api_key_file": ".secrets/nested/dino.key"}, "generation DINO client API key file"),
        ({"api_key_file": "../.secrets/dino.key"}, "generation DINO client API key file"),
        ({"api_key_file": ""}, "api_key_file"),
        ({"tls_ca_bundle_file": "./.cache/ca.pem"}, "generation DINO client"),
        ({"model": ""}, "model"),
        ({"connect_timeout_seconds": 0.0}, "connect_timeout_seconds"),
        ({"connect_timeout_seconds": float("nan")}, "connect_timeout_seconds"),
        ({"read_timeout_seconds": 0.0}, "read_timeout_seconds"),
        ({"read_timeout_seconds": float("inf")}, "read_timeout_seconds"),
        ({"total_deadline_seconds": 0.0}, "total_deadline_seconds"),
        ({"total_deadline_seconds": float("nan")}, "total_deadline_seconds"),
        ({"retry_backoff_seconds": -0.1}, "retry_backoff_seconds"),
        ({"max_attempts": 0}, "max_endpoint_attempts"),
        ({"max_attempts": True}, "max_endpoint_attempts"),
        ({"max_response_bytes": 1_023}, "max_response_bytes"),
        ({"max_response_bytes": None}, "max_response_bytes"),
        (
            {"max_attempts": 5, "retry_backoff_seconds": 10.0, "total_deadline_seconds": 30.0},
            "deadline cannot cover its retries",
        ),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_dino_client_refuses_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        GenerationDinoClientSettings.model_validate(generation_dino_client_payload(**updates))


@pytest.mark.parametrize("seconds", [604_801, 10**9, 10**18])
def test_the_selection_deadline_has_no_source_ceiling(seconds: int) -> None:
    # Decision 315: the deadline is a deployment choice; its floor and type checks stay above.
    parsed = GenerationAcceptanceSettings.model_validate(
        generation_acceptance_payload(selection_deadline_seconds=seconds)
    )
    assert parsed.selection_deadline_seconds == seconds


def test_the_dino_client_limits_have_no_source_ceiling() -> None:
    values = {
        "connect_timeout_seconds": 121.0,
        "read_timeout_seconds": 601.0,
        "total_deadline_seconds": 3_601.0,
        "max_response_bytes": 268_435_457,
    }
    parsed = GenerationDinoClientSettings.model_validate(generation_dino_client_payload(**values))
    assert {key: getattr(parsed, key) for key in values} == values


# --- tracked profiles and the digest -----------------------------------------------------


@pytest.mark.parametrize("profile", PROFILES)
def test_the_tracked_profiles_declare_the_acceptance_block(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    assert settings.generation_pipeline is not None
    acceptance = settings.generation_pipeline.acceptance
    assert acceptance == _acceptance()
    text = (ROOT / profile).read_text(encoding="utf-8")
    assert "acceptance:" in text and "identity_metric: report" in text
    assert "selection_deadline_seconds: 3600" in text


@pytest.mark.parametrize("profile", PROFILES)
def test_the_acceptance_block_is_part_of_the_dump_and_so_of_the_profile_digest(
    profile: str,
) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    dump = settings.model_dump(mode="json")
    assert dump["generation_pipeline"]["acceptance"] == generation_acceptance_payload()
    changed = settings.model_dump(mode="python")
    changed["generation_pipeline"]["acceptance"]["selection"] = "manual"
    other = RuntimeSettings.model_validate(changed).model_dump(mode="json")
    assert other != dump


def test_predicate_mode_alone_changes_the_generation_profile_identity() -> None:
    from image_correction.config import runtime_settings_identity_payload

    legacy = load_runtime_settings("configs/dev.yaml", ROOT).settings
    raw = legacy.model_dump(mode="python")
    raw["generation_pipeline"]["acceptance"]["predicate_negatives"] = "predicate"
    enabled = RuntimeSettings.model_validate(raw)
    current = runtime_settings_identity_payload(enabled)
    assert current["generation_pipeline"]["acceptance"].pop("predicate_negatives") == "predicate"
    assert current == runtime_settings_identity_payload(legacy)


def test_a_non_default_acceptance_block_round_trips_through_the_runtime_settings() -> None:
    loaded = load_runtime_settings("configs/dev.yaml", ROOT).settings
    payload = loaded.model_dump(mode="python")
    payload["generation_pipeline"]["acceptance"] = generation_acceptance_payload(
        selection="manual",
        selection_deadline_seconds=900,
        dino=generation_dino_client_payload(),
    )
    settings = RuntimeSettings.model_validate(payload)
    dump = settings.model_dump(mode="json")
    acceptance = dump["generation_pipeline"]["acceptance"]
    assert acceptance["selection"] == "manual" and acceptance["selection_deadline_seconds"] == 900
    assert acceptance["dino"]["model"] == "dino-test-model"
    assert RuntimeSettings.model_validate(dump) == settings


# --- key ownership -----------------------------------------------------------------------


def _with_dino(
    payload: dict[str, Any], key: str, url: str = "http://127.0.0.1:8095"
) -> dict[str, Any]:
    payload["generation_pipeline"]["acceptance"] = generation_acceptance_payload(
        dino=generation_dino_client_payload(api_key_file=key, base_url=url)
    )
    return payload


@pytest.mark.parametrize("shared", [".secrets/correction-key.key", ".secrets/generation-key.key"])
def test_the_dino_client_key_cannot_be_shared_with_another_client(shared: str) -> None:
    payload = _two_clients_payload(
        url="http://127.0.0.1:8195",
        correction_key=".secrets/correction-key.key",
        generation_key=".secrets/generation-key.key",
        remote=False,
    )
    assert RuntimeSettings.model_validate(_with_dino(payload, ".secrets/dino-only.key"))
    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(_with_dino(payload, shared))


def test_the_dino_client_key_is_distinct_even_with_a_case_variant() -> None:
    payload = _two_clients_payload(
        url="http://127.0.0.1:8195",
        correction_key=".secrets/Shared.key",
        generation_key=".secrets/generation-key.key",
        remote=False,
    )
    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(_with_dino(payload, ".secrets/SHARED.key"))
