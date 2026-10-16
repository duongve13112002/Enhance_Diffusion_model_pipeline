"""R3-ALWAYS-IMAGE B3b-2 (Gemini review of B2, F1-F3): a finalize site delivers the first intact
candidate, never position 0 blindly.

Labelled doubles only (scripted stages); no live inference. Fail-closed invariants: an intact
candidate is never dropped because an earlier one is missing or corrupt, a candidate the store no
longer holds byte for byte is never bound, and a job holding no intact candidate ends without an
image under a named reason.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from image_correction.deliverable_label import LABEL_UNVERIFIED
from image_correction.generation_jobs import GenerationJobState
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service, pipeline_settings
from tests.unit.test_generation_degraded import (
    assert_imageless,
    assert_unverified_image,
    flip_first_byte,
)
from tests.unit.test_generation_deliverable import never, sha
from tests.unit.test_generation_pipeline_attempt2 import restarted, waiting_job
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    finished,
    no_sleep,
    short_deadlines,
)

State = GenerationJobState


def unlink(path: Path) -> None:
    path.unlink()


def break_candidates(store: Any, job_id: str, damage: dict[int, Callable[[Path], None]]) -> None:
    artifacts = store.artifacts(job_id, "candidate")
    for index, action in damage.items():
        action(store._artifact_path(artifacts[index]))


DAMAGE = {"missing": unlink, "corrupt": flip_first_byte}


# --- F1: a failed job delivers the first intact candidate -----------------------------------


async def failed_after_damage(
    tmp_path: Path, damage: dict[int, Callable[[Path], None]]
) -> tuple[Any, Any, Any]:
    service, scripted, store = make_service(tmp_path, sleep=no_sleep)

    def broken(context: Any) -> None:
        break_candidates(store, context.job_id, damage)
        raise RuntimeError("verifier exploded")

    scripted.on_accept = broken
    job = await finished(service, n=2)
    assert job.state is State.FAILED and job.reason_code == "internal_error"
    return service, store, job


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(DAMAGE))
async def test_f1_a_failed_job_delivers_candidate_1_when_candidate_0_is_bad(
    tmp_path: Path, kind: str
) -> None:
    """Old: ``_finalize_incident`` checked only candidate 0, so the job ended imageless (409)
    although candidate 1 was intact. New: the first intact candidate is delivered."""

    service, _store, job = await failed_after_damage(tmp_path, {0: DAMAGE[kind]})
    declared = await assert_unverified_image(service, job, "internal_error")
    assert declared["candidate_index"] == 1 and declared["state"] == "failed"
    assert job.record["result"]["selected_candidate"] == 1
    assert declared["sha256"] == job.record["generation"]["candidates"][1]["sha256"]
    await service.aclose()


@pytest.mark.asyncio
async def test_f1_a_failed_job_keeps_candidate_0_when_both_are_intact(tmp_path: Path) -> None:
    service, _store, job = await failed_after_damage(tmp_path, {})
    declared = await assert_unverified_image(service, job, "internal_error")
    assert declared["candidate_index"] == 0
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("first", sorted(DAMAGE))
@pytest.mark.parametrize("second", sorted(DAMAGE))
async def test_f1_a_failed_job_with_no_intact_candidate_has_no_image(
    tmp_path: Path, first: str, second: str
) -> None:
    service, _store, job = await failed_after_damage(
        tmp_path, {0: DAMAGE[first], 1: DAMAGE[second]}
    )
    assert job.reason_code == "internal_error" and job.record["failure"] == "internal_error"
    await assert_imageless(service, job)
    await service.aclose()


# --- F2: completed_unverified binds an intact candidate only --------------------------------


async def deadline_after_damage(
    tmp_path: Path, damage: dict[int, Callable[[Path], None]]
) -> tuple[Any, Any, Any]:
    settings = pipeline_settings(deadlines=short_deadlines())
    stages = ScriptedStages(settings)
    service, _, store = make_service(tmp_path, stages, settings=settings)

    async def slow(context: Any) -> None:
        break_candidates(store, context.job_id, damage)
        await asyncio.sleep(10)

    stages.on_accept = slow
    job = await finished(service, n=2)
    return service, store, job


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(DAMAGE))
async def test_f2_a_completed_unverified_job_delivers_candidate_1_when_candidate_0_is_bad(
    tmp_path: Path, kind: str
) -> None:
    service, _store, job = await deadline_after_damage(tmp_path, {0: DAMAGE[kind]})
    assert job.state is State.COMPLETED_UNVERIFIED and "pass_proof" not in job.record
    image = await service.deliverable_image(ACTOR, job.job_id)
    assert image.label.label == LABEL_UNVERIFIED and not image.label.is_pass
    assert image.label.reason_codes and "verification_timeout" in image.label.reason_codes
    chosen = job.record["generation"]["candidates"][1]["sha256"]
    assert image.sha256 == chosen == sha(image.data)
    assert job.record["result"]["selected_candidate"] == 1
    assert job.record["deliverable"]["candidate_index"] == 1
    await service.aclose()


@pytest.mark.asyncio
async def test_f2_a_completed_unverified_job_keeps_candidate_0_when_both_are_intact(
    tmp_path: Path,
) -> None:
    service, _store, job = await deadline_after_damage(tmp_path, {})
    assert job.state is State.COMPLETED_UNVERIFIED
    assert job.record["deliverable"]["candidate_index"] == 0
    assert job.record["result"]["selected_candidate"] == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_f2_a_completed_unverified_job_with_no_intact_candidate_ends_failed_imageless(
    tmp_path: Path,
) -> None:
    """Old: the job was ``completed_unverified`` with a deliverable naming a missing file. New:
    it holds no image to call completed, so it ends ``failed`` under the same reason."""

    service, _store, job = await deadline_after_damage(tmp_path, {0: unlink, 1: flip_first_byte})
    assert job.state is State.FAILED and job.reason_code == job.record["failure"]
    assert job.reason_code == "verification_timeout"
    assert "result" not in job.record or not job.record["result"].get("selected_candidate")
    await assert_imageless(service, job)
    await service.aclose()


# --- F3: a restored wait that fails keeps its caps ------------------------------------------


@pytest.mark.asyncio
async def test_f3_a_restored_failure_keeps_the_caps_of_the_wait(tmp_path: Path) -> None:
    """Pins ``caps=cap_reasons`` in ``_restored_failed`` (the surviving mutant M2 replaced it by
    an empty tuple and no test noticed)."""

    waiting, store = await waiting_job(tmp_path)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    wait = service._restored[waiting.job_id]
    wait.record["caps"] = ["planner_unavailable", "retrieval_unavailable"]
    update = await service._restored_failed(wait, "internal_error")
    reasons = update["deliverable"]["reason_codes"]
    assert "planner_unavailable" in reasons and "retrieval_unavailable" in reasons
    assert "internal_error" in reasons
    assert update["deliverable"]["label"] == LABEL_UNVERIFIED
    await service.aclose()
