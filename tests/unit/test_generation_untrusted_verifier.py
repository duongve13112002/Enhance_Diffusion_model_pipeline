"""T-RETRIEVAL-UNTRUSTED (decision 531): the reference verifier on an untrusted ledger.

Labelled doubles only (scripted VLM, JSON retrieval service); no live inference. Pre-mortem
rows P1-3 (a request-excluded concept is not retried after ``drop_conflict``) and P2-3 (an
unproven ledger's requirements never steer the verifier).
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.generation_pipeline import PlanOutcome, plan_ledger_is_trusted
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_reference_verification import verify_generation_references
from image_correction.requirement_ledger import CoverageVerdict, LedgerStatus
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_acceptance_doubles import tags_ledger
from tests.unit.test_generation_reference_verification import (
    ScriptedVerifier,
    reply,
    retrieved,
    with_settings,
)
from tests.unit.test_generation_retrieval import Service, _client, _retrieve, retrieval_settings
from tests.unit.test_generation_untrusted_keywords import (
    PHO,
    SCRIPTS,
    ledger_for,
    plan_of,
    settings_with,
)
from tests.unit.test_generation_verify_references_wait import stage_context, verifying_stages


def _scenario() -> tuple[Any, Any, Any, Any]:
    """One segment keyword with pho-1 sent and pho-2, pho-3 approved extras."""

    chosen = settings_with()
    plan = plan_of(PHO, chosen)
    service = Service(
        {"segment-1": [Ref("pho-1", raw=0.9), Ref("pho-2", raw=0.8), Ref("pho-3", raw=0.7)]}
    )
    outcome = _retrieve(
        plan.keyword_set,
        lambda: _client(service),
        config=retrieval_settings(
            per_keyword_max_references=1,
            total_reference_limit=6,
            keyword_scripts=SCRIPTS,
            untrusted_ledger=chosen.untrusted_ledger.model_dump(mode="json"),
        ),
    )
    images = dict(outcome.images)
    for item in outcome.reserve:
        images[item.reference.blob_id] = item.data
    return outcome, images, ledger_for(PHO), plan


def _verify(verifier: Any, *, refills: int = 1, trusted: bool = False) -> Any:
    outcome, images, untrusted, _plan = _scenario()
    return verify_generation_references(
        verifier,
        bundle=outcome.bundle,
        images=images,
        request_text=PHO,
        ledger=untrusted,
        ledger_trusted=trusted,
        bound_ledger_sha256=untrusted.sha256,
        settings=with_settings(max_refills_per_concept=refills),
        owner_run_id="job-1",
        remaining_seconds=lambda: 60.0,
        cancelled=lambda: False,
        reserve=outcome.reserve,
    )


def _drop(verdict: str) -> Any:
    return lambda ids, _call: reply(
        [(i, verdict if i == "R1" else "keep", f"reason {i}") for i in ids]
    )


def test_the_scenario_starts_with_one_reference_and_two_approved_extras() -> None:
    outcome, _images, _ledger, _plan = _scenario()
    assert [item.record_id for item in outcome.bundle.references] == ["pho-1"]
    assert [item.reference.record_id for item in outcome.reserve] == ["pho-2", "pho-3"]


def test_a_conflict_on_an_untrusted_ledger_never_retries_that_concept() -> None:
    """P1-3: the request excludes what the reference shows; another asset would conflict too."""

    verifier = ScriptedVerifier(_drop("drop_conflict"))
    result = _verify(verifier)
    assert result.status == "verified"
    assert result.bundle.references == () and len(verifier.calls) == 1
    record = result.bundle.reference_verification
    assert record is not None and record.refills == ()


def test_an_off_concept_drop_on_an_untrusted_ledger_is_still_refilled() -> None:
    verifier = ScriptedVerifier(_drop("drop_off_concept"))
    result = _verify(verifier)
    assert [item.record_id for item in result.bundle.references] == ["pho-2"]
    assert len(verifier.calls) == 2


def test_an_untrusted_ledgers_requirements_never_reach_the_verifier() -> None:
    """P2-3: model output nobody proved does not steer the judge; the request text does."""

    verifier = ScriptedVerifier()
    _verify(verifier)
    payloads = [call["payload"] for call in verifier.calls]
    assert payloads and all(item["requirements"] == [] for item in payloads)
    assert all(item["request_text"] == PHO for item in payloads)


def test_a_trusted_ledgers_requirements_still_reach_the_verifier() -> None:
    from tests.unit.test_generation_reference_verification import retrieved, verify

    bundle, images, ledger = retrieved()
    verifier = ScriptedVerifier()
    verify(verifier, bundle, images, ledger)
    assert all(call["payload"]["requirements"] for call in verifier.calls)


def test_the_verifier_follows_the_pipelines_flag_not_the_ledger() -> None:
    """F3: one trust verdict. The flag, not the ledger's own status, decides what the verifier
    sees and whether a conflict refills."""

    trusted = ScriptedVerifier(_drop("drop_conflict"))
    result = _verify(trusted, trusted=True)
    assert [item.record_id for item in result.bundle.references] == ["pho-2"]
    assert len(trusted.calls) == 2
    assert all(call["payload"]["requirements"] for call in trusted.calls)
    untrusted = ScriptedVerifier(_drop("drop_conflict"))
    assert _verify(untrusted, trusted=False).bundle.references == ()
    assert len(untrusted.calls) == 1


@pytest.mark.parametrize("status", list(LedgerStatus))
@pytest.mark.parametrize("verdict", list(CoverageVerdict))
@pytest.mark.parametrize("unbound", [None, False, True])
def test_the_plan_trust_verdict_is_the_ledger_test_and_complete_concept_identity(
    status: LedgerStatus, verdict: CoverageVerdict, unbound: bool | None
) -> None:
    _, base = tags_ledger("entity:cat, entity:hat")
    ledger = base.model_copy(update={"status": status, "coverage_verdict": verdict})
    merged: Any = None if unbound is None else SimpleNamespace(concepts_unbound=unbound)
    plan = PlanOutcome(ledger, None, "planner", "model", merged=merged)
    expected = is_trusted_generation_ledger(ledger) and not unbound
    assert plan.ledger_trusted is expected
    assert plan_ledger_is_trusted(ledger, merged) is expected


def _stage_verify(merged: Any) -> list[dict[str, Any]]:
    """The real runtime's ``verify_references`` over a TRUSTED ledger; returns the payloads."""

    bundle, images, ledger = retrieved()
    plan = PlanOutcome(
        ledger,
        SimpleNamespace(ledger_sha256=ledger.sha256),  # type: ignore[arg-type]
        "planner",
        "model",
        merged=merged,
    )
    verifier = ScriptedVerifier()
    built = verifying_stages(verifier)
    built.verify_references(stage_context(time.monotonic() + 600), plan, bundle, images)
    return [call["payload"] for call in verifier.calls]


def test_a_concepts_unbound_job_is_untrusted_for_the_reference_verifier_too() -> None:
    """F3 (Sonnet review): a COMPLETE, TRUSTED ledger whose concept identity is unbound is untrusted
    for the pipeline, so its requirements must not steer the verifier either."""

    assert all(
        payload["requirements"]
        for payload in _stage_verify(SimpleNamespace(concepts_unbound=False))
    )
    unbound = _stage_verify(SimpleNamespace(concepts_unbound=True))
    assert unbound and all(payload["requirements"] == [] for payload in unbound)
