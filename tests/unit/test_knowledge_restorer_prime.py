"""KNOWPRIME (R-206, R-261): the cold first request to the knowledge host.

Three behaviours: the start-up self-test of the diacritics restorer, the caller limit that must
outlast the service limit, and a model load whose caller left. Every model, factory and allocator
reading is a labelled test double; the host GPU lease, the pool, the app lifespan and the
committed profiles are real. Nothing here is live inference.

Invariant (fail closed): a host lease goes back only when no load thread of the member runs and no
backend of it is open; the host becomes ready only when priming is off or one load, one generation
and one unload all succeeded.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import resources
from image_correction.concept_model_pool import (
    ConceptModelPool,
    ConceptModelPoolError,
    ConceptModelPoolSettings,
    PoolEvent,
    load_concept_model_pool,
)
from image_correction.concept_pool_loaders import load_pool_profiles, pool_loaders
from image_correction.concept_pool_service import (
    ConceptPoolService,
    RestorerPrimingError,
    pool_profile_digest,
)
from image_correction.config import KnowledgeConceptPoolSettings, RuntimeSettings
from image_correction.gpu_lease import GpuLeaseTimeoutError, gpu_lease_manager_from_settings
from image_correction.knowledge_server import ConceptBackendFactories
from image_correction.paths import ProjectPaths
from image_correction.pool_member_resources import load_member_in_thread
from image_correction.service_drain import StartupInterruptedError
from tests.unit import test_diacritics_restoration as restorer_doubles
from tests.unit import test_knowledge_concept_pool_composition as composition_doubles
from tests.unit import test_qwen_reranker_backend as reranker_doubles
from tests.unit.test_concept_model_pool import _cpu_block
from tests.unit.test_concept_pool_loaders import POOL, ROOT, with_timeouts
from tests.unit.test_concept_pool_owned_load import run_checked
from tests.unit.test_demo_overlay_655 import _flow
from tests.unit.test_pool_member_resources import paths as pool_paths
from tests.unit.test_pool_member_resources import pool_block

__all__ = ["pool_paths"]

test_owned_windows_acl = composition_doubles.test_owned_windows_acl

# Test-only bound that stops a hang; no passing test comes near it.
HANG_SECONDS = 30.0


class ThreadBackend:
    """Labelled double: an open model; ``aclose`` may fail a set number of times."""

    def __init__(self, loads: ThreadLoads) -> None:
        self.loads = loads

    async def restore(self, prompts: Any) -> list[Any]:
        self.loads.prompts.append(tuple(prompts))
        if self.loads.restore_error is not None:
            raise self.loads.restore_error
        return [SimpleNamespace(status=self.loads.status, text="x") for _ in prompts]

    async def aclose(self) -> None:
        if self.loads.close_failures:
            self.loads.close_failures -= 1
            raise RuntimeError("close exploded")
        with self.loads.lock:
            self.loads.open -= 1
            self.loads.closes += 1


class ThreadLoads:
    """Labelled double of a member factory whose load blocks in a thread until ``gate`` is set.

    ``resident`` counts a running load and an open backend, as the GPU would hold them.
    """

    def __init__(self, *, open_gate: bool = False) -> None:
        self.lock = threading.Lock()
        self.entered = threading.Event()
        self.gate = threading.Event()
        if open_gate:
            self.gate.set()
        self.started = self.running = self.open = self.closes = self.peak = 0
        self.load_error: Exception | None = None
        self.restore_error: Exception | None = None
        self.close_failures = 0
        self.status = "restored"
        self.prompts: list[tuple[str, ...]] = []

    @property
    def resident(self) -> int:
        with self.lock:
            return self.running + self.open

    def _load(self) -> ThreadBackend:
        with self.lock:
            self.started += 1
            self.running += 1
            self.peak = max(self.peak, self.running + self.open)
        self.entered.set()
        released = self.gate.wait(HANG_SECONDS)
        with self.lock:
            self.running -= 1
            if not released or self.load_error is not None:
                raise self.load_error or RuntimeError("the gate was never opened")
            self.open += 1
        return ThreadBackend(self)

    async def __call__(self, _settings: Any = None, *, device_id: str = "cuda:0") -> ThreadBackend:
        return await load_member_in_thread(self._load, close=ThreadBackend.aclose)


async def until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(HANG_SECONDS):
        while not condition():
            await asyncio.sleep(0.005)


async def entered(loads: ThreadLoads) -> None:
    assert await asyncio.to_thread(loads.entered.wait, HANG_SECONDS)


def gpu_pool(
    root: ProjectPaths, loads: ThreadLoads, *, teardown: float | None = None
) -> tuple[ConceptModelPool, Any]:
    """An on-demand GPU pool over the real host lease, and a peer that asks for the same GPU."""

    block = pool_block()
    if teardown is not None:
        block["teardown_seconds"] = teardown
    settings_ = ConceptModelPoolSettings.model_validate(block)
    peer = gpu_lease_manager_from_settings(root, settings_.gpu_sharing, label="peer")
    assert peer is not None
    pool = ConceptModelPool(
        settings_, root, {"restorer": loads}, allocator_probe=lambda _index: loads.resident
    )
    return pool, peer


def gpu_is_free(peer: Any) -> bool:
    try:
        peer.acquire((0,)).release()
    except GpuLeaseTimeoutError:
        return False
    return True


async def borrow(pool: ConceptModelPool) -> None:
    async with pool.use("restorer"):
        pass


# --- behaviour 3: a load whose caller left ---------------------------------------------------


@pytest.mark.parametrize("how", ["cancelled", "timed_out"])
def test_a_caller_that_leaves_a_load_does_not_wait_and_leaves_no_model(
    pool_paths: ProjectPaths, how: str
) -> None:
    loads = ThreadLoads()

    async def scenario() -> None:
        pool, peer = gpu_pool(pool_paths, loads)
        caller = asyncio.create_task(borrow(pool))
        await entered(loads)
        if how == "cancelled":
            caller.cancel()
            with pytest.raises(asyncio.CancelledError):
                await caller
        else:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(caller, 0.01)
        # The caller is gone while the thread still loads: the member keeps its host lease.
        assert loads.running == 1
        assert not gpu_is_free(peer)
        reading = pool.lifecycle()
        assert reading.loading and not reading.stranded and not reading.released
        loads.gate.set()
        await until(lambda: not pool._on_demand)
        assert (loads.started, loads.closes, loads.resident) == (1, 1, 0)
        assert pool._held == {} and gpu_is_free(peer)
        await pool.aclose()
        assert pool.lifecycle().released

    run_checked(scenario)


def test_a_caller_that_leaves_in_the_tick_its_load_finished_returns_the_lease(
    pool_paths: ProjectPaths,
) -> None:
    loads = ThreadLoads()

    async def scenario() -> None:
        pool, peer = gpu_pool(pool_paths, loads)
        caller = asyncio.create_task(borrow(pool))
        await entered(loads)
        (load,) = pool._on_demand
        load.add_done_callback(lambda _: caller.cancel())
        loads.gate.set()
        with pytest.raises(asyncio.CancelledError):
            await caller
        assert load.exception() is None
        assert (loads.started, loads.closes, loads.resident) == (1, 1, 0)
        assert gpu_is_free(peer)
        await pool.aclose()

    run_checked(scenario)


@pytest.mark.parametrize(
    ("stop_ended", "message"),
    [(True, "was closed before it was used"), (False, "was closed while it was in use")],
    ids=["closed", "closing"],
)
def test_a_pool_that_closes_as_a_load_ends_refuses_the_caller_by_name(
    pool_paths: ProjectPaths,
    monkeypatch: pytest.MonkeyPatch,
    stop_ended: bool,
    message: str,
) -> None:
    loads = ThreadLoads(open_gate=True)

    async def scenario() -> None:
        pool, peer = gpu_pool(pool_paths, loads)
        closing_backend, let_close = asyncio.Event(), asyncio.Event()
        original_close, original_lease = ThreadBackend.aclose, pool._lease
        closers: list[asyncio.Task[None]] = []

        async def held_close(backend: ThreadBackend) -> None:
            closing_backend.set()
            await let_close.wait()
            await original_close(backend)

        async def lease_then_close(name: str) -> Any:
            # The pool closes after the load ended and before the caller takes the backend.
            lease = await original_lease(name)
            closers.append(asyncio.create_task(pool.aclose()))
            await closing_backend.wait()
            if stop_ended:
                let_close.set()
                await closers[0]
            return lease

        monkeypatch.setattr(ThreadBackend, "aclose", held_close)
        monkeypatch.setattr(pool, "_lease", lease_then_close)
        with pytest.raises(ConceptModelPoolError, match=message):
            await borrow(pool)
        let_close.set()
        await closers[0]
        assert (loads.started, loads.closes, loads.resident) == (1, 1, 0)
        assert pool.lifecycle().released and gpu_is_free(peer)

    run_checked(scenario)


def test_the_next_caller_loads_after_the_abandoned_load_ended_never_beside_it(
    pool_paths: ProjectPaths,
) -> None:
    loads = ThreadLoads()

    async def scenario() -> None:
        pool, _ = gpu_pool(pool_paths, loads)
        first = asyncio.create_task(borrow(pool))
        await entered(loads)
        second = asyncio.create_task(borrow(pool))
        await asyncio.sleep(0)
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        await asyncio.sleep(0.05)
        assert loads.started == 1 and not second.done()
        loads.gate.set()
        await second
        assert (loads.started, loads.closes, loads.resident, loads.peak) == (2, 2, 0, 1)
        await pool.aclose()

    run_checked(scenario)


def test_a_caller_that_leaves_while_the_gpu_is_busy_starts_no_load(
    pool_paths: ProjectPaths,
) -> None:
    loads = ThreadLoads(open_gate=True)

    async def scenario() -> None:
        pool, peer = gpu_pool(pool_paths, loads)
        held = peer.acquire((0,))
        try:
            with pytest.raises(TimeoutError):
                async with asyncio.timeout(0.05):
                    await borrow(pool)
            await until(lambda: not pool._on_demand)
        finally:
            held.release()
        assert loads.started == 0 and pool._held == {} and gpu_is_free(peer)
        await pool.aclose()

    run_checked(scenario)


def test_an_abandoned_load_that_fails_frees_the_gpu_and_logs_no_stray_error(
    pool_paths: ProjectPaths,
) -> None:
    loads = ThreadLoads()
    loads.load_error = RuntimeError("weights missing")

    async def scenario() -> None:
        pool, peer = gpu_pool(pool_paths, loads)
        caller = asyncio.create_task(borrow(pool))
        await entered(loads)
        caller.cancel()
        await asyncio.gather(caller, return_exceptions=True)
        loads.gate.set()
        await until(lambda: not pool._on_demand)
        assert loads.resident == 0 and gpu_is_free(peer)
        await pool.aclose()

    run_checked(scenario)


def test_an_abandoned_backend_that_does_not_close_keeps_the_lease(
    pool_paths: ProjectPaths,
) -> None:
    loads = ThreadLoads()
    loads.close_failures = 1

    async def scenario() -> None:
        pool, peer = gpu_pool(pool_paths, loads)
        caller = asyncio.create_task(borrow(pool))
        await entered(loads)
        caller.cancel()
        await asyncio.gather(caller, return_exceptions=True)
        loads.gate.set()
        await until(lambda: not pool._on_demand)
        # The allocator still counts the model: no peer is admitted and the host reads as failed.
        assert loads.open == 1 and not gpu_is_free(peer)
        reading = pool.lifecycle()
        assert reading.stranded and reading.fault_code == "gpu_lease_stranded"
        assert pool.events == (
            PoolEvent("load_failed", "restorer", "restorer", "ResourceLifecycleError"),
        )
        with loads.lock:
            loads.open = 0  # test-only: the memory is gone, so the retry may prove it
        await pool.aclose()
        assert gpu_is_free(peer)

    run_checked(scenario)


def test_closing_the_pool_waits_for_an_abandoned_load(pool_paths: ProjectPaths) -> None:
    loads = ThreadLoads()

    async def scenario() -> None:
        pool, peer = gpu_pool(pool_paths, loads)
        caller = asyncio.create_task(borrow(pool))
        await entered(loads)
        caller.cancel()
        await asyncio.gather(caller, return_exceptions=True)
        closing = asyncio.create_task(pool.aclose())
        await asyncio.sleep(0.05)
        assert not closing.done()
        loads.gate.set()
        await closing
        assert (loads.closes, loads.resident) == (1, 0)
        assert pool.lifecycle().released and gpu_is_free(peer)
        with pytest.raises(ConceptModelPoolError, match="closed"):
            await borrow(pool)

    run_checked(scenario)


def test_closing_the_pool_reports_a_load_that_outlasts_the_teardown_and_keeps_its_lease(
    pool_paths: ProjectPaths,
) -> None:
    loads = ThreadLoads()

    async def scenario() -> None:
        pool, peer = gpu_pool(pool_paths, loads, teardown=0.05)
        waiting = asyncio.create_task(borrow(pool))
        await entered(loads)
        with pytest.raises(ConceptModelPoolError, match=r"'restorer'.*teardown_seconds"):
            await pool.aclose()
        assert not pool.lifecycle().released and not gpu_is_free(peer)
        loads.gate.set()
        # A caller still waiting gets a named pool error, not a cancellation it did not ask for.
        with pytest.raises(ConceptModelPoolError, match="load was cancelled"):
            await waiting
        await pool.aclose()
        assert loads.resident == 0 and pool.lifecycle().released and gpu_is_free(peer)

    run_checked(scenario)


def test_a_load_that_outlasts_its_profile_timeout_is_joined_and_closed() -> None:
    pool, _ = load_concept_model_pool(ROOT, POOL)
    committed = load_pool_profiles(ROOT, pool, documents_per_call=75, max_prompt_characters=2000)
    loads = ThreadLoads()
    loaders = pool_loaders(
        with_timeouts(committed, load=0.05, close=1.0),
        restorer_factory=loads,
        reranker_factory=loads,
        initialize_precision=lambda _: None,
    )

    async def scenario() -> None:
        for number, name in enumerate(("restorer", "reranker"), start=1):
            loads.gate.clear()
            loads.entered.clear()
            load = asyncio.ensure_future(loaders[name]())
            await entered(loads)
            await asyncio.sleep(0.1)
            assert not load.done()  # the thread still runs, so the failure is not reported yet
            loads.gate.set()
            with pytest.raises(TimeoutError):
                await load
            assert (loads.closes, loads.resident) == (number, 0)

    run_checked(scenario)


@pytest.mark.parametrize("member", ["restorer", "reranker"])
def test_the_real_factories_close_the_backend_of_a_cancelled_load(
    member: str, project_tmp: Path
) -> None:
    """The real ``_load`` of each member over labelled library doubles held at the import step."""

    doubles: Any = restorer_doubles if member == "restorer" else reranker_doubles
    entered_, gate, released = threading.Event(), threading.Event(), []

    def libraries() -> Any:
        entered_.set()
        assert gate.wait(HANG_SECONDS)
        return doubles._libraries()

    factory = doubles._factory(
        project_tmp,
        library_loader=libraries,
        host_memory_releaser=lambda: released.append(member),
    )

    async def scenario() -> None:
        load = asyncio.create_task(factory(doubles.cpu_settings(), device_id="cpu"))
        assert await asyncio.to_thread(entered_.wait, HANG_SECONDS)
        load.cancel()
        await asyncio.sleep(0.05)
        assert not load.done() and released == []
        gate.set()
        with pytest.raises(asyncio.CancelledError):
            await load
        assert released == [member]

    with doubles.configured_cudnn(doubles.torch, False):
        run_checked(scenario)


@settings(max_examples=25, deadline=None)
@given(
    leave_after=st.lists(st.integers(min_value=0, max_value=12), min_size=1, max_size=4),
    open_after=st.integers(min_value=0, max_value=12),
)
def test_property_no_order_of_leaving_callers_leaves_or_doubles_a_model(
    leave_after: list[int], open_after: int
) -> None:
    loads = ThreadLoads()

    async def scenario() -> None:
        pool = ConceptModelPool(
            ConceptModelPoolSettings.model_validate(_cpu_block()), None, {"restorer": loads}
        )
        callers = [asyncio.create_task(borrow(pool)) for _ in leave_after]
        for tick in range(13):
            if tick == open_after:
                loads.gate.set()
            for caller, when in zip(callers, leave_after, strict=True):
                if when == tick:
                    caller.cancel()
            await asyncio.sleep(0)
        await asyncio.gather(*callers, return_exceptions=True)
        await until(lambda: not pool._on_demand)
        assert loads.resident == 0 and loads.peak <= 1
        assert loads.closes == loads.started
        await pool.aclose()
        assert pool.lifecycle().released

    run_checked(scenario)


# --- behaviour 1: the start-up self-test -----------------------------------------------------


@pytest.fixture
def precision(monkeypatch: pytest.MonkeyPatch) -> list[tuple[bool, ...]]:
    """Labelled double: the process-wide Torch precision baseline is recorded, never set."""

    seen: list[tuple[bool, ...]] = []
    monkeypatch.setattr(
        resources,
        "initialize_owned_torch_precision",
        lambda policies, _entrypoint: seen.append(policies),
    )
    return seen


def compose(project_root: Path, project_tmp: Path, loads: ThreadLoads, **block: Any) -> Any:
    root = composition_doubles._owned_root_with_configs(project_root, project_tmp)
    return composition_doubles._compose(
        composition_doubles._payload(project_root, root, **block),
        root,
        managed_embedding_backend_factory=composition_doubles._never_loaded,
        concept_backend_factories=ConceptBackendFactories(
            restorer=loads, reranker=composition_doubles._concept_backend
        ),
    )


@pytest.mark.usefixtures("precision")
@pytest.mark.parametrize("retrieval", [False, True], ids=["own_pool", "shared_pool"])
@pytest.mark.parametrize("status", ["restored", "unchanged"])
def test_priming_loads_answers_and_unloads_before_the_host_is_ready(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    retrieval: bool,
) -> None:
    loads = ThreadLoads(open_gate=True)
    loads.status = status
    at_start: list[tuple[int, int]] = []
    original = ConceptPoolService.start

    async def start(self: ConceptPoolService) -> None:
        # The catalogue build asks the embedding host for the GPU: priming must be over by then.
        at_start.append((loads.closes, loads.resident))
        await original(self)

    monkeypatch.setattr(ConceptPoolService, "start", start)
    app = compose(
        project_root,
        project_tmp,
        loads,
        retrieval=retrieval,
        restorer_priming_timeout_seconds=30.0,
    ).app
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert at_start == [(1, 0)]
        assert (loads.started, loads.closes, loads.resident) == (1, 1, 0)
        assert loads.prompts == [("x",)]


@pytest.mark.usefixtures("precision")
def test_a_null_priming_value_loads_nothing_at_start(project_root: Path, project_tmp: Path) -> None:
    loads = ThreadLoads(open_gate=True)
    app = compose(project_root, project_tmp, loads).app
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    assert loads.started == 0


@pytest.mark.usefixtures("precision")
@pytest.mark.parametrize(
    ("defect", "code"),
    [
        ({"load_error": RuntimeError("weights missing")}, "restorer_priming_failed"),
        ({"restore_error": RuntimeError("inference")}, "restorer_priming_failed"),
        ({"close_failures": 1}, "restorer_priming_failed"),
        ({"status": "incomplete"}, "restorer_priming_unanswered"),
        ({"status": "integrity_failed"}, "restorer_priming_unanswered"),
        ({"status": "not_eligible"}, "restorer_priming_unanswered"),
        ({"status": "over_limit"}, "restorer_priming_unanswered"),
    ],
    ids=lambda value: str(value) if isinstance(value, str) else next(iter(value)),
)
def test_a_priming_failure_fails_the_start_by_name(
    project_root: Path,
    project_tmp: Path,
    caplog: pytest.LogCaptureFixture,
    defect: dict[str, Any],
    code: str,
) -> None:
    loads = ThreadLoads(open_gate=True)
    for name, value in defect.items():
        setattr(loads, name, value)
    app = compose(project_root, project_tmp, loads, restorer_priming_timeout_seconds=30.0).app
    served: list[bool] = []
    with (
        caplog.at_level(logging.ERROR),
        pytest.raises(RestorerPrimingError) as raised,
        TestClient(app),
    ):
        served.append(True)
    assert served == [] and raised.value.code == code and code in str(raised.value)
    assert f"knowledge start-up self-test failed ({code})" in caplog.text
    assert loads.resident == 0


@pytest.mark.usefixtures("precision")
def test_a_priming_deadline_overrun_fails_the_start_and_leaves_no_model(
    project_root: Path, project_tmp: Path
) -> None:
    loads = ThreadLoads()
    app = compose(project_root, project_tmp, loads, restorer_priming_timeout_seconds=0.1).app
    # The load thread ends 1 s later, well inside the pool's 10 s teardown bound.
    release = threading.Timer(1.0, loads.gate.set)
    release.start()
    try:
        with pytest.raises(RestorerPrimingError) as raised, TestClient(app):
            raise AssertionError("the listener must not start")
    finally:
        loads.gate.set()
        release.join()
    assert raised.value.code == "restorer_priming_timeout"
    assert loads.resident == 0 and loads.started == loads.closes


@pytest.mark.usefixtures("precision")
def test_a_stop_request_during_priming_aborts_the_start(
    project_root: Path, project_tmp: Path
) -> None:
    loads = ThreadLoads()
    composition = compose(project_root, project_tmp, loads, restorer_priming_timeout_seconds=120.0)
    outcome: dict[str, Any] = {}

    def serve() -> None:
        try:
            with TestClient(composition.app):
                outcome["listener"] = True
        except BaseException as error:  # the start-up abort is the result under test
            outcome["error"] = error

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert loads.entered.wait(HANG_SECONDS)
    composition.drain.request("sigterm")
    # The shutdown owns the running load: it cannot finish before the thread does.
    thread.join(0.5)
    assert thread.is_alive()
    loads.gate.set()
    thread.join(HANG_SECONDS)
    assert not thread.is_alive()
    assert isinstance(outcome["error"], StartupInterruptedError) and "listener" not in outcome
    assert loads.prompts == [] and loads.resident == 0
    assert composition.drain.state == "closed"


async def test_priming_is_refused_on_a_service_without_the_value(project_tmp: Path) -> None:
    from tests.unit.test_concept_pool_service import Harness

    harness = Harness(project_tmp)
    with pytest.raises(ValueError, match="not configured"):
        await harness.service.prime()
    assert harness.lender.events == []


def _pool_settings(project_root: Path, **changes: Any) -> KnowledgeConceptPoolSettings:
    return KnowledgeConceptPoolSettings.model_validate(
        composition_doubles._block(project_root, **changes)
    )


def test_an_off_priming_value_keeps_the_served_profile_digest(project_root: Path) -> None:
    raw = composition_doubles._block(project_root)
    assert raw.pop("restorer_priming_timeout_seconds") is None
    # The digest as it was computed before the key existed (81e4df0b), over the same values.
    before = hashlib.sha256(
        json.dumps(
            {"settings": raw, "extra": ["a", "b"]}, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()

    assert pool_profile_digest(_pool_settings(project_root), "a", "b") == before
    primed = _pool_settings(project_root, restorer_priming_timeout_seconds=30.0)
    assert pool_profile_digest(primed, "a", "b") != before


# --- behaviour 2: the caller limit must outlast the service limit ------------------------------

FLOWS = ("r3-gen-8gb", "r3-gen-8gb-correction")


def _caller(document: dict[str, Any], flow: str) -> dict[str, Any]:
    """The concept-pool caller block of the flow and the client that names its listener."""

    if flow == "r3-gen-8gb":
        block: dict[str, Any] = document["generation_pipeline"]["retrieval"]
        return {"selection": block["concept_selection"], "client": block["knowledge"]}
    block = document["correction"]["references"]
    return {"selection": block["catalogue"]["selection"], "client": block["knowledge"]}


@pytest.fixture(scope="module")
def flow_documents() -> dict[str, dict[str, Any]]:
    return {name: _flow(name) for name in FLOWS}


@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize("caller", [100.0, 65.0], ids=["equal", "shorter"])
def test_a_caller_limit_that_cannot_outlast_the_service_is_refused_by_name(
    flow_documents: dict[str, dict[str, Any]], flow: str, caller: float
) -> None:
    document = copy.deepcopy(flow_documents[flow])
    assert document["knowledge"]["concept_pool"]["pool_seconds"] == 100.0
    _caller(document, flow)["selection"]["pool_timeout_seconds"] = caller

    with pytest.raises(
        ValueError,
        match=rf"pool_timeout_seconds \({caller}\) must be greater than "
        r"knowledge\.concept_pool\.pool_seconds \(100\.0\)",
    ):
        RuntimeSettings.model_validate(document)


@pytest.mark.parametrize("flow", FLOWS)
def test_any_longer_caller_limit_loads_and_the_committed_flows_do(
    flow_documents: dict[str, dict[str, Any]], flow: str
) -> None:
    document = copy.deepcopy(flow_documents[flow])
    RuntimeSettings.model_validate(document)
    # No margin is imposed: one tenth of a second more than the service is the profile's choice.
    _caller(document, flow)["selection"]["pool_timeout_seconds"] = 100.1
    RuntimeSettings.model_validate(document)


def test_a_caller_of_another_listener_is_not_compared(
    flow_documents: dict[str, dict[str, Any]],
) -> None:
    # The other host's limit is not in this profile, so there is nothing to compare with.
    document = copy.deepcopy(flow_documents["r3-gen-8gb"])
    caller = _caller(document, "r3-gen-8gb")
    caller["selection"]["pool_timeout_seconds"] = 65.0
    caller["client"]["base_url"] = "http://127.0.0.1:18092"
    # One key file serves one listener, so the other host's key is another file.
    caller["client"]["api_key_file"] = ".secrets/other-knowledge-generation.api-key"
    RuntimeSettings.model_validate(document)


@given(
    caller=st.floats(min_value=1e-3, max_value=1e6),
    server=st.floats(min_value=1e-3, max_value=1e6),
)
def test_property_the_order_is_refused_exactly_when_the_caller_does_not_outlast(
    caller: float, server: float
) -> None:
    pool = SimpleNamespace(pool_seconds=server, catalogue_build_seconds=1.0)
    profile: Any = SimpleNamespace(knowledge=SimpleNamespace(concept_pool=pool))
    selection: Any = SimpleNamespace(pool_timeout_seconds=caller, catalogue_wait_seconds=1.0)

    def check() -> None:
        RuntimeSettings._require_pool_deadline_order(profile, "generation", selection)

    if caller > server:
        check()
    else:
        with pytest.raises(ValueError, match="must be greater than"):
            check()
    profile.knowledge.concept_pool = None
    check()
