"""A job serves any ``n`` up to the request parser bound (decision 278, review F-1).

Fail-closed invariants: the only count bound of a job is the candidate route's index grammar
(``CANDIDATE_INDEX_DIGITS``); the acceptance, resume and record bounds follow it, so an admitted
``n`` is never truncated or refused later; the job record bound reserves the measured
per-candidate growth. Labelled doubles only: no model, transport or network.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from image_correction import generation_acceptance, generation_resume
from image_correction.generation_jobs import (
    CANDIDATE_INDEX_DIGITS,
    MAX_CANDIDATES_PER_JOB,
    MAX_RECORD_BYTES,
    RECORD_BYTES_PER_CANDIDATE,
    GenerationJobState,
)
from image_correction.generation_jobs_api import ROUTE_PREFIX as ROUTE
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import ScriptedStages, build_store, make_service
from tests.unit.test_generation_batch_dispatch import windowed_settings
from tests.unit.test_generation_jobs_api import build_app, client_for, post
from tests.unit.test_generation_pipeline_failures import finished


def record_bytes(record: object) -> int:
    return len(json.dumps(record, sort_keys=True, separators=(",", ":")).encode())


def test_every_count_bound_follows_the_candidate_route_grammar() -> None:
    assert MAX_CANDIDATES_PER_JOB == 10**CANDIDATE_INDEX_DIGITS
    assert generation_acceptance._MAX_CANDIDATES == MAX_CANDIDATES_PER_JOB
    assert generation_resume._MAX_ITEMS == MAX_CANDIDATES_PER_JOB
    assert MAX_RECORD_BYTES == 1_048_576 + MAX_CANDIDATES_PER_JOB * RECORD_BYTES_PER_CANDIDATE


@pytest.mark.asyncio
async def test_n_65_is_served_in_one_job_with_every_candidate_addressable(
    tmp_path: Path,
) -> None:
    settings = windowed_settings(2)
    service, _, _ = make_service(tmp_path, ScriptedStages(settings), settings=settings)
    async with client_for(build_app(service)) as client:
        created = await post(client, {"prompt": PROMPT_TAGS, "n": 65, "seed": 10})
        assert created.status_code == 202
        job_id = created.json()["job_id"]
        await service.wait_idle()
        done = (await client.get(f"{ROUTE}/{job_id}")).json()
        assert done["state"] == "completed", done.get("reason_code")
        candidates = done["record"]["generation"]["candidates"]
        assert [item["seed"] for item in candidates] == list(range(10, 75))
        last = await client.get(f"{ROUTE}/{job_id}/candidates/64")
        assert last.status_code == 200 and last.content.startswith(b"\x89PNG")
        widest = await client.get(f"{ROUTE}/{job_id}/candidates/{MAX_CANDIDATES_PER_JOB - 1}")
        assert widest.status_code == 404
        beyond = await client.get(f"{ROUTE}/{job_id}/candidates/{MAX_CANDIDATES_PER_JOB}")
        assert (beyond.status_code, beyond.json()["error"]) == (400, "candidate_index_invalid")
    await service.aclose()


@pytest.mark.parametrize("policy", ["fail", "resume"])
@pytest.mark.asyncio
async def test_record_bytes_per_candidate_stay_within_the_reserve(
    tmp_path: Path, policy: str
) -> None:
    # Measured, not claimed: the record growth per requested seed keeps a 2x margin below the
    # reserve that sizes MAX_RECORD_BYTES (about 550 B fail / 650 B resume when written).
    sizes: dict[int, int] = {}
    for n in (2, 34):
        root = tmp_path / str(n)
        root.mkdir()
        settings = windowed_settings(1)
        store = build_store(root, interruption_policy=policy)
        service, _, _ = make_service(root, ScriptedStages(settings), settings=settings, store=store)
        job = await finished(service, n=n, seed=10)
        assert job.state is GenerationJobState.COMPLETED, job.reason_code
        sizes[n] = record_bytes(job.record)
        await service.aclose()
    slope = (sizes[34] - sizes[2]) / 32
    assert slope > 0 and 2 * slope <= RECORD_BYTES_PER_CANDIDATE, sizes
    assert sizes[2] < 1_048_576
