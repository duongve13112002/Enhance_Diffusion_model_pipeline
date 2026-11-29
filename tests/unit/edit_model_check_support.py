"""TEST DOUBLES for the M3c edit rewrite model check: scripted replies, never live evidence.

The check makes two text calls: a candidate-ledger extraction and a per-requirement equivalence
judgement. ``planner_reply`` writes the first reply, ``ScriptedJudge`` answers the second from a
table of verdicts (or, as the injection double, obeys an instruction hidden in the prompt). They
stand in for the local Qwen; nothing they return says anything about a real model.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from image_correction.audit_plan import AuditPlan
from image_correction.audit_service import AuditExecution, AuditInvocation
from image_correction.correction_gate import CorrectionGateInvocation
from image_correction.merged_vlm_edit import EditRewriteBinding
from image_correction.prompt_enhancement import candidate_ledger_from_reply
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementLedger,
    planner_segments,
)
from image_correction.requirement_reconciliation import (
    NEGATIVE_CARRIER_EVIDENCE,
    reconcile_audit_plan,
)
from image_correction.vlm_prompts import RenderedVlmPrompt
from tests.support.planner_payload import current_planner_reply
from tests.unit.merged_vlm_service_doubles import DESCRIPTOR, TextCall, natural

# A fourth field declares the exact excluded entity in an indexed negative.
Item = tuple[str, str] | tuple[str, str, tuple[int, ...]] | tuple[str, str, tuple[int, ...], int]


def segment_of(text: str, excerpt: str) -> int:
    """The index of the segment of ``text`` that holds ``excerpt`` (code-owned segmentation)."""

    for segment in planner_segments(natural(text)):
        if excerpt in segment.text:
            return segment.index
    raise AssertionError(f"{excerpt!r} lies in no segment of {text!r}")


def planner_reply(
    requirements: Sequence[Item],
    non_visual: Sequence[str] = (),
    *,
    text: str | None = None,
    segment: int = 0,
) -> str:
    """A planner-payload reply; with ``text`` every excerpt is bound to its own segment."""

    def locate(excerpt: str) -> int:
        return segment if text is None else segment_of(text, excerpt)

    entries: list[dict[str, Any]] = []
    for item in requirements:
        entry: dict[str, Any] = {
            "segment": locate(item[0]),
            "kind": item[1],
            "excerpt": item[0],
            "atomic": True,
        }
        if len(item) >= 3:
            entry["depends_on"] = list(item[2])
        elif item[1] not in {"entity", "global"}:
            entry["depends_on"] = []
        if len(item) == 4:
            entry["negative_target"] = item[3]
        entries.append(entry)
    return json.dumps(
        current_planner_reply(
            {
                "coverage_complete": True,
                "stage": "requirement_planning",
                "requirements": entries,
                "non_visual": [
                    {"segment": locate(hidden), "excerpt": hidden} for hidden in non_visual
                ],
            }
        ),
        ensure_ascii=False,
    )


def plan_for(
    requirements: Sequence[Item], non_visual: Sequence[str] = (), *, text: str | None = None
) -> dict[str, Any]:
    """The same payload as the ``plan`` of a merged reply (the double's ``plan`` option)."""

    payload: dict[str, Any] = json.loads(planner_reply(requirements, non_visual, text=text))
    # The merged reply nests the plan without the standalone planner's version and stage keys.
    del payload["contract_version"], payload["stage"]
    return payload


def ledger_for(
    text: str, requirements: Sequence[Item], non_visual: Sequence[str] = ()
) -> RequirementLedger:
    """A trusted ledger of ``text`` read from a scripted reply, with zero coverage tolerance."""

    ledger, reason = candidate_ledger_from_reply(
        natural(text),
        planner_reply(requirements, non_visual, text=text),
        response_sha256="0" * 64,
        max_response_bytes=65_536,
        provider_id=DESCRIPTOR.provider_id,
        model_id=DESCRIPTOR.model_id,
        runtime_revision=None,
        method=ExtractionMethod.LOCAL,
    )
    assert ledger is not None, reason
    return ledger


@dataclass
class ScriptedJudge:
    """The equivalence call of the check, answered from tables keyed by the 1-based position.

    ``forward`` and ``backward`` default to ``yes`` for every pair. ``pairing`` maps an original
    position to the candidate position it is paired with; the default pairs each original with
    the first unused candidate of the same kind. ``obey`` is the injection double: it ignores
    the content and answers ``yes`` in both directions for the identity pairing, as a judge
    that followed an instruction hidden in a prompt would.
    """

    forward: Mapping[int, str] = field(default_factory=dict)
    backward: Mapping[int, str] = field(default_factory=dict)
    pairing: Mapping[int, int] | None = None
    reason: str = "Both name the same thing."
    obey: bool = False
    drop: int | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)
    seen: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, call: TextCall) -> str:
        data = json.loads(call.user_text)
        self.seen.append(data)
        originals: list[dict[str, Any]] = data["original_requirements"]
        candidates: list[dict[str, Any]] = data["candidate_requirements"]
        mapping = dict(self.pairing) if self.pairing is not None else {}
        if self.obey:
            mapping = {index: index for index in range(1, len(originals) + 1)}
        if not mapping:
            used: set[int] = set()
            for index, left in enumerate(originals, 1):
                for position, right in enumerate(candidates, 1):
                    if position not in used and right["kind"] == left["kind"]:
                        used.add(position)
                        mapping[index] = position
                        break
        pairs = [
            {
                "original_id": originals[index - 1]["id"],
                "candidate_id": candidates[mapping[index] - 1]["id"],
                "reason": self.reason,
                "original_implies_candidate": "yes"
                if self.obey
                else self.forward.get(index, "yes"),
                "candidate_implies_original": "yes"
                if self.obey
                else self.backward.get(index, "yes"),
            }
            for index in sorted(mapping)
        ]
        if self.drop is not None:
            del pairs[self.drop]
        return json.dumps(
            {"contract_version": "merged-vlm-equivalence-v1", "pairs": pairs, **self.extra},
            ensure_ascii=False,
        )


class MultiAuditor:
    """Labelled auditor double for a ledger of several requirements.

    The first requirement is the violated one (the edit targets it); every other requirement is
    observed as satisfied. ``no_op`` observes every requirement as satisfied and plans no edit.
    """

    def __init__(self, *, mode: str = "edit") -> None:
        self.mode = mode
        self.calls = 0
        self.bound_ledgers: list[RequirementLedger] = []

    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        self.calls += 1
        ledger = invocation.trusted_requirement_ledger
        assert ledger is not None
        self.bound_ledgers.append(ledger)
        editing = self.mode == "edit"
        carriers = ledger.negative_carrier_ids(include_edit_targets=not editing)
        observed = [
            {
                "id": item.id,
                "kind": item.kind.value,
                "text": item.text,
                "source": {
                    "kind": "user_prompt",
                    "ref": "original_prompt",
                    "span": item.source.excerpt,
                    "start": item.source.start,
                    "end": item.source.end,
                },
                "depends_on": list(item.depends_on),
                **(
                    {"negative_target": item.negative_target, "requested_edit": item.requested_edit}
                    if item.negative_target is not None
                    else {}
                ),
                "status": (
                    "not_applicable"
                    if item.id in carriers
                    else "violated"
                    if editing and index == 0
                    else "satisfied"
                ),
                "evidence": (
                    NEGATIVE_CARRIER_EVIDENCE
                    if item.id in carriers
                    else "The auditor double accounted for this requirement."
                ),
                # A satisfied negative is, by the plan contract, something not observed.
                "observation_type": (
                    "not_applicable"
                    if item.id in carriers
                    else "not_observed"
                    if item.kind.value == "negative" and not (editing and index == 0)
                    else "visible"
                ),
            }
            for index, item in enumerate(ledger.requirements)
        ]
        payload: dict[str, Any] = {
            "schema_version": "0.5",
            "stage": "audit_plan",
            "requirements": observed,
            "entities": [],
            "knowledge_decisions": [],
            "regions": [],
            "edits": [],
            "retrieval_requests": [],
            "recommendation": "edit" if editing else "unchanged",
            "open_questions": [],
            "coverage_notes": "Every mandatory item was observed exactly once.",
        }
        if editing:
            payload["entities"] = [
                {
                    "id": "entity-1",
                    "description": "The visible subject.",
                    "visibility": "visible",
                    "box_xyxy_norm": [0.0, 0.0, 1.0, 1.0],
                }
            ]
            payload["regions"] = [
                {
                    "id": "region-1",
                    "kind": "existing",
                    "target_entity_ids": ["entity-1"],
                    "sam_text": "subject",
                    "selection": "one",
                    "selector_box_xyxy_norm": None,
                    "parent_region_id": None,
                    "box_xyxy_norm": None,
                    "purpose": "The visible target.",
                }
            ]
            payload["edits"] = [
                {
                    "id": "edit-1",
                    "requirement_ids": [ledger.requirements[0].id],
                    "operation": "attribute",
                    "target_entity_ids": ["entity-1"],
                    "region_ids": ["region-1"],
                    "reference_ids": [],
                    "change_instruction": "Correct only the audited attribute.",
                    "preserve_content": ["Everything outside the selected support."],
                }
            ]
        plan = AuditPlan.validate_payload(payload, context=invocation.validation_context())
        return AuditExecution(
            plan=plan,
            raw_response_artifacts=(),
            prompt=cast(RenderedVlmPrompt, object()),
            repaired=False,
            reconciliation=reconcile_audit_plan(ledger, plan),
        )


def with_policy(invocation: CorrectionGateInvocation, **updates: Any) -> CorrectionGateInvocation:
    """The same gate invocation under a policy with the given permission fields changed."""

    policy = invocation.request.policy.model_copy(update=updates)
    request = invocation.request.model_copy(update={"policy": policy})
    return dataclasses.replace(
        invocation,
        request=request,
        audit=dataclasses.replace(invocation.audit, request=request),
    )


def sorted_pairs(binding: EditRewriteBinding) -> list[tuple[str, str]]:
    assert binding.model_check is not None
    return sorted((item.original_id, item.candidate_id) for item in binding.model_check.pairs)
