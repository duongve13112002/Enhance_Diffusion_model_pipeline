"""Route-attempt seam of the bound edit rewrite (R3-MERGED-VLM M3b).

The gate binds an admitted, model-written edit prompt into the review bundle, so the bundle
digest every authorization carries covers it. Each route attempt asks the registry for it again
(the durable bundle, re-read and compared with the authorization) and adds it to the *first
full-plan pass* only, as ``SupportAssemblyRequest.rewritten_intent``. The compilers then render
it as one additive section; nothing else about the request, support or verification changes.

Fail-closed rules, in order:

* merged step off: no registry read and no change (the identity);
* the route has no rewrite form (SDXL CLIP): no change;
* the stored bundle differs from the authorization, or the recorded permissions differ from the
  verified request policy: the attempt fails (``EditRewriteChangedError``), the compiled text is
  never silently substituted for a tampered record;
* no rewrite in the bundle, a reference of any kind in the plan or the support, or an automatic
  reference overlay: no change. The pre-review token count equals the final prompt only without
  references, so the gate's fit check is exact exactly where the rewrite is applied.

Re-edit rounds and reference passes are given the support without the field by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final

from image_correction.config import ResolvedRuntimeSettings
from image_correction.correction_jobs import CorrectionJobStoreError
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
)
from image_correction.support_assembly import SupportAssemblyRequest

# Protocol-bound closed reasons of one route attempt's decision.
APPLIED: Final = "applied"
MERGED_OFF: Final = "merged_off"
NO_REWRITE_FORM: Final = "route_has_no_rewrite_form"
NO_REWRITE: Final = "no_rewrite"
REFERENCES_PRESENT: Final = "references_present"
EDIT_REWRITE_CHANGED: Final = "edit_rewrite_changed"


class EditRewriteChangedError(ReviewedAuthorizationError):
    """The stored rewrite no longer matches what the authorization was minted against."""


@dataclass(frozen=True, slots=True)
class EditRewriteDecision:
    """What one route attempt did with the bound rewrite (a closed reason, never text)."""

    applied: bool
    reason: str


def prepare_edit_rewrite_support(
    *,
    registry: ReviewedExecutionRegistry,
    authorization: ReviewedExecutionAuthorization,
    support: SupportAssemblyRequest,
    resolved: ResolvedRuntimeSettings,
    route_has_rewrite_form: bool,
) -> tuple[SupportAssemblyRequest, EditRewriteDecision]:
    """Return the support of the first full-plan pass, with the bound rewrite when it applies."""

    merged = resolved.settings.merged_vlm
    if merged is None or merged.mode != "on":
        return support, EditRewriteDecision(False, MERGED_OFF)
    if not route_has_rewrite_form:
        return support, EditRewriteDecision(False, NO_REWRITE_FORM)
    try:
        binding = registry.edit_rewrite(authorization)
    except (ReviewedAuthorizationError, CorrectionJobStoreError, ValueError) as error:
        raise EditRewriteChangedError(EDIT_REWRITE_CHANGED) from error
    if binding is None:
        return support, EditRewriteDecision(False, NO_REWRITE)
    policy = support.policy
    if (
        support.job_id != authorization.job_id
        or support.reviewed_plan != authorization.support_request.reviewed_plan
        or policy != authorization.support_request.policy
        or binding.allow_pose_change != policy.allow_pose_change
        or binding.allow_layout_change != policy.allow_layout_change
    ):
        raise EditRewriteChangedError(EDIT_REWRITE_CHANGED)
    evidence = support.evidence
    if (
        support.auto_references is not None
        or support.auto_reference_use is not None
        or any(edit.reference_ids for edit in support.reviewed_plan.plan.edits)
        or (evidence is not None and (evidence.reference_bindings or evidence.reference_images))
    ):
        return support, EditRewriteDecision(False, REFERENCES_PRESENT)
    return replace(support, rewritten_intent=binding.intent()), EditRewriteDecision(True, APPLIED)


__all__ = [
    "APPLIED",
    "EDIT_REWRITE_CHANGED",
    "MERGED_OFF",
    "NO_REWRITE",
    "NO_REWRITE_FORM",
    "REFERENCES_PRESENT",
    "EditRewriteChangedError",
    "EditRewriteDecision",
    "prepare_edit_rewrite_support",
]
