"""R3 GEN-GEMINI-PIPELINE-WIRING attempt 2: the cloud call record survives every terminal.

Invariant under test: every Gemini call that may have reached the provider leaves a durable
``cloud_generation`` entry in the job, whatever ends the job (a stage overrun, a caller cancel,
the job deadline, a shutdown), carrying the reserved and dispatched calls, the reference hashes
that were sent, the response ids known so far and an outcome. A request cut off after k of n
paid images keeps those k candidates only on an overrun or the deadline, capped, never passed.

Labelled doubles only (``Staged`` is a ``FakeInteractions`` whose later calls hang); nothing
here is live inference and no key is read.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from image_correction import generation_pipeline_runtime as runtime
from image_correction.generation_pipeline import (
    CAP_DEADLINE,
    GeneratedChunk,
    GenerationPipelineError,
    GenerationSubmission,
)
from image_correction.generation_pipeline_runtime import CAP_CLOUD_REFERENCES_FORBIDDEN
from tests.unit.test_gemini_generator import FakeInteractions
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    short_deadlines,
    submit,
    time_travel,
    until,
)
from tests.unit.test_generation_pipeline_gemini import (
    GEMINI,
    PAIR,
    Harness,
    State,
    distinct,
    granted_refs,
    sent_images,
)

MODES = ("forbidden", "rights_checked")


@pytest.fixture
def harness_for(project_tmp: Path) -> Any:
    def make(**kwargs: Any) -> Harness:
        return Harness(project_tmp, **kwargs)

    return make


class Staged(FakeInteractions):
    """TEST DOUBLE: the first ``ok`` requests answer, every later one hangs until cancelled."""

    def __init__(self, ok: int) -> None:
        super().__init__(script=distinct(8))
        self.ok = ok
        self.hung = asyncio.Event()

    async def create(self, **kwargs: Any) -> object:
        if len(self.calls) >= self.ok:
            self.calls.append(kwargs)
            self.hung.set()
            await asyncio.sleep(60)
        return await super().create(**kwargs)


def staged_harness(harness_for: Any, mode: str, ok: int, **kwargs: Any) -> Any:
    refs = granted_refs if mode == "rights_checked" else None
    return harness_for(
        cloud_references=mode,
        refs=refs,
        transport=Staged(ok),
        max_concurrent_requests=1,
        **kwargs,
    )


def expected_references(mode: str) -> int:
    return 3 if mode == "rights_checked" else 0


def check_entry(job: Any, harness: Any, mode: str, *, completed: int, outcome: str) -> None:
    (entry,) = job.record["cloud_generation"]
    assert entry["outcome"] == outcome, entry
    assert entry["requested_calls"] == entry["reserved_calls"] == 2
    assert entry["dispatched_calls"] == completed + 1 and entry["images_completed"] == completed
    assert len(entry["provider_response_ids"]) == completed
    assert entry["seed_kind"] == "slot_index"
    sent = entry["cloud_references"]["sent"]
    assert len(sent) == expected_references(mode)
    # Every sent reference is named by its hash, and the provider really received that many.
    assert all(isinstance(item, dict) and item for item in sent)
    assert sent_images(harness.transport.calls[0]) == expected_references(mode)


# --- F1: the record survives an overrun, a cancel, the deadline and a shutdown ----------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("ok", [0, 1])
async def test_f1_a_stage_overrun_keeps_the_record_and_the_paid_candidates(
    harness_for: Any,
    tmp_path: Path,
    mode: str,
    ok: int,
) -> None:
    # Only the generation stage may overrun: a loaded runner must not push the retrieval or
    # planning stage (which freezes the sent references) past its own deadline.
    harness = staged_harness(
        harness_for,
        mode,
        ok,
        deadlines=short_deadlines(
            job_seconds=200,
            planning_seconds=30,
            retrieval_seconds=30,
            enhancement_seconds=30,
            verification_seconds=30,
        ),
    )
    job = await harness.run(tmp_path, n=2)
    check_entry(job, harness, mode, completed=ok, outcome="interrupted")
    assert await harness.used() == 2
    if ok == 0:
        assert job.state is State.FAILED, job.record
        assert job.record.get("automatic_passes", []) == []
    else:
        # F2: the paid candidate of the cut-off request is kept, capped, never passed.
        assert job.state is State.COMPLETED_UNVERIFIED, job.record
        assert "n_incomplete" in job.record["caps"] and job.record.get("automatic_passes", []) == []
        generation = job.record["generation"]
        assert generation["produced"] == 1 and generation["failed_seeds"] == [1]
        assert generation["last_failure"] == "generation_timeout"
        assert generation["seed_kind"] == "slot_index"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_f1_a_caller_cancel_keeps_the_record_and_drops_the_images(
    harness_for: Any,
    tmp_path: Path,
    mode: str,
) -> None:
    harness = staged_harness(harness_for, mode, 1)
    service = harness.open_service(tmp_path)
    job = await submit(service, generator_id=GEMINI, allow_cloud=True, n=2)
    await until(harness.transport.hung.is_set)
    await service.cancel(ACTOR, job.job_id)
    await service.wait_idle()
    final = await service.get(ACTOR, job.job_id)
    await service.aclose()
    assert final.state is State.CANCELLED, final.record
    check_entry(final, harness, mode, completed=1, outcome="interrupted")
    assert await harness.used() == 2
    # A cancel asks for no result: the finished image is not turned into a candidate.
    assert "generation" not in final.record or final.record["generation"]["produced"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
async def test_f1_a_shutdown_keeps_the_record(
    harness_for: Any,
    tmp_path: Path,
    mode: str,
) -> None:
    harness = staged_harness(harness_for, mode, 1)
    service = harness.open_service(tmp_path)
    job = await submit(service, generator_id=GEMINI, allow_cloud=True, n=2)
    await until(harness.transport.hung.is_set)
    await service.aclose()
    final = await service.get(ACTOR, job.job_id)
    assert final.state is State.FAILED and final.reason_code == "interrupted", final.record
    check_entry(final, harness, mode, completed=1, outcome="interrupted")
    assert await harness.used() == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("ok", [0, 1])
async def test_f1_the_job_deadline_keeps_the_record_and_caps_the_candidates(
    harness_for: Any,
    tmp_path: Path,
    mode: str,
    ok: int,
) -> None:
    harness = staged_harness(harness_for, mode, ok, deadlines=short_deadlines())
    clock = time_travel(harness.stages, at="on_prepare", leave=0.7)
    service = harness.open_service(tmp_path, monotonic=clock)
    job = await submit(service, generator_id=GEMINI, allow_cloud=True, n=2)
    await service.wait_idle()
    final = await service.get(ACTOR, job.job_id)
    await service.aclose()
    check_entry(final, harness, mode, completed=ok, outcome="interrupted")
    assert await harness.used() == 2
    assert final.record.get("automatic_passes", []) == []
    if ok:
        assert final.state is State.COMPLETED_UNVERIFIED, final.record
        assert {"n_incomplete", CAP_DEADLINE} <= set(final.record["caps"])
        assert final.record["generation"]["produced"] == 1
    else:
        assert final.state is not State.COMPLETED


# --- F2: partial candidates ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_f2_a_partial_chunk_must_stay_inside_its_call_and_increase(
    harness_for: Any,
    tmp_path: Path,
) -> None:
    harness = harness_for(refs={})
    good = await harness.run(tmp_path / "ok", n=2)
    assert good.state is State.COMPLETED
    base = harness.stages.chunks[0]
    identity = dict(base.identity)
    image = base.images[0]
    digest = base.sha256s[0]
    cases = {
        "outside_the_range": ((5,), (image,), (digest,)),
        "not_increasing": ((1, 0), (image, image), (digest, digest)),
        "repeated": ((0, 0), (image, image), (digest, digest)),
        "no_images": ((), (), ()),
        "ragged": ((0,), (image, image), (digest,)),
    }
    for name, (seeds, images, digests) in cases.items():

        async def forged(
            _context: Any,
            _call: Any,
            _prompt: str,
            _references: Any,
            seeds: Any = seeds,
            images: Any = images,
            digests: Any = digests,
        ) -> GeneratedChunk:
            return GeneratedChunk(images, seeds, digests, identity, failure="gemini_image_missing")

        harness.stages.production.generate_call = forged  # type: ignore[method-assign]
        job = await harness.run(tmp_path / name, n=2)
        assert job.state is State.FAILED, (name, job.record)
        assert job.reason_code == "generator_output_invalid", name
        assert job.record.get("automatic_passes", []) == []


# --- F3: the reference pixel bound is checked before any upload ---------------------------------


@pytest.mark.asyncio
async def test_f3_an_oversized_reference_is_refused_before_any_call_is_paid(
    harness_for: Any,
    tmp_path: Path,
) -> None:
    # The fixture references are 4x4 = 16 pixels; the candidates 4x3 = 12.
    harness = harness_for(
        cloud_references="rights_checked", refs=granted_refs, max_output_pixels=12
    )
    job = await harness.run(tmp_path)
    assert job.state is State.FAILED and job.reason_code == "gemini_reference_pixels_exceeded"
    assert harness.transport.calls == [] and await harness.used() == 0
    assert "cloud_generation" not in job.record
    assert harness.local_clients == []


@pytest.mark.asyncio
async def test_f3_a_reference_at_the_bound_is_sent(
    harness_for: Any,
    tmp_path: Path,
) -> None:
    harness = harness_for(
        cloud_references="rights_checked", refs=granted_refs, max_output_pixels=16
    )
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED, job.record
    assert sent_images(harness.transport.calls[0]) == 3


# --- F6: the two surviving mutants of attempt 1 ----------------------------------------------


@pytest.mark.asyncio
async def test_f6_r1_staged_references_are_never_sent_when_the_prompt_goes_text_only(
    harness_for: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = harness_for(cloud_references="rights_checked", refs=granted_refs)
    # The references pass the grant check (staged), then the composed prompt is over budget.
    monkeypatch.setattr(runtime, "prompt_budget_refusal", lambda *_a, **_k: "forced_over_budget")
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert "roster_over_budget" in job.record["caps"]
    assert len(harness.stages.calls["generate_args"][0][2]) == 0
    assert sent_images(harness.transport.calls[0]) == 0
    assert job.record["cloud_generation"][0]["cloud_references"]["sent"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["policy_id", "version_id", "payload_sha256"])
async def test_f6_r2_a_grant_that_is_not_the_frozen_rights_tuple_withholds_every_reference(
    harness_for: Any,
    tmp_path: Path,
    field: str,
) -> None:
    harness = harness_for(cloud_references="rights_checked", refs=granted_refs)
    production = harness.production
    original = production._remember_rights

    def tampered(job_id: str, outcome: Any) -> None:
        original(job_id, outcome)
        grants = production._rights[job_id]
        # One grant is another policy/version/payload than the record froze.
        record_id = sorted(grants)[0]
        value = (
            "0" * 64 if field == "payload_sha256" else "other-" + getattr(grants[record_id], field)
        )
        grants[record_id] = grants[record_id].model_copy(update={field: value})

    production._remember_rights = tampered  # type: ignore[method-assign]
    job = await harness.run(tmp_path)
    assert job.state is State.COMPLETED_UNVERIFIED, job.record
    assert CAP_CLOUD_REFERENCES_FORBIDDEN in job.record["caps"]
    assert job.record.get("automatic_passes", []) == []
    assert sent_images(harness.transport.calls[0]) == 0


# --- admission: the budget pre-check and the local route -----------------------------------------


@pytest.mark.asyncio
async def test_the_precheck_refuses_only_when_the_remaining_budget_is_below_n(
    harness_for: Any,
    tmp_path: Path,
) -> None:
    harness = harness_for(refs={}, max_calls_per_job=2, max_calls_total=3)
    first = await harness.run(tmp_path, n=2)
    assert first.state is State.COMPLETED, first.record
    service = harness.open_service(tmp_path)
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="key-2",
            submission=GenerationSubmission(PAIR, generator_id=GEMINI, n=2, allow_cloud=True),
        )
    assert refused.value.code == "cloud_budget_exhausted"
    # One slot is left: a one-image job is still admitted.
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key="key-3",
        submission=GenerationSubmission(PAIR, generator_id=GEMINI, n=1, allow_cloud=True),
    )
    assert created
    await service.wait_idle()
    final = await service.get(ACTOR, job.job_id)
    await service.aclose()
    assert final.state is State.COMPLETED, final.record
    assert await harness.used() == 3


# --- N1: a replay of an existing job never meets new-job admission --------------------------------


async def post_job(service: Any, key: str, **fields: Any) -> tuple[Any, bool]:
    fields.setdefault("generator_id", GEMINI)
    fields.setdefault("allow_cloud", True)
    fields.setdefault("n", 1)
    prompt = fields.pop("prompt", PAIR)
    return await service.submit(
        actor_id=ACTOR,
        idempotency_key=key,
        submission=GenerationSubmission(prompt, **fields),
    )


@pytest.mark.asyncio
async def test_n1_a_replay_after_the_budget_is_spent_returns_the_existing_job(
    harness_for: Any,
    tmp_path: Path,
) -> None:
    harness = harness_for(refs={}, max_calls_per_job=1, max_calls_total=1)
    service = harness.open_service(tmp_path)
    job, created = await post_job(service, "key-1")
    assert created
    await service.wait_idle()
    assert await harness.used() == 1
    # The client lost the first response: the same key and request return the job it created.
    again, created_again = await post_job(service, "key-1")
    assert not created_again and again.job_id == job.job_id
    assert again.state is State.COMPLETED
    # A new key is a new job and still meets the budget.
    with pytest.raises(GenerationPipelineError) as refused:
        await post_job(service, "key-2")
    await service.aclose()
    assert (refused.value.code, refused.value.status) == ("cloud_budget_exhausted", 400)
    assert len(harness.transport.calls) == 1 and await harness.used() == 1


@pytest.mark.asyncio
async def test_n1_a_replay_while_the_job_holds_its_slots_returns_the_existing_job(
    harness_for: Any,
    tmp_path: Path,
) -> None:
    harness = staged_harness(harness_for, "forbidden", 0, max_calls_per_job=2, max_calls_total=2)
    service = harness.open_service(tmp_path)
    job, created = await post_job(service, "key-1", n=2)
    assert created
    await until(harness.transport.hung.is_set)
    assert await harness.used() == 2  # both slots are reserved: the remaining budget is 0
    again, created_again = await post_job(service, "key-1", n=2)
    assert not created_again and again.job_id == job.job_id
    with pytest.raises(GenerationPipelineError) as refused:
        await post_job(service, "key-2", n=2)
    assert refused.value.code == "cloud_budget_exhausted"
    await service.cancel(ACTOR, job.job_id)
    await service.wait_idle()
    await service.aclose()
    assert len(harness.transport.calls) == 1


@pytest.mark.asyncio
async def test_n1_the_same_key_with_another_request_is_a_conflict_not_a_budget_refusal(
    harness_for: Any,
    tmp_path: Path,
) -> None:
    harness = harness_for(refs={}, max_calls_per_job=1, max_calls_total=1)
    service = harness.open_service(tmp_path)
    await post_job(service, "key-1")
    await service.wait_idle()
    with pytest.raises(GenerationPipelineError) as reused:
        await post_job(service, "key-1", prompt=PAIR + " again")
    await service.aclose()
    assert (reused.value.code, reused.value.status) == ("idempotency_key_reused", 409)


@pytest.mark.asyncio
async def test_n1_request_validation_still_precedes_the_replay_lookup(
    harness_for: Any,
    tmp_path: Path,
) -> None:
    # Sibling sweep: the opt-in check lives in request resolution (it shapes the digest). A
    # request without the opt-in never created a job, so it has nothing to replay and stays 403.
    harness = harness_for(refs={}, max_calls_per_job=1, max_calls_total=1)
    service = harness.open_service(tmp_path)
    await post_job(service, "key-1")
    await service.wait_idle()
    with pytest.raises(GenerationPipelineError) as refused:
        await post_job(service, "key-1", allow_cloud=False)
    await service.aclose()
    assert (refused.value.code, refused.value.status) == ("cloud_not_allowed", 403)
