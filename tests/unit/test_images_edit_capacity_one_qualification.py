"""CPU tests of the capacity-one served Images Edit qualification (R2 WP12-B2b decision 56).

The endpoint under test is the real ``create_editor_app`` route served by uvicorn on a
loopback port with no listener connection cap (S1), and a gated recording test
double in place of the Qwen-Image-2.1 backend. No GPU, model or ``editor-serve`` process
is used; the live runs are reported separately.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
import uvicorn
from test_images_edit_endpoint import RecordingBackend, Settings, _qwen_capabilities, _record
from test_images_edit_qualification import (
    _BOARD,
    ROOT,
    _load_with_binding,
    _probe,
    _qwen_source,
    _qwen_without_references,
    _tmp_project,
)
from wp12_tls_material import free_port, loopback_server

import image_correction.images_edit_capacity_one_qualification as capacity
from image_correction.config import load_runtime_settings
from image_correction.editor_contracts import (
    ConcurrencyMode,
    EditorCapabilities,
    MaskTransport,
    ReferenceSupport,
)
from image_correction.editor_service import (
    EditorManagedService,
    create_editor_app,
)
from image_correction.images_edit_capacity_one_qualification import (
    CAPACITY_ONE_MODE,
    IMPLEMENTATION_FILES,
    REJECTION_CASE,
    build_capacity_one_evidence,
    exercise_capacity_one_endpoint,
    main,
    plan_capacity_one_qualification,
    run_capacity_one_qualification,
)
from image_correction.images_edit_qualification import (
    IMPLEMENTATION_FILES as SERVED_IMPLEMENTATION_FILES,
)
from image_correction.images_edit_qualification import (
    ExerciseResult,
    ImagesEditQualificationError,
    RoundObservation,
    build_capability_evidence,
    fetch_service_info,
    implementation_sha256,
)
from image_correction.local_editor import EditorBackendRegistry
from image_correction.openai_images_editor import managed_listener_budget
from image_correction.qwen21_editor import QWEN21_MODEL_ID
from tests.config_factories import make_editor_service_config
from tests.support.qualification import TEST_QUALIFICATION

CAPACITY_ROUTE = "qwen-image-2048-images-edit"
pytestmark = pytest.mark.usefixtures("stub_served_runtime_metadata")
CAPACITY_LISTENER = "qwen-image-2048"
QWEN_ROUTE = "qwen-image-images-edit"
PROMPT = "Paint the mug cobalt blue."
HOLD_SECONDS = 10.0
# Each status read closes its connection; the driver waits one poll before the second
# request, so a slower CPU host still sees that slot released.
POLL_SECONDS = 0.2


@pytest.fixture(scope="module")
def dev() -> Any:
    return load_runtime_settings(ROOT / "configs" / "dev.yaml", ROOT)


_SPAWN_ATTEMPTS: list[str] = []


class _NoProcessJob:
    """Test guard: any attempt to create the owned editor-serve fails the test."""

    def __init__(self) -> None:
        _SPAWN_ATTEMPTS.append("WindowsJob()")
        raise AssertionError("a CPU test must never start editor-serve")


@pytest.fixture(autouse=True)
def _never_spawn(monkeypatch) -> Any:
    import image_correction.images_edit_qualification as driver

    _SPAWN_ATTEMPTS.clear()
    monkeypatch.setattr(driver, "WindowsJob", _NoProcessJob)
    yield
    attempts = list(_SPAWN_ATTEMPTS)
    _SPAWN_ATTEMPTS.clear()
    if attempts:
        pytest.fail(f"a CPU test tried to start editor-serve: {attempts}", pytrace=False)


def _capacity_one_capabilities() -> EditorCapabilities:
    payload = _qwen_capabilities().model_dump(mode="python")
    payload.update(
        capability_id="qwen21-single-request-served-test",
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        concurrency_evidence=None,
    )
    return EditorCapabilities.model_validate(payload)


class _GatedBackend(RecordingBackend):
    """Test double: hold each batch until the test releases it, within a bound."""

    def edit_batch(self, work_items: tuple[Any, ...]) -> tuple[Any, ...]:
        self.record["release"].wait(timeout=HOLD_SECONDS)
        return super().edit_batch(work_items)


def _gated_record() -> dict[str, Any]:
    record = _record()
    record["release"] = threading.Event()
    return record


def _capacity_one_service(
    record: dict[str, Any], capabilities: EditorCapabilities | None = None
) -> EditorManagedService:
    served = capabilities or _capacity_one_capabilities()

    def factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(_GatedBackend(served.backend_id, record))
        return registry

    return EditorManagedService(
        make_editor_service_config(
            max_image_bytes=400_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=1_000_000,
            max_output_bytes=400_000,
            max_queue_size=1,
            max_batch_size=1,
            max_concurrent_requests=1,
            batch_window_seconds=0.0,
            request_deadline_seconds=HOLD_SECONDS + 5.0,
            worker_startup_timeout_seconds=5.0,
            worker_count=1,
        ),
        served,
        factory,
    )


def _capacity_one_app(
    record: dict[str, Any], capabilities: EditorCapabilities | None = None
) -> tuple[Any, EditorManagedService]:
    managed = _capacity_one_service(record, capabilities)
    original = managed.lifecycle_snapshot

    def lifecycle_snapshot() -> dict[str, Any]:
        # Test double: the recording backend has no worker process, so the real
        # process-reaped predicate is replaced by "no model resident".
        snapshot = original()
        snapshot["cleanup_verified"] = not managed.model_resident
        return snapshot

    managed.lifecycle_snapshot = lifecycle_snapshot  # type: ignore[method-assign]
    app = create_editor_app(
        managed,
        authorization_value=None,
        images_edit=Settings("none", ("seed",)),  # type: ignore[arg-type]
    )
    return app, managed


def _release_on_refusal(monkeypatch, record: dict[str, Any]) -> None:
    """Release the held edit once the concurrent second request has been answered."""

    original = capacity._call_edit

    def call(*args: Any, **kwargs: Any) -> Any:
        outcome = original(*args, **kwargs)
        if outcome[0] != 200:
            record["release"].set()
        return outcome

    monkeypatch.setattr(capacity, "_call_edit", call)


def _capacity_probe(base_url: str, **changes: Any) -> Any:
    values: dict[str, Any] = {
        "model": QWEN21_MODEL_ID,
        "mask_encoding": "none",
        "strength": None,
        "concurrency": 1,
        "rounds": 1,
        "poll_seconds": POLL_SECONDS,
        "request_timeout_seconds": HOLD_SECONDS + 5.0,
    }
    values.update(changes)
    return _probe(base_url, **values)


def _exercise(
    tmp_path: Path, monkeypatch, *, idle_connections: int = 0, fetch_hook: Any = None
) -> tuple[ExerciseResult, dict[str, Any]]:
    record = _gated_record()
    _release_on_refusal(monkeypatch, record)
    app, managed = _capacity_one_app(record)
    calls = [0]
    idle = [httpx.Client(timeout=5.0) for _ in range(idle_connections)]
    try:
        # S1: the listener has no connection cap; the application's one admission is the cap.
        with loopback_server(app) as base:
            for connection in idle:  # each keeps its connection open after the answer
                connection.get(f"{base}/health")

            def fetch() -> dict[str, Any]:
                info = fetch_service_info(f"{base}/v1", 5.0)
                calls[0] += 1
                return info if fetch_hook is None else fetch_hook(calls[0], info)

            result = ExerciseResult()
            try:
                exercise_capacity_one_endpoint(
                    _capacity_probe(base),
                    tmp_path,
                    fetch=fetch,
                    result=result,
                    qualification=TEST_QUALIFICATION,
                )
            finally:
                record["release"].set()
    finally:
        for connection in idle:
            connection.close()
        managed.close()
    return result, record


def test_capacity_one_exercise_observes_a_real_429_and_derives_evidence(
    tmp_path: Path, monkeypatch, dev
) -> None:
    result, record = _exercise(tmp_path, monkeypatch)
    assert [case["case"] for case in result.cases] == [
        "wrong_model",
        "mask_unsupported",
        "size_mismatch",
        "reference_overflow",
        REJECTION_CASE,
        "instruction",
    ]
    rejection = result.cases[4]
    assert (rejection["status"], rejection["code"]) == (429, "overloaded")
    assert rejection["held_request_in_flight"] is True
    assert rejection["sent_after_held_start_seconds"] >= POLL_SECONDS
    instruction = result.cases[5]
    assert instruction["candidate_check_passed"] is True and instruction["overall_mae"] >= 0.5
    assert [item["size"] for item in instruction["batches"]] == [1]
    assert result.capacity_rejection_observed is True
    assert result.completed_requests == 1 and result.rounds == []
    # The refused request never reached the scheduler: one batch, nothing rejected there.
    assert [len(batch) for batch in record["batches"]] == [1]
    after = result.service_info_after
    assert (after["concurrency"]["admitted"], after["concurrency"]["rejected"]) == (1, 0)
    assert after["active_endpoint_requests"] == 0 and after["model_resident"] is False
    assert (tmp_path / "candidate-instruction.png").is_file()

    binding = dev.settings.editor.openai_images_routes[CAPACITY_ROUTE]
    budget = managed_listener_budget(dev.settings.editor.local_services[CAPACITY_LISTENER])
    served = EditorCapabilities.model_validate(result.service_info_before["capabilities"])
    evidence = build_capacity_one_evidence(
        binding, served, result, report_sha256="a" * 64, listener_budget=budget
    )
    assert evidence.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    assert evidence.observed_concurrent_requests == 1
    assert evidence.capacity_rejection_observed is True
    assert evidence.reference_prompt_projection is None
    assert evidence.mask_transport is MaskTransport.NONE
    config = _load_with_binding(tmp_path, binding, evidence)
    assert config.max_concurrent_requests == 1
    assert config.capability_evidence.concurrency_mode is ConcurrencyMode.CAPACITY_ONE
    # The micro-batch rule never qualifies a capacity-one exercise.
    with pytest.raises(ImagesEditQualificationError, match="micro-batched"):
        build_capability_evidence(
            binding, served, result, report_sha256="a" * 64, listener_budget=budget
        )


def test_idle_connections_do_not_consume_the_one_admission_of_a_capacity_one_endpoint(
    tmp_path: Path, monkeypatch
) -> None:
    """S1: more open keep-alive connections than the retired reserved slots change nothing.

    Capacity one is the application's admission: the status read and the refused second
    request reach it and get its answers (the 429), never a listener-level 503.
    """

    result, record = _exercise(tmp_path, monkeypatch, idle_connections=6)
    rejection = result.cases[4]
    assert (rejection["status"], rejection["code"]) == (429, "overloaded")
    assert result.capacity_rejection_observed is True
    assert [len(batch) for batch in record["batches"]] == [1]


def test_a_rejection_case_is_kept_when_the_refusal_is_wrong(tmp_path: Path, monkeypatch) -> None:
    record = _gated_record()
    original = capacity._call_edit
    main_thread = threading.get_ident()

    def call(*args: Any, **kwargs: Any) -> Any:
        if threading.get_ident() != main_thread:
            return original(*args, **kwargs)
        # Test double: the concurrent second request is answered like uvicorn's 503
        # instead of the application's 429. The held edit stays real and held until the
        # refusal has been judged (released in ``finally`` below).
        return 503, None, None, 0.01

    monkeypatch.setattr(capacity, "_call_edit", call)
    app, managed = _capacity_one_app(record)
    result = ExerciseResult()
    try:
        with (
            loopback_server(app) as base,
            pytest.raises(ImagesEditQualificationError, match="not refused as overloaded"),
        ):
            try:
                exercise_capacity_one_endpoint(
                    _capacity_probe(base),
                    tmp_path,
                    fetch=lambda: fetch_service_info(f"{base}/v1", 5.0),
                    result=result,
                    qualification=TEST_QUALIFICATION,
                )
            finally:
                record["release"].set()
    finally:
        managed.close()
    (rejection,) = [case for case in result.cases if case["case"] == REJECTION_CASE]
    assert rejection["status"] == 503 and rejection["code"] is None
    assert rejection["held_request_in_flight"] is True
    assert result.capacity_rejection_observed is False


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda info: info.update(active_endpoint_requests=1), "not a capacity-one service"),
        (
            lambda info: info["capacity"].update(max_batch_size=2),
            "not a capacity-one service",
        ),
        (lambda info: info.pop("capacity"), "not a capacity-one service"),
        (lambda info: info.update(capabilities={"not": "capabilities"}), "capabilities are"),
        (
            lambda info: info.update(
                capabilities=_qwen_without_references().model_dump(mode="json")
            ),
            "not a capacity-one service",
        ),
    ],
)
def test_exercise_refuses_a_service_that_is_not_capacity_one(
    tmp_path: Path, monkeypatch, mutate: Any, message: str
) -> None:
    def first_reading(call: int, info: dict[str, Any]) -> dict[str, Any]:
        if call == 1:
            mutate(info)
        return info

    with pytest.raises(ImagesEditQualificationError, match=message):
        _exercise(tmp_path, monkeypatch, fetch_hook=first_reading)
    assert not (tmp_path / "source.png").exists()


def test_exercise_refuses_a_refusal_that_reached_the_scheduler(tmp_path: Path, monkeypatch) -> None:
    def admitted_refusal(call: int, info: dict[str, Any]) -> dict[str, Any]:
        if call == 2:  # the reading taken right after the refusals
            info["concurrency"]["admitted"] = 1
        return info

    with pytest.raises(ImagesEditQualificationError, match="refused request reached"):
        _exercise(tmp_path, monkeypatch, fetch_hook=admitted_refusal)
    assert not (tmp_path / "candidate-instruction.png").exists()


class _Client:
    def close(self) -> None:
        return None


def _held_harness(
    monkeypatch, *, held: Any, second: Any, active: Any
) -> tuple[Any, ExerciseResult]:
    """Drive ``_held_edit_with_rejection`` with test-double calls and readings."""

    caller = threading.current_thread()

    def call(*_args: Any, **_kwargs: Any) -> Any:
        # The held edit runs on its own thread; the second request on the caller's.
        return second() if threading.current_thread() is caller else held()

    monkeypatch.setattr(capacity, "_openai_client", lambda probe: _Client())
    monkeypatch.setattr(capacity, "_call_edit", call)
    probe = _capacity_probe("http://127.0.0.1:1", request_timeout_seconds=0.6, poll_seconds=0.05)
    result = ExerciseResult()

    def run() -> Any:
        return capacity._held_edit_with_rejection(
            probe,
            result,
            fetch=lambda: {"active_endpoint_requests": active()},
            check_alive=lambda: None,
        )

    return run, result


def test_held_edit_failures_are_named(monkeypatch) -> None:
    candidate = (200, None, b"png", 0.1)
    overloaded = (429, "overloaded", None, 0.01)
    # The held edit ended before any reading saw it in flight.
    run, _result = _held_harness(
        monkeypatch, held=lambda: candidate, second=lambda: overloaded, active=lambda: 0
    )
    with pytest.raises(ImagesEditQualificationError, match="ended before it was observed"):
        run()
    # The held edit never became active within the request bound.
    gate = threading.Event()

    def blocked() -> Any:
        gate.wait(timeout=5.0)
        return candidate

    run, _result = _held_harness(
        monkeypatch, held=blocked, second=lambda: overloaded, active=lambda: 0
    )
    try:
        with pytest.raises(ImagesEditQualificationError, match="never admitted"):
            run()
    finally:
        gate.set()
    # A second request that completes is not a capacity-one refusal.
    gate = threading.Event()
    run, result = _held_harness(
        monkeypatch, held=blocked, second=lambda: candidate, active=lambda: 1
    )
    try:
        with pytest.raises(ImagesEditQualificationError, match="not refused as overloaded"):
            run()
    finally:
        gate.set()
    assert result.cases[-1]["status"] == 200 and not result.capacity_rejection_observed

    # The held edit itself fails after the refusal was observed.
    def failing() -> Any:
        time.sleep(0.8)
        raise RuntimeError("held edit failed")

    run, result = _held_harness(
        monkeypatch, held=failing, second=lambda: overloaded, active=lambda: 1
    )
    with pytest.raises(ImagesEditQualificationError, match="held edit failed"):
        run()
    assert result.capacity_rejection_observed is True


def test_a_429_after_the_held_edit_finished_is_not_a_capacity_refusal(monkeypatch) -> None:
    """Independent QA (WP12-B2b): the 429 must arrive while the held edit is in flight.

    The second request waits (a join, not a wall-clock sleep) until the held edit's thread
    has ended, so its 429 no longer shows that one admission was occupied.
    """

    held_threads: list[threading.Thread] = []

    def held() -> Any:
        held_threads.append(threading.current_thread())
        return (200, None, b"png", 0.1)

    def late_overload() -> Any:
        deadline = time.monotonic() + 5.0
        while not held_threads and time.monotonic() < deadline:
            time.sleep(0.01)
        held_threads[0].join(timeout=5.0)
        assert not held_threads[0].is_alive()
        return (429, "overloaded", None, 0.01)

    run, result = _held_harness(monkeypatch, held=held, second=late_overload, active=lambda: 1)
    with pytest.raises(ImagesEditQualificationError, match="not refused as overloaded"):
        run()
    (rejection,) = [case for case in result.cases if case["case"] == REJECTION_CASE]
    assert (rejection["status"], rejection["code"]) == (429, "overloaded")
    assert rejection["held_request_in_flight"] is False
    assert result.capacity_rejection_observed is False


def _complete_result() -> ExerciseResult:
    return ExerciseResult(
        cases=[
            {"case": name}
            for name in (
                "wrong_model",
                "mask_unsupported",
                "size_mismatch",
                "reference_overflow",
                REJECTION_CASE,
                "instruction",
            )
        ],
        extension_fields_tested={"seed"},
        completed_requests=1,
        capacity_rejection_observed=True,
    )


def test_capacity_one_evidence_claims_only_what_was_observed(dev) -> None:
    binding = dev.settings.editor.openai_images_routes[CAPACITY_ROUTE]
    budget = managed_listener_budget(dev.settings.editor.local_services[CAPACITY_LISTENER])
    served = _capacity_one_capabilities()

    def build(exercise: Any, *, target: Any = binding, capabilities: Any = served) -> Any:
        return build_capacity_one_evidence(
            target, capabilities, exercise, report_sha256="b" * 64, listener_budget=budget
        )

    complete = _complete_result()
    assert build(complete).observed_concurrent_requests == 1
    together = RoundObservation(0, 2, (2,), True, 2, (3.0,), 3.0, (1.0, 1.0), (1.0,))
    for exercise, message in (
        (dataclasses.replace(complete, capacity_rejection_observed=False), "not observed"),
        (dataclasses.replace(complete, completed_requests=2), "not observed"),
        (dataclasses.replace(complete, rounds=[together]), "not observed"),
        (dataclasses.replace(complete, cases=complete.cases[:-1]), "missing a required case"),
        (dataclasses.replace(complete, extension_fields_tested=set()), "extension field"),
        (dataclasses.replace(complete, observed_reference_images=1), "instruction-only"),
        (
            dataclasses.replace(
                complete,
                reference_prompt={"projection": "edit_instruction_v06", "sha256": "0" * 64},
            ),
            "instruction-only",
        ),
    ):
        with pytest.raises(ImagesEditQualificationError, match=message):
            build(exercise)
    micro = _qwen_without_references()
    # A WeeLLM label never publishes evidence without its listener budget.
    with pytest.raises(ImagesEditQualificationError, match="does not form evidence"):
        build_capacity_one_evidence(
            binding, served, complete, report_sha256="b" * 64, listener_budget=None
        )
    for target, capabilities, message in (
        (binding.model_copy(update={"max_concurrent_requests": 2}), served, "not one request"),
        (binding, micro, "not one request"),
        (binding.model_copy(update={"mask_encoding": "openai_alpha"}), served, "instruction-only"),
        (binding.model_copy(update={"max_reference_images": 1}), served, "instruction-only"),
        (binding.model_copy(update={"model": "another-model"}), served, "model identity"),
    ):
        with pytest.raises(ImagesEditQualificationError, match=message):
            build(complete, target=target, capabilities=capabilities)


def test_dev_capacity_one_route_is_a_separate_listener(dev) -> None:
    editor = dev.settings.editor
    local = editor.local_services[CAPACITY_LISTENER]
    assert local.concurrency_mode == "capacity_one"
    assert (local.source_max_side, local.source_max_pixels) == (2048, 4_194_304)
    assert (local.max_concurrent_requests, local.max_batch_size, local.max_queue_depth) == (1, 1, 1)
    assert local.batch_window_milliseconds == 0 and not local.reference_evaluation_enabled
    assert local.service is not None and local.service.port == 8103
    assert local.service.concurrency_evidence_path is None
    assert CAPACITY_LISTENER not in editor.services
    binding = editor.openai_images_routes[CAPACITY_ROUTE]
    assert binding.max_concurrent_requests == 1 and binding.max_reference_images == 0
    assert binding.request_timeout_seconds >= local.end_to_end_deadline_seconds
    # WP8's micro-batch listener keeps 1536x1024 and its two-request batch.
    qwen = editor.local_services["qwen-image"]
    assert (qwen.source_max_side, qwen.max_batch_size, qwen.concurrency_mode) == (
        1536,
        2,
        "micro_batch",
    )
    correction = dev.settings.correction
    if correction is not None:
        assert CAPACITY_ROUTE not in correction.candidate_policy.ordered_service_ids


def test_plan_binds_the_capacity_one_route(dev, tmp_path: Path) -> None:
    resolved, sha256 = _tmp_project(dev, tmp_path, source=_qwen_source())
    inputs = {
        "route_id": CAPACITY_ROUTE,
        "source_path": Path("runs/source.png"),
        "source_sha256": sha256,
        "output_directory": Path("runs/out"),
        "prompt": PROMPT,
        "seed": 11,
        "poll_milliseconds": 200,
    }
    plan = plan_capacity_one_qualification(resolved, **inputs)
    assert (plan.service_id, plan.port) == ("qwen-image-2048-editor", 8103)
    assert plan.probe.concurrency == 1 and plan.probe.references == ()
    assert plan.probe.strength is None and plan.probe.reference_prompt_projection is None
    assert plan.local.concurrency_mode == "capacity_one"
    # The micro-batch route is refused, and a capacity-one listener that claims two
    # requests is not a capacity-one binding.
    with pytest.raises(ImagesEditQualificationError, match="concurrency mode"):
        plan_capacity_one_qualification(resolved, **{**inputs, "route_id": QWEN_ROUTE})
    editor = resolved.settings.editor
    wide = editor.model_copy(
        update={
            "local_services": {
                **editor.local_services,
                CAPACITY_LISTENER: editor.local_services[CAPACITY_LISTENER].model_copy(
                    update={"max_concurrent_requests": 2}
                ),
            },
            "openai_images_routes": {
                **editor.openai_images_routes,
                CAPACITY_ROUTE: editor.openai_images_routes[CAPACITY_ROUTE].model_copy(
                    update={"max_concurrent_requests": 2}
                ),
            },
        }
    )
    widened = dataclasses.replace(
        resolved, settings=resolved.settings.model_copy(update={"editor": wide})
    )
    with pytest.raises(ImagesEditQualificationError, match="not a capacity-one"):
        plan_capacity_one_qualification(widened, **inputs)


def test_capacity_one_scope_binds_both_drivers() -> None:
    assert IMPLEMENTATION_FILES[0] == "images_edit_capacity_one_qualification.py"
    # WP12-B2d: the micro-batch scope is import-closed, so it already names the
    # capacity-one listener module this driver serves.
    assert "qwen21_capacity_one.py" in SERVED_IMPLEMENTATION_FILES
    assert set(SERVED_IMPLEMENTATION_FILES) < set(IMPLEMENTATION_FILES)
    # Outside the micro-batch scope, so adding it did not stale micro-batch evidence.
    assert "images_edit_capacity_one_qualification.py" not in SERVED_IMPLEMENTATION_FILES
    assert implementation_sha256(IMPLEMENTATION_FILES) != implementation_sha256()
    assert CAPACITY_ONE_MODE.listener_mode == "capacity_one"
    assert CAPACITY_ONE_MODE.implementation_files == IMPLEMENTATION_FILES


def test_the_managed_listener_no_longer_reserves_or_passes_a_uvicorn_connection_limit() -> None:
    import inspect

    import image_correction.managed_service_server as server_module

    for name in (
        "LISTENER_RESERVED_SLOTS",
        "CAPACITY_ONE_LISTENER_RESERVED_SLOTS",
        "_reserved_slots",
    ):
        assert not hasattr(server_module, name), name
    assert (
        "limit_concurrency"
        not in inspect.signature(server_module.ManagedServiceRunner.__call__).parameters
    )


def _capacity_job(port: int, record: dict[str, Any]) -> type:
    """Test double for WindowsJob: "spawning" serves the capacity-one app in a thread."""

    class _Process:
        def __init__(self, thread: threading.Thread) -> None:
            self._thread = thread

        def poll(self) -> int | None:
            return None if self._thread.is_alive() else 0

        def wait(self, timeout: float) -> int:
            self._thread.join(timeout)
            if self._thread.is_alive():
                raise subprocess.TimeoutExpired("in-process", timeout)
            return 0

        def close(self) -> None:
            return None

    class _Job:
        spawned: ClassVar[list[dict[str, Any]]] = []

        def __init__(self) -> None:
            self._server: uvicorn.Server | None = None
            self._managed: Any = None
            self._terminated = False

        def spawn_project_python(self, **kwargs: Any) -> _Process:
            _Job.spawned.append(kwargs)
            served, self._managed = _capacity_one_app(record)
            self._server = uvicorn.Server(
                uvicorn.Config(
                    served,
                    host="127.0.0.1",
                    port=port,
                    log_level="warning",
                    lifespan="off",
                    ws="none",
                )
            )
            thread = threading.Thread(target=self._server.run, daemon=True)
            thread.start()
            return _Process(thread)

        def process_ids(self) -> tuple[int, ...]:
            return () if self._terminated else (os.getpid(),)

        def terminate(self) -> None:
            self._terminated = True
            record["release"].set()
            if self._server is not None:
                self._server.should_exit = True

        def close(self) -> None:
            if self._managed is not None:
                self._managed.close()

    return _Job


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_runner_publishes_capacity_one_evidence_through_an_in_process_endpoint(
    dev, tmp_path: Path, monkeypatch
) -> None:
    import image_correction.images_edit_qualification as driver

    resolved, sha256 = _tmp_project(dev, tmp_path, source=_qwen_source())
    plan = plan_capacity_one_qualification(
        resolved,
        route_id=CAPACITY_ROUTE,
        source_path=Path("runs/source.png"),
        source_sha256=sha256,
        output_directory=Path("runs/out"),
        prompt=PROMPT,
        seed=11,
        poll_milliseconds=200,
    )
    port = free_port()
    url = f"http://127.0.0.1:{port}/v1"
    plan = dataclasses.replace(
        plan,
        port=port,
        service_base_url=url,
        readiness_timeout_seconds=10.0,
        teardown_timeout_seconds=8.0,
        probe=dataclasses.replace(
            plan.probe,
            base_url=url,
            settle_timeout_seconds=5.0,
            request_timeout_seconds=HOLD_SECONDS + 5.0,
        ),
    )
    record = _gated_record()
    _release_on_refusal(monkeypatch, record)
    job = _capacity_job(port, record)
    monkeypatch.setattr(driver, "WindowsJob", job)
    monkeypatch.setattr(driver, "_weellm_process_config", lambda resolved, local: None)
    monkeypatch.setattr(driver, "_verify_installed_weellm", lambda: None)
    monkeypatch.setattr(driver, "project_editor_environment", lambda config: {})
    monkeypatch.setattr(driver, "project_editor_python", lambda root: Path("python"))
    monkeypatch.setattr(driver, "_gpu_memory_snapshot", lambda ids: [dict(_BOARD)])
    summary = run_capacity_one_qualification(resolved, plan, config_path=Path("configs/dev.yaml"))
    assert summary["status"] == "passed"
    assert job.spawned[0]["argv"][-1] == "qwen-image-2048-editor"
    root = resolved.project_paths.root
    report = json.loads((root / summary["report"]).read_text(encoding="utf-8"))
    assert report["schema_version"] == "images_edit_capacity_one_qualification_v6"
    # R2 P4a (D3): the served listener's package is recorded.
    assert report["package_identity"]["package_id"] == "qwen-image-2.1-weellm-components-v1"
    assert report["package_identity"]["weight_format"] == "gguf"
    assert report["test"] == "managed_images_edit_capacity_one_endpoint"
    assert report["listener_mode"] == "capacity_one"
    assert report["capacity_rejection_observed"] is True
    assert set(report["implementation_files"]) == set(IMPLEMENTATION_FILES)
    assert report["implementation_sha256"] == implementation_sha256(IMPLEMENTATION_FILES)
    assert report["served"]["capacity"]["max_concurrent_requests"] == 1
    assert report["rounds"] == [] and report["arrival_gaps"]["rounds"] == 0
    assert report["scheduler_after"]["admitted"] == 1
    assert report["scheduler_after"]["rejected"] == 0
    evidence_path = root / summary["evidence"]
    assert hashlib.sha256(evidence_path.read_bytes()).hexdigest() == summary["evidence_sha256"]
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    # R3-A1: Qwen evidence is v7 (it records the image tag style).
    assert evidence["evidence_revision"] == "openai_images_edit_probe_v7"
    assert evidence["concurrency_mode"] == "capacity_one"
    assert evidence["observed_concurrent_requests"] == 1
    assert evidence["capacity_rejection_observed"] is True
    assert evidence["report_sha256"] == summary["report_sha256"]
    assert evidence["managed_listener_budget"]["backend"] == "qwen_image_2_1"


@pytest.mark.skipif(sys.platform != "win32", reason="the live runner is Windows-Job only")
def test_runner_refuses_a_micro_batch_plan_before_anything_starts(dev, tmp_path: Path) -> None:
    resolved, sha256 = _tmp_project(dev, tmp_path, source=_qwen_source())
    plan = plan_capacity_one_qualification(
        resolved,
        route_id=CAPACITY_ROUTE,
        source_path=Path("runs/source.png"),
        source_sha256=sha256,
        output_directory=Path("runs/out"),
        prompt=PROMPT,
        seed=11,
        poll_milliseconds=200,
    )
    micro = dataclasses.replace(
        plan, local=plan.local.model_copy(update={"concurrency_mode": "micro_batch"})
    )
    with pytest.raises(ImagesEditQualificationError, match="concurrency mode"):
        run_capacity_one_qualification(resolved, micro, config_path=Path("configs/dev.yaml"))
    assert not (resolved.project_paths.root / "runs" / "out").exists()


def test_cli_reports_a_refused_plan_without_starting_anything(capsys) -> None:
    arguments = [
        "--project-root",
        str(ROOT),
        "--config",
        "configs/dev.yaml",
        "--route-id",
        CAPACITY_ROUTE,
        "--source",
        "runs/does-not-exist/source.png",
        "--source-sha256",
        "0" * 64,
        "--output-dir",
        "runs/wp12b2b-cpu-test-never-created",
        "--prompt",
        PROMPT,
        "--seed",
        "1",
        # 81730098 (G9c) replaced the source poll floor by "positive": zero is the refused value.
        "--poll-milliseconds",
        "0",
    ]
    assert main(arguments) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "poll interval is outside its bound",
    }
    missing = [*arguments[:3], "configs/does-not-exist.yaml", *arguments[4:]]
    assert main(missing) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
    assert not (ROOT / "runs" / "wp12b2b-cpu-test-never-created").exists()
