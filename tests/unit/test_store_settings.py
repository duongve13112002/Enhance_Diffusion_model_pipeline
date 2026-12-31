"""T22b S0 requires explicit, inert declarations in the current profiles."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel

from image_correction.config import (
    ConfigurationError,
    GenerationConceptSelectionSettings,
    GenerationPipelineSettings,
    KnowledgeSettings,
    RuntimeSettings,
    load_profile_yaml,
    load_runtime_settings,
    runtime_settings_identity_payload,
    runtime_settings_profile_payload,
)
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    InforImportRule,
    load_import_profile,
)
from image_correction.reviewed_authorizations import _canonical_json, runtime_config_sha256
from tests.support.profile_identity_history import restore_pre_store_pages
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
DEV = "configs/dev.yaml"
LAPTOP = "configs/evaluation/r3-gen-8gb.example.yaml"
CURATOR = "configs/knowledge-curator-import.example.yaml"
RUNTIME_CASES = [
    (DEV, "knowledge", "image_vectors", KnowledgeSettings),
    (DEV, "knowledge", "reference_selection", KnowledgeSettings),
    (DEV, "generation_pipeline", "part_instruction", GenerationPipelineSettings),
    (
        LAPTOP,
        "generation_pipeline.retrieval.concept_selection",
        "batch",
        GenerationConceptSelectionSettings,
    ),
    (
        LAPTOP,
        "correction.references.catalogue.selection",
        "batch",
        GenerationConceptSelectionSettings,
    ),
]
# Qualification settings digests measured from HEAD 02c6dc45 before the keys existed.
HEAD_DIGESTS = {
    DEV: "6afe341d7ef55a0d90ef06dbc6a7c21f3897a860a5c6fb2289b47721355f7b1e",
    LAPTOP: "00c4cb50ad3ee04c23060f144f4ce5a12bcc96a13ce9ba266bbdf531b67103f0",
    CURATOR: "af1db652470d3d25d689fbf78a2a496e1251e7a79bec4033b121c139c76a9f91",
}
INVALID_VALUES = [{}, {"enabled": True}, [], False, 0, "", "null"]


def _parent(raw: Any, path: str) -> Any:
    for key in path.split("."):
        if not isinstance(raw, dict):
            return None
        raw = raw.get(key)
    return raw


@pytest.mark.parametrize("profile,parent,key,model", RUNTIME_CASES)
def test_runtime_store_keys_require_null(
    profile: str, parent: str, key: str, model: type[BaseModel]
) -> None:
    # Names are explicit here as well as in the cases so the effect ratchet can link each gate.
    assert key in {"image_vectors", "reference_selection", "part_instruction", "batch"}
    assert model in {
        KnowledgeSettings,
        GenerationConceptSelectionSettings,
        GenerationPipelineSettings,
    }
    raw = load_profile_yaml((ROOT / profile).read_text(encoding="utf-8"))
    block = _parent(raw, parent)
    assert block.pop(key) is None
    with pytest.raises(ConfigurationError, match=rf"missing required setting: {key}"):
        load_runtime_settings(profile, ROOT, encoded=yaml.safe_dump(raw).encode())
    for value in INVALID_VALUES:
        block[key] = value
        with pytest.raises(ConfigurationError, match="configuration did not pass validation"):
            load_runtime_settings(profile, ROOT, encoded=yaml.safe_dump(raw).encode())

    block[key] = None
    resolved = load_runtime_settings(profile, ROOT, encoded=yaml.safe_dump(raw).encode())
    settings = resolved.settings
    parsed: object = settings
    for name in parent.split("."):
        parsed = getattr(parsed, name)
    assert isinstance(parsed, model)
    assert getattr(parsed, key) is None
    identity = runtime_settings_identity_payload(settings)
    assert key not in _parent(identity, parent)
    assert runtime_config_sha256(resolved) != HEAD_DIGESTS[profile]
    restored = restore_pre_store_pages(identity)
    assert hashlib.sha256(_canonical_json(restored)).hexdigest() == HEAD_DIGESTS[profile]
    assert RuntimeSettings.model_validate(settings.model_dump(mode="python")) == settings
    for mode in ("python", "json"):
        profile_payload = runtime_settings_profile_payload(settings, mode=mode)
        dumped_parent = _parent(profile_payload, parent)
        assert dumped_parent[key] is None
        assert RuntimeSettings.model_validate(profile_payload) == settings


def test_curator_declared_names_is_required_and_null_keeps_the_digest() -> None:
    raw = load_profile_yaml((ROOT / CURATOR).read_text(encoding="utf-8"))
    block = raw["knowledge_curator_import"]["infor_import"]
    assert block.pop("declared_names") is None
    with pytest.raises(CuratorImportError, match=r"infor_import\.declared_names: Field required"):
        load_import_profile(CURATOR, ROOT, encoded=yaml.safe_dump(raw).encode())
    for value in INVALID_VALUES:
        block["declared_names"] = value
        with pytest.raises(CuratorImportError, match=r"infor_import\.declared_names"):
            load_import_profile(CURATOR, ROOT, encoded=yaml.safe_dump(raw).encode())

    block["declared_names"] = None
    profile = load_import_profile(CURATOR, ROOT, encoded=yaml.safe_dump(raw).encode())
    assert isinstance(profile.infor_import, InforImportRule)
    assert profile.infor_import.declared_names is None
    assert "declared_names" not in profile.infor_import.model_dump()
    assert hashlib.sha256(canonical_json_bytes(profile)).hexdigest() != HEAD_DIGESTS[CURATOR]
    # The digest binds the example's earlier folder limit. S7 raised it to fit its source.
    assert block["max_images_per_folder"] == 69
    block["max_images_per_folder"] = 16
    profile = load_import_profile(CURATOR, ROOT, encoded=yaml.safe_dump(raw).encode())
    assert hashlib.sha256(canonical_json_bytes(profile)).hexdigest() == HEAD_DIGESTS[CURATOR]


DECLARED_BLOCK = {
    "separator": ";",
    "visibility_mode": "trust_declaration",
    "description_mode": "shared_paragraph",
    "description_order": "folder_order",
}


@pytest.mark.parametrize("field", DECLARED_BLOCK)
def test_all_declared_name_settings_are_required(field: str) -> None:
    raw = load_profile_yaml((ROOT / CURATOR).read_text(encoding="utf-8"))
    infor = raw["knowledge_curator_import"]["infor_import"]
    infor["declared_names"] = {key: value for key, value in DECLARED_BLOCK.items() if key != field}
    with pytest.raises(CuratorImportError, match=rf"declared_names\.{field}: Field required"):
        load_import_profile(CURATOR, ROOT, encoded=yaml.safe_dump(raw).encode())


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("separator", "", "one normalized"),
        ("separator", ";;", "one normalized"),
        ("separator", "x", "one normalized"),
        ("separator", 1, "valid string"),
        ("separator", "\u200b", "one normalized"),
        ("separator", "\uff5c", "one normalized"),
        ("visibility_mode", "model_check", "not implemented yet"),
        ("visibility_mode", "automatic", "trust_declaration"),
        ("description_mode", "model_extract", "not implemented yet"),
        ("description_mode", "unknown", "shared_paragraph"),
        ("description_order", "unknown", "single_name_folder_first"),
    ],
)
def test_invalid_or_unimplemented_declared_settings_are_refused(
    field: str, value: object, reason: str
) -> None:
    raw = load_profile_yaml((ROOT / CURATOR).read_text(encoding="utf-8"))
    infor = raw["knowledge_curator_import"]["infor_import"]
    infor["declared_names"] = DECLARED_BLOCK | {field: value}
    with pytest.raises(CuratorImportError, match=rf"declared_names\.{field}: .*{reason}"):
        load_import_profile(CURATOR, ROOT, encoded=yaml.safe_dump(raw).encode())


def test_model_describe_without_its_description_block_is_refused() -> None:
    raw = load_profile_yaml((ROOT / CURATOR).read_text(encoding="utf-8"))
    infor = raw["knowledge_curator_import"]["infor_import"]
    infor["declared_names"] = DECLARED_BLOCK | {"description_mode": "model_describe"}
    with pytest.raises(
        CuratorImportError, match=r"declared_names: .*description is required exactly"
    ):
        load_import_profile(CURATOR, ROOT, encoded=yaml.safe_dump(raw).encode())


def test_declared_block_loads_and_changes_the_curator_profile_digest() -> None:
    raw = load_profile_yaml((ROOT / CURATOR).read_text(encoding="utf-8"))
    infor = raw["knowledge_curator_import"]["infor_import"]
    # Keep the digest's folder limit, so the declared block is the only difference.
    infor["max_images_per_folder"] = 16
    infor["declared_names"] = DECLARED_BLOCK
    profile = load_import_profile(CURATOR, ROOT, encoded=yaml.safe_dump(raw).encode())
    assert profile.infor_import is not None
    assert profile.infor_import.model_dump()["declared_names"] == DECLARED_BLOCK
    assert hashlib.sha256(canonical_json_bytes(profile)).hexdigest() != HEAD_DIGESTS[CURATOR]


def test_tracked_profile_mappings_declare_every_store_key() -> None:
    keys = {(parent, key) for _, parent, key, _ in RUNTIME_CASES}
    keys.add(("knowledge_curator_import.infor_import", "declared_names"))
    seen = set()
    for path in tracked_configs(ROOT, "*.yaml"):
        raw = load_profile_yaml(path.read_text(encoding="utf-8"))
        for parent, key in keys:
            block = _parent(raw, parent)
            if isinstance(block, dict):
                assert key in block, f"{path}: missing {parent}.{key}"
                assert block[key] is None, f"{path}: {parent}.{key} must be null"
                seen.add((parent, key))
    assert seen == keys
