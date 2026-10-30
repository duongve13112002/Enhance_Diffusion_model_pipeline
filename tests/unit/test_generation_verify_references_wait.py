"""The stage wait of ``ProductionGenerationStages.verify_references`` is bounded (MERGE-VLMN).

Labelled doubles only (a scripted verifier, no endpoint). ``timeout_seconds`` is a profile integer
without a source ceiling (R3-CEILING-SWEEP, decision 315); the last hop that turns it into a
clock reading is ``bounded_wait``. The first test pins that hop behaviourally: a timeout no float
can hold neither crashes the stage nor reaches the verifier unbounded. The second models a real
stalled dependency (an event nobody sets) behind a short profile timeout and fails when the stage
hands the verifier no bound.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any

from image_correction.generation_pipeline import StageContext
from image_correction.generation_pipeline_runtime import (
    GeneratorClients,
    ProductionGenerationStages,
)
from image_correction.generation_reference_verification import ReferenceVerifierError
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
    retrieved,
)
from tests.unit.test_generation_retrieval import (
    PLANNER,
    REFERENCE_VERIFICATION,
    retrieval_settings,
)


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
    plan = SimpleNamespace(
        ledger=ledger,
        ledger_trusted=True,
        keyword_set=SimpleNamespace(ledger_sha256=ledger.sha256),
    )
    context = stage_context(deadline)
    return built.verify_references(context, plan, bundle, images)  # type: ignore[arg-type]


def test_a_stage_timeout_no_float_can_hold_is_bounded_and_the_verifier_sees_a_finite_wait() -> None:
    verifier = ScriptedVerifier()
    built = verifying_stages(verifier, timeout_seconds=10**400)

    # The job deadline is far beyond the platform wait, so only ``bounded_wait`` limits the stage.
    result = run(built, deadline=time.monotonic() + 1e12)

    assert result.status == "verified" and result.failure is None
    timeouts = [call["timeout"] for call in verifier.calls]
    assert timeouts and all(0 < value <= WAIT_PLATFORM_MAX_SECONDS for value in timeouts)


class StalledVerifier(ScriptedVerifier):
    """A VLM endpoint that never answers: it blocks on an event nobody sets.

    Like an endpoint client it waits at most the ``timeout_seconds`` it is handed and then raises
    ``timeout``. ``patience`` is the test's own watchdog: a stage that hands over no bound would
    wait that long here instead of hanging the suite.
    """

    def __init__(self, patience: float) -> None:
        super().__init__()
        self.never_set = threading.Event()
        self.patience = patience

    def __call__(self, **kwargs: Any) -> Any:
        self.calls.append({"timeout": kwargs["timeout_seconds"]})
        self.never_set.wait(timeout=min(kwargs["timeout_seconds"], self.patience))
        raise ReferenceVerifierError("timeout")


def test_a_verifier_that_never_answers_is_cut_off_at_the_profile_stage_timeout() -> None:
    verifier = StalledVerifier(patience=6.0)
    # A short profile timeout; the job deadline is far away, so only the stage timeout can end it.
    built = verifying_stages(verifier, timeout_seconds=1)

    started = time.monotonic()
    result = run(built, deadline=time.monotonic() + 600)
    elapsed = time.monotonic() - started

    assert result.status == "unavailable" and result.failure == "vlm_timeout"
    assert len(verifier.calls) == 1 and verifier.calls[0]["timeout"] <= 1.0
    assert elapsed < 4.0, "the stage waited past its profile timeout"
