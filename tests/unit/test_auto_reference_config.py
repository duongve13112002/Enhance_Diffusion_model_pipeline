"""R3-A3 reference configuration: tracked profiles, off-mode digest identity and auto validation.

Profiles are read from the worktree; no credential file is opened (the key path is only
validated as a ``.secrets`` child).
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import (
    CorrectionReferenceKnowledgeSettings,
    CorrectionReferenceSettings,
    RuntimeSettings,
    load_runtime_settings,
    validate_knowledge_client_url,
)

ROOT = Path(__file__).resolve().parents[2]


def _dev() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def _client(**updates: Any) -> dict[str, Any]:
    block: dict[str, Any] = {
        "base_url": "http://127.0.0.1:8095",
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/correction-retrieval.key",
        "tls_ca_bundle_file": None,
        "connect_timeout_seconds": 5.0,
        "read_timeout_seconds": 30.0,
        "total_deadline_seconds": 120.0,
        "max_attempts": 3,
        "retry_backoff_seconds": 0.5,
        "max_bundle_bytes": 1_048_576,
        "max_blob_bytes": 16_777_216,
        "max_total_blob_bytes": 67_108_864,
        "allowed_media_types": ["image/png", "image/jpeg", "image/webp"],
    }
    block.update(updates)
    return block


def _references(**updates: Any) -> dict[str, Any]:
    block: dict[str, Any] = {
        "mode": "auto",
        "trigger": "on_vlm_mismatch",
        "total_reference_limit": 2,
        "per_keyword_max_references": 2,
        "max_keywords": 8,
        "max_audit_reference_images": 2,
        "max_identity_reference_images": 2,
        "knowledge": _client(),
    }
    block.update(updates)
    return block


def _with_references(block: dict[str, Any] | None) -> dict[str, Any]:
    payload = _dev()
    if block is None:
        payload["correction"].pop("references", None)
    else:
        payload["correction"]["references"] = block
    return payload


def _correction_profiles() -> list[Path]:
    profiles = []
    for path in sorted((ROOT / "configs").rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("correction"), dict):
            profiles.append(path)
    return profiles


def test_every_tracked_correction_profile_declares_references_off() -> None:
    profiles = _correction_profiles()
    assert len(profiles) >= 10, profiles
    for path in profiles:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        references = raw["correction"].get("references")
        assert isinstance(references, dict), path
        # The string "off": an unquoted YAML 1.1 off would load as False and fail.
        assert references["mode"] == "off" and references["knowledge"] is None, path
        CorrectionReferenceSettings.model_validate(references)


def test_the_commented_client_example_is_a_valid_block() -> None:
    text = (ROOT / "configs/services/correction.example.yaml").read_text(encoding="utf-8")
    lines = text.split("\n")
    start = lines.index("    # BEGIN knowledge client example")
    end = lines.index("    # END knowledge client example")
    block = "\n".join(line.removeprefix("    # ") for line in lines[start + 1 : end])
    example = yaml.safe_load(block)["knowledge"]
    assert set(example) == set(CorrectionReferenceKnowledgeSettings.model_fields)
    CorrectionReferenceKnowledgeSettings.model_validate(example)
    references = CorrectionReferenceSettings.model_validate(_references(knowledge=example))
    assert references.knowledge is not None


def test_runtime_composes_the_stage_only_in_auto_mode_and_inertly() -> None:
    from dataclasses import replace

    from image_correction.auto_reference_stage import AutoReferenceStage
    from image_correction.requirement_runtime import auto_reference_stage_from_settings

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    planner = resolved.settings.requirement_planner
    assert planner is not None

    def no_qwen_client(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("construction must not lease a Qwen client")

    def no_knowledge_client() -> Any:
        raise AssertionError("construction must not open the knowledge client")

    off = auto_reference_stage_from_settings(
        resolved,
        planner_settings=planner,
        client_context=no_qwen_client,
        client_factory=no_knowledge_client,
    )
    assert off is None
    auto = replace(
        resolved, settings=RuntimeSettings.model_validate(_with_references(_references()))
    )
    # Without an injected factory the configured client is built lazily: no key read.
    stage = auto_reference_stage_from_settings(
        auto, planner_settings=planner, client_context=no_qwen_client
    )
    assert isinstance(stage, AutoReferenceStage)
    assert stage._max_source_bytes == auto.settings.require_vision().max_image_bytes


def test_unquoted_off_is_refused() -> None:
    unquoted = yaml.safe_load("mode: off\n")
    assert unquoted == {"mode": False}
    with pytest.raises(ValueError, match="mode"):
        CorrectionReferenceSettings.model_validate({**_references(knowledge=None), **unquoted})


def test_off_mode_keeps_the_configuration_dump_unchanged() -> None:
    declared = RuntimeSettings.model_validate(_dev())
    absent = RuntimeSettings.model_validate(_with_references(None))
    loaded = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert loaded.correction is not None and loaded.correction.references is not None
    assert loaded.correction.references.mode == "off"
    # The off block is omitted from dumps, so every profile digest stays the same.
    assert "references" not in loaded.correction.model_dump(mode="json")
    assert declared.model_dump_json() == absent.model_dump_json() == loaded.model_dump_json()
    # Off values never reach a dump, whatever they are.
    other_off = _references(mode="off", knowledge=None, total_reference_limit=9, trigger="always")
    assert RuntimeSettings.model_validate(_with_references(other_off)).model_dump_json() == (
        absent.model_dump_json()
    )


def test_auto_mode_is_dumped_and_keeps_every_non_default_value() -> None:
    block = _references(
        trigger="always",
        total_reference_limit=5,
        per_keyword_max_references=3,
        max_keywords=4,
        max_audit_reference_images=1,
        max_identity_reference_images=1,
        knowledge=_client(
            base_url="http://127.0.0.1:18095",
            connect_timeout_seconds=2.5,
            read_timeout_seconds=12.0,
            total_deadline_seconds=40.0,
            max_attempts=2,
            retry_backoff_seconds=1.5,
            max_bundle_bytes=65_536,
            max_blob_bytes=1_000_000,
            max_total_blob_bytes=3_000_000,
            allowed_media_types=["image/png"],
        ),
    )
    settings = RuntimeSettings.model_validate(_with_references(block))
    assert settings.correction is not None
    references = settings.correction.references
    assert references is not None
    dumped = settings.correction.model_dump(mode="json")["references"]
    assert dumped == {**block, "knowledge": {**block["knowledge"]}}
    assert references.knowledge is not None
    assert references.knowledge.allowed_media_types == ("image/png",)
    assert settings.model_dump_json() != RuntimeSettings.model_validate(_dev()).model_dump_json()


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"knowledge": None}, "requires the knowledge client block"),
        ({"max_audit_reference_images": 0}, "at least one audit reference"),
        ({"max_identity_reference_images": 0}, "at least one identity reference"),
        ({"mode": "off"}, "cannot claim a knowledge client"),
        ({"mode": "manual"}, "mode"),
        ({"trigger": "sometimes"}, "trigger"),
        ({"total_reference_limit": -1}, "total_reference_limit"),
        ({"per_keyword_max_references": 0}, "per_keyword_max_references"),
        ({"max_keywords": 0}, "max_keywords"),
        ({"max_keywords": 257}, "max_keywords"),
    ],
)
def test_reference_block_validation(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        CorrectionReferenceSettings.model_validate(_references(**updates))


def test_always_trigger_may_skip_the_audit_and_every_field_is_required() -> None:
    CorrectionReferenceSettings.model_validate(
        _references(trigger="always", max_audit_reference_images=0)
    )
    block = _references()
    block.pop("max_keywords")
    with pytest.raises(ValueError, match="every setting explicitly"):
        CorrectionReferenceSettings.model_validate(block)
    client = _client()
    client.pop("tls_ca_bundle_file")
    with pytest.raises(ValueError, match="every setting explicitly"):
        CorrectionReferenceKnowledgeSettings.model_validate(client)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"api_key_file": "keys/correction.key"}, "API key file"),
        ({"api_key_file": ".secrets/nested/correction.key"}, "API key file"),
        ({"total_deadline_seconds": 1.0, "retry_backoff_seconds": 0.5}, "cannot cover its retries"),
        ({"max_total_blob_bytes": 10, "max_blob_bytes": 11}, "below one blob"),
        ({"allowed_media_types": ["image/png", "image/png"]}, "unique"),
        ({"allowed_media_types": ["image/gif"]}, "raster check"),
        ({"connect_timeout_seconds": float("nan")}, "connect_timeout_seconds"),
        ({"read_timeout_seconds": float("inf")}, "read_timeout_seconds"),
        ({"max_attempts": 6}, "max_attempts"),
        ({"max_bundle_bytes": 1_023}, "max_bundle_bytes"),
    ],
)
def test_client_block_validation(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        CorrectionReferenceKnowledgeSettings.model_validate(_client(**updates))


@pytest.mark.parametrize(
    ("url", "remote", "expected"),
    [
        ("http://127.0.0.1:8095", False, "http://127.0.0.1:8095"),
        ("http://[::1]:8095", False, "http://[::1]:8095"),
        ("HTTP://127.0.0.1:8095/", False, "http://127.0.0.1:8095"),
        ("https://Knowledge.Example:8443", True, "https://knowledge.example:8443"),
    ],
)
def test_client_url_normalization(url: str, remote: bool, expected: str) -> None:
    assert validate_knowledge_client_url(url, allow_remote_endpoint=remote) == expected


@pytest.mark.parametrize(
    ("url", "remote", "message"),
    [
        ("https://knowledge.example:8443", False, "explicit approval"),
        ("http://knowledge.example:8095", True, "must use HTTPS"),
        ("http://localhost:8095", False, "explicit approval"),
        ("file:///srv/knowledge", True, "HTTP or HTTPS"),
        ("\\\\server\\share\\knowledge", True, "HTTP or HTTPS"),
        ("//server/share", True, "HTTP or HTTPS"),
        ("http://127.0.0.1", False, "explicit host and port"),
        ("http://127.0.0.1:8095/knowledge/v1", False, "origin without path"),
        ("http://127.0.0.1:8095?x=1", False, "origin without path"),
        ("http://user:pw@127.0.0.1:8095", False, "credentials"),
        ("http://127.0.0.1:99999", False, "port is invalid"),
        ("http://127.0.0.1:8095 ", False, "control or space"),
    ],
)
def test_client_url_refusals(url: str, remote: bool, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_knowledge_client_url(url, allow_remote_endpoint=remote)


def test_a_non_canonical_url_is_refused_in_the_profile() -> None:
    with pytest.raises(ValueError, match="canonical form"):
        CorrectionReferenceKnowledgeSettings.model_validate(
            _client(base_url="http://127.0.0.1:8095/")
        )
    remote = CorrectionReferenceKnowledgeSettings.model_validate(
        _client(base_url="https://knowledge.example:8443", allow_remote_endpoint=True)
    )
    assert remote.base_url == "https://knowledge.example:8443"


def test_auto_mode_needs_the_planner_and_vision_profile() -> None:
    payload = _with_references(_references())
    RuntimeSettings.model_validate(payload)
    disabled = copy.deepcopy(payload)
    disabled["requirement_planner"]["enabled"] = False
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(disabled)


def test_auto_audit_images_must_fit_one_managed_qwen_slot() -> None:
    # dev: a 16384-token context over 2 slots, 1024 tokens per image.
    with pytest.raises(ValueError, match="per-slot context"):
        RuntimeSettings.model_validate(_with_references(_references(max_audit_reference_images=3)))
    with pytest.raises(ValueError, match="per-slot context"):
        RuntimeSettings.model_validate(
            _with_references(_references(max_identity_reference_images=3))
        )


def _with_enabled_auto_bundle(block: dict[str, Any]) -> dict[str, Any]:
    payload = _with_references(block)
    auto = payload["knowledge"]["auto_bundle"]
    auto["enabled"] = True
    # A path string only: no key file is read while validating.
    auto["service_principal"]["api_key_file"] = ".secrets/knowledge-auto-bundle.key"
    auto["blobs"]["allowed_media_types"] = ("image/png", "image/jpeg")
    return payload


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"per_keyword_max_references": 3}, "exceed the knowledge k"),
        ({"max_keywords": 9}, "keyword bound exceeds"),
        (
            {
                "knowledge": _client(
                    max_blob_bytes=16_777_217, allowed_media_types=["image/png", "image/jpeg"]
                )
            },
            "blob bound exceeds",
        ),
        ({"knowledge": _client()}, "media types exceed"),
    ],
)
def test_auto_mode_cannot_exceed_a_co_declared_knowledge_service(
    updates: dict[str, Any], message: str
) -> None:
    within = _references(knowledge=_client(allowed_media_types=["image/png", "image/jpeg"]))
    RuntimeSettings.model_validate(_with_enabled_auto_bundle(within))
    block = _references(**{"knowledge": within["knowledge"], **updates})
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(_with_enabled_auto_bundle(block))
