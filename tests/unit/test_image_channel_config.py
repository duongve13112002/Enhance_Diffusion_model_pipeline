"""The ``knowledge.image_channel`` profile block and the VL binding overlay (T-VL-EMBED, 558).

Decision 315 / CLAUDE.md section 5: every value is a validated profile value with a stored
non-default override and a refusal for a missing or invalid value. The committed profiles keep the
channel null (the same precedent as ``concept_pool``), so their dumps and digests are unchanged;
the overlay carries the unmeasured proposals and is never loaded by itself.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    KnowledgeImageChannelSettings,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_profile_payload,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = ROOT / "configs/overlays/image-channel.example.yaml"
KNOWLEDGE_PROFILE = "configs/services/knowledge.example.yaml"
SERVICE_PROFILE = "configs/services/embedding-qwen3-vl.example.yaml"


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
    return copy.deepcopy(_raw(OVERLAY)["knowledge"]["image_channel"])


def _payload(**updates: Any) -> dict[str, Any]:
    payload = _merged(_raw(KNOWLEDGE_PROFILE), _raw(OVERLAY))
    payload["knowledge"]["image_channel"].update(updates)
    # The overlay enables the automatic route, whose principals need an operator-owned key path.
    for name, principal in payload["knowledge"]["auto_bundle"]["principals"].items():
        principal["api_key_file"] = f".secrets/{name}-test.key"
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

# Every key with a stored non-default value, and values the key refuses.
OVERRIDES: dict[str, Any] = {
    "top_k": 3,
    "min_cosine": 0.5,
    "rrf_k": 30,
    "text_weight": 2.0,
    "image_weight": 0.5,
    "max_images_per_build": 40,
    "image_max_soft_tokens": 640,
    "max_image_bytes": 4_194_304,
    "max_image_pixels": 4_194_304,
    "allowed_media_types": ["image/png"],
}
INVALID: list[tuple[str, Any]] = [
    ("top_k", 0),
    ("top_k", True),
    ("top_k", 1.0),
    ("min_cosine", 1.5),
    ("min_cosine", -1.5),
    ("min_cosine", float("nan")),
    ("min_cosine", "0.3"),
    ("rrf_k", 0),
    ("text_weight", 0.0),
    ("text_weight", float("inf")),
    ("image_weight", -1.0),
    ("image_weight", float("nan")),
    ("max_images_per_build", 0),
    ("image_max_soft_tokens", 0),
    ("image_max_soft_tokens", True),
    ("max_image_bytes", 0),
    ("max_image_bytes", 2**40),
    ("max_image_pixels", 0),
    ("max_image_pixels", 2**40),
    ("allowed_media_types", []),
    ("allowed_media_types", ["image/gif"]),
    ("allowed_media_types", ["image/png", "image/png"]),
]


def test_the_discovery_finds_the_knowledge_profiles() -> None:
    assert len(KNOWLEDGE_PROFILES) == 13


@pytest.mark.parametrize("path", KNOWLEDGE_PROFILES)
def test_every_committed_knowledge_profile_declares_the_channel_as_null(path: str) -> None:
    raw = _raw(path)

    assert "image_channel" in raw["knowledge"]
    assert raw["knowledge"]["image_channel"] is None


@pytest.mark.parametrize("path", KNOWLEDGE_PROFILES)
def test_every_committed_knowledge_profile_loads_and_dumps_the_explicit_null(path: str) -> None:
    settings = load_runtime_settings(path, ROOT).settings

    assert settings.knowledge is not None and settings.knowledge.image_channel is None
    dumped = runtime_settings_profile_payload(settings)["knowledge"]
    assert "image_channel" in dumped and dumped["image_channel"] is None


@pytest.mark.parametrize("path", KNOWLEDGE_PROFILES)
def test_a_profile_without_the_image_channel_key_is_refused(path: str) -> None:
    payload = _raw(path)
    del payload["knowledge"]["image_channel"]

    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


def test_the_committed_text_binding_is_vl_2b_at_1024_where_a_service_serves_it() -> None:
    # Decision 560: every external-client profile binds Qwen3-VL-Embedding-2B (text only, 1024
    # wide, channel off), except the services example set (knowledge.example.yaml with
    # embedding.example.yaml and the B3 variants), which keeps the 0.6B pair its live smoke and
    # cluster smoke qualify. The in-process managed runtime supports only qwen3_embedding
    # (knowledge_production.py), so a managed_local profile keeps the 0.6B model.
    for path in KNOWLEDGE_PROFILES:
        embedding = _raw(path)["knowledge"]["embedding"]
        if path == KNOWLEDGE_PROFILE:
            assert embedding["family"] == "qwen3_embedding"
            assert embedding["model"] == "Qwen/Qwen3-Embedding-0.6B"
        elif embedding["provider"] == "openai_embeddings":
            assert embedding["family"] == "qwen3_vl_embedding"
            assert embedding["model"] == "Qwen/Qwen3-VL-Embedding-2B"
            assert embedding["dimensions"] == 1024
            assert embedding["modalities"] == ["text"]
            assert embedding["prompt_owner"] == "server"
        else:
            assert embedding["provider"] == "managed_local"
            assert embedding["family"] == "qwen3_embedding"


def test_the_overlay_is_a_fragment_and_validates_on_the_knowledge_profile() -> None:
    fragment = _raw(OVERLAY)
    assert "schema_version" not in fragment and "profile" not in fragment

    settings = RuntimeSettings.model_validate(_payload())

    assert settings.knowledge is not None and settings.knowledge.image_channel is not None
    assert settings.knowledge.embedding.family == "qwen3_vl_embedding"
    kept = runtime_settings_profile_payload(settings)["knowledge"]["image_channel"]
    assert kept["top_k"] == 5 and kept["image_max_soft_tokens"] == 1280


def test_the_embed_serve_profile_for_the_vl_family_loads() -> None:
    settings = load_runtime_settings(SERVICE_PROFILE, ROOT).settings

    assert settings.embedding is not None
    engine = settings.embedding.engine
    assert engine.family == "qwen3_vl_embedding" and engine.dimensions == 1024
    assert engine.image_max_soft_tokens == _block()["image_max_soft_tokens"]


def test_every_key_has_an_override_row() -> None:
    assert set(OVERRIDES) == set(_block()) == set(KnowledgeImageChannelSettings.model_fields)


@pytest.mark.parametrize("key", sorted(OVERRIDES))
def test_a_non_default_value_is_stored(key: str) -> None:
    block = _block()
    assert block[key] != OVERRIDES[key]

    changed = KnowledgeImageChannelSettings.model_validate({**block, key: OVERRIDES[key]})

    stored = getattr(changed, key)
    assert (list(stored) if isinstance(stored, tuple) else stored) == OVERRIDES[key]


@pytest.mark.parametrize("key", sorted(OVERRIDES))
def test_a_missing_key_is_refused(key: str) -> None:
    block = _block()
    del block[key]

    with pytest.raises(ValidationError, match="declare every setting"):
        KnowledgeImageChannelSettings.model_validate(block)


@pytest.mark.parametrize(("key", "value"), INVALID)
def test_an_invalid_value_is_refused(key: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        KnowledgeImageChannelSettings.model_validate({**_block(), key: value})


def test_an_unknown_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        KnowledgeImageChannelSettings.model_validate({**_block(), "max_calls": 3})


def test_a_profile_with_the_channel_on_and_a_missing_field_is_refused() -> None:
    payload = _payload()
    del payload["knowledge"]["image_channel"]["rrf_k"]

    with pytest.raises(ValueError, match="declare every setting"):
        RuntimeSettings.model_validate(payload)


# Cross-field rules.


def test_the_channel_needs_an_image_capable_family() -> None:
    payload = _payload()
    payload["knowledge"]["embedding"]["family"] = "qwen3_embedding"

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_the_channel_needs_the_automatic_bundle() -> None:
    payload = _payload()
    payload["knowledge"]["auto_bundle"]["enabled"] = False

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_the_channel_needs_server_owned_prompts() -> None:
    payload = _payload()
    payload["knowledge"]["embedding"]["prompt_owner"] = "client"

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_the_text_only_vl_binding_is_the_same_fragment_without_the_channel() -> None:
    payload = _payload()
    payload["knowledge"]["image_channel"] = None

    settings = RuntimeSettings.model_validate(payload)

    assert settings.knowledge is not None and settings.knowledge.image_channel is None
    assert settings.knowledge.embedding.family == "qwen3_vl_embedding"
