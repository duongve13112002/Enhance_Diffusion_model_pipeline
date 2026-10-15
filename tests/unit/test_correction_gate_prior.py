"""GEN-CORRECT: the correction gate with a prior (generation) ledger and a frozen bundle.

Labelled doubles only (scripted auditor, knowledge-service double, a planner that fails when
called). Pre-mortem rows: ATK-COR-BIND-03, ATK-COR-SPY-01/02, ATK-COR-NEG-01 (the ledger the
auditor receives is the generation job's own ledger object, negations and counts intact).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.auto_reference_client import RetrievedBundle
from image_correction.auto_reference_stage import FrozenBundleInput
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorOutcome,
    PreEditorStatus,
    PriorGenerationMaterial,
    RequirementAuditCoordinator,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    RequirementLedger,
    build_structured_requirement_ledger,
)
from image_correction.requirement_planner import (
    PlannerServiceDecision,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_auto_reference_stage import (
    Harness,
    _auditable_gate_invocation,
    _gate_stage,
)
from tests.unit.test_correction_gate import PROMPT, ScriptedAuditor, _coordinator


class FailingPlanner(RequirementPlannerService):
    """A planner whose every call is a test failure and is counted."""

    calls = 0

    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        type(self).calls += 1
        raise AssertionError("the planner must not be called for a prior ledger")


def generation_ledger(prompt: str = PROMPT) -> RequirementLedger:
    """A ledger as the generation job builds it: its own prompt id, original prompt only."""

    envelope = build_prompt_envelope(
        prompt_id="gen-0123456789abcdef01234567-original",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.TAGS,
    )
    return build_structured_requirement_ledger(envelope, max_atomic_excerpt_units=4)


def coordinator(auditor: ScriptedAuditor, stage: Any = None) -> RequirementAuditCoordinator:
    base = _coordinator(auditor)
    planner = make_requirement_planner_service(
        FailingPlanner,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        primary=base._planner._primary,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    return RequirementAuditCoordinator(planner=planner, auditor=auditor, auto_references=stage)


NO_BUNDLE = FrozenBundleInput(
    retrieved=None,
    owner_principal="generation_retrieval",
    job_id="gen-0123456789abcdef01234567",
    request_sha256="0" * 64,
)


def with_prior(invocation: CorrectionGateInvocation, **prior: Any) -> CorrectionGateInvocation:
    ledger = prior.pop("ledger", None) or generation_ledger()
    prior.setdefault("frozen_bundle", NO_BUNDLE)
    return replace(
        invocation,
        prior=PriorGenerationMaterial(ledger=ledger, ledger_sha256=ledger.sha256, **prior),
    )


@pytest.fixture(autouse=True)
def reset_planner_calls() -> None:
    FailingPlanner.calls = 0


@pytest.mark.asyncio
async def test_a_prior_ledger_replaces_the_planner_and_binds_the_auditor(tmp_path: Path) -> None:
    from tests.unit.test_correction_gate import _gate_invocation

    auditor = ScriptedAuditor(mode="no_op")
    ledger = generation_ledger()
    outcome = await coordinator(auditor).run(with_prior(_gate_invocation(tmp_path), ledger=ledger))
    assert FailingPlanner.calls == 0
    assert outcome.status is PreEditorStatus.NO_OP
    assert outcome.ledger_sha256 == ledger.sha256
    # The auditor received the generation job's own ledger object (no re-interpretation).
    assert auditor.bound_ledgers == [ledger]


@pytest.mark.asyncio
async def test_without_a_prior_the_planner_still_runs(tmp_path: Path) -> None:
    from tests.unit.test_correction_gate import _gate_invocation

    # Control: the standalone path does call the planner (the gate maps its failure to review).
    outcome = await coordinator(ScriptedAuditor(mode="no_op")).run(_gate_invocation(tmp_path))
    assert FailingPlanner.calls == 1
    assert outcome.reason_codes == ("planner_execution_failed",)


@pytest.mark.asyncio
async def test_a_ledger_for_another_prompt_is_refused_before_the_auditor(tmp_path: Path) -> None:
    from tests.unit.test_correction_gate import _gate_invocation

    auditor = ScriptedAuditor(mode="no_op")
    other = generation_ledger("entity:dog")
    outcome = await coordinator(auditor).run(with_prior(_gate_invocation(tmp_path), ledger=other))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("prior_ledger_prompt_mismatch",)
    assert auditor.calls == 0 and FailingPlanner.calls == 0


@pytest.mark.asyncio
async def test_an_untrusted_prior_ledger_is_refused_before_the_auditor(tmp_path: Path) -> None:
    from tests.unit.test_correction_gate import _gate_invocation

    auditor = ScriptedAuditor(mode="no_op")
    ledger = generation_ledger().model_copy(
        update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}
    )
    outcome = await coordinator(auditor).run(with_prior(_gate_invocation(tmp_path), ledger=ledger))
    assert outcome.reason_codes == ("prior_ledger_untrusted",)
    assert auditor.calls == 0


def test_a_request_with_an_enhanced_prompt_never_matches_a_prior_ledger() -> None:
    from image_correction.correction_gate import _prior_ledger_matches_request
    from tests.unit.test_correction_gate import _request

    ledger = generation_ledger()
    request = _request()
    assert _prior_ledger_matches_request(ledger, request)
    enhanced = request.model_copy(update={"enhanced_prompt": "a richer " + PROMPT})
    assert not _prior_ledger_matches_request(ledger, enhanced)
    assert not _prior_ledger_matches_request(generation_ledger("entity:dog"), request)


def frozen_for(harness: Harness) -> FrozenBundleInput:
    built = harness.built
    return FrozenBundleInput(
        retrieved=RetrievedBundle(
            bundle=built.bundle, bundle_bytes=built.bundle_bytes, blobs=built.blobs
        ),
        owner_principal=built.bundle.owner_principal,
        job_id=built.bundle.job_id,
        request_sha256=built.bundle.request_sha256,
    )


@pytest.mark.asyncio
async def test_planner_retrieval_and_downloads_are_all_skipped_end_to_end(tmp_path: Path) -> None:
    harness = _gate_stage(tmp_path, trigger="always")
    invocation = _auditable_gate_invocation(tmp_path)
    prompt_ledger = build_structured_requirement_ledger(
        invocation.planning.original_prompt, max_atomic_excerpt_units=4
    )
    # The harness bundle is bound to this ledger digest and the request's job id.
    assert harness.built.bundle.ledger_sha256 == prompt_ledger.sha256
    invocation = replace(
        invocation,
        prior=PriorGenerationMaterial(
            ledger=prompt_ledger,
            ledger_sha256=prompt_ledger.sha256,
            frozen_bundle=frozen_for(harness),
        ),
    )
    outcome: PreEditorOutcome = await coordinator(ScriptedAuditor(mode="edit"), harness.stage).run(
        invocation
    )
    assert FailingPlanner.calls == 0
    assert harness.factory_calls == 0 and harness.service.requests == []
    assert outcome.auto_references is not None
    assert outcome.auto_references.bundle_sha256 == harness.built.bundle.bundle_sha256
    assert outcome.ledger_sha256 == prompt_ledger.sha256
    assert PlannerServiceDecision.COMPLETE
