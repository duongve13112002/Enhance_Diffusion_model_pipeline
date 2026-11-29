"""The rewritten prompt text a generation job holds in memory (R-267, decision 567).

Labelled doubles only; nothing is live inference.

Fail-closed invariants: the text exists only in service memory (never in the job record, the
store files, a digest or an error); only the job's owner can read it; it is kept after the
terminal state only inside the three ``admission.prompt_text_hold_*`` bounds (oldest dropped
first, expired by the injected monotonic clock, nothing kept above the byte bound); after
eviction, expiry or a restart the answer is "none", never an empty or invented text.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    PromptOutcome,
    PromptTexts,
)
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS, tags_ledger
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    make_service,
    pipeline_settings,
)
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    edit_settings,
    finish,
    image,
    self_hosted,
)
from tests.unit.test_generation_correction_stage import StubCorrector

ACTOR = "actor-1"
OTHER = "actor-2"
LEDGER = tags_ledger()[1]
PLAN_ROWS = tuple(
    (row.id, row.kind.value, row.text, row.id in LEDGER.negative_carrier_ids())
    for row in LEDGER.requirements
)
PLAN_BYTES = sum(
    len(identifier.encode()) + len(kind.encode()) + len(text.encode()) + 1
    for identifier, kind, text, _ in PLAN_ROWS
)


class Clock:
    """An injected monotonic clock; the doubles' deadlines read ``time.monotonic`` directly."""

    def __init__(self) -> None:
        self.base = time.monotonic()
        self.offset = 0.0

    def __call__(self) -> float:
        return self.base + self.offset


def hold_settings(entries: int, size: int, seconds: float) -> Any:
    settings = pipeline_settings()
    admission = settings.admission.model_copy(
        update={
            "prompt_text_hold_entries": entries,
            "prompt_text_hold_bytes": size,
            "prompt_text_hold_seconds": seconds,
        }
    )
    return settings.model_copy(update={"admission": admission})


def outcome(generator: str, enhanced: str | None = None) -> PromptOutcome:
    return PromptOutcome(
        generator_prompt=generator,
        enhanced_prompt=enhanced,
        send_references=False,
        cap_reasons=(),
        enhancer_saw=(),
        lineage={"double": True},
    )


async def run_one(
    service: Any,
    stages: ScriptedStages,
    generator: str,
    enhanced: str | None = None,
    *,
    key: str,
    actor: str = ACTOR,
) -> Any:
    stages.prompt_override = outcome(generator, enhanced)
    job, created = await service.submit(
        actor_id=actor, idempotency_key=key, submission=GenerationSubmission(PROMPT_TAGS, n=1)
    )
    assert created
    await service.wait_idle()
    return await service.get(actor, job.job_id)


async def held(service: Any, job: Any, actor: str = ACTOR) -> PromptTexts | None:
    seen, texts = await service.prompt_text_view(actor, job.job_id)
    assert seen.job_id == job.job_id
    return texts


@pytest.mark.asyncio
async def test_the_text_is_kept_after_the_terminal_state(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await run_one(service, stages, "a rewritten prompt", "an enhanced one", key="k1")
    assert job.state is GenerationJobState.COMPLETED
    assert await held(service, job) == PromptTexts(
        "a rewritten prompt", "an enhanced one", PLAN_ROWS
    )
    # Unchanged on a second read; a read never consumes the hold.
    assert await held(service, job) == PromptTexts(
        "a rewritten prompt", "an enhanced one", PLAN_ROWS
    )
    await service.aclose()


@pytest.mark.asyncio
async def test_an_enhancer_that_did_not_run_leaves_the_enhanced_text_none(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await run_one(service, stages, "plain", None, key="k1")
    texts = await held(service, job)
    assert texts is not None and texts.enhanced_prompt is None and texts.generator_prompt == "plain"
    await service.aclose()


@pytest.mark.asyncio
async def test_the_text_is_visible_while_the_job_is_live(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()

    async def block(_context: Any, _call: Any) -> None:
        entered.set()
        await release.wait()

    stages.on_generate = block
    stages.prompt_override = outcome("live text", "live enhanced")
    job, _ = await service.submit(
        actor_id=ACTOR, idempotency_key="k1", submission=GenerationSubmission(PROMPT_TAGS, n=1)
    )
    await asyncio.wait_for(entered.wait(), 10)
    live, texts = await service.prompt_text_view(ACTOR, job.job_id)
    assert not live.terminal
    assert texts == PromptTexts("live text", "live enhanced", PLAN_ROWS)
    release.set()
    await service.wait_idle()
    assert await held(service, job) == PromptTexts("live text", "live enhanced", PLAN_ROWS)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_live_job_before_its_prompt_exists_has_no_text(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()

    async def block(_context: Any) -> None:
        entered.set()
        await release.wait()

    stages.on_prepare = block
    job, _ = await service.submit(
        actor_id=ACTOR, idempotency_key="k1", submission=GenerationSubmission(PROMPT_TAGS, n=1)
    )
    await asyncio.wait_for(entered.wait(), 10)
    assert await held(service, job) is None
    release.set()
    await service.wait_idle()
    assert await held(service, job) is not None
    await service.aclose()


@pytest.mark.asyncio
async def test_a_foreign_actor_gets_the_not_found_of_an_unknown_job(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await run_one(service, stages, "private words", key="k1")
    with pytest.raises(GenerationPipelineError) as foreign:
        await service.prompt_text_view(OTHER, job.job_id)
    with pytest.raises(GenerationPipelineError) as unknown:
        await service.prompt_text_view(OTHER, "gen-" + "0" * 24)
    with pytest.raises(GenerationPipelineError) as unknown_owner:
        await service.prompt_text_view(ACTOR, "gen-" + "0" * 24)
    for refusal in (foreign, unknown, unknown_owner):
        assert refusal.value.code == "generation_job_not_found" and refusal.value.status == 404
        assert "private words" not in str(refusal.value)
    # The refused caller changed nothing for the owner.
    assert await held(service, job) == PromptTexts("private words", None, PLAN_ROWS)
    await service.aclose()


@pytest.mark.asyncio
async def test_two_actors_with_the_same_prompt_each_read_only_their_own(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    mine = await run_one(service, stages, "mine", key="k1", actor=ACTOR)
    theirs = await run_one(service, stages, "theirs", key="k1", actor=OTHER)
    assert await held(service, mine) == PromptTexts("mine", None, PLAN_ROWS)
    assert await held(service, theirs, OTHER) == PromptTexts("theirs", None, PLAN_ROWS)
    with pytest.raises(GenerationPipelineError):
        await service.prompt_text_view(ACTOR, theirs.job_id)
    await service.aclose()


@pytest.mark.asyncio
async def test_the_oldest_text_is_dropped_first_at_the_entry_bound(tmp_path: Path) -> None:
    settings = hold_settings(2, 1_000_000, 3_600.0)
    service, stages, _ = make_service(tmp_path, settings=settings)
    first = await run_one(service, stages, "one", key="k1")
    second = await run_one(service, stages, "two", key="k2")
    # Exactly at the limit: nothing is dropped.
    assert await held(service, first) is not None and await held(service, second) is not None
    third = await run_one(service, stages, "three", key="k3")
    assert await held(service, first) is None
    assert await held(service, second) == PromptTexts("two", None, PLAN_ROWS)
    assert await held(service, third) == PromptTexts("three", None, PLAN_ROWS)
    await service.aclose()


@pytest.mark.asyncio
async def test_reading_a_text_does_not_refresh_its_age(tmp_path: Path) -> None:
    settings = hold_settings(2, 1_000_000, 3_600.0)
    service, stages, _ = make_service(tmp_path, settings=settings)
    first = await run_one(service, stages, "one", key="k1")
    second = await run_one(service, stages, "two", key="k2")
    assert await held(service, first) is not None
    await run_one(service, stages, "three", key="k3")
    assert await held(service, first) is None and await held(service, second) is not None
    await service.aclose()


@pytest.mark.asyncio
async def test_the_byte_bound_drops_the_oldest_and_is_exact(tmp_path: Path) -> None:
    # Each job holds six prompt bytes and one copy of the planner rows.
    settings = hold_settings(100, 3 * (6 + PLAN_BYTES), 3_600.0)
    service, stages, _ = make_service(tmp_path, settings=settings)
    jobs = [
        await run_one(service, stages, f"aaa{index}", "bb", key=f"k{index}") for index in range(3)
    ]
    for job in jobs:
        assert await held(service, job) is not None
    fourth = await run_one(service, stages, "aaa3", "bb", key="k3")
    assert await held(service, jobs[0]) is None
    assert await held(service, jobs[1]) is not None and await held(service, fourth) is not None
    await service.aclose()


@pytest.mark.asyncio
async def test_a_text_one_byte_over_the_bound_is_not_kept_and_evicts_nothing(
    tmp_path: Path,
) -> None:
    settings = hold_settings(100, 10 + PLAN_BYTES, 3_600.0)
    service, stages, _ = make_service(tmp_path, settings=settings)
    small = await run_one(service, stages, "12345", key="k1")
    exact = await run_one(service, stages, "1234567890", key="k2")
    # The exact-size text (10 bytes) evicts the older one to fit; both obey the bound.
    assert await held(service, small) is None
    assert await held(service, exact) == PromptTexts("1234567890", None, PLAN_ROWS)
    big = await run_one(service, stages, "12345678901", key="k3")
    assert await held(service, big) is None
    assert await held(service, exact) is not None
    await service.aclose()


@pytest.mark.asyncio
async def test_a_big_text_evicts_as_many_old_ones_as_it_needs(tmp_path: Path) -> None:
    settings = hold_settings(100, 12 + 3 * PLAN_BYTES, 3_600.0)
    service, stages, _ = make_service(tmp_path, settings=settings)
    a = await run_one(service, stages, "1234", key="k1")
    b = await run_one(service, stages, "1234", key="k2")
    c = await run_one(service, stages, "1234", key="k3")
    big = await run_one(service, stages, "x" * (9 + 2 * PLAN_BYTES), key="k4")
    assert [await held(service, job) is None for job in (a, b, c)] == [True, True, True]
    assert await held(service, big) is not None
    await service.aclose()


@pytest.mark.asyncio
async def test_the_text_expires_by_the_injected_clock(tmp_path: Path) -> None:
    clock = Clock()
    settings = hold_settings(10, 1_000_000, 100.0)
    service, stages, _ = make_service(tmp_path, settings=settings, monotonic=clock)
    job = await run_one(service, stages, "short lived", key="k1")
    clock.offset = 99.999
    assert await held(service, job) is not None
    clock.offset = 100.0
    seen, texts = await service.prompt_text_view(ACTOR, job.job_id)
    assert texts is None and seen.job_id == job.job_id
    # Gone for good, even when the clock is read at an earlier value afterwards.
    clock.offset = 0.0
    assert await held(service, job) is None
    await service.aclose()


@pytest.mark.asyncio
async def test_an_expired_text_makes_room_before_the_next_one_is_held(tmp_path: Path) -> None:
    clock = Clock()
    settings = hold_settings(1, 1_000_000, 100.0)
    service, stages, _ = make_service(tmp_path, settings=settings, monotonic=clock)
    old = await run_one(service, stages, "old", key="k1")
    clock.offset = 150.0
    new = await run_one(service, stages, "new", key="k2")
    assert await held(service, old) is None and await held(service, new) is not None
    await service.aclose()


@pytest.mark.parametrize(
    ("entries", "size", "seconds"),
    [(0, 1_000_000, 3_600.0), (10, 0, 3_600.0), (10, 1_000_000, 0.0)],
)
@pytest.mark.asyncio
async def test_a_zero_in_any_bound_keeps_nothing_after_the_job_ends(
    tmp_path: Path, entries: int, size: int, seconds: float
) -> None:
    service, stages, _ = make_service(tmp_path, settings=hold_settings(entries, size, seconds))
    entered, release = asyncio.Event(), asyncio.Event()

    async def block(_context: Any, _call: Any) -> None:
        entered.set()
        await release.wait()

    stages.on_generate = block
    stages.prompt_override = outcome("text")
    job, _ = await service.submit(
        actor_id=ACTOR, idempotency_key="k1", submission=GenerationSubmission(PROMPT_TAGS, n=1)
    )
    await asyncio.wait_for(entered.wait(), 10)
    assert await held(service, job) == PromptTexts("text", None, PLAN_ROWS)  # still live
    release.set()
    await service.wait_idle()
    assert await held(service, job) is None
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restart_answers_none_for_a_finished_job(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path)
    job = await run_one(service, stages, "before the restart", key="k1")
    assert await held(service, job) is not None
    await service.aclose()
    assert await held(service, job) is None  # aclose drops the hold
    restarted, _, _ = make_service(tmp_path, store=store)
    seen, texts = await restarted.prompt_text_view(ACTOR, job.job_id)
    assert seen.state is GenerationJobState.COMPLETED and texts is None
    await restarted.aclose()


@pytest.mark.asyncio
async def test_a_failed_job_keeps_its_text_too(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)

    def boom(_context: Any, _call: Any) -> None:
        raise RuntimeError("generator down")

    stages.on_generate = boom
    job = await run_one(service, stages, "text of a failed job", key="k1")
    assert job.state is not GenerationJobState.COMPLETED and job.terminal
    assert await held(service, job) == PromptTexts("text of a failed job", None, PLAN_ROWS)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_cancelled_job_does_not_leave_a_text_for_a_prompt_it_never_made(
    tmp_path: Path,
) -> None:
    service, stages, _ = make_service(tmp_path)
    entered, release = asyncio.Event(), asyncio.Event()

    async def block(_context: Any) -> None:
        entered.set()
        await release.wait()

    stages.on_prepare = block
    job, _ = await service.submit(
        actor_id=ACTOR, idempotency_key="k1", submission=GenerationSubmission(PROMPT_TAGS, n=1)
    )
    await asyncio.wait_for(entered.wait(), 10)
    await service.cancel(ACTOR, job.job_id)
    release.set()
    await service.wait_idle()
    final = await service.get(ACTOR, job.job_id)
    assert final.terminal
    assert await held(service, final) is None
    await service.aclose()


@pytest.mark.asyncio
async def test_the_edit_flow_holds_no_text(tmp_path: Path) -> None:
    settings = edit_settings()
    service, _stages, _ = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=StubCorrector()
    )
    job = await finish(
        service, GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT)), (INPUT,)
    )
    assert job.record["prompt"]["lineage"] == {"skipped": "edit_flow"}
    assert await held(service, job) is None
    await service.aclose()


async def _live_job(service: Any, stages: ScriptedStages, text: str) -> tuple[Any, asyncio.Event]:
    """A job blocked inside its generator call, holding ``text`` live; release the event to end."""

    entered, release = asyncio.Event(), asyncio.Event()

    async def block(_context: Any, _call: Any) -> None:
        entered.set()
        await release.wait()

    stages.on_generate = block
    stages.prompt_override = outcome(text, None)
    job, _ = await service.submit(
        actor_id=ACTOR, idempotency_key="k1", submission=GenerationSubmission(PROMPT_TAGS, n=1)
    )
    await asyncio.wait_for(entered.wait(), 10)
    return job, release


@pytest.mark.parametrize("ended", ["superseded", "already_terminal"])
@pytest.mark.asyncio
async def test_a_writer_that_did_not_end_the_job_holds_no_text(tmp_path: Path, ended: str) -> None:
    """Only a ``written`` (or ``failed``) terminal holds the text: a superseded writer, or one
    whose job a successor already ended, announces nothing and keeps nothing (mutation-pinned)."""

    service, stages, _ = make_service(tmp_path)
    job, release = await _live_job(service, stages, "text of a writer that lost")

    async def lost(_job_id: str, _attempts: Any, _epoch: int) -> str:
        return ended

    service._write_terminal = lost
    release.set()
    await service.wait_idle()
    assert job.job_id not in service._runs  # the run is popped whatever the outcome
    assert service._held_texts == {}
    assert await held(service, job) is None
    await service.aclose()


@pytest.mark.asyncio
async def test_aclose_leaves_no_text_on_a_run_that_returned_without_a_terminal(
    tmp_path: Path,
) -> None:
    """Policy ``resume`` on shutdown returns without ``_finalize`` and keeps the run in memory:
    ``aclose`` must still drop its text."""

    service, stages, _ = make_service(tmp_path)
    job, release = await _live_job(service, stages, "text of a resumable run")
    run = service._runs[job.job_id]
    assert run.prompt_texts == PromptTexts("text of a resumable run", None, PLAN_ROWS)

    async def no_terminal(*_args: Any, **_kwargs: Any) -> bool:
        return True

    service._finalize = no_terminal
    release.set()
    await service.wait_idle()
    assert service._runs.get(job.job_id) is run  # the run stayed, as after a resume shutdown
    await service.aclose()
    assert run.prompt_texts is None and service._held_texts == {}


@pytest.mark.asyncio
async def test_no_default_repr_shows_the_held_text(tmp_path: Path) -> None:
    from image_correction.generation_pipeline import _HeldTexts

    secret = "words that must never reach a log"
    texts = PromptTexts(secret, secret + " enhanced")
    assert secret not in repr(texts) and secret not in repr(_HeldTexts(texts, 1.0))
    service, stages, _ = make_service(tmp_path)
    job, release = await _live_job(service, stages, secret)
    assert secret not in repr(service._runs[job.job_id])
    release.set()
    await service.wait_idle()
    await service.aclose()


UNICODE_TEXTS = [
    pytest.param(unicodedata.normalize("NFC", "caf\u00e9 \u1e9b\u0323"), id="nfc"),
    pytest.param(unicodedata.normalize("NFD", "caf\u00e9 \u1e9b\u0323"), id="nfd"),
    pytest.param("astral \U0001d4d0\U0001f600 end", id="astral"),
    pytest.param("nul\x00inside and\r\nnewlines", id="control"),
]


@pytest.mark.parametrize("text", UNICODE_TEXTS)
@pytest.mark.asyncio
async def test_a_text_is_held_exactly_as_the_stage_made_it(tmp_path: Path, text: str) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await run_one(service, stages, text, text[::-1], key="k1")
    assert job.terminal
    texts = await held(service, job)
    assert texts is not None
    assert texts.generator_prompt == text and texts.enhanced_prompt == text[::-1]
    await service.aclose()


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("rtl \u202eabc\u202c and \u2067mixed\u2069 text", id="bidi"),
        pytest.param("lone \ud800 surrogate", id="lone-surrogate"),
    ],
)
@pytest.mark.asyncio
async def test_unreadable_model_stage_text_is_never_held_or_generated(
    tmp_path: Path, text: str
) -> None:
    service, stages, _ = make_service(tmp_path)
    try:
        job = await run_one(service, stages, text, text[::-1], key="invalid-reader-text")
        assert job.terminal
        assert await held(service, job) is None
        assert service._held_texts == {}
        assert stages.calls.get("generate_args", []) == []
    finally:
        await service.aclose()


def test_byte_size_counts_utf8_bytes_and_never_raises() -> None:
    assert PromptTexts("abc", None).byte_size == 3
    assert PromptTexts("\u00e9", "\U0001f600").byte_size == 2 + 4
    assert PromptTexts("\ud800", None).byte_size == 3


@pytest.mark.asyncio
async def test_a_maximum_length_astral_prompt_is_held_and_bounded_by_bytes(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings()
    limit = settings.admission.max_prompt_characters
    text = "\U0001d4d0" * limit
    size = 4 * limit + PLAN_BYTES
    exact = hold_settings(10, size, 3_600.0)
    service, stages, _ = make_service(tmp_path, settings=exact)
    job = await run_one(service, stages, text, key="k1")
    texts = await held(service, job)
    assert texts is not None and texts.byte_size == size
    await service.aclose()

    tight = hold_settings(10, size - 1, 3_600.0)
    other, other_stages, _ = make_service(tmp_path / "tight", settings=tight)
    job = await run_one(other, other_stages, text, key="k1")
    assert await held(other, job) is None
    await other.aclose()


def _every_stored_byte(root: Path) -> bytes:
    return b"".join(path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file())


@pytest.mark.asyncio
async def test_the_text_is_in_no_record_no_store_file_and_no_error(tmp_path: Path) -> None:
    marker_a, marker_b = "ZQX-rewritten-9137", "ZQX-enhanced-9137"
    service, stages, store = make_service(tmp_path)
    job = await run_one(service, stages, marker_a, marker_b, key="k1")
    assert await held(service, job) is not None
    assert marker_a not in json.dumps(job.record) and marker_b not in json.dumps(job.record)
    assert marker_a not in repr(job) and marker_b not in repr(job)
    blob = _every_stored_byte(tmp_path)
    assert marker_a.encode() not in blob and marker_b.encode() not in blob
    await service.aclose()
    blob = _every_stored_byte(tmp_path)
    assert marker_a.encode() not in blob and marker_b.encode() not in blob
    assert store is not None


@pytest.mark.asyncio
async def test_the_job_record_is_the_same_with_and_without_the_hold(tmp_path: Path) -> None:
    def strip(value: Any, job_id: str) -> str:
        # Wall-clock readings (timings, instants) differ run to run; every other byte must not.
        text = json.dumps(value, sort_keys=True, default=str).replace(job_id, "JOB")
        return re.sub(r"\d+\.\d+", "T", text)

    records = []
    for name, settings in (
        ("on", hold_settings(32, 4_194_304, 3_600.0)),
        ("off", hold_settings(0, 0, 0.0)),
    ):
        service, stages, _ = make_service(tmp_path / name, settings=settings)
        job = await run_one(service, stages, "same words", "same enhanced", key="k1")
        records.append(strip(job.record, job.job_id))
        await service.aclose()
    assert records[0] == records[1]
