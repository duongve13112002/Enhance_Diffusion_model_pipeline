"""GEN-CORRECT: the generate-then-correct stage of the generation pipeline.

Labelled doubles only: scripted generation stages (``generation_pipeline_doubles``) and a
``StubCorrector`` that records what it is handed. Nothing here is live inference or a real
correction job. Pre-mortem rows
(``tasks/archive/closed-20261231/R3_GEN_CORRECT_PREMORTEM_GEMINI.md``) are named in the test names:
ATK-COR-BIND-01/03/04, LIFE-01/02/03, POL-01/02/03, UNI-01 and the master invariant (the generation
output is never dropped, demoted or replaced by the correction). PM ruling (turn 2): a verified full
automatic correction pass completes the product request with the corrected image as the named
deliverable; anything else keeps the generation terminal.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import sqlite3
import unicodedata
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.config import GenerationCorrectionSettings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    CorrectionHandoff,
    CorrectionOutcome,
    GenerationPipelineError,
    GenerationPipelineService,
    GenerationSubmission,
    StageFailureError,
    _CorrectionClaim,
    _Decision,
    _Facts,
    _terminal_for_verdict,
    job_document,
)
from image_correction.result_gate import FinalResultStatus
from tests.config_factories import generation_correction_payload
from tests.unit.generation_acceptance_doubles import MISSING, PROMPT_TAGS, ScriptedTransport
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    build_store,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_pipeline_properties import JOB, oracle_passes

ACTOR = "actor-1"
HEX = "0123456789abcdef"


def corrected(**updates: Any) -> Any:
    values = generation_correction_payload(
        mode="after_generation", provider_profile_id="profile-1", **updates
    )
    return pipeline_settings(correction=GenerationCorrectionSettings.model_validate(values))


class StubCorrector:
    """Records the handoff and replays a scripted behaviour (``ok``, ``raise``, ``block``)."""

    def __init__(self, store: Any = None, *, mode: str = "ok", state: str = "completed") -> None:
        self.store = store
        self.mode = mode
        self.state = state
        self.calls: list[CorrectionHandoff] = []
        self.released: list[str] = []
        self.abandoned: list[str] = []
        self.closed = 0
        self.cancelled = 0
        self.seen: list[tuple[str, Any]] = []
        self.entered = asyncio.Event()
        self.echo: dict[str, Any] = {}
        self.running = 0
        self.peak = 0

    async def correct(self, handoff: CorrectionHandoff) -> CorrectionOutcome:
        self.calls.append(handoff)
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            if self.store is not None:
                job = self.store.get_job(handoff.job_id)
                self.seen.append((job.state.value, job.record.get("correction")))
            self.entered.set()
            if self.mode == "block":
                await asyncio.Event().wait()
            if self.mode == "sleep":
                await asyncio.sleep(0.05)
            if self.mode == "raise":
                raise RuntimeError("test-owned backend failure")
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.running -= 1
        # Like the real adapter: the echoed bundle is the frozen one (none while withheld).
        bundle_id, bundle_sha256 = handoff.frozen_service_ids
        values: dict[str, Any] = {
            "correction_job_id": f"{handoff.job_id}-correction",
            "state": self.state,
            "reason_code": None,
            "source_sha256": handoff.candidate_sha256,
            "ledger_sha256": handoff.ledger.sha256,
            "bundle_id": bundle_id,
            "bundle_sha256": bundle_sha256,
            "result_sha256": "e" * 64,
            "cap_reasons": (),
            "passed": self.state == "completed",
        }
        values.update(self.echo)
        return CorrectionOutcome(**values)

    async def release(self, job_id: str) -> None:
        self.released.append(job_id)

    def job_id_for(self, job_id: str) -> str:
        return f"{job_id}-correction"

    async def abandon(self, job_id: str) -> None:
        self.abandoned.append(job_id)

    async def result_bytes(self, correction_job: str, sha256: str) -> tuple[bytes, str]:
        raise NotImplementedError("test-owned: this stub serves no corrected image")

    async def aclose(self) -> None:
        self.closed += 1


async def run_job(service: GenerationPipelineService, **fields: Any) -> Any:
    prompt = fields.pop("prompt", PROMPT_TAGS)
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key=fields.pop("key", "key-1"),
        submission=GenerationSubmission(prompt=prompt, **fields),
    )
    assert created
    await asyncio.wait_for(service.wait_idle(), timeout=30)
    return await service.get(ACTOR, job.job_id)


def failing_stages(settings: Any) -> ScriptedStages:
    return ScriptedStages(settings, transport=ScriptedTransport({"r0": MISSING}))


@pytest.mark.asyncio
async def test_pol01_not_passed_skips_correction_for_a_passing_candidate(tmp_path: Path) -> None:
    settings = corrected()
    corrector = StubCorrector()
    service, _stages, _store = make_service(tmp_path, settings=settings, corrector=corrector)
    job = await run_job(service)
    assert job.state is GenerationJobState.COMPLETED and job.record["result"]["passed"] is True
    assert corrector.calls == [] and corrector.released == []
    assert job.record["correction"]["status"] == "skipped"
    assert job.record["correction"]["reason"] == "candidate_passed"
    await service.aclose()


@pytest.mark.asyncio
async def test_pol02_always_keeps_a_passing_generation_beside_a_failed_correction(
    tmp_path: Path,
) -> None:
    settings = corrected(correct_when="always")
    corrector = StubCorrector(state="failed")
    service, _stages, _store = make_service(tmp_path, settings=settings, corrector=corrector)
    job = await run_job(service)
    assert len(corrector.calls) == 1
    assert job.state is GenerationJobState.COMPLETED and job.record["pass_proof"]
    view = job_document(job)
    assert view["generation"]["passed"] is True
    assert view["generation"]["candidate_sha256"] == job.record["correction"]["source_sha256"]
    assert view["correction"]["status"] == "not_corrected"
    assert view["correction"]["state"] == "failed"
    # R3-ALWAYS-IMAGE (S0.6): the record now also carries the state, the label and both digests.
    assert view["deliverable"] == {
        "kind": "generation",
        "state": "completed",
        "candidate_index": job.record["result"]["selected_candidate"],
        "sha256": job.record["correction"]["source_sha256"],
        "label": "passed",
        "reason_codes": [],
        "unmet_requirement_ids": [],
        "generation_candidate_sha256": job.record["correction"]["source_sha256"],
        "correction_result_sha256": None,
    }
    await service.aclose()


@pytest.mark.asyncio
async def test_a_generation_deliverable_is_checked_against_the_recorded_digest(
    tmp_path: Path,
) -> None:
    """The record's digest is the only authority, also when the deliverable is the candidate."""

    corrector = StubCorrector(state="failed")
    service, _stages, _store = make_service(
        tmp_path, settings=corrected(correct_when="always"), corrector=corrector
    )
    job = await run_job(service)
    assert job.record["deliverable"]["kind"] == "generation"
    data, _media = await service.deliverable_bytes(ACTOR, job.job_id)
    assert hashlib.sha256(data).hexdigest() == job.record["deliverable"]["sha256"]

    async def other_bytes(*_arguments: Any) -> tuple[bytes, str]:
        return b"not-the-candidate", "image/png"

    service.candidate_bytes = other_bytes  # type: ignore[method-assign]
    with pytest.raises(GenerationPipelineError) as caught:
        await service.deliverable_bytes(ACTOR, job.job_id)
    assert caught.value.code == "deliverable_digest_mismatch"
    await service.aclose()


@pytest.mark.asyncio
async def test_pol02_always_keeps_the_generation_when_the_correction_only_ties_it(
    tmp_path: Path,
) -> None:
    # S0.6 (decision 384(3)): both passed, so the generation candidate wins the tie.
    settings = corrected(correct_when="always")
    corrector = StubCorrector(state="completed")
    service, _stages, _store = make_service(tmp_path, settings=settings, corrector=corrector)
    job = await run_job(service)
    assert job.state is GenerationJobState.COMPLETED
    assert job.reason_code == "all_automated_checks_passed"
    view = job_document(job)
    assert view["generation"]["passed"] is True
    deliverable = view["deliverable"]
    assert deliverable["kind"] == "generation" and deliverable["label"] == "passed"
    assert deliverable["selection_reason"] == "tie_generation_wins"
    assert deliverable["sha256"] == deliverable["generation_candidate_sha256"] != "e" * 64
    assert deliverable["correction_result_sha256"] == "e" * 64
    assert "source_sha256" not in deliverable
    assert job.record["pass_proof"]["deliverable"] == "generation"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_verified_correction_pass_completes_a_failed_generation_and_is_the_deliverable(
    tmp_path: Path,
) -> None:
    settings = corrected()
    corrector = StubCorrector(state="completed")
    service, _s, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    job = await run_job(service)
    assert job.state is GenerationJobState.COMPLETED
    assert job.reason_code == "corrected_checks_passed"
    record = job.record
    assert record["result"]["passed"] is True and record["result"]["generation_passed"] is False
    assert record["correction"]["status"] == "corrected" and record["correction"]["passed"] is True
    proof = record["pass_proof"]
    assert proof["deliverable"] == "correction" and proof["correction_result_sha256"] == "e" * 64
    assert proof["correction_source_sha256"] == record["correction"]["source_sha256"]
    view = job_document(job)
    # The generation candidate and its (failed) verdict stay beside the correction.
    assert view["generation"]["passed"] is False
    assert view["generation"]["candidate_sha256"] == record["correction"]["source_sha256"]
    # R3-ALWAYS-IMAGE (S0.6): the record also carries the state, the label and both digests.
    assert view["deliverable"] == {
        "kind": "correction",
        "state": "completed",
        "candidate_index": record["result"]["selected_candidate"],
        "source_sha256": record["correction"]["source_sha256"],
        "sha256": "e" * 64,
        "label": "passed",
        "reason_codes": [],
        "unmet_requirement_ids": [],
        "generation_candidate_sha256": record["correction"]["source_sha256"],
        "correction_result_sha256": "e" * 64,
        "correction_job_id": f"{job.job_id}-correction",
    }
    chosen = record["result"]["selected_candidate"]
    data, _media = await service.candidate_bytes(ACTOR, job.job_id, chosen)
    assert hashlib.sha256(data).hexdigest() == record["correction"]["source_sha256"]
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "echo", "state"),
    [
        ("capped", {"cap_reasons": ("bundle_expired",)}, "completed"),
        ("unverified", {"passed": False}, "completed"),
        ("no_result_digest", {"result_sha256": None}, "completed"),
        ("malformed_result_digest", {"result_sha256": "E" * 64}, "completed"),
        ("source_swapped", {"source_sha256": "f" * 64}, "completed"),
        ("ledger_swapped", {"ledger_sha256": "f" * 64}, "completed"),
        ("bundle_swapped", {"bundle_id": "bundle-from-elsewhere"}, "completed"),
        ("review_pause_claims_a_pass", {"passed": True}, "awaiting_plan_review"),
        ("needs_review", {}, "needs_review"),
        ("capped_state", {}, "completed_unverified"),
        ("failed", {}, "failed"),
        ("cancelled", {}, "cancelled"),
        ("timed_out", {}, "timed_out"),
    ],
)
async def test_anything_but_a_bound_verified_uncapped_pass_never_completes(
    tmp_path: Path, case: str, echo: dict[str, Any], state: str
) -> None:
    settings = corrected()
    corrector = StubCorrector(state=state)
    corrector.echo.update(echo)
    service, _s, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    job = await run_job(service)
    assert job.state is GenerationJobState.NOT_COMPLETED, case
    assert job.record["result"]["passed"] is False and "pass_proof" not in job.record
    # R3-ALWAYS-IMAGE (S0.6, was "no deliverable"): the failed job still serves its generation
    # candidate, labelled not_met with the unmet list; no pass is ever claimed for it.
    deliverable = job_document(job)["deliverable"]
    assert deliverable["kind"] == "generation" and deliverable["state"] == "not_completed", case
    assert deliverable["label"] == "not_met" and deliverable["unmet_requirement_ids"], case
    assert deliverable["sha256"] == job.record["correction"]["source_sha256"], case
    assert job.record["result"]["label"] == "not_met", case
    assert job.record["correction"]["status"] != "corrected", case
    await service.aclose()


@pytest.mark.asyncio
async def test_the_handoff_binds_the_selected_bytes_the_ledger_and_the_original_prompt(
    tmp_path: Path,
) -> None:
    settings = corrected()
    corrector = StubCorrector()
    service, _s, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    job = await run_job(service)
    handoff = corrector.calls[0]
    record = job.record
    candidate = record["generation"]["candidates"][record["result"]["selected_candidate"]]
    assert hashlib.sha256(handoff.candidate_bytes).hexdigest() == handoff.candidate_sha256
    assert handoff.candidate_sha256 == candidate["sha256"] == record["correction"]["source_sha256"]
    assert handoff.ledger.sha256 == record["ledger_sha256"] == record["correction"]["ledger_sha256"]
    assert handoff.ledger.original_prompt_sha256 == record["original_prompt_sha256"]
    assert handoff.original_prompt == PROMPT_TAGS and handoff.actor_id == ACTOR
    assert handoff.ledger.enhanced_prompt_id is None
    await service.aclose()


@pytest.mark.asyncio
async def test_the_stage_is_durable_in_the_job_row_while_it_runs(tmp_path: Path) -> None:
    settings = corrected(correct_when="always")
    store = build_store(tmp_path)
    corrector = StubCorrector(store)
    service, _s, _ = make_service(tmp_path, settings=settings, store=store, corrector=corrector)
    job = await run_job(service)
    state, correction = corrector.seen[0]
    assert state == "correcting" and correction["status"] == "running"
    assert job.terminal and job.state is GenerationJobState.COMPLETED
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["source_sha256", "ledger_sha256", "bundle_id"])
async def test_bind_a_corrector_that_echoes_other_digests_is_not_trusted(
    tmp_path: Path, field: str
) -> None:
    settings = corrected(correct_when="always")
    corrector = StubCorrector()
    corrector.echo[field] = "f" * 64 if field != "bundle_id" else "bundle-from-elsewhere"
    service, _s, _store = make_service(tmp_path, settings=settings, corrector=corrector)
    job = await run_job(service)
    assert job.record["correction"]["status"] == "binding_mismatch"
    assert "result_sha256" not in job.record["correction"]
    assert job.state is GenerationJobState.COMPLETED
    await service.aclose()


@pytest.mark.asyncio
async def test_life02_a_backend_failure_is_recorded_released_and_keeps_the_generation(
    tmp_path: Path,
) -> None:
    settings = corrected(correct_when="always")
    corrector = StubCorrector(mode="raise")
    service, _s, _store = make_service(tmp_path, settings=settings, corrector=corrector)
    job = await run_job(service)
    assert job.state is GenerationJobState.COMPLETED
    assert job.record["correction"]["status"] == "failed"
    assert job.record["correction"]["reason"] == "correction_failed"
    assert corrector.released == [job.job_id]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_correction_timeout_is_recorded_released_and_keeps_the_generation(
    tmp_path: Path,
) -> None:
    settings = corrected(correct_when="always", timeout_seconds=1)
    corrector = StubCorrector(mode="block")
    service, _s, _store = make_service(tmp_path, settings=settings, corrector=corrector)
    job = await run_job(service)
    assert job.state is GenerationJobState.COMPLETED
    assert job.record["correction"]["status"] == "timed_out"
    assert corrector.cancelled == 1 and corrector.released == [job.job_id]
    await service.aclose()


@pytest.mark.asyncio
async def test_life01_a_cancel_during_correction_stops_it_and_delivers_the_generation(
    tmp_path: Path,
) -> None:
    settings = corrected(correct_when="always")
    corrector = StubCorrector(mode="block")
    service, _s, _store = make_service(tmp_path, settings=settings, corrector=corrector)
    submitted, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="key-1",
        submission=GenerationSubmission(prompt=PROMPT_TAGS),
    )
    await asyncio.wait_for(corrector.entered.wait(), timeout=30)
    assert (await service.get(ACTOR, submitted.job_id)).state is GenerationJobState.CORRECTING
    await service.cancel(ACTOR, submitted.job_id)
    await asyncio.wait_for(service.wait_idle(), timeout=30)
    job = await service.get(ACTOR, submitted.job_id)
    assert job.state is GenerationJobState.COMPLETED and job.record["pass_proof"]
    assert job.record["correction"]["status"] == "cancelled"
    assert corrector.cancelled == 1 and corrector.released == [job.job_id]
    chosen = job.record["result"]["selected_candidate"]
    data, _media = await service.candidate_bytes(ACTOR, job.job_id, chosen)
    assert hashlib.sha256(data).hexdigest() == job.record["correction"]["source_sha256"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_service_closing_during_correction_keeps_the_generation_result(
    tmp_path: Path,
) -> None:
    settings = corrected(correct_when="always")
    corrector = StubCorrector(mode="block")
    service, _s, store = make_service(tmp_path, settings=settings, corrector=corrector)
    submitted, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="key-1",
        submission=GenerationSubmission(prompt=PROMPT_TAGS),
    )
    await asyncio.wait_for(corrector.entered.wait(), timeout=30)
    await asyncio.wait_for(service.aclose(), timeout=30)
    job = store.get_job(submitted.job_id)
    assert job is not None and job.terminal
    assert corrector.cancelled == 1 and corrector.released == [submitted.job_id]
    # Interrupt policy (decision 253): a graceful stop ends the job as a crash would.
    assert job.state is GenerationJobState.FAILED and job.reason_code == "correction_interrupted"
    assert "pass_proof" not in job.record and job.record["result"]["passed"] is False
    assert job.record["correction"]["status"] == "interrupted"
    assert job.record["correction"]["correction_job_id"] == f"{job.job_id}-correction"
    assert corrector.closed == 1


@pytest.mark.asyncio
async def test_correction_off_leaves_the_record_as_before_and_never_calls_the_corrector(
    tmp_path: Path,
) -> None:
    corrector = StubCorrector()
    service, _s, _store = make_service(tmp_path, corrector=corrector)
    job = await run_job(service)
    assert "correction" not in job.record and corrector.calls == []
    assert job_document(job)["correction"] is None
    await service.aclose()


def test_pol03_a_profile_that_asks_for_correction_without_a_corrector_is_refused(
    tmp_path: Path,
) -> None:
    with pytest.raises(StageFailureError, match="correction_not_wired"):
        make_service(tmp_path, settings=corrected())


@pytest.mark.asyncio
async def test_two_jobs_never_run_two_corrections_at_once_on_one_heavy_slot(
    tmp_path: Path,
) -> None:
    settings = corrected(correct_when="always")
    assert settings.admission.max_concurrent_heavy_stages == 1
    corrector = StubCorrector(mode="sleep")
    service, _s, _store = make_service(tmp_path, settings=settings, corrector=corrector)
    for key in ("k1", "k2"):
        await service.submit(
            actor_id=ACTOR, idempotency_key=key, submission=GenerationSubmission(prompt=PROMPT_TAGS)
        )
    await asyncio.wait_for(service.wait_idle(), timeout=60)
    assert len(corrector.calls) == 2 and corrector.peak == 1
    assert len(corrector.released) == 2
    await service.aclose()


@pytest.mark.asyncio
async def test_life03_generation_artifacts_survive_the_correction(tmp_path: Path) -> None:
    settings = corrected(correct_when="always")
    corrector = StubCorrector()
    service, _s, store = make_service(tmp_path, settings=settings, corrector=corrector)
    job = await run_job(service, n=2)
    for artifact in store.artifacts(job.job_id, "candidate"):
        data, _ = store.read_artifact(job.job_id, "candidate", artifact.ordinal)
        assert hashlib.sha256(data).hexdigest() == artifact.sha256 and artifact.purged_at is None
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("form", ["NFC", "NFD"])
async def test_uni01_vietnamese_prompts_keep_their_own_exact_byte_digest(
    tmp_path: Path, form: str
) -> None:
    prompt = unicodedata.normalize(form, "entity:con mèo, entity:mũ đỏ")
    settings = corrected(correct_when="always")
    stages = ScriptedStages(settings)
    stages.plan_text = prompt
    corrector = StubCorrector()
    service, _s, _store = make_service(tmp_path, stages, settings=settings, corrector=corrector)
    job = await run_job(service, prompt=prompt)
    handoff = corrector.calls[0]
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    assert handoff.original_prompt == prompt
    assert handoff.ledger.original_prompt_sha256 == digest == job.record["original_prompt_sha256"]
    other = "NFD" if form == "NFC" else "NFC"
    assert digest != hashlib.sha256(unicodedata.normalize(other, prompt).encode()).hexdigest()
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", ["candidate_bytes", "ledger"])
async def test_bind04_tampered_bytes_or_ledger_are_never_handed_over(
    tmp_path: Path, tamper: str
) -> None:
    class Tampered(GenerationPipelineService):
        async def _correct(self, pending: Any, selection: Any, decision: Any, stored: Any) -> Any:
            if tamper == "candidate_bytes":
                stored.data = stored.data + b"x"
            else:
                pending.ledger = pending.ledger.model_copy(
                    update={"original_prompt_sha256": "0" * 64}
                )
            return await super()._correct(pending, selection, decision, stored)

    settings = corrected(correct_when="always")
    corrector = StubCorrector()
    service = Tampered(
        settings=settings,
        store=build_store(tmp_path),
        stages=ScriptedStages(settings),
        config_sha256="c" * 64,
        corrector=corrector,
    )
    job = await run_job(service)
    assert corrector.calls == []
    assert job.record["correction"]["status"] == "refused"
    assert job.record["correction"]["reason"] == "handoff_binding_mismatch"
    assert job.state is GenerationJobState.COMPLETED
    await service.aclose()


# --- store: the new state, the trigger refresh and the restart rule --------------------------


def _advance_to(store: Any, job_id: str, *states: GenerationJobState) -> Any:
    job = store.get_job(job_id)
    for state in states:
        job = store.transition(
            job_id, expected_version=job.version, to_state=state, record_update=None
        )
    return job


def _new_job(store: Any) -> str:
    now = datetime.now(UTC)
    job, _ = store.create_job(
        actor_id=ACTOR,
        idempotency_key="k",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=now + timedelta(hours=1),
        now=now,
    )
    return str(job.job_id)


def test_correcting_is_legal_only_from_verifying_or_awaiting_selection(tmp_path: Path) -> None:
    from image_correction.generation_jobs import legal_transition

    order = list(GenerationJobState)
    for old in order:
        legal = legal_transition(old, GenerationJobState.CORRECTING)
        assert legal == (
            old in {GenerationJobState.VERIFYING, GenerationJobState.AWAITING_SELECTION}
        )
    assert legal_transition(GenerationJobState.CORRECTING, GenerationJobState.COMPLETED)
    assert not legal_transition(GenerationJobState.CORRECTING, GenerationJobState.GENERATING)


def test_a_store_made_by_an_older_build_gains_the_correcting_state(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    del store
    database = tmp_path / "jobs.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER generation_jobs_state_allowlist")
        connection.execute(
            "CREATE TRIGGER generation_jobs_state_allowlist BEFORE UPDATE OF state ON "
            "generation_jobs WHEN NEW.state NOT IN ('accepted','planning','retrieving',"
            "'enhancing','generating','verifying','awaiting_selection','completed',"
            "'completed_unverified','needs_review','not_completed','failed','cancelled',"
            "'timed_out') BEGIN SELECT RAISE(ABORT, 'unknown generation job state'); END"
        )
    reopened = build_store(tmp_path)
    job_id = _new_job(reopened)
    job = _advance_to(
        reopened,
        job_id,
        GenerationJobState.PLANNING,
        GenerationJobState.RETRIEVING,
        GenerationJobState.ENHANCING,
        GenerationJobState.GENERATING,
        GenerationJobState.VERIFYING,
        GenerationJobState.CORRECTING,
    )
    assert job.state is GenerationJobState.CORRECTING


def test_a_job_interrupted_during_correction_ends_failed_and_keeps_the_candidate(
    tmp_path: Path,
) -> None:
    store = build_store(tmp_path)
    job_id = _new_job(store)
    job = _advance_to(
        store,
        job_id,
        GenerationJobState.PLANNING,
        GenerationJobState.RETRIEVING,
        GenerationJobState.ENHANCING,
        GenerationJobState.GENERATING,
        GenerationJobState.VERIFYING,
    )
    result = {
        "selected_candidate": 1,
        "selection_status": "automatic",
        "status": "passed_automated_checks",
        "passed": False,
        "reason_codes": ["x"],
    }
    store.transition(
        job_id,
        expected_version=job.version,
        to_state=GenerationJobState.CORRECTING,
        record_update={"result": result, "correction": {"status": "running"}},
    )
    recovered = store.recover_interrupted(now=datetime.now(UTC), config_sha256="c" * 64)
    # Decisions 245, 246: the interrupt policy is fail, never a human review.
    assert recovered == ((job_id, GenerationJobState.FAILED, "correction_interrupted"),)
    final = store.get_job(job_id)
    assert final is not None and final.state is GenerationJobState.FAILED
    assert final.record["correction"] == {"status": "interrupted"}
    assert final.record["result"]["selected_candidate"] == 1
    assert final.record["result"]["passed"] is False
    # The generation verdict stays as it was decided; only the pass flag is closed.
    assert final.record["result"]["status"] == "passed_automated_checks"
    assert final.record["result"]["reason_codes"] == ["x"]


# --- property: the binding invariant ---------------------------------------------------------


def _handoff(bundle: Any) -> CorrectionHandoff:
    ledger = SimpleNamespace(sha256="1" * 64)
    return CorrectionHandoff(
        job_id="gen-0123456789abcdef01234567",
        actor_id=ACTOR,
        original_prompt="p",
        candidate_index=0,
        candidate_sha256="2" * 64,
        candidate_bytes=b"x",
        media_type="image/png",
        width=1,
        height=1,
        ledger=ledger,  # type: ignore[arg-type]
        bundle=bundle,
        service_bundle_bytes=None,
        reference_blobs={},
        allow_cloud=False,
        generator_identity={},
        attested_violations=(),
    )


digest = st.text(alphabet=HEX, min_size=64, max_size=64)


@given(
    source=digest,
    ledger=digest,
    bundle_id=st.one_of(st.none(), st.text(min_size=1, max_size=12)),
    bundle_sha=st.one_of(st.none(), digest),
    with_bundle=st.booleans(),
)
def test_property_a_correction_is_recorded_as_bound_only_when_all_four_digests_match(
    source: str, ledger: str, bundle_id: str | None, bundle_sha: str | None, with_bundle: bool
) -> None:
    bundle = (
        SimpleNamespace(service_bundle_id="bundle-1", service_bundle_sha256="3" * 64)
        if with_bundle
        else None
    )
    handoff = _handoff(bundle)
    outcome = CorrectionOutcome(
        correction_job_id="c-1",
        state="completed",
        reason_code=None,
        source_sha256=source,
        ledger_sha256=ledger,
        bundle_id=bundle_id,
        bundle_sha256=bundle_sha,
        result_sha256="4" * 64,
        cap_reasons=(),
        passed=True,
    )
    record = GenerationPipelineService._correction_record(handoff, outcome)
    expected = (
        "2" * 64,
        "1" * 64,
        "bundle-1" if with_bundle else None,
        "3" * 64 if with_bundle else None,
    )
    bound = (source, ledger, bundle_id, bundle_sha) == expected
    assert (record["status"] != "binding_mismatch") == bound
    assert ("result_sha256" in record) == bound


def test_a_partial_result_is_recorded_beside_a_not_corrected_status() -> None:
    handoff = _handoff(None)
    partial = {"label": "partial", "passed": False, "unmet_requirement_ids": ["q1"]}
    outcome = CorrectionOutcome(
        correction_job_id="c-1",
        state="completed_unverified",
        reason_code="candidate_routes_exhausted",
        source_sha256="2" * 64,
        ledger_sha256="1" * 64,
        bundle_id=None,
        bundle_sha256=None,
        result_sha256="4" * 64,
        cap_reasons=(),
        passed=False,
        partial_result=partial,
    )
    record = GenerationPipelineService._correction_record(handoff, outcome)
    assert record["status"] == "not_corrected" and record["passed"] is False
    assert record["partial_result"] == partial
    plain = GenerationPipelineService._correction_record(
        handoff, replace(outcome, partial_result=None)
    )
    assert "partial_result" not in plain


# --- property: completed needs a full pass of at least one of the two verdicts ---------------

GOOD = "a" * 64
OTHER = "b" * 64
# At most one deliberate break per side keeps "everything else is right" likely, so the rescue
# path (a bound correction over a non-pass or bound generation) is exercised, not just refused.
VERDICT_BREAKS = (
    None,
    None,
    None,
    "job_id",
    "ledger",
    "prompt",
    "refs",
    "stored",
    "caps",
    "stage_failure",
    "selection",
    "job_caps",
    "verification_unavailable",
    "identity_unreferenced",
)
JOB_CAPS = {
    "job_caps": frozenset({"n_incomplete"}),
    "verification_unavailable": frozenset({"reference_verification_unavailable"}),
    "identity_unreferenced": frozenset({"identity_unreferenced"}),
}
CLAIM_BREAKS = (
    None,
    None,
    None,
    "source",
    "ledger",
    "bundle_id",
    "bundle_sha",
    "result",
    "caps",
    "passed",
    "offer",
    "candidate",
)


@st.composite
def correction_case(draw: st.DrawFn) -> tuple[_Facts, _CorrectionClaim | None]:
    pick = st.sampled_from
    broken = draw(pick(VERDICT_BREAKS))
    job_caps = JOB_CAPS.get(broken or "", frozenset())
    verdict_caps = frozenset({"deadline_exceeded"}) if broken == "caps" else job_caps
    verdict = SimpleNamespace(
        job_id="gen-ffffffffffffffffffffffff" if broken == "job_id" else JOB,
        ledger_sha256=OTHER if broken == "ledger" else GOOD,
        original_prompt_sha256=OTHER if broken == "prompt" else GOOD,
        references_sha256=OTHER if broken == "refs" else GOOD,
        candidate_sha256=GOOD,
        cap_reasons=tuple(sorted(verdict_caps)),
        status=draw(pick(list(FinalResultStatus))),
    )
    bundle_id = draw(pick((None, "bundle-1")))
    bundle_sha = draw(pick((None, "5" * 64)))
    facts = _Facts(
        job_id=JOB,
        job_caps=job_caps,
        stage_failure="generator_failed" if broken == "stage_failure" else None,
        verdict=verdict,
        selection_status="none" if broken == "selection" else "automatic",
        stored_sha256=None if broken == "stored" else GOOD,
        ledger_sha256=GOOD,
        original_prompt_sha256=GOOD,
        references_sha256=GOOD,
        bundle_id=bundle_id,
        bundle_sha256=bundle_sha,
    )
    claim_break = draw(pick(CLAIM_BREAKS))
    claim = draw(
        st.one_of(
            st.none(),
            st.just(
                _CorrectionClaim(
                    correction_job_id="gen-x-correction",
                    source_sha256=OTHER if claim_break == "source" else GOOD,
                    ledger_sha256=OTHER if claim_break == "ledger" else GOOD,
                    bundle_id="other-bundle" if claim_break == "bundle_id" else bundle_id,
                    bundle_sha256="6" * 64 if claim_break == "bundle_sha" else bundle_sha,
                    result_sha256=(
                        "E" * 64
                        if claim_break == "result"
                        else GOOD
                        if claim_break == "candidate"
                        else "e" * 64
                    ),
                    cap_reasons=("bundle_expired",) if claim_break == "caps" else (),
                    passed=claim_break != "passed",
                    offered_sha256="f" * 64 if claim_break == "offer" else None,
                )
            ),
        )
    )
    return replace(facts, correction=claim), claim


def claim_is_bound(facts: _Facts, claim: _CorrectionClaim | None) -> bool:
    """Independent oracle of a bound, uncapped, verified correction pass. A job that carries any
    cap is never a pass (decision 344 false pass; S0.6 old -> new: only the two caps
    ``reference_verification_unavailable`` and ``identity_unreferenced`` blocked it before)."""

    return (
        claim is not None
        and not facts.job_caps
        and claim.passed
        and claim.source_sha256 == facts.stored_sha256
        and claim.ledger_sha256 == facts.ledger_sha256
        and (claim.bundle_id, claim.bundle_sha256) == (facts.bundle_id, facts.bundle_sha256)
        and re.fullmatch(r"[0-9a-f]{64}", claim.result_sha256) is not None
        and claim.result_sha256 != facts.stored_sha256
        and claim.offered_sha256 in (None, claim.result_sha256)
        and claim.cap_reasons == ()
    )


@settings(max_examples=600)
@given(correction_case())
def test_property_completed_needs_a_full_pass_and_the_deliverable_is_the_one_that_passed(
    case: tuple[_Facts, _CorrectionClaim | None],
) -> None:
    facts, claim = case
    decision = _terminal_for_verdict(facts)
    generation_passes = oracle_passes(replace(facts, correction=None))
    bound = claim_is_bound(facts, claim)
    completed = decision.state is GenerationJobState.COMPLETED
    # A pass of at least one verdict, never anything else.
    assert completed == (generation_passes or (bound and verdict_is_bound(facts)))
    assert decision.passed == completed
    # The generation verdict is reported truthfully whatever the correction says.
    assert decision.generation_passed == generation_passes
    if not completed:
        assert decision.deliverable is None
    elif bound:
        assert decision.deliverable == "correction"
    else:
        assert generation_passes and decision.deliverable == "generation"
    if facts.stage_failure is not None:
        assert decision.state is GenerationJobState.FAILED


def verdict_is_bound(facts: _Facts) -> bool:
    """Independent oracle: the generation verdict belongs to this job and is not a failed or
    inconsistent one (only then may a correction pass rescue the job)."""

    verdict = facts.verdict
    return (
        facts.stage_failure is None
        and verdict is not None
        and facts.selection_status in ("automatic", "manual", "deadline_default")
        and verdict.job_id == facts.job_id
        and verdict.ledger_sha256 == facts.ledger_sha256
        and verdict.original_prompt_sha256 == facts.original_prompt_sha256
        and verdict.references_sha256 == facts.references_sha256
        and facts.stored_sha256 is not None
        and verdict.candidate_sha256 == facts.stored_sha256
        and frozenset(verdict.cap_reasons) == facts.job_caps
        and not (verdict.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS and facts.job_caps)
    )


@pytest.mark.parametrize(
    "cap", ["reference_verification_unavailable", "identity_unreferenced", "n_incomplete"]
)
def test_a_bound_correction_pass_never_completes_a_job_with_a_no_rescue_cap(cap: str) -> None:
    caps = frozenset({cap})
    verdict = SimpleNamespace(
        job_id=JOB,
        ledger_sha256=GOOD,
        original_prompt_sha256=GOOD,
        references_sha256=GOOD,
        candidate_sha256=GOOD,
        cap_reasons=tuple(caps),
        status=FinalResultStatus.COMPLETED_UNVERIFIED,
    )
    claim = _CorrectionClaim(
        correction_job_id="gen-x-correction",
        source_sha256=GOOD,
        ledger_sha256=GOOD,
        bundle_id=None,
        bundle_sha256=None,
        result_sha256="e" * 64,
        cap_reasons=(),
        passed=True,
    )
    facts = _Facts(
        job_id=JOB,
        job_caps=caps,
        stage_failure=None,
        verdict=verdict,
        selection_status="automatic",
        stored_sha256=GOOD,
        ledger_sha256=GOOD,
        original_prompt_sha256=GOOD,
        references_sha256=GOOD,
        bundle_id=None,
        bundle_sha256=None,
        correction=claim,
    )
    # Decisions 286a and 355 (P4): the job stays capped unverified; the same claim rescues
    # an uncapped job.
    assert _terminal_for_verdict(facts).state is GenerationJobState.COMPLETED_UNVERIFIED
    uncapped = replace(facts, job_caps=frozenset(), verdict=replace_ns(verdict, cap_reasons=()))
    assert _terminal_for_verdict(uncapped).state is GenerationJobState.COMPLETED


def replace_ns(namespace: SimpleNamespace, **changes: object) -> SimpleNamespace:
    return SimpleNamespace(**{**vars(namespace), **changes})


# --- ATK-COR-LIFE-03 / hook point 5: the nested correction output survives the purge ---------


def test_the_nested_correction_output_is_untouched_by_the_generation_purge(tmp_path: Path) -> None:
    store = build_store(tmp_path, retention_seconds=1)
    job_id = _new_job(store)
    now = datetime.now(UTC)
    candidate = store.add_artifact(
        job_id, "candidate", 0, b"candidate-bytes", media_type="image/png", purge_at=now
    )
    nested = store.artifact_root / job_id / "correction"
    nested.mkdir()
    output = nested / "final.png"
    output.write_bytes(b"corrected-bytes")
    assert store.sweep_expired(now + timedelta(seconds=5)) == 1
    # The generation candidate's bytes are purged on schedule; the correction output is not.
    assert not (store.artifact_root / job_id / Path(candidate.relative_path).name).exists()
    assert output.read_bytes() == b"corrected-bytes"
    assert store.artifacts(job_id, "candidate")[0].purged_at is not None


# --- refusal paths and reason codes (pinned) ---------------------------------------------------


@pytest.mark.asyncio
async def test_a_job_that_failed_its_own_checks_never_runs_a_correction(tmp_path: Path) -> None:
    class Failed(GenerationPipelineService):
        async def _correct(self, pending: Any, selection: Any, decision: Any, stored: Any) -> Any:
            failed = _Decision(GenerationJobState.FAILED, "verdict_cap_mismatch")
            return await super()._correct(pending, selection, failed, stored)

    settings = corrected(correct_when="always")
    corrector = StubCorrector()
    service = Failed(
        settings=settings,
        store=build_store(tmp_path),
        stages=ScriptedStages(settings),
        config_sha256="c" * 64,
        corrector=corrector,
    )
    job = await run_job(service)
    assert corrector.calls == [] and corrector.released == []
    assert job.record["correction"]["status"] == "skipped"
    assert job.record["correction"]["reason"] == "generation_not_deliverable"
    await service.aclose()


@pytest.mark.asyncio
async def test_missing_handoff_material_is_a_refusal_with_its_own_reason(tmp_path: Path) -> None:
    class NoJobRow(GenerationPipelineService):
        async def _correct(self, pending: Any, selection: Any, decision: Any, stored: Any) -> Any:
            real = self._store.get_job
            self._store.get_job = lambda _job_id: None  # type: ignore[method-assign]
            try:
                return await super()._correct(pending, selection, decision, stored)
            finally:
                self._store.get_job = real  # type: ignore[method-assign]

    settings = corrected(correct_when="always")
    corrector = StubCorrector()
    service = NoJobRow(
        settings=settings,
        store=build_store(tmp_path),
        stages=ScriptedStages(settings),
        config_sha256="c" * 64,
        corrector=corrector,
    )
    job = await run_job(service)
    assert corrector.calls == []
    assert job.record["correction"]["status"] == "refused"
    assert job.record["correction"]["reason"] == "handoff_material_unavailable"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_completed_job_without_a_proven_pass_records_why(tmp_path: Path) -> None:
    settings = corrected()
    corrector = StubCorrector(state="completed")
    corrector.echo.update({"passed": False, "unverified_reason": "disposition_missing"})
    service, _s, _store = make_service(
        tmp_path, failing_stages(settings), settings=settings, corrector=corrector
    )
    job = await run_job(service)
    part = job.record["correction"]
    assert part["status"] == "not_corrected" and part["reason"] == "correction_pass_unverified"
    assert part["unverified_reason"] == "disposition_missing"
    assert job.state is GenerationJobState.NOT_COMPLETED
    await service.aclose()
