"""R3-AUTO-MODE configuration: committed profiles, explicit keys, overrides and refusals.

Requirements: R-070 (switched by validated config), R-071/R-160 (decisions 199d, 202a:
automatic is the committed default and the key is explicit in every profile that declares
a review block).
"""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.candidate_coordinator import candidate_settings_from_runtime
from image_correction.config import RuntimeSettings, load_runtime_settings
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
# Committed profiles that run fully automatic by default (R-071).
AUTOMATIC_PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/services/correction.example.yaml",
    "configs/r1-gemini-planner-e2e.example.yaml",
    "configs/r1-white-mug-e2e.example.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)
# Declared review blocks that stay non-automatic, each for a documented reason: the
# automatic guard refuses their non-production routes (evaluation and external runtimes).
NON_AUTOMATIC_PROFILES = {
    "configs/external-vllm-omni-flux2-klein.example.yaml": "policy_selectable",
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": "policy_selectable",
    "configs/r1-c06-three-route-evaluation.example.yaml": "always_review",
    "configs/r1-private-flux-evaluation.example.yaml": "policy_selectable",
}


def _payload(path: str = "configs/dev.yaml") -> dict[str, Any]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


@pytest.mark.parametrize("path", AUTOMATIC_PROFILES)
def test_committed_profiles_default_to_automatic_with_explicit_keys(path: str) -> None:
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    review = raw["correction"]["review"]
    assert review["mode"] == "automatic"
    # R-192 (user decision 215): the deployment attests that it composes no protected masks.
    assert review["automatic_protected_evidence"] == "deployment_attests_no_masks"
    assert review["automatic_global_pass"] == "completed_unverified_only"
    resolved = load_runtime_settings(path, ROOT)
    candidate = candidate_settings_from_runtime(resolved)
    assert candidate.review_mode.value == "automatic"
    assert candidate.automatic_global_pass == "completed_unverified_only"


@pytest.mark.parametrize("path", sorted(NON_AUTOMATIC_PROFILES))
def test_profiles_with_non_production_routes_keep_their_documented_review_mode(
    path: str,
) -> None:
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    review = raw["correction"]["review"]
    assert review["mode"] == NON_AUTOMATIC_PROFILES[path]
    assert "automatic_protected_evidence" not in review
    assert "automatic_global_pass" not in review
    resolved = load_runtime_settings(path, ROOT)
    assert candidate_settings_from_runtime(resolved).automatic_global_pass is None


def test_every_committed_profile_declaring_automatic_names_both_keys() -> None:
    """The key is explicit in every profile: nothing relies on a hidden source default."""

    declared = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        # Ignored operator profiles (*.local.yaml) are not committed.
        if path.name.endswith(".local.yaml"):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        review = (raw.get("correction") or {}).get("review") if isinstance(raw, dict) else None
        if not isinstance(review, dict):
            continue
        if review.get("mode") == "automatic":
            declared.append(path.relative_to(ROOT).as_posix())
            assert {
                "automatic_protected_evidence",
                "automatic_global_pass",
                "automatic_plural_approval",
            } <= set(review)
    assert declared == sorted(AUTOMATIC_PROFILES)


@pytest.mark.parametrize("evidence", ["refuse", "deployment_attests_no_masks"])
@pytest.mark.parametrize("global_pass", ["completed_unverified_only", "structure_verified"])
def test_every_valid_value_loads_and_reaches_the_coordinator_settings(
    evidence: str, global_pass: str
) -> None:
    payload = _payload()
    review = payload["correction"]["review"]
    review["automatic_protected_evidence"] = evidence
    review["automatic_global_pass"] = global_pass
    if global_pass == "structure_verified":
        # R-028: the profile names the calibration that qualified the thresholds.
        review["structure_calibration"] = {"run_id": "calib-run-1", "report_sha256": "a" * 64}
    resolved = replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )
    assert resolved.settings.correction is not None
    assert resolved.settings.correction.review.automatic_protected_evidence == evidence
    assert candidate_settings_from_runtime(resolved).automatic_global_pass == global_pass


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"automatic_protected_evidence": None}, "requires automatic_protected_evidence"),
        ({"automatic_global_pass": None}, "requires automatic_protected_evidence"),
        ({"automatic_plural_approval": None}, "requires automatic_protected_evidence"),
        ({"automatic_plural_approval": "allow"}, "automatic_plural_approval"),
        ({"automatic_plural_approval": True}, "automatic_plural_approval"),
        ({"automatic_protected_evidence": "attest"}, "automatic_protected_evidence"),
        ({"automatic_global_pass": "always"}, "automatic_global_pass"),
        ({"automatic_global_pass": ""}, "automatic_global_pass"),
        ({"automatic_protected_evidence": True}, "automatic_protected_evidence"),
        ({"unknown_automatic_key": "x"}, "unknown_automatic_key"),
    ],
)
def test_invalid_or_missing_automatic_keys_are_refused(
    changes: dict[str, Any], message: str
) -> None:
    payload = _payload()
    payload["correction"]["review"].update(changes)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("mode", ["always_review", "policy_selectable"])
def test_automatic_keys_are_refused_outside_automatic_mode(mode: str) -> None:
    payload = without_partial_results(_payload())
    payload["correction"]["review"]["mode"] = mode
    with pytest.raises(ValueError, match="require review mode automatic"):
        RuntimeSettings.model_validate(payload)
    payload["correction"]["review"].pop("automatic_protected_evidence")
    payload["correction"]["review"].pop("automatic_global_pass")
    payload["correction"]["review"].pop("automatic_plural_approval")
    payload["correction"]["review"].pop("automatic_add")
    payload["correction"]["review"].pop("automatic_count_removal")
    # Without automatic count reading one object kind is placed (I1, decision 282b).
    payload["placement_planning"]["max_placements_per_audit"] = 1
    loaded = RuntimeSettings.model_validate(payload)
    assert loaded.correction is not None and loaded.correction.review.mode == mode


def test_overriding_the_default_to_a_human_mode_is_possible_per_profile() -> None:
    """always_review and policy_selectable stay available as explicit overrides."""

    for mode in ("always_review", "policy_selectable"):
        payload = without_partial_results(copy.deepcopy(_payload()))
        review = payload["correction"]["review"]
        review["mode"] = mode
        del (
            review["automatic_protected_evidence"],
            review["automatic_global_pass"],
            review["automatic_plural_approval"],
        )
        del review["automatic_add"], review["automatic_count_removal"]
        # Without automatic count reading one object kind is placed (I1, decision 282b).
        payload["placement_planning"]["max_placements_per_audit"] = 1
        resolved = replace(
            load_runtime_settings("configs/dev.yaml", ROOT),
            settings=RuntimeSettings.model_validate(payload),
        )
        assert candidate_settings_from_runtime(resolved).review_mode.value == mode
        assert candidate_settings_from_runtime(resolved).automatic_global_pass is None


@pytest.mark.parametrize("chain", ["ordered", "fallback"])
def test_automatic_mode_still_refuses_a_non_production_route(chain: str) -> None:
    payload = _payload()
    policy = payload["correction"]["candidate_policy"]
    # Decision 282c: a fallback route runs inside the same automatic job, so it is guarded too.
    if chain == "fallback":
        policy["fallback_service_ids"] = ["sdxl-images-edit"]
    service = policy["ordered_service_ids"][0] if chain == "ordered" else "sdxl-images-edit"
    payload["editor"]["services"][service].update(production_eligible=False, evaluation_only=True)
    with pytest.raises(ValueError, match="automatic review cannot use non-production"):
        RuntimeSettings.model_validate(payload)
