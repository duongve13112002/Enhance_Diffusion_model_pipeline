"""Who authored a merged plan: the identity follows the accepted reply's route (M4 fix round 1, F1).

Class: *identity taken from the configured service instead of the route that authored the reply*.
A Claude-accepted ledger that is stamped with the local Qwen identity reads as
``different_provider`` to a Claude verifier, which overstates independence (decision 309: a Claude
route never attests alone). The consumers of the merged identity are swept on both paths:

* generation: ``MergedGenerationPlan.descriptor`` -> ``PlanOutcome.planner_*`` -> the plan
  document, the job record and the acceptance provenance (through
  ``ProductionGenerationStages.plan``);
* edit: the ledger the gate returns (its provider-authored requirements and planner attempts) and
  the identity the same ledger-reading function derives from it.

Every reply comes from the labelled ``TransportDouble`` and ``RouteDouble``; nothing is live.
"""

from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_pipeline import StageContext
from image_correction.generation_pipeline_runtime import _planner_identity
from image_correction.merged_vlm_service import (
    CLAUDE_PROVIDER_FAILURE,
    MergedEscalationError,
)
from image_correction.requirement_ledger import PlannerAttemptKind, PlannerAttemptOutcome
from image_correction.verification_contracts import verification_relation, verification_trust
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.generation_pipeline_doubles import resolved_submission
from tests.unit.merged_vlm_escalation_doubles import (
    CLAUDE_DESCRIPTOR,
    CLAUDE_MODEL,
    RouteDouble,
    answering,
)
from tests.unit.merged_vlm_service_doubles import (
    DESCRIPTOR,
    TransportDouble,
    oracle,
)
from tests.unit.test_correction_gate import ScriptedAuditor
from tests.unit.test_generation_pipeline_runtime import GENERATOR, JOB
from tests.unit.test_merged_vlm_gate_wiring import _invocation, merged_gate
from tests.unit.test_merged_vlm_generation_wiring import CAT, GOLD, HAT, merged_stages

pytestmark = pytest.mark.usefixtures("no_network")

# Verifier provider ids of the Claude lineage that a profile may name.
CLAUDE_VERIFIER_PROVIDERS = ("claude-api", "claude-api-planner", "claude", "anthropic")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def cloud_context(prompt: str = "a red cat") -> StageContext:
    """A generation job whose request allows the cloud (the shared helper is local-only)."""

    return StageContext(
        job_id=JOB,
        submission=resolved_submission(prompt, None, 1, GENERATOR, None, True),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )


def outage() -> TransportDouble:
    return TransportDouble(default=MergedVlmDouble.outage())


def never_independent_of_claude(provider_id: str, model_id: str) -> None:
    """A Claude-authored plan is never ``different_provider`` to a Claude-lineage verifier."""

    for verifier in CLAUDE_VERIFIER_PROVIDERS:
        for verifier_model in (CLAUDE_MODEL, "claude-sonnet-5-5"):
            relation = verification_relation(provider_id, model_id, verifier, verifier_model)
            assert relation != "different_provider", (verifier, verifier_model)
            assert verification_trust(relation, "provider") is False


def test_a_claude_accepted_generation_plan_names_the_claude_route() -> None:
    route = RouteDouble(default=answering(GOLD))
    built, _step = merged_stages(outage(), escalation=route)

    outcome = run(built.plan(cloud_context()))

    assert outcome.merged is not None and outcome.merged.call.route == "claude"
    assert (outcome.planner_provider_id, outcome.planner_model_id) == (
        CLAUDE_DESCRIPTOR.provider_id,
        CLAUDE_MODEL,
    )
    # The plan stage's identity is what the ledger itself says: one author, one identity.
    assert _planner_identity(outcome.ledger) == (outcome.planner_provider_id, CLAUDE_MODEL)
    assert outcome.merged.descriptor == CLAUDE_DESCRIPTOR
    record = outcome.merged.record()
    assert (record["route"], record["model"]) == ("claude", CLAUDE_MODEL)
    never_independent_of_claude(outcome.planner_provider_id, outcome.planner_model_id)
    assert (
        verification_relation(
            outcome.planner_provider_id, outcome.planner_model_id, "claude-api", CLAUDE_MODEL
        )
        == "same_model"
    )


def test_a_local_generation_plan_still_names_the_local_service() -> None:
    # The honest side of the same rule: a Qwen-authored plan IS independent of a Claude verifier.
    transport = TransportDouble(default=oracle(GOLD, prompt="a red cat on a mat"))
    route = RouteDouble(default=answering(GOLD))
    built, _step = merged_stages(transport, escalation=route)

    outcome = run(built.plan(cloud_context()))

    assert outcome.merged is not None and outcome.merged.call.route == "local"
    assert (outcome.planner_provider_id, outcome.planner_model_id) == (
        DESCRIPTOR.provider_id,
        DESCRIPTOR.model_id,
    )
    assert route.calls == []
    relation = verification_relation(
        outcome.planner_provider_id, outcome.planner_model_id, "claude-api", CLAUDE_MODEL
    )
    assert relation == "different_provider"


def test_a_local_plan_after_a_failed_window_call_names_the_local_service() -> None:
    # The window route asked Claude first and it failed; the accepted reply is the local one, so
    # the label records the Claude failure but the author is Qwen.
    error = MergedEscalationError(
        CLAUDE_PROVIDER_FAILURE, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=True
    )
    route = RouteDouble(window=True, default=error)
    built, _step = merged_stages(TransportDouble(default=oracle(GOLD)), escalation=route)

    outcome = run(built.plan(cloud_context()))

    call = outcome.merged.call if outcome.merged is not None else None
    assert call is not None and call.route == "local"
    assert call.escalation is not None and call.escalation.claude_failure == CLAUDE_PROVIDER_FAILURE
    assert (outcome.planner_provider_id, outcome.planner_model_id) == (
        DESCRIPTOR.provider_id,
        DESCRIPTOR.model_id,
    )
    assert _planner_identity(outcome.ledger) == (DESCRIPTOR.provider_id, DESCRIPTOR.model_id)


def test_a_repaired_claude_generation_plan_names_the_claude_route() -> None:
    route = RouteDouble(steps=(answering(GOLD, bad_plan=True), answering(GOLD)))
    built, _step = merged_stages(outage(), escalation=route)

    outcome = run(built.plan(cloud_context()))

    assert outcome.merged is not None and outcome.merged.call.route == "claude"
    assert outcome.merged.call.escalation is not None and outcome.merged.call.escalation.repaired
    assert outcome.planner_provider_id == CLAUDE_DESCRIPTOR.provider_id
    never_independent_of_claude(outcome.planner_provider_id, outcome.planner_model_id)


def test_a_generation_plan_nobody_authored_keeps_the_nominal_local_identity() -> None:
    # Both routes failed: the ledger is the capped review ledger, not a Claude-authored plan.
    route = RouteDouble(default="not json at all", repair_attempts=0)
    built, _step = merged_stages(outage(), escalation=route)

    outcome = run(built.plan(cloud_context()))

    assert outcome.merged is not None and outcome.merged.call.route is None
    assert (outcome.planner_provider_id, outcome.planner_model_id) == (
        DESCRIPTOR.provider_id,
        DESCRIPTOR.model_id,
    )


def test_the_authoring_descriptor_refuses_a_claude_reply_the_service_cannot_attribute() -> None:
    route = RouteDouble(default=answering(GOLD))
    built, step = merged_stages(outage(), escalation=route)
    plan = run(built.plan(cloud_context())).merged
    assert plan is not None
    service = step.service

    assert service.authoring_descriptor(plan.call) == CLAUDE_DESCRIPTOR
    other_model = dataclasses.replace(plan.call, model="claude-3-haiku-20240307")
    with pytest.raises(ValueError, match="route's model"):
        service.authoring_descriptor(other_model)
    _bare_stages, bare_step = merged_stages(TransportDouble(default=oracle(GOLD)))
    with pytest.raises(ValueError, match="needs the Claude route"):
        bare_step.service.authoring_descriptor(plan.call)


# ----------------------------------------------------------------------------- the edit gate


def cloud_invocation(tmp_path: Path, text: str = "a red cat") -> Any:
    base = _invocation(tmp_path, text)
    request = base.request.model_copy(
        update={"policy": base.request.policy.model_copy(update={"allow_cloud": True})}
    )
    planning = base.planning.model_copy(
        update={"allow_cloud": True, "escalation_job_id": request.request_id}
    )
    return dataclasses.replace(
        base,
        request=request,
        planning=planning,
        audit=dataclasses.replace(base.audit, request=request),
    )


def test_a_claude_accepted_edit_plan_carries_the_claude_identity(tmp_path: Path) -> None:
    route = RouteDouble(default=answering(GOLD))
    auditor = ScriptedAuditor(mode="no_op")
    gate, step, _source = merged_gate(auditor, outage(), concepts=(CAT, HAT), escalation=route)

    outcome = run(gate.run(cloud_invocation(tmp_path)))

    ledger = outcome.ledger
    assert ledger is not None and auditor.bound_ledgers[0].sha256 == ledger.sha256
    # Every provider-authored requirement and the accepting attempt name the Claude route.
    producers = {item.source.provider_id for item in ledger.requirements if item.source.provider_id}
    assert producers == {CLAUDE_DESCRIPTOR.provider_id}
    accepted = [
        item for item in ledger.planner_attempts if item.outcome is PlannerAttemptOutcome.SUCCEEDED
    ]
    assert [(item.provider_id, item.model_id) for item in accepted] == [
        (CLAUDE_DESCRIPTOR.provider_id, CLAUDE_MODEL)
    ]
    assert [item.attempt for item in ledger.planner_attempts] == [
        PlannerAttemptKind.NORMAL,
        PlannerAttemptKind.FALLBACK,
    ]
    identity = _planner_identity(ledger)
    assert identity == (CLAUDE_DESCRIPTOR.provider_id, CLAUDE_MODEL)
    never_independent_of_claude(*identity)
    # The service attributes the same call to the same route.
    plan = run(step.plan(cloud_invocation(tmp_path).planning))
    assert plan.outcome.call.route == "claude"
    descriptor = step.service.authoring_descriptor(plan.outcome.call)
    assert (descriptor.provider_id, descriptor.model_id) == identity


def test_a_local_edit_plan_after_a_failed_window_call_carries_the_local_identity(
    tmp_path: Path,
) -> None:
    error = MergedEscalationError(
        CLAUDE_PROVIDER_FAILURE, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=True
    )
    route = RouteDouble(window=True, default=error)
    auditor = ScriptedAuditor(mode="no_op")
    gate, _step, _source = merged_gate(
        auditor, TransportDouble(default=oracle(GOLD)), concepts=(CAT, HAT), escalation=route
    )

    outcome = run(gate.run(cloud_invocation(tmp_path)))

    assert outcome.ledger is not None
    identity = _planner_identity(outcome.ledger)
    assert identity == (DESCRIPTOR.provider_id, DESCRIPTOR.model_id)
    assert verification_relation(*identity, "claude-api", CLAUDE_MODEL) == "different_provider"
