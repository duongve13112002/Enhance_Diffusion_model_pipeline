"""Gate 3: no hidden material default in the profile models (G9a, decision 315, section 5).

A profile that leaves a user or deployment choice out is refused; the source never completes it.
``tests/support/config_default_scan.py`` finds the three shapes that hide such a value (a
``DEFAULT_*`` constant, an ``exclude_if`` that is not a pure absence test, a non-absent field
default in ``config.py`` or a literal field default that carries a choice in any other module
of the package, G9b); each needs a reviewed row in
``tests/fixtures/config_default_registry.json``.
The allowed classes are real limits (protocol-bound, artifact-bound, safety-bound fail-closed
denies); ``defect`` rows are hidden defaults still to move into the profiles and may only fall.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
    runtime_settings_profile_payload,
)
from image_correction.reviewed_authorizations import runtime_config_sha256
from tests.config_factories import glossary_payload
from tests.support import config_default_scan as scan
from tests.support.source_root import source_root

REGISTRY = Path(__file__).resolve().parents[1] / "fixtures" / "config_default_registry.json"
SCHEMA = "config-default-registry-v1"
CLASSES = frozenset({"protocol-bound", "artifact-bound", "safety-bound", "test-only", "defect"})
MIN_REASON_LENGTH = 40
# Lower in the change that moves a default into the profiles; a rise means a new hidden default:
# make the field required instead.
# G9b: the 8 profile-model defects and 14 of the 20 the widened scan found outside ``config.py``
# are cleared (required keys); what stays is the bootstrap tool (3, needs ``model_setup`` keys)
# and the local-vision verifier (3, needs a vision key), counted and still to clear.
DEFECT_CEILING = 0


@pytest.fixture(scope="module")
def found() -> list[scan.Finding]:
    return scan.scan(source_root())


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    loaded = json.loads(REGISTRY.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_the_scan_reads_the_profile_models(found: list[scan.Finding]) -> None:
    assert any(row.file == "image_correction/config.py" for row in found)


def test_every_hidden_default_is_registered(
    found: list[scan.Finding], document: dict[str, Any]
) -> None:
    rows = {row["key"] for row in document["rows"]}
    missing = [row.key for row in found if row.key not in rows]
    assert not missing, (
        f"{len(missing)} hidden default(s) without a row. A user or deployment choice must be a "
        "required profile value (decision 315): drop the default and add the key to every "
        f"committed profile. Found: {missing[:6]}"
    )


def test_no_row_outlives_its_default(found: list[scan.Finding], document: dict[str, Any]) -> None:
    present = {row.key for row in found}
    stale = [row["key"] for row in document["rows"] if row["key"] not in present]
    assert not stale, f"{len(stale)} registry row(s) without a default in the source: {stale[:6]}"


def test_a_row_records_the_default_it_reviewed(
    found: list[scan.Finding], document: dict[str, Any]
) -> None:
    by_key = {row.key: row for row in found}
    changed = [
        f"{row['key']}: reviewed {row['default']!r}, source has {by_key[row['key']].default!r}"
        for row in document["rows"]
        if row["key"] in by_key and by_key[row["key"]].default != row["default"]
    ]
    assert not changed, f"a reviewed default changed, review it again: {changed[:4]}"


def test_classes_and_reasons_are_valid(document: dict[str, Any]) -> None:
    assert document["schema"] == SCHEMA
    reasons = document["reasons"]
    keys = [row["key"] for row in document["rows"]]
    assert len(keys) == len(set(keys))
    for row in document["rows"]:
        assert set(row) == {"key", "class", "reason", "default"}, row["key"]
        assert row["class"] in CLASSES, row["key"]
        assert row["reason"] in reasons, row["key"]
        assert len(reasons[row["reason"]]) >= MIN_REASON_LENGTH, row["reason"]
    assert {row["reason"] for row in document["rows"]} == set(reasons), "unused or missing reason"


def test_a_reason_belongs_to_one_class(document: dict[str, Any]) -> None:
    classes: dict[str, set[str]] = {}
    for row in document["rows"]:
        classes.setdefault(row["reason"], set()).add(row["class"])
    split = {reason: found for reason, found in classes.items() if len(found) > 1}
    assert not split, f"one reason under two classes: {sorted(split)}"


def test_the_defect_count_only_falls(document: dict[str, Any]) -> None:
    defects = sum(1 for row in document["rows"] if row["class"] == "defect")
    assert defects == DEFECT_CEILING, (
        "lower DEFECT_CEILING with the change that moves a default into the profiles (a rise "
        "means a new hidden default: make the field required instead)"
    )


@pytest.mark.parametrize(
    "profile", ["configs/dev.yaml", "configs/services/correction.example.yaml"]
)
def test_correction_capable_profiles_cannot_inherit_the_standalone_policy(
    project_root: Path, profile: str
) -> None:
    settings = load_runtime_settings(profile, project_root).settings
    raw = runtime_settings_profile_payload(settings, mode="python")
    assert RuntimeSettings.model_validate(raw).policy == settings.policy
    del raw["policy"]
    with pytest.raises(ValueError, match=r"policy is required explicitly|lacks sections.*policy"):
        RuntimeSettings.model_validate(raw)


def test_standalone_knowledge_policy_denies_by_default_and_preserves_identity(
    project_root: Path,
) -> None:
    settings = load_runtime_settings(
        "configs/services/knowledge.example.yaml", project_root
    ).settings
    raw = runtime_settings_profile_payload(settings, mode="python")
    explicit = RuntimeSettings.model_validate(raw)
    del raw["policy"]
    omitted = RuntimeSettings.model_validate(raw)

    policy = omitted.policy
    assert (
        not policy.allow_cloud and not policy.allow_pose_change and not policy.allow_layout_change
    )
    assert not policy.allow_global_edit and not policy.allow_partial_result
    assert not policy.reference_asset_paste and not policy.generated_region_reinsert
    assert policy.require_same_size and policy.placement_approval == "review_required"
    assert policy.preservation_mode == "semantic" and not policy.change_kind_ceiling
    assert "policy" not in omitted.model_fields_set
    assert runtime_settings_identity_payload(omitted) == runtime_settings_identity_payload(explicit)

    override = RuntimeSettings.model_validate(
        {**raw, "policy": {**policy.model_dump(mode="python"), "allow_cloud": True}}
    )
    assert override.policy.allow_cloud
    assert runtime_settings_identity_payload(override)["policy"] != policy.model_dump(mode="json")


@pytest.mark.parametrize(
    "profile", ["configs/dev.yaml", "configs/services/correction.example.yaml"]
)
def test_explicit_null_glossary_preserves_dump_and_identity(
    project_root: Path, profile: str
) -> None:
    resolved = load_runtime_settings(profile, project_root)
    settings = resolved.settings
    assert settings.glossary is None
    assert settings.model_dump(mode="json")["glossary"] is None
    assert runtime_settings_profile_payload(settings, mode="json")["glossary"] is None
    assert "glossary" not in runtime_settings_identity_payload(settings)

    raw = yaml.safe_load((project_root / profile).read_text(encoding="utf-8"))
    del raw["glossary"]
    with pytest.raises(ConfigurationError, match="declare glossary explicitly"):
        load_runtime_settings(profile, project_root, encoded=yaml.safe_dump(raw).encode("utf-8"))

    # Override test validates non-null glossary in RuntimeSettings and identity payload.
    raw_override = yaml.safe_load((project_root / profile).read_text(encoding="utf-8"))
    raw_override["glossary"] = glossary_payload(path="data/glossary.csv")
    overridden = RuntimeSettings.model_validate(raw_override)
    assert "glossary" in runtime_settings_identity_payload(overridden)
    assert runtime_config_sha256(replace(resolved, settings=overridden)) != runtime_config_sha256(
        resolved
    )

    standalone = load_runtime_settings("configs/services/knowledge.example.yaml", project_root)
    standalone_dump = standalone.settings.model_dump(mode="json")
    assert RuntimeSettings.model_validate(standalone_dump).glossary is None
    assert "glossary" not in runtime_settings_identity_payload(standalone.settings)
