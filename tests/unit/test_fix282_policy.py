"""Request policy for rounds and reference budgets, and the SAM plural bound (282c, D5, D7)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import SupportPreviewSettings
from image_correction.contracts import CorrectionPolicy
from image_correction.sam3_contracts import SamQuery
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
PLURAL_PROFILES = sorted(
    path.relative_to(ROOT).as_posix()
    for path in tracked_configs(ROOT, "*.yaml")
    # Ignored operator profiles (*.local.yaml) are not committed and pin their own values.
    if not path.name.endswith(".local.yaml")
    and "max_plural_candidates" in path.read_text(encoding="utf-8")
)


def test_unset_policy_defers_rounds_and_references_to_the_deployment() -> None:
    policy = CorrectionPolicy()
    assert policy.max_edit_rounds is None
    assert policy.max_reference_images is None
    assert policy.allow_partial_result is False
    assert policy.reference_budget(5) == 5


@pytest.mark.parametrize("rounds", [1, 2, 100, 101, 10**6])
def test_request_edit_rounds_above_one_load(rounds: int) -> None:
    # Decision 315: the round count is a request choice with no source ceiling; the deployment's
    # own maximum is what clamps it (see the reference-budget tests below).
    assert CorrectionPolicy(max_edit_rounds=rounds).max_edit_rounds == rounds


@pytest.mark.parametrize("rounds", [0, -1, True, "2", 2.0])
def test_request_edit_rounds_outside_the_contract_are_refused(rounds: object) -> None:
    with pytest.raises(ValidationError):
        CorrectionPolicy.model_validate({"max_edit_rounds": rounds})


def test_a_partial_result_request_is_a_strict_boolean() -> None:
    assert CorrectionPolicy.model_validate({"allow_partial_result": True}).allow_partial_result
    for value in ("false", "true", 0, 1, None):
        with pytest.raises(ValidationError):
            CorrectionPolicy.model_validate({"allow_partial_result": value})


def test_an_unset_partial_result_request_keeps_the_stored_wire_shape() -> None:
    assert CorrectionPolicy().model_dump()["allow_partial_result"] is False


@pytest.mark.parametrize("value", [-1, True, "2"])
def test_reference_budget_outside_the_contract_is_refused(value: object) -> None:
    with pytest.raises(ValidationError):
        CorrectionPolicy.model_validate({"max_reference_images": value})


@pytest.mark.parametrize("value", [1_001, 10**6])
def test_a_reference_budget_above_one_thousand_loads(value: int) -> None:
    assert CorrectionPolicy(max_reference_images=value).max_reference_images == value


@given(
    route=st.integers(min_value=0, max_value=64),
    requested=st.none() | st.integers(min_value=0, max_value=1_000),
)
def test_reference_budget_never_exceeds_the_route_or_the_request(
    route: int, requested: int | None
) -> None:
    budget = CorrectionPolicy(max_reference_images=requested).reference_budget(route)
    assert 0 <= budget <= route
    if requested is None:
        assert budget == route
    else:
        assert budget == min(route, requested)


def test_the_plural_candidate_setting_is_bounded_by_the_sam_wire_only() -> None:
    # D5 (decision 278): 128 is the SamQuery protocol bound, not a product cap.
    setting = SupportPreviewSettings.model_fields["max_plural_candidates"].metadata
    wire = SamQuery.model_fields["max_candidates"].metadata
    assert setting == wire


@pytest.mark.parametrize("path", PLURAL_PROFILES)
def test_every_committed_profile_uses_the_full_plural_candidate_bound(path: str) -> None:
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    assert raw["correction"]["support_preview"]["max_plural_candidates"] == 128


def test_the_profile_list_covers_both_deployment_profiles() -> None:
    assert {"configs/dev.yaml", "configs/linux-h200.yaml"} <= set(PLURAL_PROFILES)
