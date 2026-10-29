"""R-028 x R-260 (MERGE-1029d): the planner's question and the global-structure pass together.

B1 (``correction.global_structure``, ``automatic_global_pass``) and D1+D2
(``correction.clarification``) were built apart. Fail-closed invariants under test: a stored
``usable`` question turns even a fully structure-verified global edit into an unverified delivery
(``interpretation_unconfirmed``, never ``completed``); a question never hides a failure and never
overrides an earlier unverified gate. Real durable store and coordinator; the only doubles are the
labelled scripted route and the labelled evidence-binding stub of ``test_automatic_coordinator``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_automatic_coordinator import automatic_settings, behaviour, disposition
from test_candidate_coordinator import _authorization_payload, job_store, queue_candidate, route

from image_correction.automatic_review import write_clarification
from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.correction_jobs import CorrectionJobState
from image_correction.deliverable_label import (
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    REASON_INTERPRETATION_UNCONFIRMED,
)

State = CorrectionJobState
QUESTION = "Which reading do you mean?"


async def run_global_edit(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    job_id: str,
    *,
    mode: str | None,
    bound_evidence: bool,
    question: str | None,
) -> tuple[Any, Any]:
    monkeypatch.setattr(
        CandidateCoordinator,
        "_has_automatic_global_evidence",
        lambda *_args, **_kwargs: bound_evidence,
    )
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        job_id,
        "route0",
        authorization_payload=_authorization_payload("route0", "global", region_kind="global"),
        candidate_review_mode="automatic",
    )
    if question is not None:
        write_clarification(store, job_id, interpretation=question, question=QUESTION)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", behaviour("passed", []), lambda: None),),
        settings=automatic_settings("route0", automatic_global_pass=mode),
    )
    return store, await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)


@pytest.mark.asyncio
async def test_a_structure_verified_global_edit_passes_without_a_question(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, final = await run_global_edit(
        project_tmp,
        monkeypatch,
        "gs-clear",
        mode="structure_verified",
        bound_evidence=True,
        question=None,
    )
    assert (final.state, final.reason_code) == (State.COMPLETED, "candidate_accepted_automatically")
    delivered = store.read_deliverable("gs-clear")
    assert delivered is not None and delivered[0].label.label == LABEL_PASSED


@pytest.mark.asyncio
async def test_a_usable_question_keeps_a_structure_verified_global_edit_from_passing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, final = await run_global_edit(
        project_tmp,
        monkeypatch,
        "gs-usable",
        mode="structure_verified",
        bound_evidence=True,
        question="usable",
    )
    assert (final.state, final.reason_code) == (
        State.COMPLETED_UNVERIFIED,
        REASON_INTERPRETATION_UNCONFIRMED,
    )
    record = disposition(store, "gs-usable")
    assert record["gate_id"] == "G22" and record["passed_automated_checks"] is False
    delivered = store.read_deliverable("gs-usable")
    assert delivered is not None
    assert delivered[0].label.label == LABEL_UNVERIFIED and not delivered[0].label.is_pass


@pytest.mark.asyncio
async def test_an_earlier_unverified_gate_is_not_overridden_by_a_usable_question(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No qualified structure check (``completed_unverified_only``) ends at G20 first.
    store, final = await run_global_edit(
        project_tmp,
        monkeypatch,
        "gs-g20",
        mode="completed_unverified_only",
        bound_evidence=True,
        question="usable",
    )
    assert (final.state, final.reason_code) == (
        State.COMPLETED_UNVERIFIED,
        "global_structure_check_unqualified",
    )
    assert disposition(store, "gs-g20")["gate_id"] == "G20"


@pytest.mark.asyncio
async def test_a_usable_question_does_not_soften_an_unbound_structure_failure(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, final = await run_global_edit(
        project_tmp,
        monkeypatch,
        "gs-unbound",
        mode="structure_verified",
        bound_evidence=False,
        question="usable",
    )
    assert (final.state, final.reason_code) == (State.FAILED, "global_structure_evidence_unbound")
    assert disposition(store, "gs-unbound")["passed_automated_checks"] is False
