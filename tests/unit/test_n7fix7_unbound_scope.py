"""n7fix7: a reply whose dependency names a typed negative is a typed refusal, never a KeyError.

Haiku lmf691 row B05 ended as a bare ``KeyError``. A refused first reply is bound again, without the
strict payload model, to recover its negative scopes (``raw_negative_scope_baseline``). A typed
negative's bound key carries its scope, so a ``depends_on`` that names one found no carrier id.
CPU only; no provider call.
"""

from __future__ import annotations

import pytest

from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    PlannerRequirementItem,
    RequirementPlannerPayload,
    _resolve_planner_reply,
    raw_negative_scope_baseline,
)


def _original() -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="n7fix7-prompt",
        role=PromptRole.ORIGINAL,
        raw_content="a rabbit not on grass",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _row(kind: str, excerpt: str, **extra: object) -> dict[str, object]:
    return {"segment": 0, "kind": kind, "excerpt": excerpt, "atomic": True, **extra}


def _reply(rows: list[dict[str, object]]) -> dict[str, object]:
    return {
        "contract_version": "5",
        "coverage_complete": True,
        "requirements": rows,
        "non_visual": [],
        "source_selectors": [],
    }


def _depends_on_negative() -> list[dict[str, object]]:
    return [
        _row("entity", "rabbit", depends_on=[]),
        _row("entity", "grass", depends_on=[]),
        _row("negative", "not on grass", depends_on=[0, 1], negative_target="predicate"),
        _row("relation", "on", depends_on=[2, 0]),
    ]


def test_dependency_on_a_typed_negative_does_not_raise_in_the_raw_baseline() -> None:
    baseline = raw_negative_scope_baseline(_original(), _reply(_depends_on_negative()))
    assert baseline is not None
    assert len(baseline.declared) == 1


def test_dependency_on_a_typed_negative_is_a_binding_unbound_issue() -> None:
    payload = RequirementPlannerPayload.model_construct(
        contract_version="4",
        requirements=tuple(
            PlannerRequirementItem.model_validate(r) for r in _depends_on_negative()
        ),
    )
    _, issues, _, _ = _resolve_planner_reply(_original(), payload, edit_instruction=False)
    unbound = [issue for issue in issues if issue.code == "binding_unbound"]
    assert [issue.item for issue in unbound] == [3]
    assert all(issue.blocking for issue in unbound)


@pytest.mark.parametrize("dependency", [[0, 1], [1, 0]])
def test_a_negative_with_its_participants_binds_without_an_issue(dependency: list[int]) -> None:
    rows = [
        _row("entity", "rabbit", depends_on=[]),
        _row("entity", "grass", depends_on=[]),
        _row("negative", "not on grass", depends_on=dependency, negative_target="predicate"),
    ]
    payload = RequirementPlannerPayload.model_construct(
        contract_version="4",
        requirements=tuple(PlannerRequirementItem.model_validate(r) for r in rows),
    )
    _, issues, _, _ = _resolve_planner_reply(_original(), payload, edit_instruction=False)
    assert "binding_unbound" not in {issue.code for issue in issues}
