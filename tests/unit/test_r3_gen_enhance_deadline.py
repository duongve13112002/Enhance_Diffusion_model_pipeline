"""R3-GEN-ENHANCE-DEADLINE (decision 250b): the enhancement stage deadline and its overrun path.

Root cause pinned here with labelled doubles (no GPU, model or network): the enhancer's own
window ``vlm.enhancement.timeout_seconds`` covered the GPU wait, the cold model load and both
VLM calls together (and overrode ``vision.startup_timeout_seconds``), a startup deadline was
classified as a server defect, an enhancer timeout added no cap, a stage overrun dropped the
references, and a FIFO heavy slot queued the enhancer behind a generation. The tests cover the
static budget validator, the supervisor and enhancer telemetry, the overrun path (original
prompt, references kept, job capped) and the priority gate. Pre-mortem rows A1-A13 are mapped
in tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import math
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.generation_pipeline as pipeline_module
from image_correction.config import RuntimeSettings, UniqueKeySafeLoader, load_runtime_settings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    CAP_ENHANCEMENT_TIMEOUT,
    PromptOutcome,
    StageFailureError,
)
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.prompt_enhancement import (
    _LOCAL_MODEL_FAILURE_REASONS,
    ENHANCEMENT_OVERRUN_REASONS,
    ENHANCEMENT_TIMING_SINK,
    ENHANCER_SHUTDOWN_TIMEOUT,
    ENHANCER_STARTUP_TIMEOUT,
    LEDGER_STAGE,
    REWRITE_STAGE,
    EnhancementResult,
    _finite_seconds,
)
from image_correction.qwen_client import QwenClientError
from image_correction.qwen_service import (
    SHARED_STARTUP_BUDGET,
    STARTUP_TIMING,
    QwenServerSupervisor,
    QwenServiceError,
)
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import ScriptedStages, pipeline_settings
from tests.unit.test_generation_enhancement import (
    COLLAR_ITEMS,
    COLLAR_TEXT,
    GenHarness,
    collar_script,
)
from tests.unit.test_generation_pipeline_attempt2 import with_deadlines
from tests.unit.test_generation_pipeline_failures import dated, finished, retrieval_setup, until
from tests.unit.test_generation_pipeline_runtime import (
    FakeEnhancer,
    context,
    references_and_images,
    stages,
    tags_plan,
)
from tests.unit.test_prompt_enhancement_modes import enhancement_settings, reply, rewrite
from tests.unit.test_qwen_service import (
    FakeProcess,
    project_paths,
    service_config,
)

ROOT = Path(__file__).resolve().parents[2]
State = GenerationJobState
PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/qwen-image-2-1.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
)


def test_import_origin_is_this_worktree() -> None:
    import image_correction

    assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")


# --- Q2: the deadline is static and derived from validated configuration -------------------


def dev_payload() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.load(
        (ROOT / "configs/dev.yaml").read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader
    )
    return raw


def vlm_payload(**updates: Any) -> dict[str, Any]:
    """Dev with the generation enhancement on the VLM and the given ``vlm.enhancement`` keys."""

    raw = dev_payload()
    raw["generation_pipeline"]["enhancement"]["mode"] = "vlm"
    raw["vlm"]["enhancement"].update(updates)
    return raw


@pytest.mark.parametrize("name", PROFILES)
def test_committed_profiles_declare_the_static_budget_and_it_fits(name: str) -> None:
    settings_ = load_runtime_settings(name, ROOT).settings
    assert settings_.vlm is not None and settings_.generation_pipeline is not None
    enhancement = settings_.vlm.enhancement
    assert enhancement.deadline_margin_seconds == 30.0
    assert enhancement.timeout_seconds == 300.0
    # The enhancer window, the teardown reserve and the margin all sit inside the stage.
    assert settings_.generation_pipeline.deadlines.enhancement_seconds >= 325


def test_the_committed_dev_budget_arithmetic_is_the_documented_one() -> None:
    raw = dev_payload()
    startup = raw["vision"]["startup_timeout_seconds"]
    enhancement = raw["vlm"]["enhancement"]
    calls = enhancement["calls_per_request"] + enhancement["verification_calls_per_request"]
    required = startup + calls * enhancement["call_timeout_seconds"] + 30.0
    assert required == 270.0 <= enhancement["timeout_seconds"] == 300.0
    assert (
        enhancement["timeout_seconds"] + raw["requirement_planner"]["cleanup_timeout_seconds"]
        <= (raw["generation_pipeline"]["deadlines"]["enhancement_seconds"])
    )


def test_a_non_default_margin_and_budget_are_accepted_and_enter_the_dump() -> None:
    resolved = RuntimeSettings.model_validate(
        vlm_payload(deadline_margin_seconds=45.0, timeout_seconds=320.0)
    )
    assert resolved.vlm is not None
    assert resolved.vlm.enhancement.deadline_margin_seconds == 45.0
    dumped = resolved.model_dump(mode="json")["vlm"]["enhancement"]
    assert dumped["deadline_margin_seconds"] == 45.0 and dumped["timeout_seconds"] == 320.0


def test_a_smaller_startup_timeout_lowers_the_required_window() -> None:
    raw = vlm_payload(timeout_seconds=200.0)
    with pytest.raises(ValueError, match="needs at least 270 seconds"):
        RuntimeSettings.model_validate(raw)
    raw["vision"]["startup_timeout_seconds"] = 90.0  # 90 + 2 * 30 + 30 = 180
    assert RuntimeSettings.model_validate(raw).vlm is not None


def test_a_missing_margin_is_refused_when_the_vlm_enhances() -> None:
    raw = vlm_payload()
    del raw["vlm"]["enhancement"]["deadline_margin_seconds"]
    with pytest.raises(ValueError, match="deadline_margin_seconds is required"):
        RuntimeSettings.model_validate(raw)
    # A verified caller prompt also calls the VLM.
    raw["generation_pipeline"]["enhancement"].update(
        {"mode": "caller_supplied", "verify_caller_supplied": True}
    )
    with pytest.raises(ValueError, match="deadline_margin_seconds is required"):
        RuntimeSettings.model_validate(raw)


def test_an_off_profile_needs_no_margin_and_its_dump_omits_the_key() -> None:
    raw = dev_payload()
    del raw["vlm"]["enhancement"]["deadline_margin_seconds"]
    resolved = RuntimeSettings.model_validate(raw)
    assert resolved.vlm is not None and resolved.vlm.enhancement.deadline_margin_seconds is None
    assert "deadline_margin_seconds" not in resolved.model_dump(mode="json")["vlm"]["enhancement"]


@pytest.mark.parametrize("margin", [0, -1.0, 600.5, math.inf, math.nan, "30", True])
def test_an_invalid_margin_is_refused(margin: Any) -> None:
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(vlm_payload(deadline_margin_seconds=margin))


def test_a_window_shorter_than_startup_calls_and_margin_is_refused() -> None:
    # startup 180 + 2 calls * 30 + margin 30 = 270.
    with pytest.raises(ValueError, match="needs at least 270 seconds"):
        RuntimeSettings.model_validate(vlm_payload(timeout_seconds=269.0))
    RuntimeSettings.model_validate(vlm_payload(timeout_seconds=270.0))
    with pytest.raises(ValueError, match=r"needs at least 300\.5 seconds"):
        RuntimeSettings.model_validate(vlm_payload(deadline_margin_seconds=60.5))


def test_the_window_plus_cleanup_must_fit_the_stage_deadline() -> None:
    raw = vlm_payload(timeout_seconds=575.0)
    raw["generation_pipeline"]["deadlines"]["enhancement_seconds"] = 600
    cleanup = raw["requirement_planner"]["cleanup_timeout_seconds"]
    assert 575 + cleanup == 600
    RuntimeSettings.model_validate(raw)
    raw["vlm"]["enhancement"]["timeout_seconds"] = 576.0
    with pytest.raises(ValueError, match=r"must fit generation_pipeline\.deadlines"):
        RuntimeSettings.model_validate(raw)


def test_an_enabled_claude_enhancement_window_must_fit_too() -> None:
    raw = vlm_payload()
    raw["policy"]["allow_cloud"] = True
    raw["claude"]["enabled"] = True
    raw["claude"]["escalation"]["enabled"] = True
    raw["claude"]["escalation"]["roles"]["prompt_enhancement"]["enabled"] = True
    raw["claude"]["escalation"]["triggers"]["per_request"]["enabled"] = True
    # 300 + 25 + a second 300 s Claude window exceeds the 600 s stage.
    with pytest.raises(ValueError, match="Claude escalation window"):
        RuntimeSettings.model_validate(raw)
    raw["generation_pipeline"]["deadlines"]["enhancement_seconds"] = 700
    assert RuntimeSettings.model_validate(raw).claude is not None


# --- root cause: one 60 s-style window covered the cold start and both calls ----------------


def collar_reply() -> str:
    """Labelled model reply: each collar/fox attribute names its actual participant."""
    payload = json.loads(reply(COLLAR_ITEMS))
    payload["requirements"][1]["depends_on"] = [0]
    payload["requirements"][4]["depends_on"] = [3]
    return json.dumps(payload)


def cold_start_harness(
    load_seconds: float, call_seconds: float, *, timeout_seconds: float
) -> GenHarness:
    """The managed server's cold load happens when the lease is entered, as in production."""

    harness = GenHarness(
        {
            REWRITE_STAGE: [(call_seconds, rewrite(COLLAR_TEXT))],
            LEDGER_STAGE: [(call_seconds, collar_reply())],
        }
    )
    inner = harness.enhancer._context

    @asynccontextmanager
    async def cold(shutdown: float, work: float) -> AsyncIterator[Any]:
        await asyncio.sleep(load_seconds)
        async with inner(shutdown, work) as client:
            yield client

    harness.enhancer._context = cold
    harness.enhancer.settings = enhancement_settings(
        call_timeout_seconds=timeout_seconds / 2, timeout_seconds=timeout_seconds
    )
    return harness


@pytest.mark.asyncio
async def test_the_old_window_ran_out_during_the_cold_start_and_the_static_budget_does_not() -> (
    None
):
    # Scaled 1:100 from the field values: load 40 s, two calls of 15 s, old window 60 s.
    old = cold_start_harness(0.4, 0.15, timeout_seconds=0.6)
    result = await old.run()
    assert result.enhanced_prompt is None and result.lineage["reason"] == "timeout"
    assert result.lineage["timing"]["timer_fired"] == "work_deadline"
    # The statically derived window (startup + calls + margin) lets the same work finish.
    static = cold_start_harness(0.4, 0.15, timeout_seconds=1.0)
    accepted = await static.run()
    assert accepted.enhanced_prompt == COLLAR_TEXT
    timing = accepted.lineage["timing"]
    assert timing["timer_fired"] == "none" and timing["reason"] not in ENHANCEMENT_OVERRUN_REASONS
    # 0.4 s load and 0.15 s calls; each floor allows one Windows monotonic-clock tick (~15.6 ms).
    assert timing["lease_acquire_seconds"] >= 0.38
    assert timing["rewrite_call_seconds"] >= 0.13 and timing["ledger_call_seconds"] >= 0.13


# --- supervisor telemetry and the shared startup budget -------------------------------------


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class SlowLeaseManager:
    """Labelled double of the host GPU lease: acquiring costs ``wait`` clock seconds."""

    def __init__(self, clock: ManualClock, wait: float) -> None:
        self.clock = clock
        self.wait = wait
        self.deadlines: list[float | None] = []

    def acquire(self, _gpu_ids: Any, *, deadline: float | None) -> Any:
        self.deadlines.append(deadline)
        self.clock.now += self.wait
        return SimpleNamespace(release=lambda: None)


def supervisor_with(
    project_tmp: Path, clock: ManualClock, *, ready_after: float | None, lease_wait: float = 0.0
) -> tuple[QwenServerSupervisor, SlowLeaseManager]:
    config = service_config(project_tmp)
    fake = FakeProcess()
    spawned_at: list[float] = []

    def factory(*_args: Any, **_kwargs: Any) -> FakeProcess:
        spawned_at.append(clock.now)
        return fake

    def probe(_url: str, _alias: str, _timeout: float) -> bool:
        return ready_after is not None and clock.now - spawned_at[0] >= ready_after

    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=factory,  # type: ignore[arg-type]
        readiness_probe=probe,
        clock=clock,
        wait=lambda seconds: setattr(clock, "now", clock.now + seconds),
    )
    manager = SlowLeaseManager(clock, lease_wait)
    if lease_wait:
        supervisor._gpu_lease_request = (manager, (0,))  # type: ignore[assignment]
    return supervisor, manager


def test_the_supervisor_records_gpu_wait_and_model_load_seconds(project_tmp: Path) -> None:
    clock = ManualClock()
    supervisor, _ = supervisor_with(project_tmp, clock, ready_after=0.3, lease_wait=0.2)
    sink: dict[str, Any] = {}
    token = STARTUP_TIMING.set(sink)
    try:
        supervisor.start()
    finally:
        STARTUP_TIMING.reset(token)
    assert sink["server_started"] is True and sink["startup_outcome"] == "ready"
    assert sink["gpu_lease_wait_seconds"] == pytest.approx(0.2)
    assert 0.3 <= sink["vlm_load_seconds"] <= 0.5
    assert sink["startup_timeout_seconds"] == 1.0
    assert sink["startup_bounded_by_work_deadline"] is False


def test_the_gpu_wait_and_the_load_share_one_startup_budget(project_tmp: Path) -> None:
    # configured startup 1.0 s: a 0.8 s lease wait leaves 0.2 s, so a 0.5 s load overruns.
    clock = ManualClock()
    supervisor, manager = supervisor_with(project_tmp, clock, ready_after=0.5, lease_wait=0.8)
    sink: dict[str, Any] = {}
    token = STARTUP_TIMING.set(sink)
    shared = SHARED_STARTUP_BUDGET.set(True)
    try:
        with pytest.raises(QwenServiceError, match="deadline"):
            supervisor.start()
    finally:
        SHARED_STARTUP_BUDGET.reset(shared)
        STARTUP_TIMING.reset(token)
    assert manager.deadlines == [1.0]
    assert sink["startup_outcome"] == "readiness_deadline_exceeded"
    assert sink["gpu_lease_wait_seconds"] == pytest.approx(0.8)
    assert sink["vlm_load_seconds"] <= 0.2 + 1e-9


def test_correction_keeps_the_original_lease_wait_and_a_fresh_load_window(
    project_tmp: Path,
) -> None:
    # R1: without the enhancer's flag the 0.8 s lease wait does not shrink the 1.0 s load window.
    clock = ManualClock()
    supervisor, manager = supervisor_with(project_tmp, clock, ready_after=0.5, lease_wait=0.8)
    assert SHARED_STARTUP_BUDGET.get() is False
    supervisor.start()
    # The lease wait alone is bounded by one startup window from its own start, as before.
    assert supervisor.running and manager.deadlines == [1.0]


def test_correction_hands_the_caller_deadline_to_the_lease_unchanged(project_tmp: Path) -> None:
    clock = ManualClock()
    supervisor, manager = supervisor_with(project_tmp, clock, ready_after=0.0, lease_wait=0.1)
    supervisor.start(deadline=0.4)
    assert manager.deadlines == [0.4]


def test_correction_startup_window_is_pinned_to_its_configured_value(project_tmp: Path) -> None:
    # The load window is the configured startup timeout counted from the spawn, with or
    # without a telemetry sink; a load just inside it is ready, one just outside it is not.
    for sink_on in (False, True):
        inside = ManualClock()
        supervisor, _ = supervisor_with(project_tmp, inside, ready_after=0.9, lease_wait=0.6)
        token = STARTUP_TIMING.set({}) if sink_on else None
        try:
            supervisor.start()
        finally:
            if token is not None:
                STARTUP_TIMING.reset(token)
        assert supervisor.running
        outside = ManualClock()
        supervisor, _ = supervisor_with(project_tmp, outside, ready_after=None, lease_wait=0.6)
        token = STARTUP_TIMING.set({}) if sink_on else None
        try:
            with pytest.raises(QwenServiceError, match="deadline"):
                supervisor.start()
        finally:
            if token is not None:
                STARTUP_TIMING.reset(token)
        assert outside.now == pytest.approx(0.6 + 1.0, abs=0.35)  # lease wait + the full window


def test_a_caller_deadline_is_flagged_when_it_bounds_the_startup(project_tmp: Path) -> None:
    clock = ManualClock()
    supervisor, _ = supervisor_with(project_tmp, clock, ready_after=None)
    sink: dict[str, Any] = {}
    token = STARTUP_TIMING.set(sink)
    try:
        with pytest.raises(QwenServiceError):
            supervisor.start(deadline=0.3)
    finally:
        STARTUP_TIMING.reset(token)
    assert sink["startup_bounded_by_work_deadline"] is True
    assert sink["startup_outcome"] == "readiness_deadline_exceeded"


def test_without_a_sink_the_supervisor_records_nothing_and_still_starts(
    project_tmp: Path,
) -> None:
    clock = ManualClock()
    supervisor, _ = supervisor_with(project_tmp, clock, ready_after=0.0)
    supervisor.start()
    assert supervisor.running and STARTUP_TIMING.get() is None


# --- enhancer telemetry and classification --------------------------------------------------


def failing_context(
    harness: GenHarness, record: dict[str, Any], error: BaseException | None = None
) -> None:
    @asynccontextmanager
    async def context_(_shutdown: float, _work: float) -> AsyncIterator[Any]:
        sink = STARTUP_TIMING.get()
        assert sink is not None
        sink.update(record)
        if error is not None:
            raise error
        yield SimpleNamespace()

    harness.enhancer._context = context_


STARTUP_RECORD: dict[str, Any] = {
    "server_started": True,
    "startup_timeout_seconds": 180.0,
    "gpu_lease_wait_seconds": 4.5,
    "vlm_load_seconds": 175.5,
}


@pytest.mark.parametrize(
    ("outcome", "bounded", "timer"),
    [
        ("readiness_deadline_exceeded", False, "readiness_deadline_exceeded"),
        ("gpu_lease_timeout", False, "gpu_lease_timeout"),
        ("readiness_deadline_exceeded", True, "work_deadline"),
    ],
)
@pytest.mark.asyncio
async def test_a_startup_deadline_is_a_startup_timeout_with_the_timer_that_fired(
    outcome: str, bounded: bool, timer: str
) -> None:
    harness = GenHarness(collar_script())
    failing_context(
        harness,
        STARTUP_RECORD | {"startup_outcome": outcome, "startup_bounded_by_work_deadline": bounded},
        QwenServiceError("Qwen service did not become ready before its deadline"),
    )
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == ENHANCER_STARTUP_TIMEOUT
    timing = result.lineage["timing"]
    assert timing["timer_fired"] == timer and timing["startup_outcome"] == outcome
    assert timing["gpu_lease_wait_seconds"] == 4.5 and timing["vlm_load_seconds"] == 175.5
    configured = timing["configured"]
    assert configured["timeout_seconds"] == 60.0 and configured["call_timeout_seconds"] == 30.0
    assert configured["cleanup_seconds"] == 1.0 and configured["startup_timeout_seconds"] == 180.0
    assert configured["deadline_margin_seconds"] is None


@pytest.mark.asyncio
async def test_a_server_defect_stays_a_failure_not_a_timeout() -> None:
    # Pre-mortem A11: the child exited before readiness (a crash, not a deadline).
    harness = GenHarness(collar_script())
    failing_context(
        harness,
        STARTUP_RECORD | {"startup_outcome": "child_exited_before_ready"},
        QwenServiceError("Qwen service exited before readiness"),
    )
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] not in ENHANCEMENT_OVERRUN_REASONS
    assert result.lineage["timing"]["timer_fired"] == "none"
    assert result.lineage["timing"]["startup_outcome"] == "child_exited_before_ready"


@pytest.mark.asyncio
async def test_a_call_that_runs_out_of_window_records_which_timer_and_the_call_seconds() -> None:
    harness = GenHarness(
        {REWRITE_STAGE: [rewrite(COLLAR_TEXT)], LEDGER_STAGE: [(1.0, collar_reply())]}
    )
    harness.enhancer.settings = enhancement_settings(call_timeout_seconds=0.05, timeout_seconds=0.1)
    result = await harness.run()
    timing = result.lineage["timing"]
    assert result.lineage["reason"] == "timeout" and timing["timer_fired"] == "work_deadline"
    assert timing["rewrite_call_seconds"] is not None and timing["rewrite_call_seconds"] >= 0
    assert timing["ledger_call_seconds"] is not None and timing["ledger_call_seconds"] < 0.5
    assert harness.entered == harness.closed == 1


@pytest.mark.asyncio
async def test_an_attempt_cancelled_from_outside_still_fills_the_timing_sink() -> None:
    # Pre-mortem A3: the stage timer cancels the enhancer during a cold load.
    harness = GenHarness(collar_script())
    inner = harness.enhancer._context

    loading = asyncio.Event()

    @asynccontextmanager
    async def slow(shutdown: float, work: float) -> AsyncIterator[Any]:
        STARTUP_TIMING.get().update(  # type: ignore[union-attr]
            {"server_started": True, "startup_outcome": "ready"}
        )
        # Real elapsed load time before the cancellation, so the sink must record a positive total;
        # asyncio never wakes before the deadline on its own monotonic clock.
        await asyncio.sleep(0.06)
        loading.set()
        await asyncio.sleep(30)
        async with inner(shutdown, work) as client:
            yield client

    harness.enhancer._context = slow
    sink: dict[str, Any] = {}
    token = ENHANCEMENT_TIMING_SINK.set(sink)
    current = asyncio.current_task()
    assert current is not None

    async def cancel_during_the_load() -> None:
        # An event, not a sleep: the cancellation lands while the enhancer is loading, on any
        # clock resolution.
        await loading.wait()
        current.cancel()

    canceller = asyncio.ensure_future(cancel_during_the_load())
    try:
        with pytest.raises(asyncio.CancelledError):
            await harness.run()
        current.uncancel()
    finally:
        ENHANCEMENT_TIMING_SINK.reset(token)
        # A run that ends before the load starts leaves the canceller waiting; stop it so the
        # test fails on its assertions instead of hanging.
        if not canceller.done():
            canceller.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await canceller
    assert sink["timing"]["timer_fired"] == "cancelled"
    local_total = sink["timing"]["local_total_seconds"]
    assert local_total is not None and local_total >= 0.04
    assert STARTUP_TIMING.get() is None


@given(
    st.one_of(
        st.floats(allow_nan=True, allow_infinity=True),
        st.integers(),
        st.booleans(),
        st.none(),
        st.text(max_size=4),
    )
)
@settings(max_examples=200)
def test_property_telemetry_never_carries_nan_infinity_or_a_negative(value: Any) -> None:
    # Pre-mortem A8: a faulty timer is dropped to null, never published.
    seconds = _finite_seconds(value)
    assert seconds is None or (math.isfinite(seconds) and seconds >= 0)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        assert (seconds is None) == (value < 0)


def test_the_timing_record_of_a_failed_clock_read_is_null_not_nan() -> None:
    assert _finite_seconds(math.nan) is None and _finite_seconds(-0.001) is None
    assert _finite_seconds(math.inf) is None and _finite_seconds("1") is None
    assert _finite_seconds(0) == 0.0 and _finite_seconds(2.5) == 2.5


@pytest.mark.asyncio
async def test_a_vietnamese_prompt_survives_the_overrun_unchanged() -> None:
    # Pre-mortem A10: the original is never rewritten by the timing or fallback code.
    original = "Sao lại timeout ta tui nghĩ support full á"
    built, _, _ = stages(
        enhancer=FakeEnhancer(result=EnhancementResult(None, {"reason": "timeout"}))
    )
    outcome = await built.prepare_prompt(context(original), tags_plan(), (), {})
    assert outcome.generator_prompt == original
    assert CAP_ENHANCEMENT_TIMEOUT in outcome.cap_reasons


# --- Q4 and Q1: runtime stages cap an overrun and keep the references -----------------------


@pytest.mark.parametrize("reason", sorted(ENHANCEMENT_OVERRUN_REASONS))
@pytest.mark.asyncio
async def test_an_enhancer_that_ran_out_of_time_caps_the_job_and_keeps_the_references(
    reason: str,
) -> None:
    enhancer = FakeEnhancer(result=EnhancementResult(None, {"reason": reason}))
    built, _, _ = stages(enhancer=enhancer)
    records, images = references_and_images()
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    assert outcome.cap_reasons == (CAP_ENHANCEMENT_TIMEOUT,)
    assert outcome.enhanced_prompt is None and outcome.send_references is True
    assert outcome.generator_prompt.splitlines()[1:] == [
        "Image 1 shows the hat1.",
        "Image 2 shows the hat2.",
    ]


@pytest.mark.parametrize("reason", ["invalid_output", "enhancer_failed", "candidate_rejected"])
@pytest.mark.asyncio
async def test_other_fallback_reasons_add_no_timeout_cap(reason: str) -> None:
    enhancer = FakeEnhancer(result=EnhancementResult(None, {"reason": reason}))
    built, _, _ = stages(enhancer=enhancer)
    outcome = await built.prepare_prompt(context(), tags_plan(), (), {})
    assert CAP_ENHANCEMENT_TIMEOUT not in outcome.cap_reasons


class HangingEnhancer(FakeEnhancer):
    """Writes its timing like the real enhancer and then never returns."""

    async def enhance(self, original: str, **kwargs: Any) -> EnhancementResult:
        self.calls.append({"original": original, **kwargs})
        sink = ENHANCEMENT_TIMING_SINK.get()
        assert sink is not None
        sink["timing"] = {"timer_fired": "cancelled", "vlm_load_seconds": 41.0}
        await asyncio.sleep(60)
        raise AssertionError("unreachable")


@pytest.mark.asyncio
async def test_the_fallback_prompt_is_the_enhancement_off_path_with_the_cap_and_timing() -> None:
    enhancer = HangingEnhancer()
    built, _, _ = stages(enhancer=enhancer)
    records, images = references_and_images()
    task = asyncio.ensure_future(built.prepare_prompt(context(), tags_plan(), records, images))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    outcome = await built.fallback_prompt(context(), tags_plan(), records, images)
    assert len(enhancer.calls) == 1  # the fallback never asks the enhancer again
    assert outcome.enhanced_prompt is None and outcome.send_references is True
    assert outcome.cap_reasons == (CAP_ENHANCEMENT_TIMEOUT,)
    assert outcome.enhancer_saw == tuple(record.roster_index for record in records)
    assert outcome.lineage["timing"] == {"timer_fired": "cancelled", "vlm_load_seconds": 41.0}
    # F4: the real configured mode, not the ``off`` of the path taken, plus the fallback marker.
    assert outcome.lineage["mode"] == enhancer.mode == "caller_or_vlm"
    assert outcome.lineage["path"] == "enhancement_off_fallback"
    plain = await stages()[0].prepare_prompt(context(), tags_plan(), records, images)
    assert outcome.generator_prompt == plain.generator_prompt  # the same bytes as enhancement off
    assert outcome.lineage["prompt_budget"] == plain.lineage["prompt_budget"]
    assert "path" not in plain.lineage
    await built.release(context().job_id)


@pytest.mark.asyncio
async def test_a_roster_over_budget_keeps_its_own_refusal_and_adds_the_cap() -> None:
    # Pre-mortem A7: the off path refuses the roster; no new drop rule is invented.
    built, _, _ = stages(enhancer=FakeEnhancer())
    records, images = references_and_images()
    long_prompt = "word " * 511  # one word under the budget, the roster pushes it over
    off = await built.prepare_prompt(
        context(long_prompt), tags_plan(), records, images
    )  # reference behaviour with the enhancer returning no candidate
    outcome = await built.fallback_prompt(context(long_prompt), tags_plan(), records, images)
    assert outcome.send_references is off.send_references is False
    assert "roster_over_budget" in outcome.cap_reasons
    assert outcome.cap_reasons[-1] == CAP_ENHANCEMENT_TIMEOUT
    assert outcome.lineage["roster_refusal"] == off.lineage["roster_refusal"]


@pytest.mark.asyncio
async def test_release_drops_a_timing_sink_nobody_collected() -> None:
    built, _, _ = stages(enhancer=HangingEnhancer())
    task = asyncio.ensure_future(built.prepare_prompt(context(), tags_plan(), (), {}))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert built._enhancement_timing  # a cancelled attempt leaves its sink for the fallback
    await built.release(context().job_id)
    assert built._enhancement_timing == {}


def test_the_runtime_stage_class_declares_the_fallback_of_the_protocol() -> None:
    assert callable(ProductionGenerationStages.fallback_prompt)
    assert "fallback_prompt" in pipeline_module.GenerationStages.__dict__


# --- the orchestrator: overrun keeps references, refusals stand, nothing is plain completed --


@pytest.mark.asyncio
async def test_a_stage_overrun_fallback_refusal_fails_with_its_own_code(tmp_path: Path) -> None:
    settings_, scripted, _ = retrieval_setup()
    settings_ = with_deadlines(settings_, scripted, job_seconds=60)

    async def slow(_context: Any) -> None:
        await asyncio.sleep(10)

    def refuse(_context: Any) -> None:
        raise StageFailureError("prompt_over_budget")

    scripted.on_prepare = slow
    scripted.on_fallback = refuse
    service, _, _ = dated(tmp_path, settings_, scripted)
    job = await finished(service, n=1)
    assert job.state is State.FAILED and job.reason_code == "prompt_over_budget"
    assert scripted.calls.get("generate_args") is None
    await service.aclose()


@pytest.mark.asyncio
async def test_a_fallback_that_overruns_too_fails_closed(tmp_path: Path) -> None:
    settings_, scripted, _ = retrieval_setup()
    settings_ = with_deadlines(settings_, scripted, job_seconds=60)

    async def slow(_context: Any) -> None:
        await asyncio.sleep(10)

    scripted.on_prepare = slow
    scripted.on_fallback = slow
    service, _, _ = dated(tmp_path, settings_, scripted)
    job = await finished(service, n=1)
    assert job.state is State.FAILED and job.reason_code == "enhancement_fallback_timeout"
    await service.aclose()


@pytest.mark.asyncio
async def test_an_enhancer_internal_timeout_cap_is_never_a_plain_completion(
    tmp_path: Path,
) -> None:
    settings_ = pipeline_settings()
    scripted = ScriptedStages(settings_)
    scripted.prompt_override = PromptOutcome(
        generator_prompt="plain",
        enhanced_prompt=None,
        send_references=False,
        cap_reasons=(CAP_ENHANCEMENT_TIMEOUT,),
        enhancer_saw=(),
        lineage={"reason": "timeout"},
    )
    service, _, _ = dated(tmp_path, settings_, scripted)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert CAP_ENHANCEMENT_TIMEOUT in job.record["caps"]
    await service.aclose()


# --- Q3: the enhancer is admitted before every queued stage and never pre-empts -------------


async def order_of_admission(
    gate: pipeline_module._PriorityGate, queued: list[tuple[str, int]]
) -> list[str]:
    started: list[str] = []

    async def stage(name: str, priority: int) -> None:
        async with gate.slot(priority):
            started.append(name)
            await asyncio.sleep(0)

    async with gate.slot(pipeline_module._DEFAULT_PRIORITY):
        tasks = [asyncio.ensure_future(stage(name, priority)) for name, priority in queued]
        await asyncio.sleep(0.01)
        assert gate.waiting() == len(queued)
    await asyncio.gather(*tasks)
    return started


@pytest.mark.asyncio
async def test_a_queued_enhancement_is_admitted_before_a_queued_generation() -> None:
    gate = pipeline_module._PriorityGate(1)
    started = await order_of_admission(
        gate,
        [("generation", 1), ("verification", 1), ("enhancement", 0), ("enhancement-2", 0)],
    )
    assert started == ["enhancement", "enhancement-2", "generation", "verification"]


@pytest.mark.asyncio
async def test_a_running_generation_is_never_pre_empted_by_an_enhancement() -> None:
    gate = pipeline_module._PriorityGate(1)
    events: list[str] = []
    release = asyncio.Event()

    async def generation() -> None:
        async with gate.slot(pipeline_module._DEFAULT_PRIORITY):
            events.append("generation:start")
            await release.wait()
            events.append("generation:end")

    async def enhancement() -> None:
        async with gate.slot(pipeline_module._ENHANCEMENT_PRIORITY):
            events.append("enhancement:start")

    running = asyncio.ensure_future(generation())
    await asyncio.sleep(0.01)
    waiting = asyncio.ensure_future(enhancement())
    await asyncio.sleep(0.01)
    assert events == ["generation:start"]
    release.set()
    await asyncio.gather(running, waiting)
    assert events == ["generation:start", "generation:end", "enhancement:start"]


@pytest.mark.asyncio
async def test_a_cancelled_waiter_neither_leaks_nor_steals_a_slot() -> None:
    gate = pipeline_module._PriorityGate(1)
    holder = gate.slot(1)
    await holder.__aenter__()
    cancelled = asyncio.ensure_future(gate.slot(0).__aenter__())
    survivor = asyncio.ensure_future(gate.slot(1).__aenter__())
    await asyncio.sleep(0.01)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert gate.waiting() == 1
    await holder.__aexit__(None, None, None)
    await asyncio.wait_for(survivor, 1.0)
    assert gate._value == 0
    gate._release()
    assert gate._value == 1 and gate.waiting() == 0


@pytest.mark.asyncio
async def test_a_waiter_cancelled_after_the_grant_hands_the_slot_on() -> None:
    gate = pipeline_module._PriorityGate(1)
    holder = gate.slot(1)
    await holder.__aenter__()
    doomed = asyncio.ensure_future(gate.slot(0).__aenter__())
    heir = asyncio.ensure_future(gate.slot(1).__aenter__())
    await asyncio.sleep(0.01)
    await holder.__aexit__(None, None, None)  # grants the slot to ``doomed``...
    doomed.cancel()  # ...which is cancelled before it resumes
    with pytest.raises(asyncio.CancelledError):
        await doomed
    await asyncio.wait_for(heir, 1.0)
    assert gate._value == 0


@pytest.mark.asyncio
async def test_capacity_is_never_exceeded() -> None:
    gate = pipeline_module._PriorityGate(2)
    inside = {"now": 0, "peak": 0}

    async def stage(priority: int) -> None:
        async with gate.slot(priority):
            inside["now"] += 1
            inside["peak"] = max(inside["peak"], inside["now"])
            await asyncio.sleep(0.01)
            inside["now"] -= 1

    await asyncio.gather(*(stage(index % 2) for index in range(10)))
    assert inside["peak"] == 2 and gate._value == 2


@given(st.lists(st.integers(min_value=0, max_value=3), min_size=1, max_size=12))
@settings(max_examples=60, deadline=None)
def test_property_admission_is_by_priority_then_arrival(priorities: list[int]) -> None:
    async def scenario() -> list[int]:
        gate = pipeline_module._PriorityGate(1)
        granted: list[int] = []

        async def stage(index: int, priority: int) -> None:
            async with gate.slot(priority):
                granted.append(index)

        async with gate.slot(1):
            tasks = [
                asyncio.ensure_future(stage(index, priority))
                for index, priority in enumerate(priorities)
            ]
            await asyncio.sleep(0)
            await asyncio.sleep(0)
        await asyncio.gather(*tasks)
        return granted

    expected = [
        index for index, _ in sorted(enumerate(priorities), key=lambda item: (item[1], item[0]))
    ]
    assert asyncio.run(scenario()) == expected


@pytest.mark.asyncio
async def test_the_enhancer_stage_never_waits_behind_a_queued_generation_stage(
    tmp_path: Path,
) -> None:
    """One heavy slot: stages are admitted by the orchestrator's own table (the real ``_stage``)."""

    base = pipeline_settings()
    settings_ = base.model_copy(
        update={"admission": base.admission.model_copy(update={"max_concurrent_heavy_stages": 1})}
    )
    service, _, store = dated(tmp_path, settings_, ScriptedStages(settings_))
    job, created = store.create_job(
        actor_id="actor-1",
        idempotency_key="priority",
        request_sha256="a" * 64,
        config_sha256="c" * 64,
        deadline_at=NOW + timedelta(seconds=60),
        now=NOW,
    )
    assert created
    run = SimpleNamespace(
        job_id=job.job_id,
        resumes=0,
        cancel=threading.Event(),
        deadline_monotonic=time.monotonic() + 60,
        timeline=[],
    )
    started: list[str] = []
    release = asyncio.Event()

    async def hold(name: str) -> None:
        started.append(name)
        await release.wait()

    async def quick(name: str) -> None:
        started.append(name)

    running = asyncio.ensure_future(
        service._stage(
            run,
            "planning",
            30,
            lambda: hold("planning"),
            heavy=True,  # type: ignore[arg-type]
        )
    )
    await until(lambda: started == ["planning"], seconds=30)
    generation = asyncio.ensure_future(
        service._stage(
            run,
            "generation",
            30,
            lambda: quick("generation"),
            heavy=True,  # type: ignore[arg-type]
        )
    )
    await until(lambda: service._heavy.waiting() == 1, seconds=30)
    enhancement = asyncio.ensure_future(
        service._stage(
            run,
            "enhancement",
            30,
            lambda: quick("enhancement"),
            heavy=True,  # type: ignore[arg-type]
        )
    )
    try:
        await until(lambda: service._heavy.waiting() == 2, seconds=30)
        assert started == ["planning"]
        release.set()
        await asyncio.gather(running, generation, enhancement)
        assert started == ["planning", "enhancement", "generation"]
    finally:
        for task in (running, generation, enhancement):
            task.cancel()
        await asyncio.gather(running, generation, enhancement, return_exceptions=True)
        await service.aclose()


def test_the_priority_table_ranks_only_the_managed_vlm_stages_ahead() -> None:
    # R3-REF-VERIFY: the reference check uses the same managed VLM as the enhancer, right
    # before it, so it is admitted at the enhancer's rank; every other stage keeps the default.
    assert pipeline_module._HEAVY_PRIORITY == {"enhancement": 0, "reference_verification": 0}
    assert pipeline_module._ENHANCEMENT_PRIORITY < pipeline_module._DEFAULT_PRIORITY


def test_the_profile_payload_helpers_do_not_alias_the_loaded_yaml() -> None:
    first, second = vlm_payload(), vlm_payload()
    first["vlm"]["enhancement"]["timeout_seconds"] = 1.0
    assert second["vlm"]["enhancement"]["timeout_seconds"] == 300.0
    assert copy.deepcopy(first) == first


# --- F1: an infrastructure deadline is never a local model failure ---------------------------


class EscalationSpy:
    """Labelled double of the Claude escalation controller: records what the enhancer asks."""

    provider_id = "claude-api"
    model_id = "claude-haiku-5-5"
    runtime_revision = "c" * 40

    def __init__(self) -> None:
        self.recorded: list[bool] = []
        self.paid_calls = 0

    async def window_route(self, _job_id: str, _role: str) -> None:
        return None

    async def record_local(self, _job_id: str, _role: str, *, failed: bool) -> None:
        self.recorded.append(failed)

    def per_request(self, _role: str) -> bool:
        return True


def escalating(harness: GenHarness) -> EscalationSpy:
    spy = EscalationSpy()
    harness.enhancer._escalation = spy  # type: ignore[assignment]
    enhance = harness.enhancer.enhance

    async def with_job(*args: Any, **kwargs: Any) -> EnhancementResult:
        return await enhance(*args, escalation_job_id="job-1", **kwargs)

    harness.enhancer.enhance = with_job  # type: ignore[method-assign]

    async def paid(*_args: Any, **_kwargs: Any) -> tuple[None, str]:
        spy.paid_calls += 1
        return None, "claude_unavailable"

    harness.enhancer._escalated = paid  # type: ignore[method-assign]
    return spy


def hanging_startup(harness: GenHarness) -> None:
    @asynccontextmanager
    async def never_starts(_shutdown: float, _work: float) -> AsyncIterator[Any]:
        await asyncio.sleep(30)
        yield SimpleNamespace()

    harness.enhancer._context = never_starts


def hanging_teardown(harness: GenHarness) -> None:
    inner = harness.enhancer._context

    @asynccontextmanager
    async def never_stops(shutdown: float, work: float) -> AsyncIterator[Any]:
        async with inner(shutdown, work) as client:
            yield client
        await asyncio.sleep(30)

    harness.enhancer._context = never_stops


def cleanup_overrun(harness: GenHarness) -> None:
    inner = harness.enhancer._context

    @asynccontextmanager
    async def late(shutdown: float, work: float) -> AsyncIterator[Any]:
        async with inner(shutdown, work) as client:
            yield client
        raise QwenClientError("deadline_exceeded", "the cleanup ran past its reserve")

    harness.enhancer._context = late


def lease_pre_check(harness: GenHarness) -> None:
    failing_context(harness, {}, QwenClientError("deadline_exceeded", "no time left for the lease"))


def startup_overrun(outcome: str) -> Any:
    def arrange(harness: GenHarness) -> None:
        failing_context(
            harness,
            STARTUP_RECORD
            | {"startup_outcome": outcome, "startup_bounded_by_work_deadline": False},
            QwenServiceError("Qwen service did not become ready before its deadline"),
        )

    return arrange


def child_exit(harness: GenHarness) -> None:
    failing_context(
        harness,
        STARTUP_RECORD | {"startup_outcome": "child_exited_before_ready"},
        QwenServiceError("Qwen service exited before readiness"),
    )


def lease_conflict(harness: GenHarness) -> None:
    failing_context(harness, {}, QwenServiceError("gpu_lease_conflict"))


def identity_refused(harness: GenHarness) -> None:
    # A client failure that is not a model answer: recognised (``refused_model_mismatch``), never
    # in the failure window and never escalated. (``overloaded`` was dropped from the vocabulary:
    # no raiser in ``src`` emits it.)
    failing_context(harness, {}, QwenClientError("model_mismatch", "identity refused"))


def hanging_call(harness: GenHarness) -> None:
    harness.script[REWRITE_STAGE] = [(30.0, rewrite(COLLAR_TEXT))]


def call_deadline(harness: GenHarness) -> None:
    harness.script[REWRITE_STAGE] = [QwenClientError("deadline_exceeded", "call bound")]


OVERRUN_EXPECTED = {
    "timeout",
    "same_intent_timeout",
    "refused_deadline_exceeded",
    ENHANCER_STARTUP_TIMEOUT,
    ENHANCER_SHUTDOWN_TIMEOUT,
}
# (arrangement, reason, timer, counted as a local model failure): the sweep table of attempt 2.
SWEEP = [
    (startup_overrun("gpu_lease_timeout"), ENHANCER_STARTUP_TIMEOUT, "gpu_lease_timeout", False),
    (
        startup_overrun("readiness_deadline_exceeded"),
        ENHANCER_STARTUP_TIMEOUT,
        "readiness_deadline_exceeded",
        False,
    ),
    (lease_pre_check, ENHANCER_STARTUP_TIMEOUT, "lease_deadline", False),
    (hanging_startup, ENHANCER_STARTUP_TIMEOUT, "shutdown_deadline", False),
    (hanging_teardown, ENHANCER_SHUTDOWN_TIMEOUT, "shutdown_deadline", False),
    (cleanup_overrun, ENHANCER_SHUTDOWN_TIMEOUT, "cleanup_deadline", False),
    (child_exit, "enhancer_failed", "none", False),
    (lease_conflict, "enhancer_failed", "none", False),
    (identity_refused, "refused_model_mismatch", "none", False),
    (hanging_call, "timeout", "work_deadline", True),
    (call_deadline, "refused_deadline_exceeded", "call_deadline", True),
]


@pytest.mark.parametrize(("arrange", "reason", "timer", "counted"), SWEEP)
@pytest.mark.asyncio
async def test_only_a_model_failure_is_recorded_and_escalated(
    arrange: Any, reason: str, timer: str, counted: bool
) -> None:
    harness = GenHarness(collar_script())
    harness.enhancer.settings = enhancement_settings(call_timeout_seconds=0.2, timeout_seconds=0.4)
    harness.enhancer._cleanup_seconds = 0.05
    spy = escalating(harness)
    arrange(harness)
    result = await harness.run()
    assert result.enhanced_prompt is None and result.lineage["reason"] == reason
    assert result.lineage["timing"]["timer_fired"] == timer
    assert spy.recorded == ([True] if counted else [])
    assert spy.paid_calls == (1 if counted else 0)
    # The cap set (read by the runtime) holds exactly the overrun reasons, counted or not.
    assert (reason in ENHANCEMENT_OVERRUN_REASONS) == (reason in OVERRUN_EXPECTED)


def test_the_infrastructure_reasons_are_overruns_but_never_model_failures() -> None:
    infrastructure = {ENHANCER_STARTUP_TIMEOUT, ENHANCER_SHUTDOWN_TIMEOUT}
    assert infrastructure <= ENHANCEMENT_OVERRUN_REASONS
    assert not infrastructure & _LOCAL_MODEL_FAILURE_REASONS
    assert {"timeout", "refused_deadline_exceeded"} <= _LOCAL_MODEL_FAILURE_REASONS
    assert ENHANCEMENT_OVERRUN_REASONS == OVERRUN_EXPECTED


@pytest.mark.asyncio
async def test_a_cancelled_attempt_is_never_recorded_as_a_model_failure() -> None:
    harness = GenHarness(collar_script())
    spy = escalating(harness)
    hanging_startup(harness)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await harness.run()
    assert spy.recorded == [] and spy.paid_calls == 0


@pytest.mark.asyncio
async def test_a_successful_attempt_after_a_slow_start_is_recorded_as_a_success() -> None:
    harness = cold_start_harness(0.1, 0.05, timeout_seconds=1.0)
    spy = escalating(harness)
    result = await harness.run()
    assert result.enhanced_prompt == COLLAR_TEXT
    assert spy.recorded == [False] and spy.paid_calls == 0


# --- F2: the gate survives a waiter cancelled in the tick of a release ----------------------


@pytest.mark.asyncio
async def test_a_waiter_cancelled_in_the_tick_of_the_release_neither_leaks_nor_crashes() -> None:
    gate = pipeline_module._PriorityGate(1)
    granted: list[str] = []

    async def stage(name: str, priority: int) -> None:
        async with gate.slot(priority):
            granted.append(name)

    async with gate.slot(1):
        first = asyncio.ensure_future(stage("first", 0))
        second = asyncio.ensure_future(stage("second", 1))
        await asyncio.sleep(0)
        first.cancel()  # its future is cancelled now...
    # ...and the holder left in the same tick: the release must skip the dead waiter.
    await asyncio.wait_for(second, 1.0)
    with pytest.raises(asyncio.CancelledError):
        await first
    assert granted == ["second"]
    assert gate._value == 1 and gate.waiting() == 0


# --- F5: lease-level deadline errors are labelled as such ------------------------------------


@pytest.mark.asyncio
async def test_a_lease_pre_check_deadline_is_not_labelled_a_call_deadline() -> None:
    harness = GenHarness(collar_script())
    lease_pre_check(harness)
    timing = (await harness.run()).lineage["timing"]
    assert timing["timer_fired"] == "lease_deadline"
    assert timing["lease_acquire_seconds"] is None  # the lease was never entered


@pytest.mark.asyncio
async def test_a_cleanup_past_its_reserve_is_labelled_a_cleanup_deadline() -> None:
    harness = GenHarness(collar_script())
    cleanup_overrun(harness)
    result = await harness.run()
    assert result.lineage["reason"] == ENHANCER_SHUTDOWN_TIMEOUT
    timing = result.lineage["timing"]
    assert timing["timer_fired"] == "cleanup_deadline"
    assert timing["rewrite_call_seconds"] is not None  # the calls had finished


# --- F6: the committed profiles still fit when the VLM enhancement is switched on -----------


def profile_payload(name: str) -> dict[str, Any]:
    raw: dict[str, Any] = yaml.load(
        (ROOT / name).read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader
    )
    return raw


def enable_profile_rewrite(raw: dict[str, Any]) -> None:
    raw["generation_pipeline"]["enhancement"]["mode"] = "vlm"
    raw["vlm"]["enhancement"].setdefault("rewrite_max_output_tokens", 1024)


@pytest.mark.parametrize("name", PROFILES)
def test_every_committed_profile_fits_the_budget_with_the_vlm_enhancement_on(name: str) -> None:
    raw = profile_payload(name)
    assert raw["generation_pipeline"]["enhancement"]["mode"] == "off"
    enable_profile_rewrite(raw)
    resolved = RuntimeSettings.model_validate(raw)
    assert resolved.generation_pipeline is not None
    assert resolved.generation_pipeline.enhancement.mode == "vlm"


@pytest.mark.parametrize("name", PROFILES)
def test_a_committed_profile_with_the_vlm_enhancement_on_refuses_a_short_window(name: str) -> None:
    raw = profile_payload(name)
    enable_profile_rewrite(raw)
    required = raw["vision"]["startup_timeout_seconds"] + 2 * 30.0 + 30.0
    raw["vlm"]["enhancement"]["timeout_seconds"] = required - 1.0
    with pytest.raises(ValueError, match="needs at least"):
        RuntimeSettings.model_validate(raw)
    raw = profile_payload(name)
    enable_profile_rewrite(raw)
    cleanup = raw["requirement_planner"]["cleanup_timeout_seconds"]
    window = raw["vlm"]["enhancement"]["timeout_seconds"]
    raw["generation_pipeline"]["deadlines"]["enhancement_seconds"] = int(window + cleanup - 1)
    with pytest.raises(ValueError, match=r"must fit generation_pipeline\.deadlines"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.asyncio
async def test_a_work_deadline_timeout_keeps_its_reason_when_the_teardown_hangs_too() -> None:
    # The model ran out of time first (a model failure); the later teardown overrun does not
    # rewrite that into an infrastructure reason.
    harness = GenHarness(collar_script())
    harness.enhancer.settings = enhancement_settings(call_timeout_seconds=0.2, timeout_seconds=0.4)
    harness.enhancer._cleanup_seconds = 0.05
    spy = escalating(harness)
    hanging_call(harness)
    hanging_teardown(harness)
    result = await harness.run()
    assert result.lineage["reason"] == "timeout"
    assert result.lineage["timing"]["timer_fired"] == "work_deadline"
    assert spy.recorded == [True] and spy.paid_calls == 1


@pytest.mark.asyncio
async def test_a_work_deadline_timeout_keeps_its_label_when_the_cleanup_overruns_its_reserve() -> (
    None
):
    harness = GenHarness(collar_script())
    # Wide margins: with 0.2/0.4 s a loaded Windows runner let the outer window lapse
    # during the cleanup, so the shutdown timer fired instead of the work deadline.
    harness.enhancer.settings = enhancement_settings(call_timeout_seconds=0.5, timeout_seconds=3.0)
    harness.enhancer._cleanup_seconds = 0.05
    spy = escalating(harness)
    hanging_call(harness)
    cleanup_overrun(harness)
    result = await harness.run()
    assert result.lineage["reason"] == "timeout"
    assert result.lineage["timing"]["timer_fired"] == "work_deadline"
    assert spy.recorded == [True] and spy.paid_calls == 1


# R3-CI-FIX6: the work and the shutdown deadline are only the cleanup reserve apart; one stall
# of the event loop longer than both makes the two timers due in the same loop iteration.
STALL_START_SECONDS = 0.05
STALL_SECONDS = 0.6  # longer than the 0.4 s work window plus the 0.05 s reserve


def stall_the_loop(harness: GenHarness, where: str) -> None:
    """Block the loop once, ``where`` the attempt is: ``start``, ``calls``, ``teardown`` (after
    the calls returned) or ``teardown_after_failure`` (after a call failed, not timed out)."""

    inner = harness.enhancer._context

    def stall() -> None:
        asyncio.get_running_loop().call_later(STALL_START_SECONDS, time.sleep, STALL_SECONDS)

    @asynccontextmanager
    async def stalled(shutdown: float, work: float) -> AsyncIterator[Any]:
        if where == "start":
            stall()
            await asyncio.sleep(30)
        async with inner(shutdown, work) as client:
            if where == "calls":
                stall()
            try:
                yield client
            finally:
                if where in {"teardown", "teardown_after_failure"}:
                    stall()
                    await asyncio.sleep(30)

    harness.enhancer._context = stalled


@pytest.mark.parametrize(
    ("where", "reason", "timer", "counted"),
    [
        ("calls", "timeout", "work_deadline", True),
        ("start", ENHANCER_STARTUP_TIMEOUT, "shutdown_deadline", False),
        ("teardown", ENHANCER_SHUTDOWN_TIMEOUT, "shutdown_deadline", False),
        ("teardown_after_failure", ENHANCER_SHUTDOWN_TIMEOUT, "shutdown_deadline", False),
    ],
)
@pytest.mark.asyncio
async def test_a_loop_stall_past_both_deadlines_keeps_the_first_deadline_that_ran_out(
    where: str, reason: str, timer: str, counted: bool
) -> None:
    harness = GenHarness(collar_script())
    harness.enhancer.settings = enhancement_settings(call_timeout_seconds=0.2, timeout_seconds=0.4)
    harness.enhancer._cleanup_seconds = 0.05
    spy = escalating(harness)
    if where == "calls":
        hanging_call(harness)
    if where == "teardown_after_failure":
        harness.script[REWRITE_STAGE] = [QwenClientError("model_mismatch", "identity refused")]
    stall_the_loop(harness, where)
    result = await harness.run()
    assert result.enhanced_prompt is None and result.lineage["reason"] == reason
    assert result.lineage["timing"]["timer_fired"] == timer
    assert spy.recorded == ([True] if counted else [])
    assert spy.paid_calls == (1 if counted else 0)


# --- N1: the shared startup budget is on inside the enhancer's start and off after it --------


def observing_context(harness: GenHarness, seen: list[bool], error: BaseException | None) -> None:
    inner = harness.enhancer._context

    @asynccontextmanager
    async def observed(shutdown: float, work: float) -> AsyncIterator[Any]:
        # The supervisor starts on a worker thread: the flag must cross ``to_thread``.
        seen.append(await asyncio.to_thread(SHARED_STARTUP_BUDGET.get))
        if error is not None:
            raise error
        async with inner(shutdown, work) as client:
            yield client

    harness.enhancer._context = observed


@pytest.mark.parametrize("mode", ["success", "failure", "timeout", "cancel"])
@pytest.mark.asyncio
async def test_the_enhancer_shares_the_startup_budget_only_while_it_runs(mode: str) -> None:
    harness = GenHarness(collar_script())
    harness.enhancer.settings = enhancement_settings(call_timeout_seconds=0.2, timeout_seconds=0.4)
    seen: list[bool] = []
    observing_context(
        harness,
        seen,
        QwenServiceError("Qwen service exited before readiness") if mode == "failure" else None,
    )
    if mode == "timeout":
        hanging_call(harness)
    assert SHARED_STARTUP_BUDGET.get() is False
    if mode == "cancel":
        harness.script[REWRITE_STAGE] = [(30.0, rewrite(COLLAR_TEXT))]
        # Cancel only once the enhancer has started (a fixed 0.05 s timer could fire
        # before the start on a loaded runner, and the check would observe nothing).
        task = asyncio.create_task(harness.run())
        async with asyncio.timeout(10.0):
            while not seen:
                await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        await harness.run()
    assert seen == [True]
    assert SHARED_STARTUP_BUDGET.get() is False
