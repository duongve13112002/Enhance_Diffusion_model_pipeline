"""``endpoints`` and ``dispatch`` profile blocks: override and refusal tests per key (R3 S3).

Every key is required (a missing one is refused), has a non-default override test and an invalid
value refusal; there is no source ceiling on any of them (decision 315). Sections are taken from
tracked profiles, so a profile that drifts from the models fails here first. Labelled doubles
only; nothing is loaded from the network.
"""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    GenerationClientSettings,
    GenerationDinoClientSettings,
    KnowledgeEmbeddingSettings,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    SegmentationSettings,
    VisionSettings,
    load_runtime_settings,
)
from image_correction.endpoint_settings import DispatchSettings, set_section_url
from image_correction.generation_http_client import (
    GenerationHttpClientSettings,
    load_generation_http_client_settings,
)
from image_correction.paths import ProjectPaths
from tests.config_factories import endpoint_dispatch_payload, generation_dino_client_payload
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "configs"
DISPATCH_KEYS = (
    "policy",
    "readings",
    "idempotent",
    "capacity_poll_seconds",
    "capacity_ttl_seconds",
    "cooldown_seconds",
    "max_endpoint_attempts",
)
SECOND = "https://replica-2.internal.example:8443/v1"


def _yaml(name: str) -> dict[str, Any]:
    return yaml.safe_load((CONFIGS / name).read_text("utf-8"))


def _vision() -> dict[str, Any]:
    return copy.deepcopy(_yaml("vlm-vllm.example.yaml")["vision"])


def _segmentation() -> dict[str, Any]:
    return copy.deepcopy(_yaml("external-sam3.example.yaml")["segmentation"])


def _embedding() -> dict[str, Any]:
    return copy.deepcopy(_yaml("external-knowledge.example.yaml")["knowledge"]["embedding"])


def _dino() -> dict[str, Any]:
    return generation_dino_client_payload(
        endpoints=[{"url": "https://dino.internal.example:9443"}],
        allow_remote_endpoint=True,
    )


def _job_client() -> dict[str, Any]:
    return copy.deepcopy(_yaml("evaluation/r3-gen-8gb-correction-client.example.yaml"))


# (label, class, payload factory, retry class is pure_compute, transport_retries key or None)
MULTI_SECTIONS = [
    pytest.param(VisionSettings, _vision, "transport_retries", id="vision"),
    pytest.param(SegmentationSettings, _segmentation, None, id="segmentation"),
    pytest.param(KnowledgeEmbeddingSettings, _embedding, "transport_retries", id="embedding"),
    pytest.param(GenerationDinoClientSettings, _dino, None, id="dino"),
]


def _two_endpoints(payload: dict[str, Any], retries_key: str | None) -> dict[str, Any]:
    # The second replica keeps the first one's path (the DINO client takes an origin only).
    path = urlsplit(payload["endpoints"][0]["url"]).path
    payload["endpoints"] = [
        *payload["endpoints"],
        {"url": "https://replica-2.internal.example:8443" + path},
    ]
    payload["dispatch"] = {**payload["dispatch"], "readings": "service_signals"}
    if retries_key is not None:
        payload[retries_key] = 0
    return payload


# --- the committed shape ----------------------------------------------------------------------


@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS)
def test_the_committed_section_carries_endpoints_and_dispatch(
    cls: Any, factory: Any, retries_key: str | None
) -> None:
    section = cls.model_validate(factory())
    assert len(section.endpoints) == 1
    assert set(section.dispatch.model_dump()) == set(DISPATCH_KEYS)
    assert "base_url" not in cls.model_fields and "max_attempts" not in cls.model_fields


@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS)
def test_several_endpoints_are_accepted_with_service_signals_and_no_sdk_retries(
    cls: Any, factory: Any, retries_key: str | None
) -> None:
    section = cls.model_validate(_two_endpoints(factory(), retries_key))
    assert section.endpoints[-1].url.startswith("https://replica-2.internal.example:8443")
    assert section.dispatch.readings == "service_signals"
    with pytest.raises(ValueError, match="several endpoints"):
        _ = section.base_url  # a missed single-URL reader fails loudly


# --- per-key override (non-default values are accepted and read back) -----------------------------


OVERRIDES = [
    ("policy", "ordered"),
    ("readings", "service_signals"),
    ("idempotent", True),
    ("capacity_poll_seconds", 1.5),
    ("capacity_ttl_seconds", 30.0),
    ("cooldown_seconds", 2.5),
    # No source ceiling: far above the old `le=5` of max_attempts.
    ("max_endpoint_attempts", 50),
]


@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS)
@pytest.mark.parametrize(("key", "value"), OVERRIDES)
def test_every_dispatch_key_has_a_non_default_override(
    cls: Any, factory: Any, retries_key: str | None, key: str, value: Any
) -> None:
    payload = factory()
    payload["dispatch"] = {**payload["dispatch"], key: value}
    assert getattr(cls.model_validate(payload).dispatch, key) == value


# --- per-key refusal ------------------------------------------------------------------------------


@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS)
@pytest.mark.parametrize("key", DISPATCH_KEYS)
def test_a_missing_dispatch_key_is_refused(
    cls: Any, factory: Any, retries_key: Any, key: str
) -> None:
    payload = factory()
    del payload["dispatch"][key]
    with pytest.raises(ValueError):
        cls.model_validate(payload)


@pytest.mark.parametrize("field", ["endpoints", "dispatch"])
@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS)
def test_a_missing_endpoints_or_dispatch_key_is_refused(
    cls: Any, factory: Any, retries_key: Any, field: str
) -> None:
    payload = factory()
    del payload[field]
    with pytest.raises(ValueError):
        cls.model_validate(payload)


INVALID = [
    ("policy", "random"),
    ("policy", None),
    ("readings", "poll"),
    ("readings", None),
    ("idempotent", "yes"),
    ("idempotent", 1),
    ("idempotent", None),
    ("capacity_poll_seconds", 0.0),
    ("capacity_poll_seconds", -1.0),
    ("capacity_poll_seconds", math.nan),
    ("capacity_poll_seconds", math.inf),
    ("capacity_poll_seconds", True),
    ("capacity_poll_seconds", "5"),
    ("capacity_poll_seconds", 20.0),  # above capacity_ttl_seconds (15.0)
    ("capacity_ttl_seconds", 0.0),
    ("capacity_ttl_seconds", math.nan),
    ("capacity_ttl_seconds", 3.0),  # below capacity_poll_seconds (5.0)
    ("cooldown_seconds", 0.0),
    ("cooldown_seconds", -0.5),
    ("cooldown_seconds", math.nan),
    ("cooldown_seconds", False),
    ("max_endpoint_attempts", 0),
    ("max_endpoint_attempts", -1),
    ("max_endpoint_attempts", True),
    ("max_endpoint_attempts", 1.5),
    ("max_endpoint_attempts", "3"),
]


@pytest.mark.parametrize(("key", "value"), INVALID)
def test_an_invalid_dispatch_value_is_refused(key: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        DispatchSettings.model_validate({**endpoint_dispatch_payload(), key: value})
    payload = _vision()
    payload["dispatch"] = {**payload["dispatch"], key: value}
    with pytest.raises(ValueError):
        VisionSettings.model_validate(payload)


def test_an_unknown_dispatch_or_endpoint_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        DispatchSettings.model_validate({**endpoint_dispatch_payload(), "max_attempts": 3})
    payload = _vision()
    # PM answer Q4: an entry is {url} only; key, CA bundle and remote approval stay section-level.
    payload["endpoints"] = [{"url": payload["endpoints"][0]["url"], "api_key_file": ".secrets/x"}]
    with pytest.raises(ValueError):
        VisionSettings.model_validate(payload)


# --- endpoint list rules ------------------------------------------------------------------------


@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS)
def test_dispatch_without_endpoints_and_endpoints_without_dispatch_are_refused(
    cls: Any, factory: Any, retries_key: Any
) -> None:
    payload = factory()
    payload["endpoints"] = []
    with pytest.raises(ValueError):
        cls.model_validate(payload)


@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS)
def test_the_same_server_twice_is_refused(cls: Any, factory: Any, retries_key: Any) -> None:
    payload = _two_endpoints(factory(), retries_key)
    payload["endpoints"][-1] = dict(payload["endpoints"][0])
    with pytest.raises(ValueError, match="different servers"):
        cls.model_validate(payload)


@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS)
def test_several_endpoints_without_readings_are_refused(
    cls: Any, factory: Any, retries_key: Any
) -> None:
    payload = _two_endpoints(factory(), retries_key)
    payload["dispatch"]["readings"] = "none"
    with pytest.raises(ValueError, match="service_signals"):
        cls.model_validate(payload)


@pytest.mark.parametrize(
    ("cls", "factory", "retries_key"),
    [param for param in MULTI_SECTIONS if param.values[2] is not None],
)
def test_several_endpoints_with_sdk_retries_are_refused(
    cls: Any, factory: Any, retries_key: str
) -> None:
    payload = _two_endpoints(factory(), retries_key)
    payload[retries_key] = 2
    with pytest.raises(ValueError, match="transport_retries 0"):
        cls.model_validate(payload)
    # One endpoint keeps its SDK retries.
    single = factory()
    single[retries_key] = 2
    assert cls.model_validate(single).transport_retries == 2


def test_managed_local_vision_is_one_endpoint_because_its_listener_is_bound() -> None:
    managed = copy.deepcopy(_yaml("dev.yaml")["vision"])
    managed["endpoints"] = [*managed["endpoints"], {"url": "http://127.0.0.1:8081/v1"}]
    managed["dispatch"]["readings"] = "service_signals"
    managed["transport_retries"] = 0
    with pytest.raises(ValueError, match="evidence re-binding"):
        VisionSettings.model_validate(managed)


# --- the base_url migration alias -------------------------------------------------------


@pytest.mark.parametrize(("cls", "factory", "retries_key"), MULTI_SECTIONS[:3])
def test_base_url_is_an_input_alias_and_never_beside_endpoints(
    cls: Any, factory: Any, retries_key: Any
) -> None:
    payload = factory()
    url = payload["endpoints"][0]["url"]
    both = {**payload, "base_url": url}
    with pytest.raises(ValueError, match="migration alias"):
        cls.model_validate(both)
    alias = {k: v for k, v in payload.items() if k != "endpoints"}
    alias["base_url"] = url
    assert cls.model_validate(alias).base_url == url
    neither = {k: v for k, v in payload.items() if k != "endpoints"}
    with pytest.raises(ValueError):
        cls.model_validate(neither)


def test_set_section_url_keeps_the_shape_the_section_already_uses() -> None:
    migrated = {"endpoints": [{"url": "http://a:1/v1"}], "dispatch": {"policy": "ordered"}}
    set_section_url(migrated, "https://b:2/v1")
    assert migrated == {"endpoints": [{"url": "https://b:2/v1"}], "dispatch": {"policy": "ordered"}}
    # A stray alias beside the list would be refused at load, so the helper drops it.
    both = {"endpoints": [{"url": "http://a:1/v1"}], "base_url": "http://a:1/v1"}
    set_section_url(both, "https://b:2/v1")
    assert both == {"endpoints": [{"url": "https://b:2/v1"}]}
    bound = {"base_url": "http://a:1/v1", "allow_remote_endpoint": False}
    set_section_url(bound, "https://b:2/v1")
    assert bound == {"base_url": "https://b:2/v1", "allow_remote_endpoint": False}


# --- sections bound to one URL by evidence (PM answer Q1) -------------------------------


@pytest.mark.parametrize("field", ["endpoints", "dispatch"])
@pytest.mark.parametrize(
    "cls", [LocalEditorSettings, OpenAIImagesEditorSettings, GenerationClientSettings]
)
def test_an_evidence_bound_section_refuses_an_endpoint_list_by_name(cls: Any, field: str) -> None:
    value: Any = [{"url": SECOND}] if field == "endpoints" else endpoint_dispatch_payload()
    with pytest.raises(ValueError, match="evidence re-binding task"):
        cls.model_validate({field: value})


def test_the_job_client_accepts_exactly_one_endpoint_and_refuses_a_second_by_name() -> None:
    client = GenerationHttpClientSettings.model_validate(_job_client())
    assert client.base_url == "http://127.0.0.1:8070"
    two = _job_client()
    two["endpoints"].append({"url": "http://127.0.0.1:8071"})
    two["dispatch"]["readings"] = "service_signals"
    with pytest.raises(ValueError, match="evidence re-binding task"):
        GenerationHttpClientSettings.model_validate(two)


def test_a_job_submission_cannot_be_marked_idempotent() -> None:
    payload = _job_client()
    payload["dispatch"]["idempotent"] = True
    with pytest.raises(ValueError, match="pure_compute"):
        GenerationHttpClientSettings.model_validate(payload)


@pytest.mark.parametrize("payload", [_job_client, _dino])
def test_max_attempts_is_removed_and_refused_by_name(payload: Any) -> None:
    cls = GenerationHttpClientSettings if payload is _job_client else GenerationDinoClientSettings
    value = payload()
    value["max_attempts"] = 3
    with pytest.raises(ValueError, match="max_attempts was removed"):
        cls.model_validate(value)


def test_the_retry_budget_must_fit_the_request_deadline_with_the_profile_attempts() -> None:
    payload = _job_client()
    payload["dispatch"]["max_endpoint_attempts"] = 30
    payload["request_deadline_seconds"] = 20.0
    with pytest.raises(ValueError):
        GenerationHttpClientSettings.model_validate(payload)


# --- the tracked profiles -----------------------------------------------------------------------


def _client_sections(raw: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    sections: list[tuple[str, dict[str, Any]]] = []
    for name in ("vision", "segmentation"):
        if isinstance(raw.get(name), dict):
            sections.append((name, raw[name]))
    embedding = (raw.get("knowledge") or {}).get("embedding")
    if isinstance(embedding, dict):
        sections.append(("knowledge.embedding", embedding))
    return sections


def test_every_tracked_client_section_states_endpoints_and_dispatch_and_no_base_url() -> None:
    checked = 0
    for path in tracked_configs(CONFIGS.parent, "*.yaml"):
        if is_partial_overlay(path.relative_to(ROOT).as_posix()):
            continue
        raw = yaml.safe_load(path.read_text("utf-8"))
        if not isinstance(raw, dict):
            continue
        for name, section in _client_sections(raw):
            where = f"{path.relative_to(ROOT).as_posix()}:{name}"
            assert "base_url" not in section, where
            assert "max_attempts" not in section, where
            assert "endpoints" in section and "dispatch" in section, where
            if section["endpoints"]:
                assert set(section["dispatch"]) == set(DISPATCH_KEYS), where
                assert len(section["endpoints"]) == 1, where
                assert all(set(entry) == {"url"} for entry in section["endpoints"]), where
            else:
                assert section["dispatch"] is None, where
            checked += 1
    assert checked >= 60


def test_the_committed_job_client_example_loads_with_one_endpoint() -> None:
    loaded = load_generation_http_client_settings(
        ProjectPaths(ROOT), "configs/evaluation/r3-gen-8gb-correction-client.example.yaml"
    )
    assert [entry.url for entry in loaded.endpoints] == ["http://127.0.0.1:8070"]
    assert loaded.dispatch.max_endpoint_attempts == 3


def test_the_dev_profile_loads_through_the_runtime_loader() -> None:
    resolved = load_runtime_settings(Path("configs/dev.yaml"), ROOT)
    vision = resolved.settings.require_vision()
    assert vision.dispatch is not None and vision.dispatch.readings == "none"
    assert resolved.settings.knowledge is not None
