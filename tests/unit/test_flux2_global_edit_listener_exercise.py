"""The global-edit qualification exercise against the real FLUX listener app (decision 300).

Requirements: R-193, R-194, R-195. The endpoint is the real ``create_editor_app`` served by
uvicorn on a loopback port; only the diffusion pipeline is the labelled CPU double of
``test_flux2_generation`` (no GPU, model, ``editor-serve`` process or paid call), so this is
not live inference evidence. A listener that enforces its declared capacity one makes the
driver pass (second concurrent edit refused 429 ``overloaded``, first edit served); a listener
that admits and queues the second edit makes the driver fail closed without a rejection.
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_flux2_generation import (
    RegularPipeline,
    backend,
    global_policy,
    policy,
    service,
)
from test_local_editor import png
from wp12_tls_material import loopback_server

import image_correction.editor_service as editor_service
import image_correction.images_edit_capacity_one_qualification as capacity
from image_correction.editor_service import create_editor_app
from image_correction.flux2_global_edit_qualification import (
    OTHER_OUTCOME,
    QUEUED_OUTCOME,
    REJECTED_OUTCOME,
    exercise_global_edit_endpoint,
)
from image_correction.images_edit_capacity_one_qualification import REJECTION_CASE
from image_correction.images_edit_qualification import (
    ExerciseResult,
    ImagesEditQualificationError,
    fetch_service_info,
)
from tests.support.qualification import TEST_QUALIFICATION

POLL_SECONDS = 0.2
SIDE = 16
CONNECTION_LIMIT = 8


def _listener(project_tmp: Path) -> tuple[Any, Any, RegularPipeline]:
    pipe = RegularPipeline()
    pipe.entered, pipe.release = threading.Event(), threading.Event()
    managed = service(backend(project_tmp, pipe))
    app = create_editor_app(
        managed,
        images_edit=SimpleNamespace(mask_encoding="openai_alpha", extension_fields=("seed",)),
        images_generations=policy(),
        generation_root=project_tmp,
        generation_deployment={},
        flux_global_edit=global_policy(),
        global_configuration={},
    )
    return app, managed, pipe


def _settled(managed: Any) -> None:
    original = managed.lifecycle_snapshot

    def lifecycle_snapshot() -> dict[str, Any]:
        # Test double: the pipeline double has no worker process, so the real
        # process-reaped predicate is replaced by "no model resident".
        snapshot: dict[str, Any] = original()
        snapshot["cleanup_verified"] = not managed.model_resident
        return snapshot

    managed.lifecycle_snapshot = lifecycle_snapshot


def _probe(base_url: str, model: str) -> Any:
    from test_images_edit_qualification import _probe as shared_probe

    return shared_probe(
        base_url,
        model=model,
        source=png(SIDE, SIDE, color=(1, 2, 3)),
        width=SIDE,
        height=SIDE,
        mask_encoding="none",
        strength=None,
        concurrency=1,
        rounds=1,
        served_reference_limit=0,
        poll_seconds=POLL_SECONDS,
        request_timeout_seconds=20.0,
        max_image_pixels=4096,
    )


def _release_after_second_request(monkeypatch: pytest.MonkeyPatch, pipe: RegularPipeline) -> None:
    """Release the held edit once the concurrent second request has been answered."""

    original = capacity._call_edit

    def call(*args: Any, **kwargs: Any) -> Any:
        outcome = original(*args, **kwargs)
        if outcome[0] != 200:
            assert pipe.release is not None
            pipe.release.set()
        return outcome

    monkeypatch.setattr(capacity, "_call_edit", call)


def _exercise(
    base: str, managed: Any, tmp_path: Path, result: ExerciseResult | None = None
) -> ExerciseResult:
    return exercise_global_edit_endpoint(
        _probe(base, managed.capabilities.model_id),
        tmp_path,
        fetch=lambda: fetch_service_info(f"{base}/v1", 5.0),
        result=result,
        qualification=TEST_QUALIFICATION,
    )


def test_a_listener_that_enforces_capacity_one_passes_the_exercise(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, managed, pipe = _listener(project_tmp)
    _settled(managed)
    _release_after_second_request(monkeypatch, pipe)
    try:
        with loopback_server(app, limit_concurrency=CONNECTION_LIMIT) as base:
            try:
                result = _exercise(base, managed, tmp_path)
            finally:
                assert pipe.release is not None
                pipe.release.set()
    finally:
        managed.close(timeout_seconds=30)
    rejection = next(case for case in result.cases if case["case"] == REJECTION_CASE)
    assert (rejection["status"], rejection["code"]) == (429, "overloaded")
    assert rejection["second_request_outcome"] == REJECTED_OUTCOME
    assert rejection["held_request_in_flight"] is True
    assert result.capacity_rejection_observed and result.completed_requests == 1
    # The first edit was served; the refused one never reached the pipeline.
    assert len(pipe.calls) == 1


def test_a_listener_that_admits_the_second_global_edit_fails_closed(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Test double of the pre-decision-300 listener: the global admission is as wide as the
    # listener-wide one, so the second edit is admitted instead of refused. Whatever the
    # double then answers (a queued 200 is classified ``queued`` in the driver unit tests),
    # the driver must record no rejection and write no evidence.
    original = editor_service._EndpointAdmission
    sizes: list[int] = []

    def widened(capacity_: int) -> Any:
        sizes.append(capacity_)
        return original(capacity_ + 1 if len(sizes) == 2 else capacity_)

    monkeypatch.setattr(editor_service, "_EndpointAdmission", widened)
    app, managed, pipe = _listener(project_tmp)
    _settled(managed)
    assert sizes == [2, 1]
    assert pipe.release is not None
    timer = threading.Timer(2.0, pipe.release.set)
    timer.start()
    result = ExerciseResult()
    try:
        with loopback_server(app, limit_concurrency=CONNECTION_LIMIT) as base:
            try:
                with pytest.raises(ImagesEditQualificationError, match="not refused as overloaded"):
                    _exercise(base, managed, tmp_path, result)
            finally:
                pipe.release.set()
    finally:
        timer.cancel()
        managed.close(timeout_seconds=30)
    rejection = result.cases[-1]
    assert rejection["case"] == REJECTION_CASE and rejection["status"] != 429
    assert rejection["second_request_outcome"] in {QUEUED_OUTCOME, OTHER_OUTCOME}
    assert rejection["second_request_outcome"] != REJECTED_OUTCOME
    assert not result.capacity_rejection_observed
