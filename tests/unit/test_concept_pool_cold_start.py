"""COLDSTART (R-206, R-242, R-261): a job sent during a cold catalogue build keeps its references.

The class sweep: every state the concept catalogue can be in, against what ``/health`` says, what a
pool request answers, what the caller does and where the keyword ends. Invariant: a keyword loses
its pool to the catalogue only when the service names a state that cannot become usable, or the
job's own ``catalogue_wait_seconds`` is spent. The embedder, the restorer, the clocks, Claude and
the scripted pool client are the labelled doubles of the imported test modules; the service, the
route, the HTTP client, the stage and the contracts are real, and nothing leaves the process.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import concept_pool_service
from image_correction.concept_pool_client import KnowledgeConceptPoolClient
from image_correction.concept_pool_contracts import (
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolSettingsWire,
    canonical_pool_response_bytes,
    failed_pool_response,
)
from image_correction.concept_retrieval_contracts import WireModel
from image_correction.concept_selection_schema import PICKED, POOL_FAILED, POOL_UNAVAILABLE
from image_correction.generation_concept_selection import ConceptSelectionStage
from image_correction.knowledge_api import GatewayPrincipal, create_knowledge_app
from image_correction.knowledge_auto_bundles import SERVICE_PRINCIPAL_ID
from image_correction.knowledge_service_identity import (
    SCOPE_CONCEPTS_POOL,
    KnowledgeServiceIdentityMiddleware,
)
from tests.unit import test_knowledge_api as api_fixture
from tests.unit.route_a_doubles import PoolDouble, concept, keyword, same, stage_for
from tests.unit.test_concept_catalog import NOW, rights_payload, wrap
from tests.unit.test_concept_pool_build_lifecycle import (
    always_failing,
    closing,
    failing_on,
    until,
)
from tests.unit.test_concept_pool_service import Harness
from tests.unit.test_generation_concept_selection import run
from tests.unit.test_knowledge_concept_pool_route import HEADERS, KEY, RecordingProduction

PHO = "phở bò"
# The fields of an answer before ``catalogue_state`` existed.
EARLIER_FIELDS = {
    "contract_version",
    "job_id",
    "request_sha256",
    "status",
    "failure",
    "query_sha256",
    "identity",
    "settings",
    "restoration",
    "restored_text",
    "pool",
    "pool_sha256",
    "seconds",
}


def request_of(text: str = PHO) -> ConceptPoolRequest:
    return ConceptPoolRequest(contract_version="concept-pool-v1", job_id="job-1", text=text)


def gated(env: Harness) -> asyncio.Event:
    """Every document batch waits for the returned event."""

    gate = asyncio.Event()

    async def blocked(_call: int) -> None:
        await gate.wait()

    env.embedder.on_documents = blocked
    return gate


# The service: one row per catalogue state.


async def _never_built(env: Harness) -> None:
    gated(env)


async def _building(env: Harness) -> None:
    gated(env)
    await env.service.start()


async def _between_attempts(env: Harness) -> None:
    env.hold_sleep = asyncio.Event()
    env.embedder.on_documents = always_failing
    await env.service.start()
    await until(lambda: len(env.sleeps) == 1)


async def _active(env: Harness) -> None:
    await env.ready()


async def _empty_store(env: Harness) -> None:
    env.membership = set()
    await env.ready()


async def _no_index(env: Harness) -> None:
    env.revision = None
    await env.ready()


async def _embedder_failed(env: Harness) -> None:
    env.embedder.on_documents = always_failing
    await env.ready()


async def _load_failed(env: Harness) -> None:
    async def broken() -> list[Any]:
        raise RuntimeError("a private store message")

    env._load = broken  # type: ignore[method-assign]
    await env.ready()


async def _rights_lapsed(env: Harness) -> None:
    expiry = NOW + timedelta(hours=1)
    kept = [record for record in env.records if record.record_id != "rights-1"]
    env.records = [*kept, wrap(rights_payload(expires_at=expiry), "short")]
    await env.ready()
    env.clock = expiry
    gate = asyncio.Event()
    load = env._load

    async def held() -> list[Any]:
        await gate.wait()
        return await load()

    env._load = held  # type: ignore[method-assign]


async def _unreadable(env: Harness) -> None:
    await env.ready()

    async def busy() -> Any:
        raise RuntimeError("the store is busy")

    env.service._catalogue_key = busy


async def _closed(env: Harness) -> None:
    await env.ready()
    await env.service.close()


SWEEP = [
    # setup, /health state, last failure, the answer's failure, the answer's state
    pytest.param(
        _never_built, "not_built", None, "catalogue_unusable", "building", id="never-built"
    ),
    pytest.param(_building, "building", None, "catalogue_unusable", "building", id="building"),
    pytest.param(
        _between_attempts,
        "building",
        "embedder_batch_failed",
        "catalogue_unusable",
        "building",
        id="between-attempts",
    ),
    pytest.param(_active, "active", None, None, None, id="active"),
    pytest.param(_empty_store, "empty", None, "catalogue_unusable", "empty", id="empty-store"),
    pytest.param(_no_index, "empty", None, "catalogue_unusable", "empty", id="no-index"),
    pytest.param(
        _embedder_failed,
        "failed",
        "embedder_batch_failed",
        "embedder_failed",
        "failed",
        id="failed-embedder",
    ),
    pytest.param(
        _load_failed,
        "failed",
        "catalogue_load_failed",
        "catalogue_unusable",
        "failed",
        id="failed-load",
    ),
    pytest.param(
        _rights_lapsed, "not_built", None, "catalogue_unusable", "building", id="rights-lapsed"
    ),
    pytest.param(_unreadable, "unknown", None, "catalogue_unusable", None, id="unreadable-store"),
    pytest.param(_closed, "closed", None, "internal_error", None, id="closed"),
]


@pytest.mark.parametrize(("setup", "health", "last", "failure", "state"), SWEEP)
async def test_every_catalogue_state_is_named_in_health_and_in_the_answer(
    project_tmp: Path,
    setup: Any,
    health: str,
    last: str | None,
    failure: str | None,
    state: str | None,
) -> None:
    async with closing(project_tmp, pool_seconds=0.2, catalogue_build_retries=1) as env:
        await setup(env)
        loads = env.records_calls
        status = await env.service.catalogue_status()
        assert env.records_calls == loads, "reading the state started a build"
        answer = await env.pool(PHO)
    assert status == {"state": health, "last_build_failure": last}
    assert (answer.failure, answer.catalogue_state) == (failure, state)


# F1 and its siblings: what a request says when its time ends around a build.


async def test_a_request_still_queued_behind_the_waiters_says_the_catalogue_is_building(
    project_tmp: Path,
) -> None:
    async with closing(
        project_tmp, pool_seconds=0.2, max_concurrent_requests=1, max_queue_requests=3
    ) as env:
        gated(env)
        await env.service.start()
        answers = await asyncio.gather(*(env.pool(PHO, job=f"job-{i}") for i in range(4)))
        counters = (env.service._running, env.service._waiting)
    assert {(item.failure, item.catalogue_state) for item in answers} == {
        ("catalogue_unusable", "building")
    }
    assert counters == (0, 0)


async def test_a_request_queued_while_the_last_attempt_failed_blames_the_catalogue(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp, catalogue_build_retries=0, pool_seconds=0.3) as env:
        env.embedder.on_documents = always_failing
        held = env.service._slots
        # Every slot is taken by a labelled stand-in, so the request stays queued to its deadline.
        for _ in range(env.service._settings.max_concurrent_requests):
            await held.acquire()
        env.service._running = env.service._settings.max_concurrent_requests
        asked = asyncio.create_task(env.pool(PHO))
        await until(lambda: env.service._waiting == 1)
        await env.ready()
        answer = await asked
        env.service._running = 0
        for _ in range(env.service._settings.max_concurrent_requests):
            held.release()
    assert (answer.failure, answer.catalogue_state) == ("catalogue_unusable", None)


async def test_a_queue_filled_by_waiters_names_the_build(project_tmp: Path) -> None:
    async with closing(project_tmp, max_concurrent_requests=1, max_queue_requests=0) as env:
        gate = gated(env)
        await env.service.start()
        waiting = asyncio.create_task(env.pool(PHO))
        await until(lambda: env.service._running == 1)
        refused = await env.pool(PHO, job="job-x")
        gate.set()
        assert (await waiting).status == "ok"
    assert (refused.failure, refused.catalogue_state) == ("retrieval_busy", "building")


@pytest.mark.parametrize("queued", [False, True])
async def test_a_build_that_ends_too_late_for_a_request_asks_for_a_new_one(
    project_tmp: Path, queued: bool
) -> None:
    async with closing(
        project_tmp, pool_seconds=0.3, max_concurrent_requests=1, max_queue_requests=1
    ) as env:
        gate = gated(env)
        env.embedder.gate = asyncio.Event()  # The query embedding never answers in time.
        await env.service.start()
        tasks = [asyncio.create_task(env.pool(PHO, job=f"job-{i}")) for i in range(1 + queued)]
        await until(lambda: env.service._running == 1 and env.service._waiting == int(queued))
        gate.set()
        late = await tasks[-1]
        await asyncio.gather(*tasks)
        # The same slowness with a catalogue that was active from the start is a plain timeout.
        warm = await env.pool(PHO)
    assert (late.failure, late.catalogue_state) == ("retrieval_timeout", "active")
    assert (warm.failure, warm.catalogue_state) == ("retrieval_timeout", None)


async def test_a_key_that_moves_while_ranking_names_the_new_state(project_tmp: Path) -> None:
    async with closing(project_tmp) as env:
        await env.ready()
        env.embedder.gate = asyncio.Event()
        asked = asyncio.create_task(env.pool(PHO))
        await env.embedder.entered.wait()
        env.revision = "rev-2"
        env.embedder.gate.set()
        moved = await asked
        again = await env.pool(PHO)
    assert (moved.failure, moved.catalogue_state) == ("catalogue_unusable", "not_built")
    assert again.status == "ok"


# F4 and F5: the build run itself.


async def test_a_stray_cancellation_is_a_failed_attempt_with_a_delay(project_tmp: Path) -> None:
    async with closing(project_tmp, catalogue_build_retries=2) as env:

        async def stray(_call: int) -> None:
            raise asyncio.CancelledError

        env.embedder.on_documents = stray
        await env.ready()
        held = [await env.pool(PHO) for _ in range(5)]
        status = await env.service.catalogue_status()
    assert len(env.embedder.document_calls) == 3 and env.sleeps == [30.0, 30.0]
    assert status == {"state": "failed", "last_build_failure": "catalogue_build_failed"}
    assert {(item.failure, item.catalogue_state) for item in held} == {
        ("catalogue_unusable", "failed")
    }


async def test_a_key_that_moves_in_the_last_attempt_keeps_its_own_full_run(
    project_tmp: Path,
) -> None:
    async with closing(project_tmp, catalogue_build_retries=1) as env:

        async def move_on_the_last(call: int) -> None:
            if call == 2:
                env.revision = "rev-2"
            if call in (1, 2, 3):
                raise RuntimeError("down")

        env.embedder.on_documents = move_on_the_last
        await env.ready()
        status = await env.service.catalogue_status()
        answer = await env.pool(PHO)
    assert status["state"] == "not_built"
    # The new key fails once more and still has its retry.
    assert answer.status == "ok" and env.sleeps == [30.0, 30.0]


# The wire.


async def active_catalogue_job(project_tmp: Path) -> dict[str, Any]:
    """One picked keyword and one failed one against an active catalogue, over the real route."""

    wire: list[bytes] = []
    records: list[dict[str, Any]] = []
    calls = 0
    async with served(project_tmp) as (env, transport):
        await env.ready()
        # Labelled clock double: ``seconds`` is the one field that differs between two runs.
        env.service._monotonic = lambda: 0.0

        class Recorded(httpx.AsyncBaseTransport):
            """The route's own transport; it keeps the bytes of every answer."""

            async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                answer = await transport.handle_async_request(request)
                wire.append(await answer.aread())
                return httpx.Response(answer.status_code, headers=answer.headers, content=wire[-1])

        for name, fails in (("ok", False), ("failed", True)):
            env.embedder.fail_queries = fails
            root = project_tmp / name
            root.mkdir()
            stage, _, fake, _ = stage_for(
                root,
                same("C1", of=1),
                pool=client_factory(Recorded(), 2.0),
                selection={"pool_timeout_seconds": 2.0, "pool_retry_interval_seconds": 0.5},
            )
            _, record = await run(stage, [keyword(1, PHO)])
            records.append(record.as_record())
            calls += len(fake.calls)
        embedded = (len(env.embedder.document_calls), len(env.embedder.query_calls))
    digest = hashlib.sha256(
        json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    )
    return {
        "answers": [hashlib.sha256(item).hexdigest() for item in wire],
        "outcomes": [item["keywords"][0]["outcome"] for item in records],
        "pool_requests": len(wire),
        "selector_calls": calls,
        "embedder_batches": embedded,
        "records": digest.hexdigest(),
    }


@pytest.mark.parametrize(
    ("names_its_scoring", "ok_sha256", "records_sha256"),
    [
        (
            False,
            "2f85e458c2153b1e645615a049d684a48d00af660135222e66f2a8060511c0ea",
            "a0fa6f6ab7c36bac3cd70d5a7bc479444b50f0e803a6bcd70301e68f333e9642",
        ),
        (
            True,
            "70d12b1c60322b89f8789b0273b9fce9aef0709238d735abea61b44bba8a1cb4",
            "c05cb7653bba68a9ed54fc514997ae311f357ceab790808a613876f20b651324",
        ),
    ],
)
async def test_an_active_catalogue_leaves_bytes_calls_and_job_record_as_they_were(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    names_its_scoring: bool,
    ok_sha256: str,
    records_sha256: str,
) -> None:
    if not names_its_scoring:
        # Labelled double of the producer before ``settings.restored_prompt_scoring`` existed.
        def earlier_settings(**values: Any) -> PoolSettingsWire:
            assert values.pop("restored_prompt_scoring") is not None
            return PoolSettingsWire(**values)

        monkeypatch.setattr(concept_pool_service, "PoolSettingsWire", earlier_settings)
    job = await active_catalogue_job(project_tmp)

    # Every value is what the same job gave on the sources of 37ea3c36, before the catalogue wait;
    # only the scored answer and the record that binds it have a second digest, because the answer
    # now names its scoring rule.
    ok, failed = job["answers"]
    assert ok == ok_sha256
    assert failed == "f7d6220c0ffd2525e8357361b63b765fbc6fdd7a04043670b3a5f2354a69e966"
    assert job["records"] == records_sha256
    assert job["outcomes"] == [PICKED, POOL_FAILED]
    assert (job["pool_requests"], job["selector_calls"]) == (2, 1)
    assert job["embedder_batches"] == (4, 2)


def test_the_state_is_closed_and_belongs_to_a_failed_answer() -> None:
    answer = failed_pool_response(
        request_of(), "catalogue_unusable", seconds=0.5, catalogue_state="building"
    )
    wire = json.loads(canonical_pool_response_bytes(answer))
    assert ConceptPoolResponse.model_validate(wire).catalogue_state == "building"
    assert set(wire) - EARLIER_FIELDS == {"catalogue_state"}
    with pytest.raises(ValidationError):
        ConceptPoolResponse.model_validate({**wire, "catalogue_state": "warming"})


async def test_an_ok_answer_with_a_state_is_refused(project_tmp: Path) -> None:
    async with closing(project_tmp) as env:
        await env.ready()
        wire = (await env.pool(PHO)).model_dump(mode="json")
    with pytest.raises(ValidationError, match="only a failed pool"):
        ConceptPoolResponse.model_validate({**wire, "catalogue_state": "active"})


def test_an_earlier_caller_refuses_the_new_field_instead_of_misreading_it() -> None:
    class EarlierResponse(WireModel):
        """Labelled double of the strict model an earlier caller has: the same closed fields."""

        contract_version: Any
        job_id: Any
        request_sha256: Any
        status: Any
        failure: Any
        query_sha256: Any
        identity: Any
        settings: Any
        restoration: Any
        restored_text: Any
        pool: Any
        pool_sha256: Any
        seconds: Any

    assert set(EarlierResponse.model_fields) == EARLIER_FIELDS
    plain = failed_pool_response(request_of(), "catalogue_unusable", seconds=0.5)
    named = failed_pool_response(
        request_of(), "catalogue_unusable", seconds=0.5, catalogue_state="building"
    )
    EarlierResponse.model_validate(plain.model_dump(mode="json"))
    with pytest.raises(ValidationError):
        EarlierResponse.model_validate(named.model_dump(mode="json"))


# The caller.


class StatePool(PoolDouble):
    """Labelled double: one step per request, ``ok`` or ``(failure, state)``; the last repeats."""

    def __init__(self, *steps: Any, seconds: float = 0.0) -> None:
        super().__init__(default=[concept(1)])
        self.steps = steps
        self.seconds = seconds
        self.asked: list[float] = []

    async def pool(self, request: ConceptPoolRequest) -> ConceptPoolResponse:
        step = self.steps[min(len(self.requests), len(self.steps) - 1)]
        self.asked.append(time.monotonic())
        if self.seconds:
            await asyncio.sleep(self.seconds)
        if step == "ok":
            return await super().pool(request)
        self.requests.append(request)
        failure, state = step
        return failed_pool_response(request, failure, seconds=0.01, catalogue_state=state)


def wait(**changes: Any) -> dict[str, Any]:
    return {
        "pool_timeout_seconds": 0.1,
        "pool_retry_interval_seconds": 0.01,
        "catalogue_wait_seconds": 5.0,
        **changes,
    }


BUILDING = ("catalogue_unusable", "building")


@pytest.mark.parametrize(
    "pending",
    [
        BUILDING,
        ("retrieval_busy", "building"),
        ("retrieval_timeout", "active"),
        ("catalogue_unusable", "not_built"),
    ],
)
async def test_the_caller_waits_past_one_pool_timeout_and_gets_its_pool(
    project_tmp: Path, pending: tuple[str, str]
) -> None:
    pool = StatePool(*[pending] * 8, "ok", seconds=0.03)
    stage, _, fake, _ = stage_for(project_tmp, same("C1", of=1), pool=pool, selection=wait())

    selection, record = await run(stage)

    assert record.keywords[0].outcome == PICKED and len(selection.picks) == 1
    assert len(pool.requests) == 9 and len(fake.calls) == 1
    # Eight waits are longer than the time that bounds one request.
    assert pool.asked[-1] - pool.asked[0] > stage._settings.pool_timeout_seconds


STATELESS_BURST = [("retrieval_busy", None), ("retrieval_timeout", None)]


@pytest.mark.parametrize("burst", STATELESS_BURST)
async def test_a_keyword_that_waited_is_asked_again_when_the_burst_after_the_build_fails_it(
    project_tmp: Path, burst: tuple[str, None]
) -> None:
    pool = StatePool(BUILDING, burst, burst, "ok")
    stage, _, fake, _ = stage_for(project_tmp, same("C1", of=1), pool=pool, selection=wait())

    selection, record = await run(stage)

    assert record.keywords[0].outcome == PICKED and len(selection.picks) == 1
    assert len(pool.requests) == 4 and len(fake.calls) == 1


@pytest.mark.parametrize("burst", STATELESS_BURST)
async def test_a_keyword_that_never_waited_keeps_that_failure(
    project_tmp: Path, burst: tuple[str, None]
) -> None:
    pool = StatePool(burst, "ok")
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=wait())

    _, record = await run(stage)

    assert (record.keywords[0].outcome, record.keywords[0].detail) == (POOL_FAILED, burst[0])
    assert len(pool.requests) == 1


@pytest.mark.parametrize("burst", STATELESS_BURST)
async def test_the_burst_after_the_build_spends_the_same_budget(
    project_tmp: Path, burst: tuple[str, None]
) -> None:
    pool = StatePool(BUILDING, burst)
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=wait(catalogue_wait_seconds=0.3))

    _, record = await asyncio.wait_for(run(stage), 10.0)

    assert (record.keywords[0].outcome, record.keywords[0].detail) == (POOL_FAILED, burst[0])
    assert pool.requests[2:], "the burst answer was not asked again"
    assert pool.asked[-1] - pool.asked[0] <= stage._settings.catalogue_wait_seconds


async def test_the_caller_stops_at_its_budget_with_the_earlier_outcome(project_tmp: Path) -> None:
    pool = StatePool(BUILDING)
    stage, _, fake, _ = stage_for(
        project_tmp, pool=pool, selection=wait(catalogue_wait_seconds=0.3)
    )

    selection, record = await asyncio.wait_for(run(stage), 10.0)

    row = record.keywords[0]
    assert (row.outcome, row.detail) == (POOL_FAILED, "catalogue_unusable")
    assert selection.picks == {} and fake.calls == []
    assert len(pool.requests) >= 2
    # No request starts after the budget, which began before the first one.
    assert pool.asked[-1] - pool.asked[0] <= stage._settings.catalogue_wait_seconds


async def test_all_keywords_of_a_job_share_one_budget(project_tmp: Path) -> None:
    pool = StatePool(BUILDING)
    stage, _, _, _ = stage_for(
        project_tmp, pool=pool, selection=wait(catalogue_wait_seconds=0.3, pool_concurrency=1)
    )

    _, record = await asyncio.wait_for(run(stage, 4), 10.0)

    assert {row.outcome for row in record.keywords} == {POOL_FAILED}
    texts = [request.text for request in pool.requests]
    # The first keyword spends the budget; each later one asks once and does not wait again.
    assert texts.count("lantern 1") >= 2
    assert [texts.count(f"lantern {i}") for i in (2, 3, 4)] == [1, 1, 1]


@pytest.mark.parametrize(
    "final",
    [
        ("catalogue_unusable", "empty"),
        ("catalogue_unusable", "failed"),
        ("embedder_failed", "failed"),
        ("catalogue_unusable", "closed"),
    ],
)
@pytest.mark.parametrize("before", [0, 2])
async def test_a_state_that_cannot_become_usable_ends_at_once(
    project_tmp: Path, final: tuple[str, str], before: int
) -> None:
    pool = StatePool(*[BUILDING] * before, final, "ok")
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=wait())

    _, record = await run(stage)

    assert (record.keywords[0].outcome, record.keywords[0].detail) == (POOL_FAILED, final[0])
    assert len(pool.requests) == before + 1


async def test_an_earlier_service_without_a_state_keeps_the_pool_timeout(project_tmp: Path) -> None:
    pool = StatePool(("catalogue_unusable", None))
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=wait())

    _, record = await asyncio.wait_for(run(stage), 10.0)

    assert (record.keywords[0].outcome, record.keywords[0].detail) == (
        POOL_FAILED,
        "catalogue_unusable",
    )
    assert len(pool.requests) >= 2
    assert pool.asked[-1] - pool.asked[0] <= stage._settings.pool_timeout_seconds


async def test_an_unreadable_store_during_the_wait_does_not_end_it(project_tmp: Path) -> None:
    pool = StatePool(
        *[BUILDING] * 6, ("catalogue_unusable", None), ("catalogue_unusable", None), "ok",
        seconds=0.03,
    )  # fmt: skip
    stage, _, _, _ = stage_for(project_tmp, same("C1", of=1), pool=pool, selection=wait())

    _, record = await run(stage)

    assert record.keywords[0].outcome == PICKED and len(pool.requests) == 9


async def test_a_cancelled_job_stops_waiting_for_the_catalogue(project_tmp: Path) -> None:
    pool = StatePool(BUILDING)
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=wait())
    task = asyncio.create_task(run(stage))
    await until(lambda: len(pool.requests) >= 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    asked = len(pool.requests)
    await asyncio.sleep(0.05)
    assert len(pool.requests) == asked


@pytest.fixture(scope="module")
def waiting_stage(tmp_path_factory: pytest.TempPathFactory) -> ConceptSelectionStage:
    """One real stage for every example; only its pool client is replaced."""

    return stage_for(
        tmp_path_factory.mktemp("wait"),
        selection=wait(
            pool_timeout_seconds=60.0,
            pool_retry_interval_seconds=0.0001,
            catalogue_wait_seconds=120.0,
        ),
    )[0]


@given(
    steps=st.lists(
        st.sampled_from(
            [
                BUILDING,
                ("retrieval_busy", "building"),
                ("retrieval_timeout", "active"),
                ("catalogue_unusable", "not_built"),
                ("catalogue_unusable", "empty"),
                ("embedder_failed", "failed"),
                ("retrieval_timeout", None),
                ("retrieval_busy", None),
                "ok",
            ]
        ),
        min_size=1,
        max_size=8,
    )
)
def test_property_the_first_answer_that_is_not_pending_ends_the_wait(
    waiting_stage: ConceptSelectionStage, steps: list[Any]
) -> None:
    pending = {"building", "active", "not_built"}
    script = [*steps, ("catalogue_unusable", "empty")]
    # A busy or slow service without a state is asked again only by a keyword that waited.
    last = next(
        i
        for i, step in enumerate(script)
        if step == "ok" or (step[1] not in pending and not (i > 0 and step in STATELESS_BURST))
    )
    pool = StatePool(*script)
    waiting_stage._pool_client = lambda: pool  # type: ignore[assignment,return-value]

    async def ask() -> ConceptPoolResponse:
        deadline = asyncio.get_running_loop().time() + 60.0
        return await waiting_stage._ask_pool(request_of(), deadline)

    answer = asyncio.run(ask())

    assert len(pool.requests) == last + 1
    expected = (None, None) if script[last] == "ok" else script[last]
    assert (answer.failure, answer.catalogue_state) == expected


# Both sides over the real route and the real client.


@asynccontextmanager
async def served(
    project_tmp: Path, **changes: Any
) -> AsyncIterator[tuple[Harness, httpx.ASGITransport]]:
    """The pool service behind the real app and identity middleware, inside this process."""

    async with closing(project_tmp, **changes) as env:
        app = create_knowledge_app(
            store=api_fixture._store(project_tmp, project_tmp),
            import_limits=api_fixture._import_limits(),
            api_settings=api_fixture._api_settings(
                enable_index=True,
                enable_retrieval=True,
                enable_bundles=True,
                max_request_bytes=4_096,
                max_response_bytes=65_536,
            ),
            public_runtime=api_fixture._public_runtime(production_enabled=True),
            record_scan_limit=17,
            authorizer=api_fixture.FixedAuthorizer(GatewayPrincipal("curator-7")),
            production_service=RecordingProduction([]),  # type: ignore[arg-type]
            concept_pool_service=env.service,
        )
        wrapped = KnowledgeServiceIdentityMiddleware(
            service_app=app,
            curator_app=app,
            expected_authorization=f"Bearer {KEY}".encode("ascii"),
            principal_id=SERVICE_PRINCIPAL_ID,
            scopes=(SCOPE_CONCEPTS_POOL,),
        )
        yield env, httpx.ASGITransport(app=wrapped)


def client_factory(transport: httpx.AsyncBaseTransport, pool_seconds: float) -> Any:
    return lambda: KnowledgeConceptPoolClient(
        base_url="http://127.0.0.1",
        authorization=HEADERS["Authorization"].encode("ascii"),
        ca_bundle=None,
        connect_timeout_seconds=1.0,
        pool_seconds=pool_seconds,
        max_response_bytes=65_536,
        transport=transport,
    )


async def health_of(transport: httpx.ASGITransport) -> Any:
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        answer = await client.get("/health", headers=HEADERS)
    assert answer.status_code == 200
    return answer.json()["concept_pool_catalogue"]


async def test_a_job_sent_during_a_cold_build_keeps_its_references(project_tmp: Path) -> None:
    async with served(project_tmp, pool_seconds=0.2, max_queue_requests=0) as (env, transport):
        gate = asyncio.Event()

        async def fail_once_then_block(call: int) -> None:
            if call == 1:
                raise RuntimeError("the first attempt fails")
            await gate.wait()

        env.embedder.on_documents = fail_once_then_block
        await env.service.start()
        stage, _, _, _ = stage_for(
            project_tmp,
            *[same("C1", of=1)] * 3,
            pool=client_factory(transport, 2.0),
            selection=wait(
                pool_timeout_seconds=2.0, catalogue_wait_seconds=20.0, pool_concurrency=3
            ),
        )
        job = asyncio.create_task(run(stage, [keyword(i, PHO) for i in (1, 2, 3)]))
        # Several whole pool deadlines pass while the catalogue is still being built.
        await asyncio.sleep(0.7)
        during = await health_of(transport)
        assert not job.done()
        gate.set()
        selection, record = await asyncio.wait_for(job, 20.0)
        after = await health_of(transport)
        counters = (env.service._running, env.service._waiting)
    assert during == {"state": "building", "last_build_failure": "embedder_batch_failed"}
    assert after == {"state": "active", "last_build_failure": "embedder_batch_failed"}
    assert [row.outcome for row in record.keywords] == [PICKED] * 3
    assert len(selection.picks) == 3 and counters == (0, 0)


async def test_a_failed_catalogue_ends_the_job_at_once_over_the_route(project_tmp: Path) -> None:
    async with served(project_tmp, catalogue_build_retries=0) as (env, transport):
        env.embedder.on_documents = failing_on(1)
        await env.ready()
        stage, _, _, _ = stage_for(
            project_tmp,
            pool=client_factory(transport, 2.0),
            selection=wait(pool_timeout_seconds=2.0, catalogue_wait_seconds=600.0),
        )
        _, record = await asyncio.wait_for(run(stage, [keyword(1, PHO)]), 10.0)
        status = await health_of(transport)
    assert (record.keywords[0].outcome, record.keywords[0].detail) == (
        POOL_FAILED,
        "embedder_failed",
    )
    assert status == {"state": "failed", "last_build_failure": "embedder_batch_failed"}


async def test_a_service_that_goes_away_during_the_wait_is_named(project_tmp: Path) -> None:
    pool = StatePool(BUILDING)
    stage, _, _, _ = stage_for(project_tmp, pool=pool, selection=wait())
    job = asyncio.create_task(run(stage))
    await until(lambda: len(pool.requests) >= 2)
    pool.steps, pool.error = ("ok",), "knowledge_transport_failed"

    _, record = await asyncio.wait_for(job, 10.0)

    row = record.keywords[0]
    assert (row.outcome, row.detail) == (POOL_UNAVAILABLE, "knowledge_transport_failed")


@given(
    actions=st.lists(
        st.sampled_from(["ask", "ask", "cancel", "move", "fail", "release", "expire", "tick"]),
        min_size=1,
        max_size=14,
    )
)
def test_property_no_interleaving_loses_a_slot_or_hides_the_build(
    tmp_path_factory: pytest.TempPathFactory, actions: list[str]
) -> None:
    async def scenario() -> None:
        env = Harness(
            tmp_path_factory.getbasetemp(),
            pool_seconds=0.03,
            catalogue_build_retries=1,
            max_concurrent_requests=1,
            max_queue_requests=1,
        )
        env.embedder.batch_size = 1
        gate, broken = asyncio.Event(), False

        async def batch(_call: int) -> None:
            await gate.wait()
            if broken:
                raise RuntimeError("scripted")

        async def ask(job: str) -> tuple[bool, ConceptPoolResponse]:
            warm = env.service._active is not None
            return warm, await env.pool(PHO, job=job)

        env.embedder.on_documents = batch
        tasks: list[asyncio.Task[tuple[bool, ConceptPoolResponse]]] = []
        try:
            for index, action in enumerate(actions):
                if action == "ask":
                    tasks.append(asyncio.create_task(ask(f"job-{index}")))
                elif action == "cancel" and tasks:
                    tasks[-1].cancel()
                elif action == "move":
                    env.generation += 1
                elif action == "fail":
                    broken = True
                elif action == "release":
                    broken = False
                    gate.set()
                elif action == "expire":
                    await asyncio.sleep(0.035)
                await asyncio.sleep(0)
            answers = await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5.0)
            assert (env.service._running, env.service._waiting) == (0, 0)
            for item in answers:
                if isinstance(item, asyncio.CancelledError):
                    continue
                assert isinstance(item, tuple)
                warm, answer = item
                # A request that began without a catalogue never blames the retrieval alone; one
                # that began with it may simply have been slow on this machine.
                if answer.failure == "retrieval_timeout" and not warm:
                    assert answer.catalogue_state == "active"
            broken = False
            gate.set()
            env.skipped += 30.0
            await env.settle()
            async with asyncio.timeout(5.0):
                while (await env.pool(PHO)).status != "ok":
                    env.skipped += 30.0
        finally:
            await asyncio.wait_for(env.service.close(), 5.0)

    asyncio.run(scenario())
