"""R3-REF-VERIFY (R-250) in the orchestrator: one heavy stage between retrieval and enhancement.

Labelled doubles only (``ScriptedStages`` with a scripted VLM); nothing here is live inference.
Pre-mortem rows 4.2 (heavy slot), 4.3 (cancel), 4.4 (timing and overrun), 6.1 (a drop is not a
cap) and 6.4 (the stored bundle is the verified one) are covered here.
"""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_jobs import GenerationJobState, read_verified_bundle
from image_correction.generation_reference_verification import (
    ReferenceVerificationResult,
    ReferenceVerifierError,
)
from image_correction.generation_references import REFERENCE_VERIFICATION_UNAVAILABLE
from tests.unit.generation_pipeline_doubles import ScriptedStages, pipeline_settings
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    PAIR,
    dated,
    finished,
    submit,
    until,
)
from tests.unit.test_generation_reference_verification import (
    ScriptedVerifier,
    retrieved,
    verdicts,
)
from tests.unit.test_generation_retrieval import (
    REFERENCE_VERIFICATION,
    Service,
    _client,
    _keyword_set,
    _refs,
    retrieval_settings,
)

State = GenerationJobState


def verifying_setup(refs: Any = None, **verification: Any) -> tuple[Any, ScriptedStages]:
    keyword_set = _keyword_set(PAIR)
    service = Service(_refs(keyword_set) if refs is None else refs)
    settings = pipeline_settings(
        retrieval=retrieval_settings(
            reference_verification={**REFERENCE_VERIFICATION, **verification}
        )
    )
    stages = ScriptedStages(settings, retrieval_client_factory=lambda: _client(service))
    stages.plan_text = PAIR
    stages.reference_verifier = ScriptedVerifier()
    return settings, stages


def scripted(stages: ScriptedStages) -> ScriptedVerifier:
    assert isinstance(stages.reference_verifier, ScriptedVerifier)
    return stages.reference_verifier


def sent_images(stages: ScriptedStages) -> tuple[bytes, ...]:
    return tuple(stages.calls["generate_args"][0][2])


@pytest.mark.asyncio
async def test_verified_references_are_sent_and_the_stage_is_timed(tmp_path: Path) -> None:
    settings, stages = verifying_setup()
    service, _, store = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED, job.record
    names = stages.names()
    assert (
        names.index("retrieve") < names.index("verify_references") < names.index("prepare_prompt")
    )
    entry = next(
        item for item in job.record["timeline"] if item["stage"] == "reference_verification"
    )
    assert entry["started_at"] is not None and entry["finished_at"] >= entry["started_at"]
    evidence = job.record["reference_verification"]
    assert evidence["status"] == "verified" and evidence["calls"] == 2
    stored = read_verified_bundle(store, job.job_id)
    assert stored.sha256 == job.record["retrieval"]["bundle_sha256"] == evidence["bundle_sha256"]
    assert stored.reference_verification is not None
    assert len(sent_images(stages)) == 3 and job.record["caps"] == []
    await service.aclose()


@pytest.mark.asyncio
async def test_a_dropped_reference_is_never_sent_stored_or_capped(tmp_path: Path) -> None:
    """6.1, 6.4: the generator, acceptance and the stored bundle see only the kept ones."""

    settings, stages = verifying_setup()
    scripted(stages).answer = verdicts(R1="drop_conflict")
    service, _, store = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED, job.record
    stored = read_verified_bundle(store, job.job_id)
    kept = tuple(item.blob_id for item in stored.references)
    assert len(kept) == 2 and job.record["retrieval"]["references"] == 2
    accepted = stages.calls["accept_args"][0]["references"]
    assert len(sent_images(stages)) == len(accepted) == 2
    assert job.record["caps"] == []
    assert job.record["reference_verification"]["verdicts"]["R1"] == "drop_conflict"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_failed_verification_sends_nothing_and_caps_the_job(tmp_path: Path) -> None:
    settings, stages = verifying_setup()
    scripted(stages).answer = lambda _ids, _call: ReferenceVerifierError("timeout")
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert REFERENCE_VERIFICATION_UNAVAILABLE in job.record["caps"]
    assert job.record["reference_verification"]["failure"] == "vlm_timeout"
    assert sent_images(stages) == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_stage_overrun_is_unavailable_and_capped_not_the_job_deadline(
    tmp_path: Path,
) -> None:
    settings, stages = verifying_setup(timeout_seconds=1)
    stages.on_verify = lambda _context: time.sleep(1.4)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    entry = next(
        item for item in job.record["timeline"] if item["stage"] == "reference_verification"
    )
    assert entry.get("overrun") is True
    assert job.record["reference_verification"]["failure"] == "stage_timeout"
    assert REFERENCE_VERIFICATION_UNAVAILABLE in job.record["caps"]
    assert sent_images(stages) == ()
    await service.aclose()


@pytest.mark.parametrize("kind", ["foreign_bundle", "exception"])
@pytest.mark.asyncio
async def test_a_stage_result_that_is_not_this_bundles_verification_fails_closed(
    tmp_path: Path, kind: str
) -> None:
    settings, stages = verifying_setup()
    other, other_images, other_ledger = retrieved("entity:cat, entity:dog")

    def override(_bundle: Any) -> ReferenceVerificationResult:
        if kind == "exception":
            raise RuntimeError("stage bug")
        from tests.unit.test_generation_reference_verification import verify

        return verify(
            ScriptedVerifier(), other, other_images, other_ledger, text="entity:cat, entity:dog"
        )

    stages.verify_override = override
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.record["reference_verification"]["failure"] == (
        "orchestrator_error" if kind == "exception" else "verification_binding_mismatch"
    )
    assert REFERENCE_VERIFICATION_UNAVAILABLE in job.record["caps"]
    assert sent_images(stages) == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_cancel_during_verification_is_cancelled_never_capped(tmp_path: Path) -> None:
    """4.3."""

    settings, stages = verifying_setup()
    started = threading.Event()

    def block(context: Any) -> None:
        started.set()
        while not context.cancelled():
            time.sleep(0.01)

    stages.on_verify = block
    service, _, _ = dated(tmp_path, settings, stages)
    job = await submit(service)
    await until(started.is_set)
    cancelled = await service.cancel(ACTOR, job.job_id)
    assert cancelled.state is State.CANCELLED
    assert "prepare_prompt" not in stages.names() and "generate_call" not in stages.names()
    assert REFERENCE_VERIFICATION_UNAVAILABLE not in cancelled.record.get("caps", [])
    await service.aclose()


@pytest.mark.parametrize(("mode", "refs", "status"), [("off", None, "off"), ("on", {}, None)])
@pytest.mark.asyncio
async def test_off_or_no_reference_makes_no_verification_call(
    tmp_path: Path, mode: str, refs: Any, status: str | None
) -> None:
    """2.5: no reference means nothing to verify, no call and no cap."""

    settings, stages = verifying_setup(refs, mode=mode)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert "verify_references" not in stages.names()
    assert scripted(stages).calls == []
    assert REFERENCE_VERIFICATION_UNAVAILABLE not in job.record["caps"]
    # An empty retrieval result is text-only, so the stage records not_applicable.
    assert job.record["reference_verification"] == {"status": status or "not_applicable"}
    await service.aclose()


@pytest.mark.asyncio
async def test_verification_holds_the_heavy_slot(tmp_path: Path) -> None:
    """4.2: with one heavy slot no model stage runs during a verification (GPU lease)."""

    settings, stages = verifying_setup()
    settings = settings.model_copy(
        update={
            "admission": settings.admission.model_copy(update={"max_concurrent_heavy_stages": 1})
        }
    )
    stages.settings = settings
    lock = threading.Lock()
    inside = {"now": 0, "peak": 0}

    def enter() -> None:
        with lock:
            inside["now"] += 1
            inside["peak"] = max(inside["peak"], inside["now"])

    def leave() -> None:
        with lock:
            inside["now"] -= 1

    async def busy(*_args: Any) -> None:
        enter()
        await asyncio.sleep(0.1)
        leave()

    def busy_thread(_context: Any) -> None:
        enter()
        time.sleep(0.1)
        leave()

    stages.on_plan = busy
    stages.on_prepare = busy
    stages.on_generate = busy
    stages.on_accept = busy
    stages.on_verify = busy_thread
    service, _, _ = dated(tmp_path, settings, stages)
    first = await submit(service, key="k1", n=1)
    second = await submit(service, key="k2", n=1)
    await service.wait_idle()
    for job in (first, second):
        assert (await service.get(ACTOR, job.job_id)).state is State.COMPLETED
    assert stages.names().count("verify_references") == 2
    assert inside["peak"] == 1
    await service.aclose()
