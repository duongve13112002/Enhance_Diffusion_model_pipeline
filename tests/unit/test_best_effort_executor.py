"""R3-ALWAYS-IMAGE B3b-2: the Images Edit route's plan-less call (``best_effort``).

Evidence class: ``mock_contract``. Case 1 drives the real executor, adapter and OpenAI SDK
against the test-owned loopback mock (a mask-free FLUX.2 Klein route). Case 2 injects the
executor's controls (the pattern of ``qwen_dispatch``) with a labelled transport that records the
``EditRequest`` it is given, because no tracked example profile pairs a hard-mask capability with a
local mock. No real runtime, GPU, network or credential is used.
"""

from __future__ import annotations

import hashlib
import io
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from test_editor_contracts import capabilities as contract_capabilities
from test_openai_images_correction_route import DUMMY_KEY, MODEL, build_executor

import image_correction.openai_images_correction_route as route_module
from image_correction import best_effort_edit as effort
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    EditRequest,
    MaskTransport,
)
from image_correction.openai_images_correction_route import (
    OpenAIImagesCorrectionRouteError,
    OpenAIImagesCorrectionRouteExecutor,
    _TransportGate,
)
from tests.support.images_edit_mocks import VLLM_OMNI_FLUX2_KLEIN, running_mock

SIZE = (16, 16)
PROMPT = "Replace the red car with a blue bicycle."


def png(color: tuple[int, int, int] = (40, 80, 120)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", SIZE, color).save(out, format="PNG")
    return out.getvalue()


def mask_png() -> bytes:
    image = Image.new("L", SIZE, 0)
    image.paste(255, (3, 2, 11, 13))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


class AssetsRuntime:
    """Labelled double of the digest-checked request-asset loader."""

    def __init__(
        self,
        *,
        source: bytes,
        user_mask: bytes | None = None,
        allow_cloud: bool = False,
        preservation_mode: str = "semantic",
        references: tuple[str, ...] = (),
        user_references: tuple[Any, ...] = (),
        allow_pose_change: bool = False,
        allow_layout_change: bool = False,
    ) -> None:
        self.source, self.user_mask = source, user_mask
        self.user_references = user_references
        self.allow_cloud, self.preservation_mode = allow_cloud, preservation_mode
        self.references = references
        # The request model's defaults (``CorrectionPolicy``): both changes are forbidden.
        self.allow_pose_change, self.allow_layout_change = allow_pose_change, allow_layout_change
        self.loads = 0

    def load_request_assets(self, job_id: str, *, cloud_editor: bool, evaluated_at: Any) -> Any:
        self.loads += 1
        return SimpleNamespace(
            request=SimpleNamespace(
                original_prompt=PROMPT,
                explicit_reference_ids=self.references,
                policy=SimpleNamespace(
                    allow_cloud=self.allow_cloud,
                    preservation_mode=self.preservation_mode,
                    allow_pose_change=self.allow_pose_change,
                    allow_layout_change=self.allow_layout_change,
                ),
            ),
            references=SimpleNamespace(editor_references=()),
            source_bytes=self.source,
            user_mask=self.user_mask,
            user_references=self.user_references,
        )


def context_for(executor: Any, job_id: str, *, cancelled: bool = False) -> effort.BestEffortContext:
    execution = executor._resolved.settings.execution
    return effort.BestEffortContext(
        job_id=job_id,
        ordinal=0,
        service_id=executor._service_id,
        capability_id=executor._capabilities.capability_id,
        deadline_monotonic=time.monotonic() + 60,
        max_logical_calls=1,
        max_safe_transport_attempts=1,
        retry_ambiguous_outcomes=False,
        gpu_ids=execution.gpu_ids,
        max_gpu_workers=execution.max_gpu_workers,
        cancel_requested=lambda: cancelled,
    )


def test_a_mask_free_route_sends_the_prompt_and_the_source_and_no_mask(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = png()
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _registry, _runtime, _capabilities = build_executor(
            project_tmp, mock, monkeypatch
        )
        assets = AssetsRuntime(source=source)
        executor._runtime_loader = lambda: assets  # type: ignore[assignment]
        output = executor.best_effort(context_for(executor, "be-job"))

    assert output.result.status is EditorResultStatus.COMPLETED
    assert effort.check_candidate(output) is None
    assert output.source_sha256 == hashlib.sha256(source).hexdigest()
    assert output.user_mask_sha256 is None
    (received,) = mock.requests
    fields = received.fields()
    assert PROMPT in fields["prompt"][0]
    assert [part.data for part in received.image_parts()] == [source]
    assert not received.files("mask", "mask_image")
    # The caller's lifecycle contract: nothing stays owned or leased after the call.
    assert executor._calls == {} and executor._transport_slots._active == 0
    assert assets.loads == 2  # loaded once, re-verified once immediately before dispatch


@pytest.mark.parametrize(
    ("pose", "layout"), [(True, True), (False, True), (True, False), (False, False)]
)
def test_the_sent_prompt_asks_to_keep_a_forbidden_pose_or_layout(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, pose: bool, layout: bool
) -> None:
    """Decision 409 end to end on a real route: the wire prompt carries the keep texts."""

    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _registry, _runtime, _capabilities = build_executor(
            project_tmp, mock, monkeypatch
        )
        executor._runtime_loader = lambda: AssetsRuntime(  # type: ignore[assignment]
            source=png(), allow_pose_change=pose, allow_layout_change=layout
        )
        output = executor.best_effort(context_for(executor, "be-keep"))
    (received,) = mock.requests
    prompt = received.fields()["prompt"][0]
    assert (effort._KEEP_POSE_TEXT in prompt) is (not pose)
    assert (effort._KEEP_LAYOUT_TEXT in prompt) is (not layout)
    assert PROMPT in prompt
    assert (output.allow_pose_change, output.allow_layout_change) == (pose, layout)


@pytest.mark.parametrize(
    "changes",
    [
        {"allow_cloud": True, "references": ("ref-1",)},
        {"preservation_mode": "pixel_exact"},
        # E1c: a plan-less call has no reference seam, so user references are refused, not dropped.
        {"user_references": ("user-reference-stand-in",)},
    ],
)
def test_a_request_a_plan_less_edit_must_not_serve_is_refused_before_any_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _registry, _runtime, _capabilities = build_executor(
            project_tmp, mock, monkeypatch
        )
        executor._runtime_loader = lambda: AssetsRuntime(  # type: ignore[assignment]
            source=png(), **changes
        )
        with pytest.raises(OpenAIImagesCorrectionRouteError, match="best-effort request"):
            executor.best_effort(context_for(executor, "be-refused"))
    assert mock.requests == []
    assert executor._calls == {}


def test_a_mask_free_route_never_takes_a_user_mask(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _registry, _runtime, _capabilities = build_executor(
            project_tmp, mock, monkeypatch
        )
        executor._runtime_loader = lambda: AssetsRuntime(  # type: ignore[assignment]
            source=png(), user_mask=mask_png()
        )
        with pytest.raises(effort.BestEffortError) as error:
            executor.best_effort(context_for(executor, "be-masked-free"))
    assert error.value.code == effort.FAILED_MASK
    assert mock.requests == []


def test_a_cancelled_job_makes_no_call(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with running_mock(
        VLLM_OMNI_FLUX2_KLEIN, served_model=MODEL, expected_api_key=DUMMY_KEY
    ) as mock:
        executor, _registry, _runtime, _capabilities = build_executor(
            project_tmp, mock, monkeypatch
        )
        executor._runtime_loader = lambda: AssetsRuntime(source=png())  # type: ignore[assignment]
        with pytest.raises(OpenAIImagesCorrectionRouteError, match="deadline unavailable"):
            executor.best_effort(context_for(executor, "be-cancelled", cancelled=True))
    assert mock.requests == []


def hard_mask_executor(
    monkeypatch: pytest.MonkeyPatch, assets: AssetsRuntime, transport_log: list[EditRequest]
) -> Any:
    """The executor with a hard-mask capability and a labelled transport that records requests."""

    from test_openai_images_editor import config

    capabilities = contract_capabilities(mask_transport=MaskTransport.NATIVE_MASK)
    executor = object.__new__(OpenAIImagesCorrectionRouteExecutor)
    executor._service_id = "sdxl"
    executor._capabilities = capabilities
    executor._config = config().model_copy(update={"max_input_pixels": 1_024})
    executor._prompt_token_counter = None
    executor._resolved = SimpleNamespace(
        settings=SimpleNamespace(
            execution=SimpleNamespace(gpu_ids=(0,), max_gpu_workers=1, max_edit_rounds=1)
        )
    )
    executor._cloud_editor = False
    executor._editor_placed_only = False
    executor._transport_slots = _TransportGate(2)
    executor._lock, executor._calls = threading.Lock(), {}
    executor._runtime_loader = lambda: assets
    executor._source_geometry = SimpleNamespace(size_multiple=1, max_pixels=1_024)
    # Labelled double: the prompt token guard belongs to the FLUX/Qwen route classes and is
    # covered on the real mask-free route above; this capability class has none.
    executor._prompt_budget_refusal = lambda *_args: None

    async def transport(_owned: Any, _config: Any, sent: EditRequest, _compiled: Any) -> Any:
        transport_log.append(sent)
        return EditorResult(
            request_id=sent.request_id,
            capability_id=sent.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED,
            reason_codes=("labelled_transport_reached",),
        )

    executor._run_call = transport

    def run_labelled_transport(coroutine: Any) -> EditorResult:
        try:
            coroutine.send(None)
        except StopIteration as done:
            return done.value
        finally:
            coroutine.close()
        pytest.fail("labelled transport unexpectedly suspended")

    monkeypatch.setattr(route_module.asyncio, "run", run_labelled_transport)
    return executor


def test_a_hard_mask_route_sends_exactly_the_request_mask(monkeypatch: pytest.MonkeyPatch) -> None:
    """E8: the transport receives the request's mask (byte equal, so pixel equal) and no other."""

    source, mask = png(), mask_png()
    sent: list[EditRequest] = []
    executor = hard_mask_executor(monkeypatch, AssetsRuntime(source=source, user_mask=mask), sent)
    output = executor.best_effort(context_for(executor, "be-hard"))
    assert sent, (output.result.status, output.result.reason_codes)
    (request,) = sent
    assert request.native_mask is not None and request.region_guide is None
    assert request.native_mask.image.data == mask
    with (
        Image.open(io.BytesIO(request.native_mask.image.data)) as got,
        Image.open(io.BytesIO(mask)) as want,
    ):
        assert (got.mode, got.size, got.tobytes()) == (want.mode, want.size, want.tobytes())
    assert request.source.data == source
    assert request.requirements[0].text == PROMPT
    assert request.references == () and request.transport_prompt is None
    assert output.user_mask_sha256 == hashlib.sha256(mask).hexdigest()
    assert executor._calls == {} and executor._transport_slots._active == 0


def test_a_hard_mask_route_without_a_mask_makes_no_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hard-mask capability cannot run mask-free: the coordinator returns the source instead."""

    sent: list[EditRequest] = []
    executor = hard_mask_executor(monkeypatch, AssetsRuntime(source=png()), sent)
    with pytest.raises(effort.BestEffortError) as error:
        executor.best_effort(context_for(executor, "be-hard-none"))
    assert error.value.code == effort.FAILED_MASK
    assert sent == []
    assert executor._calls == {} and executor._transport_slots._active == 0


def test_a_source_outside_the_routes_geometry_makes_no_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[EditRequest] = []
    executor = hard_mask_executor(
        monkeypatch, AssetsRuntime(source=png(), user_mask=mask_png()), sent
    )
    executor._source_geometry = SimpleNamespace(size_multiple=7, max_pixels=1_024)
    with pytest.raises(OpenAIImagesCorrectionRouteError, match="geometry"):
        executor.best_effort(context_for(executor, "be-geometry"))
    assert sent == [] and executor._calls == {}
