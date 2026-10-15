"""Negation checks for added candidates (R3-CONCEPT-RETRIEVAL levers (a1) and (a2)).

Fail-closed allowlist invariant (decisions 130, 385): a candidate that only an added
channel supports (``flagged_only``, ``whole_only``, ``restored_only``) is accept-eligible
only when its check is ``passed``; ``failed`` and ``not_run`` both go to review, and a real
negation of the original prompt is always refused.

- (a1) ``structural_check``, for ``whole_only`` (v1, PM-approved): the whole prompt reads no
  negation scope, so it passes only when the prompt's mention plan refused nothing and
  holds no negated, unverifiable or ambiguous span and no flagged window.
- (a2), for ``flagged_only`` and ``restored_only``: not written. Its support rule (which
  restored mention backs a concept) waits for the pre-mortem catalogue (decision 130).

Neither check is wired into acceptance yet (PM, 2026-10-16): the evaluation reports added
candidates as ``not_run``.
"""

from __future__ import annotations

from typing import Literal

from image_correction.concept_mentions import MentionPlan

StructuralCheck = Literal["passed", "failed"]


def structural_check(plan: MentionPlan) -> StructuralCheck:
    """(a1): ``passed`` only for a plan with no refusal, no exclusion, no rule-6 span and no
    window marked unverifiable or ambiguous; anything else is ``failed``."""

    if not isinstance(plan, MentionPlan):
        raise TypeError("plan must be a MentionPlan")
    if (
        plan.refusal is not None
        or plan.excluded
        or plan.ambiguous
        or plan.ambiguous_windows
        or not plan.windows
        or any(w.negation_unverifiable or w.negation_ambiguous for w in plan.windows)
    ):
        return "failed"
    return "passed"


__all__ = ["StructuralCheck", "structural_check"]
