"""R3-ALWAYS-IMAGE B1: the generation deliverable and its label (decisions 375-378, 382, 384).

Labelled doubles only (scripted stages, a scripted verifier transport, a stub corrector): nothing
here is live inference. Fail-closed invariants under test: every job that produced an image
delivers it with exactly one label, ``passed`` needs the pass gate, a record names the served
bytes' digest, and no verifier credit goes to bytes it did not verify.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.deliverable_label import (
    HEADER_REASON_CODES,
    HEADER_SHA256,
    HEADER_STATUS,
    HEADER_UNMET_REQUIREMENTS,
    LABEL_AWAITING_REVIEW,
    LABEL_NOT_EDITED,
    LABEL_NOT_MET,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    SELECTION_TIE_GENERATION_WINS,
    DeliverableLabel,
    demote_unbound,
    label_rank,
)
from image_correction.generation_http_client import _require_declared
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_jobs_api import ROUTE_PREFIX
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    _choose_deliverable,
    _CorrectionClaim,
    _CorrectionImage,
    _Decision,
    _unmet_ids,
    deliverable_record,
)
from image_correction.result_gate import FinalResultStatus
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_correction_stage import (
    StubCorrector,
    corrected,
    failing_stages,
    run_job,
)
from tests.unit.test_generation_http_client import (
    CORRECTED,
    CORRECTED_SHA,
    CorrectedStub,
    adapter,
    finish,
    real_app,
)
from tests.unit.test_generation_jobs_api import build_app, client_for, post
from tests.unit.test_generation_pipeline_attempt2 import restarted, waiting_job
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    finished,
    first_candidate_misses,
    manual_settings,
    short_deadlines,
    submit,
)

State = GenerationJobState
GENERATION_SHA = "a" * 64
OTHER_SHA = "b" * 64


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def never(_seconds: float) -> None:
    await asyncio.Event().wait()


def tamper(service: Any, change: Callable[[dict[str, Any]], None]) -> None:
    """Serve the next ``get`` with a damaged copy of the stored record (a terminal row is
    immutable in the store, so the damage is injected at the service boundary)."""

    original = service.get

    async def damaged(actor_id: str, job_id: str) -> Any:
        job = await original(actor_id, job_id)
        record = json.loads(json.dumps(job.record))
        change(record)
        return replace(job, record=record)

    service.get = damaged


# --- E2: a passing job without a correction stage serves its deliverable ------------------


@pytest.mark.asyncio
async def test_e2_a_passing_job_without_a_correction_stage_serves_its_candidate(
    tmp_path: Path,
) -> None:
    """E2 proof: at the base a passing job without a correction profile has no deliverable."""

    service, _stages, _store = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        created = await post(client, {"prompt": PROMPT_TAGS})
        job_id = created.json()["job_id"]
        await asyncio.wait_for(service.wait_idle(), timeout=30)
        receipt = (await client.get(f"{ROUTE_PREFIX}/{job_id}")).json()
        assert receipt["state"] == State.COMPLETED.value
        response = await client.get(f"{ROUTE_PREFIX}/{job_id}/deliverable")
        assert response.status_code == 200, response.text
        digest = sha(response.content)
        declared: dict[str, Any] = receipt["record"]["deliverable"]
        assert declared["sha256"] == digest and declared["label"] == LABEL_PASSED
        assert response.headers[HEADER_STATUS] == LABEL_PASSED
        assert response.headers[HEADER_SHA256] == digest
        assert response.headers[HEADER_REASON_CODES] == ""
        assert HEADER_UNMET_REQUIREMENTS not in response.headers
    await service.aclose()


# --- E1: not_met with the unmet requirement list -------------------------------------------


@pytest.mark.asyncio
async def test_e1_a_failed_job_serves_its_candidate_as_not_met_with_the_unmet_list(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings()
    service, _s, _store = make_service(tmp_path, failing_stages(settings), settings=settings)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await asyncio.wait_for(service.wait_idle(), timeout=30)
        receipt = (await client.get(f"{ROUTE_PREFIX}/{job_id}")).json()
        record = receipt["record"]
        assert receipt["state"] == State.NOT_COMPLETED.value
        assert "pass_proof" not in record and record["result"]["passed"] is False
        declared = record["deliverable"]
        assert declared["kind"] == "generation" and declared["label"] == LABEL_NOT_MET
        assert declared["unmet_requirement_ids"] and declared["state"] == "not_completed"
        response = await client.get(f"{ROUTE_PREFIX}/{job_id}/deliverable")
        assert response.status_code == 200
        assert sha(response.content) == declared["sha256"] == response.headers[HEADER_SHA256]
        assert response.headers[HEADER_STATUS] == LABEL_NOT_MET
        assert (
            response.headers[HEADER_UNMET_REQUIREMENTS].split(",")
            == (declared["unmet_requirement_ids"])
        )
        assert record["result"]["label"] == LABEL_NOT_MET
    await service.aclose()


def test_a_verdict_measured_on_other_bytes_gives_no_unmet_list() -> None:
    """Evidence binding: the unmet ids come only from a verdict about the served digest."""

    verdict = SimpleNamespace(
        status=FinalResultStatus.NOT_COMPLETED, reason_codes=("mandatory_requirement_failed",)
    )
    decision = _Decision(State.NOT_COMPLETED, "mandatory_requirement_failed")
    delivery = _choose_deliverable(
        decision, verdict=verdict, candidate_index=0, candidate_sha256=GENERATION_SHA, caps=()
    )
    assert delivery is not None
    # Not a verdict object that proves its digest: unverified with the list marked unavailable.
    assert delivery.label.label == LABEL_UNVERIFIED
    assert "unmet_list_unavailable" in delivery.label.reason_codes


@pytest.mark.asyncio
async def test_unmet_ids_are_read_only_for_the_digest_the_verdict_measured(
    tmp_path: Path,
) -> None:
    """A real verdict gives its violated ids for its own bytes and nothing for other bytes."""

    settings = pipeline_settings()
    stages = failing_stages(settings)
    seen: list[Any] = []
    original = stages.accept

    async def spy(*arguments: Any, **keywords: Any) -> Any:
        result = await original(*arguments, **keywords)
        seen.append(result)
        return result

    stages.accept = spy  # type: ignore[method-assign]
    service, _s, _store = make_service(tmp_path, stages, settings=settings)
    job = await finished(service, n=1)
    verdict = seen[0].ranked[0]
    ids, available = _unmet_ids(verdict, verdict.candidate_sha256)
    assert available and ids == tuple(job.record["deliverable"]["unmet_requirement_ids"])
    assert ids
    assert _unmet_ids(verdict, OTHER_SHA) == ((), False)
    await service.aclose()


# --- E9-gen: awaiting_review ---------------------------------------------------------------


async def live_wait(tmp_path: Path) -> tuple[Any, Any, str]:
    settings = manual_settings()
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))
    service, _, store = make_service(tmp_path, stages, settings=settings, sleep=never)
    job = await submit(service, n=2)
    await service.wait_idle()
    waiting = await service.get(ACTOR, job.job_id)
    assert waiting.state is State.AWAITING_SELECTION
    return service, store, job.job_id


@pytest.mark.asyncio
async def test_e9_a_manual_wait_serves_the_top_candidate_as_awaiting_review(
    tmp_path: Path,
) -> None:
    service, _store, job_id = await live_wait(tmp_path)
    image = await service.deliverable_image(ACTOR, job_id)
    waiting = await service.get(ACTOR, job_id)
    assert image.label.label == LABEL_AWAITING_REVIEW and not image.label.is_pass
    top = waiting.record["ranking"][0]
    assert image.sha256 == sha(image.data) == top["candidate_sha256"]
    assert waiting.record["deliverable"]["state"] == "awaiting_selection"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_waiting_record_is_never_served_for_the_state_after_the_wait(
    tmp_path: Path,
) -> None:
    service, _store, job_id = await live_wait(tmp_path)
    before = (await service.get(ACTOR, job_id)).record["deliverable"]
    assert before["label"] == LABEL_AWAITING_REVIEW
    chosen = await service.select(ACTOR, job_id, 1)
    assert chosen.state is State.COMPLETED
    after = deliverable_record(chosen)
    assert after is not None and after["state"] == "completed" and after["label"] == LABEL_PASSED
    image = await service.deliverable_image(ACTOR, job_id)
    assert image.label.is_pass and image.sha256 == after["sha256"] == sha(image.data)
    # The earlier waiting record, replayed on the concluded job, is not served.
    stale = SimpleNamespace(record={"deliverable": before}, state=chosen.state)
    assert deliverable_record(stale) is None  # type: ignore[arg-type]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_manual_choice_of_the_failing_candidate_is_not_met_never_passed(
    tmp_path: Path,
) -> None:
    service, _store, job_id = await live_wait(tmp_path)
    chosen = await service.select(ACTOR, job_id, 0)
    assert chosen.state is not State.COMPLETED
    image = await service.deliverable_image(ACTOR, job_id)
    assert image.label.label == LABEL_NOT_MET and image.label.unmet_requirement_ids
    assert image.sha256 == chosen.record["generation"]["candidates"][0]["sha256"]
    await service.aclose()


# --- incident completed_unverified ---------------------------------------------------------


@pytest.mark.asyncio
async def test_an_incident_with_candidates_delivers_the_first_as_unverified(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)

    async def slow(_context: Any) -> None:
        await asyncio.sleep(10)

    stages.on_accept = slow
    service, _, _ = make_service(tmp_path, stages, settings=settings)
    job = await finished(service, n=2)
    assert job.state is State.COMPLETED_UNVERIFIED and "pass_proof" not in job.record
    image = await service.deliverable_image(ACTOR, job.job_id)
    assert image.label.label == LABEL_UNVERIFIED and not image.label.is_pass
    assert "verification_timeout" in image.label.reason_codes
    first = job.record["generation"]["candidates"][0]["sha256"]
    assert image.sha256 == first == sha(image.data)
    assert job.record["result"]["label"] == LABEL_UNVERIFIED
    await service.aclose()


# --- restored paths ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_restored_wait_that_re_verifies_delivers_the_passed_candidate(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    live = await service.deliverable_image(ACTOR, waiting.job_id)
    assert live.label.label == LABEL_AWAITING_REVIEW
    chosen = await service.select(ACTOR, waiting.job_id, 1)
    assert chosen.state is State.COMPLETED and chosen.record["pass_proof"]["restored"] is True
    image = await service.deliverable_image(ACTOR, waiting.job_id)
    assert image.label.is_pass and image.sha256 == sha(image.data)
    assert image.sha256 == chosen.record["deliverable"]["sha256"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_whose_verdict_record_is_gone_is_unverified_never_passed(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    artifact = store.artifacts(waiting.job_id, "verdicts")[0]
    (store.artifact_root / artifact.relative_path).unlink()
    chosen = await service.select(ACTOR, waiting.job_id, 1)
    assert chosen.state is State.NEEDS_REVIEW and "pass_proof" not in chosen.record
    image = await service.deliverable_image(ACTOR, waiting.job_id)
    assert image.label.label == LABEL_UNVERIFIED and not image.label.is_pass
    assert "restored_after_restart" in image.label.reason_codes
    assert image.sha256 == sha(image.data) == chosen.record["deliverable"]["sha256"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_that_lost_the_chosen_candidate_delivers_another_intact_one(
    tmp_path: Path,
) -> None:
    """B2 fix round 1 (F1), S0.6 log. Old: the job ended ``failed`` with no deliverable
    (``final.record.get("deliverable") is None``, 409) although candidate 0 was still intact.
    New: Q2 delivers the first intact ranked candidate, ``unverified``, with the reason
    ``restored_candidate_unavailable``; the job state stays ``failed``."""

    waiting, store = await waiting_job(tmp_path)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    artifact = store.artifacts(waiting.job_id, "candidate")[1]
    (store.artifact_root / artifact.relative_path).unlink()
    final = await service.select(ACTOR, waiting.job_id, 1)
    assert final.state is State.FAILED and final.reason_code == "restored_candidate_unavailable"
    declared = final.record["deliverable"]
    assert declared["candidate_index"] == 0 and declared["state"] == "failed"
    assert declared["label"] == LABEL_UNVERIFIED and "pass_proof" not in final.record
    assert "restored_candidate_unavailable" in declared["reason_codes"]
    image = await service.deliverable_image(ACTOR, waiting.job_id)
    assert image.label.label == LABEL_UNVERIFIED and not image.label.is_pass
    assert image.sha256 == declared["sha256"] == sha(image.data)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_wait_with_no_intact_candidate_has_no_deliverable(tmp_path: Path) -> None:
    waiting, store = await waiting_job(tmp_path)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    for artifact in store.artifacts(waiting.job_id, "candidate"):
        (store.artifact_root / artifact.relative_path).unlink()
    final = await service.select(ACTOR, waiting.job_id, 1)
    assert final.state is State.FAILED and final.record.get("deliverable") is None
    with pytest.raises(GenerationPipelineError) as caught:
        await service.deliverable_image(ACTOR, waiting.job_id)
    assert caught.value.status == 409 and caught.value.code == "job_has_no_deliverable"
    await service.aclose()


# --- decision 384(3): generate-then-correct delivers the better label ---------------------


class OfferingStub(CorrectedStub):
    """A corrector that offers one image and the label its own store wrote for it."""

    def __init__(
        self,
        data: bytes,
        label: dict[str, Any],
        *,
        state: str = "completed_unverified",
        same_bytes: bool = False,
    ) -> None:
        super().__init__(data)
        self.state = state
        self.same_bytes = same_bytes
        self.echo = {
            "result_sha256": None,
            "passed": False,
            "delivered_sha256": sha(data),
            "delivered_label": label,
        }

    async def correct(self, handoff: Any) -> Any:
        if self.same_bytes:
            self.echo["delivered_sha256"] = handoff.candidate_sha256
        return await super().correct(handoff)


UNVERIFIED = {
    "label": "unverified",
    "reason_codes": ["review_pending"],
    "unmet_requirement_ids": [],
}
NOT_MET = {"label": "not_met", "reason_codes": ["x"], "unmet_requirement_ids": ["req_1"]}
CLAIMS_PASS = {"label": "passed", "reason_codes": [], "unmet_requirement_ids": []}


async def correct_a_failing_generation(
    tmp_path: Path, corrector: StubCorrector, *, passing: bool = False
) -> tuple[Any, Any]:
    settings = corrected(correct_when="always" if passing else "not_passed")
    stages = ScriptedStages(settings) if passing else failing_stages(settings)
    service, _s, _store = make_service(tmp_path, stages, settings=settings, corrector=corrector)
    return service, await run_job(service)


@pytest.mark.asyncio
async def test_a_strictly_better_correction_label_wins_and_both_digests_are_recorded(
    tmp_path: Path,
) -> None:
    corrector = OfferingStub(CORRECTED, UNVERIFIED)
    service, job = await correct_a_failing_generation(tmp_path, corrector)
    declared = job.record["deliverable"]
    assert job.state is State.NOT_COMPLETED
    assert declared["kind"] == "correction" and declared["label"] == LABEL_UNVERIFIED
    assert declared["sha256"] == declared["correction_result_sha256"] == CORRECTED_SHA
    assert declared["generation_candidate_sha256"] == job.record["correction"]["source_sha256"]
    image = await service.deliverable_image(ACTOR, job.job_id)
    assert (image.data, image.sha256, image.label.label) == (CORRECTED, CORRECTED_SHA, "unverified")
    await service.aclose()


@pytest.mark.asyncio
async def test_a_tie_keeps_the_generation_candidate_and_records_the_correction_digest(
    tmp_path: Path,
) -> None:
    corrector = OfferingStub(CORRECTED, NOT_MET)
    service, job = await correct_a_failing_generation(tmp_path, corrector)
    declared = job.record["deliverable"]
    assert declared["kind"] == "generation" and declared["label"] == LABEL_NOT_MET
    assert declared["sha256"] == declared["generation_candidate_sha256"] != CORRECTED_SHA
    assert declared["correction_result_sha256"] == CORRECTED_SHA
    assert declared["selection_reason"] == SELECTION_TIE_GENERATION_WINS
    await service.aclose()


@pytest.mark.asyncio
async def test_a_worse_correction_label_loses_to_a_passing_generation(tmp_path: Path) -> None:
    corrector = OfferingStub(CORRECTED, UNVERIFIED)
    service, job = await correct_a_failing_generation(tmp_path, corrector, passing=True)
    declared = job.record["deliverable"]
    assert job.state is State.COMPLETED and declared["kind"] == "generation"
    assert declared["label"] == LABEL_PASSED
    assert declared["correction_result_sha256"] == CORRECTED_SHA
    await service.aclose()


@pytest.mark.asyncio
async def test_the_same_bytes_from_the_correction_never_win(tmp_path: Path) -> None:
    corrector = OfferingStub(CORRECTED, UNVERIFIED, same_bytes=True)
    service, job = await correct_a_failing_generation(tmp_path, corrector)
    declared = job.record["deliverable"]
    assert declared["kind"] == "generation" and declared["label"] == LABEL_NOT_MET
    assert declared["correction_result_sha256"] is None or (
        declared["correction_result_sha256"] == declared["sha256"]
    )
    await service.aclose()


@pytest.mark.asyncio
async def test_a_correction_record_that_claims_passed_is_demoted_never_trusted(
    tmp_path: Path,
) -> None:
    corrector = OfferingStub(CORRECTED, CLAIMS_PASS)
    service, job = await correct_a_failing_generation(tmp_path, corrector)
    declared = job.record["deliverable"]
    assert job.state is State.NOT_COMPLETED and "pass_proof" not in job.record
    assert declared["kind"] == "correction" and declared["label"] == LABEL_UNVERIFIED
    assert "pass_not_bound" in declared["reason_codes"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_correction_offer_with_mismatched_digests_is_not_recorded(tmp_path: Path) -> None:
    corrector = OfferingStub(CORRECTED, UNVERIFIED)
    corrector.echo["source_sha256"] = "f" * 64
    service, job = await correct_a_failing_generation(tmp_path, corrector)
    declared = job.record["deliverable"]
    assert declared["kind"] == "generation" and declared["correction_result_sha256"] is None
    assert "delivered" not in job.record["correction"]
    await service.aclose()


def test_choose_deliverable_gives_the_correction_no_credit_for_a_generation_pass() -> None:
    """The generation verdict verified the candidate; a correction image gets its own label."""

    verdict = SimpleNamespace(status=FinalResultStatus.PASSED_AUTOMATED_CHECKS, reason_codes=())
    decision = _Decision(
        State.COMPLETED,
        "all_automated_checks_passed",
        passed=True,
        deliverable="generation",
        generation_passed=True,
    )
    offered = _CorrectionImage(OTHER_SHA, DeliverableLabel(LABEL_PASSED), "c-1")
    delivery = _choose_deliverable(
        decision,
        verdict=verdict,
        candidate_index=0,
        candidate_sha256=GENERATION_SHA,
        caps=(),
        offered=offered,
    )
    assert delivery is not None and delivery.kind == "generation"
    assert delivery.sha256 == GENERATION_SHA and delivery.correction_sha256 == OTHER_SHA


# --- the HTTP client binds the response to the record --------------------------------------


class Rewrite(httpx.AsyncBaseTransport):
    """Changes the headers (or bytes) of the deliverable response only."""

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport,
        headers: dict[str, str | None] | None = None,
        body: bytes | None = None,
    ) -> None:
        self._inner = inner
        self._headers = headers or {}
        self._body = body

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        if not request.url.path.endswith("/deliverable"):
            return response
        content = await response.aread()
        headers = dict(response.headers)
        for key, value in self._headers.items():
            headers.pop(key.lower(), None)
            if value is not None:
                headers[key.lower()] = value
        if self._body is not None:
            content = self._body
        headers.pop("content-length", None)
        return httpx.Response(response.status_code, headers=headers, content=content)


async def client_job(tmp_path: Path, **rewrite: Any) -> tuple[Any, Any, Any]:
    service, _stages, _store = make_service(tmp_path)
    inner = httpx.ASGITransport(app=real_app(service))
    http = adapter(Rewrite(inner, **rewrite) if rewrite else inner)
    await http.start()
    job = await finish(http, service)
    return service, http, job


@pytest.mark.asyncio
async def test_the_client_returns_the_label_of_a_response_that_matches_the_record(
    tmp_path: Path,
) -> None:
    service, http, job = await client_job(tmp_path)
    try:
        declared = job.record["deliverable"]
        image = await http.deliverable_image("x", job.job_id, declared=declared)
        assert image.label.is_pass and image.sha256 == declared["sha256"] == sha(image.data)
    finally:
        await http.aclose()
        await service.aclose()


@pytest.mark.parametrize(
    ("headers", "body", "code"),
    [
        ({HEADER_SHA256: "0" * 64}, None, "deliverable_digest_mismatch"),
        ({HEADER_SHA256: None}, None, "deliverable_label_invalid"),
        ({HEADER_STATUS: None}, None, "deliverable_label_invalid"),
        ({HEADER_STATUS: "great"}, None, "deliverable_label_invalid"),
        ({HEADER_STATUS: "not_met"}, None, "deliverable_label_invalid"),
        ({HEADER_REASON_CODES: "surprise"}, None, "deliverable_label_invalid"),
        (
            {HEADER_STATUS: "unverified", HEADER_REASON_CODES: "why"},
            None,
            "deliverable_label_mismatch",
        ),
        ({}, b"\x89PNG\r\n\x1a\nother-bytes", "deliverable_digest_mismatch"),
    ],
)
@pytest.mark.asyncio
async def test_the_client_refuses_a_response_that_disagrees_with_its_record(
    tmp_path: Path, headers: dict[str, str | None], body: bytes | None, code: str
) -> None:
    service, http, job = await client_job(tmp_path, headers=headers, body=body)
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.deliverable_image("x", job.job_id, declared=job.record["deliverable"])
        assert (caught.value.code, caught.value.status) == (code, 502)
    finally:
        await http.aclose()
        await service.aclose()


@pytest.mark.parametrize("header_label", ["awaiting_review", "not_met"])
def test_the_client_refuses_a_label_that_differs_from_the_record_with_equal_reasons(
    header_label: str,
) -> None:
    declared = {
        "sha256": GENERATION_SHA,
        **DeliverableLabel(LABEL_UNVERIFIED, ("why",)).record(),
    }
    unmet = ("R1",) if header_label == "not_met" else ()
    label = DeliverableLabel(header_label, ("why",), unmet)
    with pytest.raises(GenerationPipelineError) as caught:
        _require_declared(declared, GENERATION_SHA, label)
    assert caught.value.code == "deliverable_label_mismatch"
    _require_declared(declared, GENERATION_SHA, DeliverableLabel(LABEL_UNVERIFIED, ("why",)))


@pytest.mark.parametrize(
    "header_reasons",
    [("other",), ("why", "extra"), ("extra", "why"), ("why-not",)],
    ids=["other_code", "extra_code", "reordered_extra", "near_miss"],
)
def test_the_client_refuses_reason_codes_that_differ_from_the_record_at_an_equal_label(
    header_reasons: tuple[str, ...],
) -> None:
    """F3: label and digest agree, only the reason codes differ (mutant R3 survived this)."""

    declared = {
        "sha256": GENERATION_SHA,
        **DeliverableLabel(LABEL_UNVERIFIED, ("why", "more")).record(),
    }
    label = DeliverableLabel(LABEL_UNVERIFIED, header_reasons)
    with pytest.raises(GenerationPipelineError) as caught:
        _require_declared(declared, GENERATION_SHA, label)
    assert (caught.value.code, caught.value.status) == ("deliverable_label_mismatch", 502)
    _require_declared(declared, GENERATION_SHA, DeliverableLabel(LABEL_UNVERIFIED, ("why", "more")))


def test_the_client_refuses_unmet_ids_that_differ_from_the_record_at_an_equal_label() -> None:
    declared = {
        "sha256": GENERATION_SHA,
        **DeliverableLabel(LABEL_NOT_MET, ("why",), ("req_1", "req_2")).record(),
    }
    other = DeliverableLabel(LABEL_NOT_MET, ("why",), ("req_1", "req_3"))
    with pytest.raises(GenerationPipelineError) as caught:
        _require_declared(declared, GENERATION_SHA, other)
    assert caught.value.code == "deliverable_label_mismatch"


@pytest.mark.asyncio
async def test_the_client_checks_the_headers_against_the_bytes_without_a_record(
    tmp_path: Path,
) -> None:
    service, http, job = await client_job(tmp_path, headers={HEADER_SHA256: "0" * 64})
    try:
        with pytest.raises(GenerationPipelineError) as caught:
            await http.deliverable_bytes("x", job.job_id)
        assert caught.value.code == "deliverable_digest_mismatch"
    finally:
        await http.aclose()
        await service.aclose()


@pytest.mark.asyncio
async def test_a_corrected_deliverable_keeps_its_label_through_the_client(tmp_path: Path) -> None:
    corrector = CorrectedStub()
    # S0.6: a passing generation now wins its tie with a passing correction (decision 384(3)),
    # so the correction is the deliverable only when the generation did not pass.
    settings = corrected()
    service, _stages, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    http = adapter(httpx.ASGITransport(app=real_app(service)))
    await http.start()
    try:
        job = await finish(http, service)
        image = await http.deliverable_image("x", job.job_id, declared=job.record["deliverable"])
        assert image.data == CORRECTED and image.sha256 == CORRECTED_SHA and image.label.is_pass
    finally:
        await http.aclose()
        await service.aclose()


# --- serve-time guards, cross-actor access and retention -----------------------------------


@pytest.mark.asyncio
async def test_a_record_the_state_does_not_allow_is_refused_at_serve_time(tmp_path: Path) -> None:
    settings = pipeline_settings()
    service, _s, _store = make_service(tmp_path, failing_stages(settings), settings=settings)
    job = await finished(service, n=1)
    assert job.state is State.NOT_COMPLETED

    def claim_pass(record: dict[str, Any]) -> None:
        record["deliverable"].update(label="passed", reason_codes=[], unmet_requirement_ids=[])

    tamper(service, claim_pass)
    with pytest.raises(GenerationPipelineError) as caught:
        await service.deliverable_image(ACTOR, job.job_id)
    assert (caught.value.code, caught.value.status) == ("deliverable_label_inconsistent", 500)

    def garbage(record: dict[str, Any]) -> None:
        record["deliverable"]["label"] = "great"

    tamper(service, garbage)
    with pytest.raises(GenerationPipelineError) as invalid:
        await service.deliverable_image(ACTOR, job.job_id)
    assert (invalid.value.code, invalid.value.status) == ("deliverable_record_invalid", 500)

    def legacy(record: dict[str, Any]) -> None:
        record["deliverable"].pop("state")

    tamper(service, legacy)
    with pytest.raises(GenerationPipelineError) as stale:
        await service.deliverable_image(ACTOR, job.job_id)
    assert (stale.value.code, stale.value.status) == ("job_has_no_deliverable", 409)
    await service.aclose()


@pytest.mark.asyncio
async def test_another_actor_gets_no_image_and_no_label(tmp_path: Path) -> None:
    service, _stages, _store = make_service(tmp_path)
    async with client_for(build_app(service)) as client:
        job_id = (await post(client, {"prompt": PROMPT_TAGS})).json()["job_id"]
        await service.wait_idle()
        other = await client.get(
            f"{ROUTE_PREFIX}/{job_id}/deliverable", headers={"x-test-actor": "someone-else"}
        )
        assert other.status_code == 404 and other.json() == {"error": "generation_job_not_found"}
        assert HEADER_STATUS not in other.headers and HEADER_SHA256 not in other.headers
        denied = await client.get(
            f"{ROUTE_PREFIX}/{job_id}/deliverable", headers={"x-test-actor": "forbidden"}
        )
        assert denied.status_code == 403 and HEADER_STATUS not in denied.headers
    await service.aclose()


@pytest.mark.asyncio
async def test_the_sweep_keeps_a_live_wait_and_a_purged_deliverable_is_gone_not_wrong(
    tmp_path: Path,
) -> None:
    service, store, waiting_id = await live_wait(tmp_path)
    later = datetime.now(UTC) + timedelta(days=3650)
    assert await asyncio.to_thread(store.sweep_expired, later) == 0
    live = await service.deliverable_image(ACTOR, waiting_id)
    assert live.label.label == LABEL_AWAITING_REVIEW and live.sha256 == sha(live.data)
    chosen = await service.select(ACTOR, waiting_id, 1)
    declared = chosen.record["deliverable"]
    assert await asyncio.to_thread(store.sweep_expired, later) > 0
    with pytest.raises(GenerationPipelineError) as caught:
        await service.deliverable_image(ACTOR, waiting_id)
    assert caught.value.status == 410
    kept = (await service.get(ACTOR, waiting_id)).record["deliverable"]
    assert kept == declared and kept["label"] == LABEL_PASSED
    await service.aclose()


def test_a_failed_job_with_a_cleared_deliverable_names_none() -> None:
    stale = SimpleNamespace(record={"deliverable": None}, state=State.FAILED)
    assert deliverable_record(stale) is None  # type: ignore[arg-type]


# --- properties (ci profile): the served digest is the record's, no pass without the gate --

STATES = st.sampled_from(
    [
        State.COMPLETED,
        State.COMPLETED_UNVERIFIED,
        State.NEEDS_REVIEW,
        State.NOT_COMPLETED,
        State.AWAITING_SELECTION,
        State.FAILED,
    ]
)
DIGESTS = st.sampled_from([GENERATION_SHA, OTHER_SHA, "c" * 64])
CORRECTION_DIGESTS = st.sampled_from([OTHER_SHA, "c" * 64])
REASONS = st.lists(st.sampled_from(["capped", "slow", "odd.reason", "Bad Token", ""]), max_size=4)
IDS = st.lists(st.sampled_from(["req_1", "req_2", "identity:k", "bad id"]), max_size=3)


@st.composite
def offers(draw: st.DrawFn) -> _CorrectionImage | None:
    if not draw(st.booleans()):
        return None
    label = draw(
        st.sampled_from(
            [
                DeliverableLabel(LABEL_PASSED),
                DeliverableLabel(LABEL_UNVERIFIED, ("why",)),
                DeliverableLabel(LABEL_NOT_MET, ("why",), ("req_1",)),
            ]
        )
    )
    return _CorrectionImage(draw(CORRECTION_DIGESTS), label, "corr-1")


@given(
    state=STATES,
    passed=st.booleans(),
    generation_passed=st.booleans(),
    kind=st.sampled_from([None, "generation", "correction"]),
    claim_digest=CORRECTION_DIGESTS,
    offered=offers(),
    status=st.sampled_from(list(FinalResultStatus)),
    caps=REASONS,
)
def test_property_the_record_digest_is_the_served_digest_and_a_pass_needs_the_gate(
    state: GenerationJobState,
    passed: bool,
    generation_passed: bool,
    kind: str | None,
    claim_digest: str,
    offered: _CorrectionImage | None,
    status: FinalResultStatus,
    caps: list[str],
) -> None:
    decision = _Decision(
        state, "r", passed=passed, deliverable=kind, generation_passed=generation_passed
    )
    claim = _CorrectionClaim(
        "corr-1", GENERATION_SHA, "d" * 64, None, None, claim_digest, (), passed
    )
    verdict = SimpleNamespace(status=status, reason_codes=("mandatory_requirement_failed",))
    delivery = _choose_deliverable(
        decision,
        verdict=verdict,  # type: ignore[arg-type]
        candidate_index=0,
        candidate_sha256=GENERATION_SHA,
        caps=tuple(caps),
        claim=claim,
        offered=offered,
    )
    if delivery is None:
        assert state is State.FAILED
        return
    document = delivery.document(state)
    # The record names the served bytes: a generation image is the candidate, a correction
    # image is the digest its own claim or offer bound.
    assert document["sha256"] == delivery.sha256
    if delivery.kind == "generation":
        assert delivery.sha256 == GENERATION_SHA
    else:
        assert delivery.sha256 == delivery.correction_sha256 != GENERATION_SHA
        assert delivery.sha256 in {claim_digest, offered.sha256 if offered else claim_digest}
    assert document["generation_candidate_sha256"] == GENERATION_SHA
    label = DeliverableLabel.from_record(document)
    if label.is_pass:
        assert state is State.COMPLETED and passed
        if delivery.kind == "generation":
            assert generation_passed
        else:
            assert kind == "correction"
    if state is State.AWAITING_SELECTION:
        assert label.label == LABEL_AWAITING_REVIEW
    assert (label.label == LABEL_NOT_MET) == bool(label.unmet_requirement_ids)


# Every label pair: the correction wins only when its label is strictly better, a tie (also
# passed/passed) serves the generation and names the reason, nothing is ever downgraded.
OWN_CASES = {
    LABEL_PASSED: (State.COMPLETED, True),
    LABEL_UNVERIFIED: (State.NEEDS_REVIEW, False),
    LABEL_NOT_MET: (State.NOT_COMPLETED, False),
    LABEL_AWAITING_REVIEW: (State.AWAITING_SELECTION, False),
}
OTHER_LABELS = {
    LABEL_PASSED: DeliverableLabel(LABEL_PASSED),
    LABEL_UNVERIFIED: DeliverableLabel(LABEL_UNVERIFIED, ("why",)),
    LABEL_NOT_MET: DeliverableLabel(LABEL_NOT_MET, ("why",), ("req_1",)),
    LABEL_AWAITING_REVIEW: DeliverableLabel(LABEL_AWAITING_REVIEW, ("awaiting_selection",)),
    LABEL_NOT_EDITED: DeliverableLabel(LABEL_NOT_EDITED, ("no_change",)),
}


def pair_delivery(own: str, other: DeliverableLabel | None) -> Any:
    """The delivery for a generation of label ``own`` and a correction of label ``other``
    (``None``: a bound correction pass claim instead of an offered record)."""

    state, passed = OWN_CASES[own]
    status = (
        FinalResultStatus.NOT_COMPLETED
        if own == LABEL_NOT_MET
        else FinalResultStatus.PASSED_AUTOMATED_CHECKS
    )
    verdict = SimpleNamespace(status=status, reason_codes=("mandatory_requirement_failed",))
    claim = offer = None
    if other is None:
        # A correction pass completes the job whatever the generation's own verdict was.
        decision = _Decision(
            State.COMPLETED, "r", passed=True, deliverable="correction", generation_passed=passed
        )
        claim = _CorrectionClaim(
            "corr-1", GENERATION_SHA, "d" * 64, None, None, OTHER_SHA, (), True
        )
    else:
        decision = _Decision(state, "r", passed=passed, generation_passed=passed)
        offer = _CorrectionImage(OTHER_SHA, other, "corr-1")
    ids = (("req_1",), True) if own == LABEL_NOT_MET else ((), True)
    with mock.patch("image_correction.generation_pipeline._unmet_ids", return_value=ids):
        return _choose_deliverable(
            decision,
            verdict=verdict,  # type: ignore[arg-type]
            candidate_index=0,
            candidate_sha256=GENERATION_SHA,
            caps=(),
            claim=claim,
            offered=offer,
        )


@given(own=st.sampled_from(sorted(OWN_CASES)), other=st.sampled_from(sorted(OTHER_LABELS)))
def test_property_every_label_pair_picks_the_better_label_and_the_generation_wins_ties(
    own: str, other: str
) -> None:
    delivery = pair_delivery(own, OTHER_LABELS[other])
    waiting = own == LABEL_AWAITING_REVIEW
    # The label the generation carries alone (a not_edited offer never outranks anything).
    alone = pair_delivery(own, OTHER_LABELS[LABEL_NOT_EDITED]).label
    assert alone.label == own
    # An offered record reaches the comparison with any pass taken away.
    seen = demote_unbound(OTHER_LABELS[other], ())
    if not waiting and label_rank(seen) > label_rank(alone):
        assert (delivery.kind, delivery.sha256, delivery.label) == ("correction", OTHER_SHA, seen)
        assert delivery.selection_reason is None
    else:
        assert (delivery.kind, delivery.sha256, delivery.label) == (
            "generation",
            GENERATION_SHA,
            alone,
        )
        tie = not waiting and label_rank(seen) == label_rank(alone)
        assert delivery.selection_reason == (SELECTION_TIE_GENERATION_WINS if tie else None)
    assert label_rank(delivery.label) >= label_rank(alone)
    assert delivery.generation_sha256 == GENERATION_SHA
    assert delivery.correction_sha256 == OTHER_SHA


@pytest.mark.parametrize("own", [LABEL_PASSED, LABEL_UNVERIFIED])
def test_a_bound_correction_pass_beats_a_weaker_generation_and_ties_a_passing_one(
    own: str,
) -> None:
    delivery = pair_delivery(own, None)
    if own == LABEL_PASSED:
        assert delivery.kind == "generation" and delivery.sha256 == GENERATION_SHA
        assert delivery.selection_reason == SELECTION_TIE_GENERATION_WINS
    else:
        assert delivery.kind == "correction" and delivery.label.is_pass
        assert delivery.sha256 == OTHER_SHA and delivery.selection_reason is None
    assert (delivery.generation_sha256, delivery.correction_sha256) == (GENERATION_SHA, OTHER_SHA)
