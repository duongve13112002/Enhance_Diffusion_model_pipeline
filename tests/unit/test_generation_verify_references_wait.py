"""The stage wait of ``ProductionGenerationStages.verify_references`` is bounded (MERGE-VLMN).

Labelled doubles only (a scripted verifier, no endpoint). ``timeout_seconds`` is a profile integer
without a source ceiling (R3-CEILING-SWEEP, decision 315); the last hop that turns it into a
clock reading is ``bounded_wait``. These tests pin that hop behaviourally: a timeout no float can
hold neither crashes the stage nor reaches the verifier unbounded, and a verifier that stalls
past the stage budget ends the stage with a closed failure code instead of waiting on.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

from image_correction.generation_pipeline import StageContext
from image_correction.generation_pipeline_runtime import (
    GeneratorClients,
    ProductionGenerationStages,
)
from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS
from tests.unit.generation_acceptance_doubles import ScriptedTransport, real_verifier
from tests.unit.generation_budget_doubles import word_budget_factory
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    pipeline_settings,
    resolved_submission,
)
from tests.unit.test_generation_pipeline_runtime import JOB, FakeReference, FakeText
from tests.unit.test_generation_reference_verification import (
    PAIR,
    ScriptedVerifier,
    reply,
    retrieved,
)
from tests.unit.test_generation_retrieval import (
    PLANNER,
    REFERENCE_VERIFICATION,
    retrieval_settings,
)

KEEP = ("keep", "shows the requested object")


def verifying_stages(verifier: ScriptedVerifier, **verification: Any) -> ProductionGenerationStages:
    settings = pipeline_settings(
        retrieval=retrieval_settings(
            reference_verification={**REFERENCE_VERIFICATION, **verification}
        )
    )
    return ProductionGenerationStages(
        settings=settings,
        planner_settings=PLANNER,
        planner=object(),
        enhancer=None,
        clients=lambda _generator: GeneratorClients(
            FakeText(),  # type: ignore[arg-type]
            FakeReference(),  # type: ignore[arg-type]
        ),
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(settings),
        reference_verifier=verifier,
    )


def stage_context(deadline: float) -> StageContext:
    return StageContext(
        job_id=JOB,
        submission=resolved_submission(PAIR, None, 1, GENERATOR, None, False),
        deadline_monotonic=deadline,
        cancelled=lambda: False,
    )


def run(built: ProductionGenerationStages, deadline: float) -> Any:
    bundle, images, ledger = retrieved()
    plan = SimpleNamespace(ledger=ledger, keyword_set=SimpleNamespace(ledger_sha256=ledger.sha256))
    return built.verify_references(stage_context(deadline), plan, bundle, images)  # type: ignore[arg-type]


def test_a_stage_timeout_no_float_can_hold_is_bounded_and_the_verifier_sees_a_finite_wait() -> None:
    verifier = ScriptedVerifier()
    built = verifying_stages(verifier, timeout_seconds=10**400)

    # The job deadline is far beyond the platform wait, so only ``bounded_wait`` limits the stage.
    result = run(built, deadline=time.monotonic() + 1e12)

    assert result.status == "verified" and result.failure is None
    timeouts = [call["timeout"] for call in verifier.calls]
    assert timeouts and all(0 < value <= WAIT_PLATFORM_MAX_SECONDS for value in timeouts)


def test_a_verifier_that_stalls_past_the_stage_budget_ends_the_stage_with_a_closed_code() -> None:
    def stall(ids: list[str], index: int) -> Any:
        if index == 0:
            time.sleep(1.2)
        return reply([(item, *KEEP) for item in ids])

    verifier = ScriptedVerifier(stall)
    # One reference per call: the second call finds the 1 s stage budget spent.
    built = verifying_stages(verifier, timeout_seconds=1, max_references_per_call=1)

    result = run(built, deadline=time.monotonic() + 600)

    assert result.status == "unavailable" and result.failure == "stage_deadline"
    assert len(verifier.calls) == 1 and verifier.calls[0]["timeout"] <= 1.0
