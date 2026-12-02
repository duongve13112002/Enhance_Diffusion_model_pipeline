"""GEN-PIPELINE attempt 3: restored waits can pass only through a re-check by hash (decision 247).

* A2-1: no wait is removed before its fallible reads; an unexpected error leaves the wait
  selectable (a retryable 503) or ends the job ``failed``, and a job is never left neither
  selectable nor terminal.
* Decision 247 item 8: a choice (or the deadline) on a restored wait ends ``completed`` only
  through ``_terminal_for_verdict`` and only when the stored candidate bytes, the stored
  verdict record (bound to the candidate digest, the request, the planner ids and the
  configuration) and the job record re-hash identically; any other item ends ``needs_review``.
* P3 gaps of the second review: the partial-store ``failed_seeds`` of a generation overrun.

No network, GPU, model or credential; every collaborator is a scripted double.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_jobs import GenerationJobState, GenerationJobStore
from image_correction.generation_pipeline import GenerationPipelineError
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service, pipeline_settings
from tests.unit.test_generation_pipeline_attempt2 import restarted, waiting_job
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    finished,
    manual_settings,
    short_deadlines,
    until,
)

State = GenerationJobState
CONFIG = "c" * 64


async def never(_seconds: float) -> None:
    await asyncio.Event().wait()


def edit_record(tmp_path: Path, job_id: str, mutate: Callable[[dict[str, Any]], None]) -> None:
    """Rewrite the stored job record directly (a tamper or corruption the service never makes)."""

    with sqlite3.connect(tmp_path / "jobs.sqlite3") as connection:
        (document,) = connection.execute(
            "SELECT record_json FROM generation_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        record = json.loads(document)
        mutate(record)
        connection.execute(
            "UPDATE generation_jobs SET record_json = ? WHERE job_id = ?",
            (json.dumps(record), job_id),
        )


def rewrite_verdict_record(
    tmp_path: Path,
    store: GenerationJobStore,
    job_id: str,
    mutate: Callable[[dict[str, Any]], None] | bytes,
) -> None:
    """Replace the stored verdict record and keep every digest that names it consistent.

    The artifact row and the job record are updated alike, so only the document's own
    bindings can reveal the change (a consistent rewrite, the hardest case for the re-check).
    """

    artifact = store.artifacts(job_id, "verdicts")[0]
    path = store.artifact_root / artifact.relative_path
    if isinstance(mutate, bytes):
        data = mutate
    else:
        document = json.loads(path.read_bytes())
        mutate(document)
        data = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    with sqlite3.connect(tmp_path / "jobs.sqlite3") as connection:
        connection.execute(
            "UPDATE generation_artifacts SET sha256 = ?, byte_size = ? "
            "WHERE job_id = ? AND kind = 'verdicts' AND ordinal = 0",
            (digest, len(data), job_id),
        )
    edit_record(tmp_path, job_id, lambda record: record.update(verdict_record_sha256=digest))


def entry(document: dict[str, Any], index: int) -> dict[str, Any]:
    return next(item for item in document["verdicts"] if item["candidate_index"] == index)


async def restored(tmp_path: Path, **kwargs: Any) -> tuple[Any, Any, GenerationJobStore]:
    waiting, store = await waiting_job(tmp_path)
    return waiting, *await started(tmp_path, store, **kwargs)


async def started(tmp_path: Path, store: GenerationJobStore, **kwargs: Any) -> tuple[Any, Any]:
    kwargs.setdefault("sleep", never)
    kwargs.setdefault("clock", lambda: NOW)
    service, _stages = restarted(tmp_path, store, **kwargs)
    await service.start()
    return service, store


def assert_review(job: Any, item: str, *, selected: int = 1) -> None:
    assert job.state is State.NEEDS_REVIEW and job.reason_code == "restored_after_restart"
    assert job.record["restored_recheck"] == item
    assert job.record["result"]["passed"] is False and job.record["result"]["status"] == (
        "needs_review"
    )
    assert job.record["result"]["selected_candidate"] == selected
    assert "pass_proof" not in job.record and "restored_after_restart" in job.record["caps"]


# --- decision 247: what a verified restored wait ends as ------------------------------------------


@pytest.mark.asyncio
async def test_the_stored_verdict_record_binds_the_job_request_planner_and_candidates(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)
    job = store.get_job(waiting.job_id)
    assert job is not None
    data, artifact = store.read_artifact(waiting.job_id, "verdicts", 0)
    assert job.record["verdict_record_sha256"] == artifact.sha256
    document = json.loads(data)
    assert document["schema"] == "generation_verdict_record_v2"
    assert "requirement_verdicts" in job.record
    assert "requirement_verdicts" not in document
    assert all("requirement_verdicts" not in item for item in document["verdicts"])
    assert document["job_id"] == job.job_id and document["request_sha256"] == job.request_sha256
    assert document["config_sha256"] == CONFIG
    assert document["planner"] == job.record["planner"] and document["planner"]["provider_id"]
    assert document["ledger_sha256"] == job.record["ledger_sha256"]
    assert document["references_sha256"] == job.record["references_sha256"]
    assert [(v["candidate_index"], v["candidate_sha256"]) for v in document["verdicts"]] == [
        (item["candidate_index"], item["candidate_sha256"]) for item in job.record["ranking"]
    ]


@pytest.mark.asyncio
async def test_a_restored_choice_of_a_failing_candidate_ends_like_the_live_verdict(
    tmp_path: Path,
) -> None:
    waiting, service, _store = await restored(tmp_path)
    ranking = {item["candidate_index"]: item for item in waiting.record["ranking"]}
    assert ranking[0]["status"] != "passed_automated_checks"  # candidate 0 misses a requirement
    final = await service.select(ACTOR, waiting.job_id, 0)
    expected = {
        "needs_review": State.NEEDS_REVIEW,
        "not_completed": State.NOT_COMPLETED,
        "completed_unverified": State.COMPLETED_UNVERIFIED,
    }[ranking[0]["status"]]
    assert final.state is expected and final.record["result"]["passed"] is False
    assert "pass_proof" not in final.record and final.record["restored_recheck"] == "verified"
    await service.aclose()


TAMPERS: list[tuple[str, Callable[[dict[str, Any]], None], str, int]] = [
    ("request", lambda d: d.update(request_sha256="d" * 64), "verdict_record_invalid", 1),
    ("config", lambda d: d.update(config_sha256="d" * 64), "verdict_record_invalid", 1),
    ("job", lambda d: d.update(job_id="gen-other"), "verdict_record_invalid", 1),
    (
        "planner",
        lambda d: d.update(planner={"provider_id": "x", "model_id": "y"}),
        "verdict_record_invalid",
        1,
    ),
    ("extra_key", lambda d: d.update(extra=1), "verdict_record_invalid", 1),
    ("schema", lambda d: d.update(schema="v0"), "verdict_record_invalid", 1),
    (
        "candidate_digest",
        lambda d: entry(d, 1).update(candidate_sha256="e" * 64),
        "verdict_record_invalid",
        1,
    ),
    (
        "rank_order",
        lambda d: d.update(verdicts=list(reversed(d["verdicts"]))),
        "verdict_record_invalid",
        1,
    ),
    ("ledger", lambda d: d.update(ledger_sha256="f" * 64), "verdict_binding_mismatch", 1),
    (
        "prompt",
        lambda d: d.update(original_prompt_sha256="f" * 64),
        "verdict_binding_mismatch",
        1,
    ),
    ("references", lambda d: d.update(references_sha256="f" * 64), "verdict_binding_mismatch", 1),
    (
        "caps_on_a_pass",
        lambda d: entry(d, 1).update(cap_reasons=["n_incomplete"]),
        "verdict_record_invalid",
        1,
    ),
    (
        "caps_differ_from_the_job",
        lambda d: entry(d, 0).update(cap_reasons=["n_incomplete"]),
        "verdict_cap_mismatch",
        0,
    ),
    (
        "pass_with_a_violation",
        lambda d: entry(d, 1).update(violated_count=1, mandatory_satisfied=0),
        "verdict_record_invalid",
        1,
    ),
    (
        "pass_with_another_reason",
        lambda d: entry(d, 1).update(reason_codes=["some_other_reason"]),
        "verdict_record_invalid",
        1,
    ),
    (
        "pass_reason_on_a_non_pass",
        lambda d: entry(d, 0).update(reason_codes=["all_automated_checks_passed"]),
        "verdict_record_invalid",
        0,
    ),
    (
        "non_pass_upgraded_to_a_pass",
        lambda d: entry(d, 0).update(status="passed_automated_checks"),
        "verdict_record_invalid",
        0,
    ),
    ("unknown_status", lambda d: entry(d, 1).update(status="great"), "verdict_record_invalid", 1),
    (
        "negative_count",
        lambda d: entry(d, 1).update(violated_count=-1),
        "verdict_record_invalid",
        1,
    ),
]


@pytest.mark.parametrize(
    ("mutate", "item", "selected"),
    [case[1:] for case in TAMPERS],
    ids=[case[0] for case in TAMPERS],
)
@pytest.mark.asyncio
async def test_a_consistently_rewritten_verdict_record_never_passes(
    tmp_path: Path, mutate: Callable[[dict[str, Any]], None], item: str, selected: int
) -> None:
    waiting, store = await waiting_job(tmp_path)
    rewrite_verdict_record(tmp_path, store, waiting.job_id, mutate)
    service, _ = await started(tmp_path, store)
    final = await service.select(ACTOR, waiting.job_id, selected)
    assert_review(final, item, selected=selected)
    await service.aclose()


@pytest.mark.asyncio
async def test_malformed_verdict_record_bytes_never_pass(tmp_path: Path) -> None:
    waiting, store = await waiting_job(tmp_path)
    rewrite_verdict_record(tmp_path, store, waiting.job_id, b"not json at all")
    service, _ = await started(tmp_path, store)
    assert_review(await service.select(ACTOR, waiting.job_id, 1), "verdict_record_invalid")
    await service.aclose()


@pytest.mark.asyncio
async def test_a_verdict_record_whose_bytes_changed_without_its_digest_never_passes(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)
    artifact = store.artifacts(waiting.job_id, "verdicts")[0]
    path = store.artifact_root / artifact.relative_path
    path.write_bytes(
        path.read_bytes().replace(b"passed_automated_checks", b"passed_automated_chacks")
    )
    service, _ = await started(tmp_path, store)
    assert_review(await service.select(ACTOR, waiting.job_id, 1), "verdict_record_unreadable")
    await service.aclose()


@pytest.mark.asyncio
async def test_a_verdict_record_named_by_another_digest_never_passes(tmp_path: Path) -> None:
    waiting, store = await waiting_job(tmp_path)
    edit_record(
        tmp_path, waiting.job_id, lambda record: record.update(verdict_record_sha256="a" * 64)
    )
    service, _ = await started(tmp_path, store)
    assert_review(await service.select(ACTOR, waiting.job_id, 1), "verdict_record_mismatch")
    await service.aclose()


@pytest.mark.parametrize("missing", ["digest", "file"])
@pytest.mark.asyncio
async def test_a_missing_verdict_record_never_passes(tmp_path: Path, missing: str) -> None:
    waiting, store = await waiting_job(tmp_path)
    if missing == "digest":
        edit_record(tmp_path, waiting.job_id, lambda record: record.pop("verdict_record_sha256"))
        item = "verdict_record_missing"
    else:
        artifact = store.artifacts(waiting.job_id, "verdicts")[0]
        (store.artifact_root / artifact.relative_path).unlink()
        item = "verdict_record_unreadable"
    service, _ = await started(tmp_path, store)
    assert_review(await service.select(ACTOR, waiting.job_id, 1), item)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_record_written_by_an_older_build_without_a_verdict_record_never_passes(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)
    edit_record(
        tmp_path,
        waiting.job_id,
        lambda record: [record.pop(key) for key in ("verdict_record_sha256", "references_sha256")],
    )
    service, _ = await started(tmp_path, store)
    assert_review(await service.select(ACTOR, waiting.job_id, 1), "verdict_record_missing")
    await service.aclose()


@pytest.mark.asyncio
async def test_job_record_bindings_the_verdict_record_cannot_vouch_for_never_pass(
    tmp_path: Path,
) -> None:
    """The job record is the second store: a changed ledger or prompt digest there differs from
    the verdict record's, so the pass decision refuses (the planner id is checked alike)."""

    for key, value, item in (
        ("ledger_sha256", "9" * 64, "verdict_binding_mismatch"),
        ("original_prompt_sha256", "9" * 64, "verdict_binding_mismatch"),
        ("references_sha256", "9" * 64, "verdict_binding_mismatch"),
        ("planner", {"provider_id": "x", "model_id": "y"}, "verdict_record_invalid"),
        ("caps", ["n_incomplete"], "verdict_cap_mismatch"),
    ):
        root = tmp_path / key
        waiting, store = await waiting_job(root)
        edit_record(root, waiting.job_id, lambda record, k=key, v=value: record.update({k: v}))
        service, _ = await started(root, store)
        final = await service.select(ACTOR, waiting.job_id, 1)
        assert final.state is State.NEEDS_REVIEW and final.record["restored_recheck"] == item, key
        assert "pass_proof" not in final.record, key
        await service.aclose()


@pytest.mark.asyncio
async def test_a_wait_whose_head_changed_configuration_since_the_restore_never_passes(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)
    service, _ = await started(tmp_path, store)
    with sqlite3.connect(tmp_path / "jobs.sqlite3") as connection:
        connection.execute(
            "UPDATE generation_jobs SET config_sha256 = ? WHERE job_id = ?",
            ("b" * 64, waiting.job_id),
        )
    assert_review(await service.select(ACTOR, waiting.job_id, 1), "config_changed")
    await service.aclose()


@pytest.mark.asyncio
async def test_the_deadline_of_a_restored_wait_applies_the_same_recheck(tmp_path: Path) -> None:
    waiting, store = await waiting_job(tmp_path)
    rewrite_verdict_record(
        tmp_path, store, waiting.job_id, lambda d: d.update(ledger_sha256="f" * 64)
    )
    deadline = manual_settings().acceptance.selection_deadline_seconds

    async def fire(_seconds: float) -> None:
        return None

    service, _ = restarted(
        tmp_path,
        store,
        clock=lambda: NOW + timedelta(seconds=deadline + 5),
        sleep=fire,
    )
    await service.start()
    await until(lambda: store.get_job(waiting.job_id).terminal)  # type: ignore[union-attr]
    final = store.get_job(waiting.job_id)
    assert final is not None
    assert_review(final, "verdict_binding_mismatch")
    assert final.record["result"]["selection_status"] == "deadline_default"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_is_not_given_a_pass_by_a_second_start_or_a_second_choice(
    tmp_path: Path,
) -> None:
    waiting, service, _store = await restored(tmp_path)
    wait = service._restored[waiting.job_id]
    assert await service.start() == ()  # a repeated start() re-arms nothing
    assert service._restored[waiting.job_id] is wait
    first = await service.select(ACTOR, waiting.job_id, 1)
    assert first.state is State.COMPLETED
    with pytest.raises(GenerationPipelineError) as second:
        await service.select(ACTOR, waiting.job_id, 1)
    assert second.value.status == 409 and second.value.code == "job_not_awaiting_selection"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_verdict_record_that_cannot_be_stored_leaves_a_wait_that_only_reviews(
    tmp_path: Path,
) -> None:
    settings = manual_settings()
    stages = ScriptedStages(settings)
    service, _, store = make_service(
        tmp_path, stages, settings=settings, sleep=never, clock=lambda: NOW
    )
    real = store.add_artifact

    def add(job_id: str, kind: str, *args: Any, **kwargs: Any) -> Any:
        if kind == "verdicts":
            raise OSError("disk full")
        return real(job_id, kind, *args, **kwargs)

    store.add_artifact = add  # type: ignore[method-assign]
    from tests.unit.test_generation_pipeline_failures import submit

    job = await submit(service, n=2)
    await service.wait_idle()
    waiting = await service.get(ACTOR, job.job_id)
    assert waiting.state is State.AWAITING_SELECTION
    assert "verdict_record_sha256" not in waiting.record
    await service.aclose()
    store.add_artifact = real  # type: ignore[method-assign]
    again, _ = await started(tmp_path, store)
    assert_review(await again.select(ACTOR, job.job_id, 1), "verdict_record_missing")
    await again.aclose()


# --- A2-1: no wait is removed before its fallible reads -------------------------------------------


@pytest.mark.parametrize(
    "error",
    [sqlite3.OperationalError("database is locked"), PermissionError("sharing violation")],
    ids=["operational_error", "permission_error"],
)
@pytest.mark.asyncio
async def test_a_transient_read_error_on_a_choice_keeps_the_wait_selectable(
    tmp_path: Path, error: Exception
) -> None:
    waiting, service, store = await restored(tmp_path)
    real = store.read_artifact
    calls: list[str] = []

    def flaky(job_id: str, kind: str, ordinal: int) -> Any:
        calls.append(kind)
        if len(calls) == 1:
            raise error
        return real(job_id, kind, ordinal)

    store.read_artifact = flaky  # type: ignore[method-assign]
    with pytest.raises(GenerationPipelineError) as first:
        await service.select(ACTOR, waiting.job_id, 1)
    assert (first.value.status, first.value.code) == (503, "restored_recheck_unavailable")
    # The wait is intact and its timer armed: the retry is the same choice.
    assert waiting.job_id in service._restored
    assert not service._restored[waiting.job_id].timer.done()  # type: ignore[union-attr]
    assert (await service.get(ACTOR, waiting.job_id)).state is State.AWAITING_SELECTION
    final = await service.select(ACTOR, waiting.job_id, 1)
    assert final.state is State.COMPLETED and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_a_persistent_read_error_ends_the_job_failed_at_the_deadline_not_stranded(
    tmp_path: Path,
) -> None:
    waiting, store = await waiting_job(tmp_path)
    gate = asyncio.Event()

    async def sleeper(_seconds: float) -> None:
        await gate.wait()

    service, _ = await started(tmp_path, store, sleep=sleeper)

    def broken(_job_id: str, _kind: str, _ordinal: int) -> Any:
        raise sqlite3.OperationalError("database is locked")

    store.read_artifact = broken  # type: ignore[method-assign]
    for _ in range(2):  # every retry stays a refusal; nothing is dropped
        with pytest.raises(GenerationPipelineError) as raised:
            await service.select(ACTOR, waiting.job_id, 1)
        assert raised.value.status == 503
    assert store.count_open() == 1
    gate.set()  # the selection deadline arrives
    await until(lambda: store.get_job(waiting.job_id).terminal)  # type: ignore[union-attr]
    final = store.get_job(waiting.job_id)
    assert (
        final is not None and final.state is State.FAILED and final.reason_code == "internal_error"
    )
    assert store.count_open() == 0 and waiting.job_id not in service._restored
    await service.aclose()


@pytest.mark.asyncio
async def test_a_live_selection_that_raises_after_the_wait_is_removed_ends_the_job(
    tmp_path: Path,
) -> None:
    """Sibling form (live wait): the pending entry is popped before ``_conclude`` runs."""

    settings = manual_settings()
    stages = ScriptedStages(settings)
    service, _, store = make_service(tmp_path, stages, settings=settings, sleep=never)
    from tests.unit.test_generation_pipeline_failures import submit

    job = await submit(service, n=2)
    await service.wait_idle()
    assert (await service.get(ACTOR, job.job_id)).state is State.AWAITING_SELECTION

    async def broken(_pending: Any, _selection: Any) -> None:
        raise RuntimeError("boom")

    service._conclude_job = broken  # type: ignore[method-assign]
    final = await service.select(ACTOR, job.job_id, 1)
    assert final.state is State.FAILED and final.reason_code == "internal_error"
    assert store.count_open() == 0 and job.job_id not in service._pending
    await service.aclose()


@pytest.mark.asyncio
async def test_a_cancel_of_a_restored_wait_concludes_it_and_frees_the_slot(tmp_path: Path) -> None:
    waiting, service, store = await restored(tmp_path)
    cancelled = await service.cancel(ACTOR, waiting.job_id)
    assert cancelled.state is State.CANCELLED and store.count_open() == 0
    assert waiting.job_id not in service._restored
    await service.aclose()


# --- P3 (second review A2-4): the seeds of a call that stored some candidates and overran ---------


@pytest.mark.asyncio
async def test_failed_seeds_of_a_partly_stored_call_list_only_the_seeds_that_were_not_stored(
    tmp_path: Path,
) -> None:
    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)
    service, _, store = make_service(tmp_path, stages, settings=settings)
    real = store.add_artifact

    def add(job_id: str, kind: str, ordinal: int, *args: Any, **kwargs: Any) -> Any:
        if kind == "candidate" and ordinal == 3:
            time.sleep(1.5)  # the second image of the second call: past the stage's second
            raise OSError("late")
        return real(job_id, kind, ordinal, *args, **kwargs)

    store.add_artifact = add  # type: ignore[method-assign]
    job = await finished(service, n=4)
    generation = job.record["generation"]
    stored = {item["seed"] for item in generation["candidates"]}
    assert generation["produced"] == 3 and generation["last_failure"] == "generation_timeout"
    assert len(generation["failed_seeds"]) == 1 and not set(generation["failed_seeds"]) & stored
    assert "n_incomplete" in job.record["caps"] and "deadline_exceeded" not in job.record["caps"]
    await service.aclose()
