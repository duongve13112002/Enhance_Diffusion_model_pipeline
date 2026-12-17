"""R-195: limits that remain are named, quantitative and free of user text.

Covers the E2 route chain (no silent slice), the A13 preservation list (no clamp), the G5
generation details, and the R2 reference-budget message. A10, A15, G1, G4, P2, P3 and E1
messages are asserted beside their existing tests.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_audit_plan import valid_plan, validate
from test_flux2_generation import policy

from image_correction.config import CorrectionCandidatePolicySettings
from image_correction.contracts import ImageSize
from image_correction.correction_production import _budget_refusal, _route_budget_finding
from image_correction.image_generation import GenerationError, limit_detail, normalize_generation
from image_correction.observation_audit import preservation_goals
from tests.unit.test_correction_production import _budget_route, _qwen_double
from tests.unit.test_missing_object_placement import SAT, make_ledger, verdicts

_ROUTE_IDS = st.lists(st.sampled_from([f"r{index}" for index in range(80)]), unique=True)


@given(
    _ROUTE_IDS.filter(lambda ids: 1 <= len(ids) <= 64),
    _ROUTE_IDS.filter(lambda ids: len(ids) <= 64),
)
def test_the_route_chain_is_the_whole_order_then_fallback_or_a_named_refusal(
    ordered: list[str], fallback: list[str]
) -> None:
    # Decision 282c: edit rounds never slice the chain; an overlap is refused, not merged.
    if set(ordered) & set(fallback):
        with pytest.raises(ValueError, match="fallback list repeats an ordered editor service"):
            CorrectionCandidatePolicySettings(
                mode="ordered", ordered_service_ids=ordered, fallback_service_ids=fallback
            )
        return
    policy = CorrectionCandidatePolicySettings(
        mode="ordered", ordered_service_ids=ordered, fallback_service_ids=fallback
    )
    assert policy.route_chain == (*ordered, *fallback)


def test_every_satisfied_requirement_is_a_preservation_goal_without_a_clamp() -> None:
    # A13: nine satisfied requirements are nine goals; no fixed number drops the rest.
    animals = ["fox", "cat", "dog", "owl", "hen", "pig", "cow", "bee", "ant"]
    texts = [f"a {name}" for name in animals]
    ledger = make_ledger(", ".join(texts), [("entity", text) for text in texts])
    goals = preservation_goals(ledger, verdicts(*[SAT] * len(texts)))
    assert goals == tuple(texts)


def test_a_generation_count_beyond_the_dev_profile_bound_names_both_numbers() -> None:
    # G5: the refusal carries the requested n and the bound, not the request.
    with pytest.raises(GenerationError) as refused:
        normalize_generation({"prompt": "a mug", "n": 3}, policy())
    assert refused.value.code == "inference_setting_out_of_bounds"
    assert refused.value.detail == limit_detail("n", 3, 2, what="bound")
    assert refused.value.detail == "n: 3 requested, bound 2"


def test_a_generation_prompt_over_the_character_limit_names_the_limit_not_the_text() -> None:
    settings = policy()
    text = "p" * (settings.max_prompt_characters + 1)
    with pytest.raises(GenerationError) as refused:
        normalize_generation({"prompt": text}, settings)
    assert refused.value.code == "invalid_prompt"
    assert refused.value.detail == (
        f"prompt: {len(text)} requested, character limit {settings.max_prompt_characters}"
    )
    assert text not in refused.value.detail


@pytest.mark.parametrize("size", ["32x31", "8x8", "16x24"])
def test_a_generation_size_outside_the_geometry_names_the_side(size: str) -> None:
    with pytest.raises(GenerationError) as refused:
        normalize_generation({"prompt": "a mug", "size": size}, policy())
    assert refused.value.code == "size_geometry_unsupported"
    assert refused.value.detail.startswith("size: side ")


def _refusal(plan: Any, max_reference_images: int) -> str:
    route = _budget_route(_qwen_double(), max_references=max_reference_images)
    finding = _route_budget_finding(
        {route.route_id: route}, route.route_id, plan, ImageSize(width=256, height=256), None
    )
    assert finding is not None
    return _budget_refusal(finding)


def test_the_qwen_budget_refusal_names_the_reference_count_when_it_is_the_cause() -> None:
    plan = validate(valid_plan())
    referenced = len({ref for edit in plan.edits for ref in edit.reference_ids})
    assert referenced >= 1
    assert _refusal(plan, referenced - 1).endswith(
        f"{referenced} reference images requested, the route allows {referenced - 1}"
    )
    # Within the reference limit, another budget failed: the message does not blame the count.
    assert _refusal(plan, referenced) == "Prompt budget is unsupported before authorization"
