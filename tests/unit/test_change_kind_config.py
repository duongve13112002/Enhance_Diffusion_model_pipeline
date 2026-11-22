"""R-259 configuration and wire contracts: the required ceiling, flag agreement, request kinds.

Each operational value has a non-default override test and a refusal test (CLAUDE.md section 5):
``policy.change_kind_ceiling``, ``permissions.change_kind_ceiling``,
``CorrectionPolicy.change_kinds`` and the R-028 ``structure_calibration`` record.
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

from image_correction.change_kinds import (
    SCOPES_BY_KIND,
    ChangeKind,
    ChangeScope,
    legacy_pairs,
)
from image_correction.config import (
    PolicySettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.support_assembly import policy_sha256
from tests.config_factories import (
    change_kind_ceiling_payload,
    with_permission_flags,
    with_policy_flags,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
T, W = ChangeScope.TARGET, ChangeScope.WHOLE_IMAGE
BASE = [
    {"kind": "attribute", "scope": "target"},
    {"kind": "object_add", "scope": "target"},
    {"kind": "object_remove", "scope": "target"},
    {"kind": "object_replace", "scope": "target"},
    {"kind": "count", "scope": "target"},
]
OFF_UNTIL_MEASURED = {"identity", "age_or_gender", "expression", "viewpoint", "text"}


def raw_profile(path: str = "configs/dev.yaml") -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def committed_profiles() -> list[Path]:
    return [
        path
        for path in tracked_configs(ROOT, "*.yaml")
        # configs/overlays/ holds fragments merged over a profile (584d3031 added a policy block
        # to vast-knowledge-service.yaml, "Not a runtime profile"); the merged profile states
        # the translation, not the fragment.
        if path.parent.name != "overlays"
        and not path.name.endswith(".local.yaml")
        and isinstance(raw := yaml.safe_load(path.read_text(encoding="utf-8")), dict)
        and "policy" in raw
        and "preservation_mode" in raw["policy"]
    ]


def test_every_committed_profile_states_the_translation_of_its_flags() -> None:
    profiles = committed_profiles()
    assert len(profiles) >= 25
    for path in profiles:
        policy = raw_profile(path.relative_to(ROOT).as_posix())["policy"]
        expected = change_kind_ceiling_payload(
            pose=policy.get("allow_pose_change", False),
            layout=policy.get("allow_layout_change", False),
            global_edit=policy["allow_global_edit"],
        )

        def pairs(entries: list[dict[str, str]]) -> set[tuple[str, str]]:
            return {(item["kind"], item["scope"]) for item in entries}

        assert len(policy["change_kind_ceiling"]) == len(expected), path.name
        assert pairs(policy["change_kind_ceiling"]) == pairs(expected), path.name
        kinds = {item["kind"] for item in policy["change_kind_ceiling"]}
        assert not kinds & OFF_UNTIL_MEASURED, path.name


def test_the_committed_generation_handoff_asks_only_for_the_ungated_kinds() -> None:
    for name in ("dev", "linux-h200", "evaluation/r3-gen-8gb", "evaluation/r3-gen-8gb-correction"):
        suffix = "" if name in {"dev", "linux-h200"} else ".example"
        permissions = raw_profile(f"configs/{name}{suffix}.yaml")["generation_pipeline"][
            "correction"
        ]["permissions"]
        assert permissions["change_kind_ceiling"] == BASE, name


def test_the_h200_profile_ceiling_is_the_five_ungated_kinds_pose_layout_and_three_global() -> None:
    ceiling = raw_profile("configs/linux-h200.yaml")["policy"]["change_kind_ceiling"]
    assert {(item["kind"], item["scope"]) for item in ceiling} == {
        ("attribute", "target"),
        ("object_add", "target"),
        ("object_remove", "target"),
        ("object_replace", "target"),
        ("count", "target"),
        ("pose", "target"),
        ("layout", "target"),
        ("background", "whole_image"),
        ("lighting_or_time", "whole_image"),
        ("style", "whole_image"),
    }


@pytest.mark.parametrize("path", ["configs/dev.yaml", "configs/linux-h200.yaml"])
def test_a_profile_without_the_ceiling_is_refused(path: str) -> None:
    raw = raw_profile(path)
    del raw["policy"]["change_kind_ceiling"]
    with pytest.raises(ValidationError, match="change_kind_ceiling is required explicitly"):
        RuntimeSettings.model_validate(raw)


def test_the_loader_reads_the_ceiling_of_a_committed_profile() -> None:
    resolved = load_runtime_settings("configs/linux-h200.yaml", ROOT)
    assert (ChangeKind.POSE, T) in {
        item.pair for item in resolved.settings.policy.change_kind_ceiling
    }


def test_a_non_default_ceiling_loads_and_an_empty_one_allows_no_edit() -> None:
    raw = raw_profile("configs/external-qwen.example.yaml")
    assert raw["policy"]["change_kind_ceiling"] == BASE
    raw["policy"]["change_kind_ceiling"] = BASE[:2]
    settings = RuntimeSettings.model_validate(raw)
    assert [item.kind.value for item in settings.policy.change_kind_ceiling] == [
        "attribute",
        "object_add",
    ]
    raw["policy"]["change_kind_ceiling"] = []
    assert RuntimeSettings.model_validate(raw).policy.change_kind_ceiling == ()


@pytest.mark.parametrize(
    "entry",
    [
        {"kind": "alter_face", "scope": "target"},
        {"kind": "Pose", "scope": "target"},
        {"kind": "pose ", "scope": "target"},
        {"kind": "p\u043ese", "scope": "target"},  # Cyrillic o
        {"kind": "pose", "scope": "everywhere"},
        {"kind": "expression", "scope": "whole_image"},
        {"kind": "style", "scope": "target"},
        {"kind": "pose"},
        {"scope": "target"},
        {"kind": "pose", "scope": "target", "extra": 1},
        "pose",
        ["pose", "target"],
        None,
    ],
)
def test_an_invalid_ceiling_entry_is_refused(entry: object) -> None:
    raw = raw_profile("configs/external-qwen.example.yaml")
    raw["policy"]["change_kind_ceiling"] = [*BASE, entry]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_a_duplicate_ceiling_entry_is_refused() -> None:
    raw = raw_profile("configs/external-qwen.example.yaml")
    raw["policy"]["change_kind_ceiling"] = [*BASE, BASE[0]]
    with pytest.raises(ValidationError, match="unique"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("flag", "entries"),
    [
        ("allow_pose_change", [{"kind": "pose", "scope": "target"}]),
        ("allow_layout_change", [{"kind": "layout", "scope": "target"}]),
        ("allow_global_edit", [{"kind": "style", "scope": "whole_image"}]),
    ],
)
def test_the_flags_must_agree_with_the_ceiling_both_ways(
    flag: str, entries: list[dict[str, str]]
) -> None:
    # Ceiling lists the kind, the flag is false: refused (the ceiling would out-allow the flag).
    raw = raw_profile("configs/external-qwen.example.yaml")
    assert raw["policy"].get(flag, False) is False
    raw["policy"]["change_kind_ceiling"] = [*BASE, *entries]
    with pytest.raises(ValidationError, match="disagrees with allow_pose_change"):
        RuntimeSettings.model_validate(raw)
    # Flag true, the ceiling lacks the kind: refused (the flag would out-allow the ceiling).
    raw = raw_profile("configs/external-qwen.example.yaml")
    raw["policy"][flag] = True
    with pytest.raises(ValidationError, match="disagrees with allow_pose_change"):
        RuntimeSettings.model_validate(raw)


def test_the_flags_and_the_ceiling_agree_through_the_test_helper() -> None:
    raw = raw_profile("configs/external-qwen.example.yaml")
    with_policy_flags(raw["policy"], allow_pose_change=True, allow_layout_change=True)
    settings = RuntimeSettings.model_validate(raw)
    assert settings.policy.allow_pose_change and settings.policy.allow_layout_change
    assert {item.kind.value for item in settings.policy.change_kind_ceiling} >= {"pose", "layout"}


def test_the_handoff_ceiling_is_required_non_empty_and_inside_the_deployment_ceiling() -> None:
    raw = raw_profile()
    block = raw["generation_pipeline"]["correction"]["permissions"]
    del block["change_kind_ceiling"]
    with pytest.raises(ValidationError, match="must declare every key"):
        RuntimeSettings.model_validate(raw)
    raw = raw_profile()
    raw["generation_pipeline"]["correction"]["permissions"]["change_kind_ceiling"] = []
    with pytest.raises(ValidationError, match="must list a kind"):
        RuntimeSettings.model_validate(raw)
    # Inside the deployment ceiling: narrower loads, wider is refused by name.
    raw = raw_profile()
    raw["generation_pipeline"]["correction"]["permissions"]["change_kind_ceiling"] = BASE[:1]
    assert RuntimeSettings.model_validate(raw)
    raw = raw_profile()
    raw["policy"]["change_kind_ceiling"] = BASE
    raw["policy"]["allow_pose_change"] = False
    raw["policy"]["allow_layout_change"] = False
    raw["policy"]["allow_global_edit"] = False
    raw["generation_pipeline"]["correction"]["permissions"]["change_kind_ceiling"] = [
        *BASE[:2],
    ]
    narrower = RuntimeSettings.model_validate(raw)
    assert narrower.policy.change_kind_ceiling
    raw["policy"]["change_kind_ceiling"] = BASE[:1]
    with pytest.raises(ValidationError, match=r"permissions\.change_kind_ceiling exceeds policy"):
        RuntimeSettings.model_validate(raw)


def test_the_handoff_flags_must_agree_with_its_ceiling() -> None:
    raw = raw_profile()
    block = raw["generation_pipeline"]["correction"]["permissions"]
    with_permission_flags(block, layout_change=True)
    assert RuntimeSettings.model_validate(raw)
    block["change_kind_ceiling"] = BASE
    with pytest.raises(ValidationError, match="disagrees with pose_change"):
        RuntimeSettings.model_validate(raw)


def test_the_default_policy_of_a_standalone_service_profile_allows_no_edit() -> None:
    assert PolicySettings.model_fields["change_kind_ceiling"].is_required()
    default = RuntimeSettings.model_fields["policy"].default
    assert default.change_kind_ceiling == ()
    assert not default.allow_pose_change and not default.allow_global_edit


# CorrectionPolicy (wire 0.5): the request side.


def test_a_wire_05_policy_carries_no_kinds_and_keeps_its_digest() -> None:
    policy = CorrectionPolicy(allow_cloud=True, max_extra_vlm_calls=2)
    dumped = policy.model_dump(mode="json")
    assert "change_kinds" not in dumped
    # The digest of a stored policy is the hash of its canonical JSON: unchanged by R-259.
    canonical = json.dumps(dumped, sort_keys=True, separators=(",", ":"), allow_nan=False)
    assert policy_sha256(policy) == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert set(dumped) == {
        "allow_cloud",
        "allow_pose_change",
        "allow_layout_change",
        "allow_global_edit",
        "placement_approval",
        "preservation_mode",
        "require_same_size",
        "reference_asset_paste",
        "generated_region_reinsert",
        "max_edit_rounds",
        "allow_partial_result",
        "max_reference_images",
        "max_extra_vlm_calls",
    }
    # An old stored policy deserialises unchanged and round-trips to the same bytes.
    assert CorrectionPolicy.model_validate(dumped).model_dump(mode="json") == dumped


def test_the_flag_defaults_stay_readable_from_the_model_fields() -> None:
    # best_effort_edit reads stored requests through ``CorrectionPolicy.model_fields``.
    for key in ("allow_pose_change", "allow_layout_change", "allow_global_edit"):
        assert CorrectionPolicy.model_fields[key].default is False


def test_the_flag_implied_kinds_are_the_effective_request() -> None:
    assert CorrectionPolicy().effective_change_kinds() == legacy_pairs(
        pose=False, layout=False, global_edit=False
    )
    assert (ChangeKind.POSE, T) in CorrectionPolicy(allow_pose_change=True).effective_change_kinds()
    assert (ChangeKind.STYLE, W) in CorrectionPolicy(
        allow_global_edit=True
    ).effective_change_kinds()


def test_explicit_request_kinds_are_the_effective_request_and_must_agree_with_the_flags() -> None:
    policy = CorrectionPolicy(
        allow_global_edit=True,
        change_kinds=[
            {"kind": "style", "scope": "whole_image"},
            {"kind": "attribute", "scope": "target"},
        ],  # type: ignore[arg-type]
    )
    assert policy.effective_change_kinds() == {(ChangeKind.STYLE, W), (ChangeKind.ATTRIBUTE, T)}
    assert policy.model_dump(mode="json")["change_kinds"] == [
        {"kind": "attribute", "scope": "target"},
        {"kind": "style", "scope": "whole_image"},
    ] or policy.model_dump(mode="json")["change_kinds"] == [
        {"kind": "style", "scope": "whole_image"},
        {"kind": "attribute", "scope": "target"},
    ]
    with pytest.raises(ValidationError, match="disagrees with allow_pose_change"):
        pose: Any = [{"kind": "pose", "scope": "target"}]
        CorrectionPolicy(change_kinds=pose)
    attribute: Any = [{"kind": "attribute", "scope": "target"}]
    with pytest.raises(ValidationError, match="disagrees with allow_pose_change"):
        CorrectionPolicy(
            allow_pose_change=True,
            change_kinds=attribute,
        )


@pytest.mark.parametrize(
    "extra",
    [
        {"change_kinds": [{"kind": "deepfake", "scope": "target"}]},
        {"change_kinds": [{"kind": "*", "scope": "target"}]},
        {"change_kinds": ["*"]},
        {"change_kinds": [{"kind": "style", "scope": "target"}]},
        {"permitted_change_kinds": ["*"]},
        {"change_kind_ceiling": []},
    ],
)
def test_a_request_with_an_unknown_kind_or_field_is_refused(extra: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CorrectionPolicy.model_validate(extra)


def test_scope_table_has_no_kind_without_a_scope() -> None:
    assert all(SCOPES_BY_KIND[kind] for kind in ChangeKind)


# R-028: structure_verified needs a calibration record.


def test_structure_verified_needs_a_named_calibration_record() -> None:
    raw = raw_profile()
    review = raw["correction"]["review"]
    review["automatic_global_pass"] = "structure_verified"
    with pytest.raises(ValidationError, match="structure_calibration is required"):
        RuntimeSettings.model_validate(raw)
    review["structure_calibration"] = {"run_id": "calib-run-1", "report_sha256": "b" * 64}
    settings = RuntimeSettings.model_validate(copy.deepcopy(raw))
    assert settings.correction is not None
    record = settings.correction.review.structure_calibration
    assert record is not None and record.run_id == "calib-run-1"


@pytest.mark.parametrize(
    "record",
    [
        {"run_id": "", "report_sha256": "b" * 64},
        {"run_id": "r 1", "report_sha256": "b" * 64},
        {"run_id": "r1", "report_sha256": "B" * 64},
        {"run_id": "r1", "report_sha256": "b" * 63},
        {"run_id": "r1"},
        {"report_sha256": "b" * 64},
        {"run_id": "r1", "report_sha256": "b" * 64, "extra": 1},
    ],
)
def test_a_malformed_calibration_record_is_refused(record: dict[str, Any]) -> None:
    raw = raw_profile()
    raw["correction"]["review"]["automatic_global_pass"] = "structure_verified"
    raw["correction"]["review"]["structure_calibration"] = record
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_a_calibration_record_without_structure_verified_is_refused() -> None:
    raw = raw_profile()
    assert raw["correction"]["review"]["automatic_global_pass"] == "completed_unverified_only"
    raw["correction"]["review"]["structure_calibration"] = {
        "run_id": "calib-run-1",
        "report_sha256": "b" * 64,
    }
    with pytest.raises(ValidationError, match="only valid with"):
        RuntimeSettings.model_validate(raw)


def test_no_committed_profile_selects_structure_verified() -> None:
    for path in tracked_configs(ROOT, "*.yaml"):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        review = (raw.get("correction") or {}).get("review") if isinstance(raw, dict) else None
        if isinstance(review, dict):
            assert review.get("automatic_global_pass") != "structure_verified", path.name
            assert "structure_calibration" not in review, path.name
