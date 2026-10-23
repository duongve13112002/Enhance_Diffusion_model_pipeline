"""Backend handling of the served Images Edit transport fields (R2 WP12-A2).

Every model here is an explicitly labelled test double; no model, GPU or network is used.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from test_flux2_editor import (
    FakeFiniteResult,
    FakeGenerator,
    FakeTensor,
    NativePipeline,
    flux_capabilities,
)
from test_flux2_editor import backend_config as flux_backend_config
from test_local_editor import backend_config as sdxl_backend_config
from test_local_editor import (  # noqa: F401  (fixture re-export)
    injected_snapshot_verifier,
    make_request,
    png,
)
from test_qwen21_editor import backend as qwen_backend
from test_qwen21_editor import qwen_config
from test_qwen21_editor import request as qwen_request

from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_concurrency_smoke import ServiceBatchEvidence
from image_correction.editor_contracts import EditRequest
from image_correction.editor_service import _REFERENCE_CAPABILITY_PREFIXES
from image_correction.flux2_editor import Flux2KleinNativeMaskBackend
from image_correction.local_editor import (
    EditorWorkItem,
    LocalEditorError,
    SdxlDiffusersBackend,
    batch_strength,
    request_prompt_text,
    sdxl_native_prompt,
)
from image_correction.qwen21_editor import (
    QWEN21_BACKEND_ID,
    QWEN21_MAX_REFERENCE_IMAGES,
    QWEN21_PROMPT_RESERVED_TOKEN,
)
from tests.support.precision import cuda_allocator_double, precision_backends


def with_transport(request: EditRequest, **fields: object) -> EditRequest:
    """Rebuild a request through full validation with served transport fields."""

    return EditRequest.model_validate({**request.model_dump(mode="python"), **fields})


class RecordingSdxlPipeline:
    """Test double of the pinned SDXL inpaint pipeline that records each native call."""

    def __init__(self) -> None:
        self.vae = SimpleNamespace(enable_tiling=lambda: None, enable_slicing=lambda: None)
        self.calls: list[dict[str, Any]] = []

    def enable_model_cpu_offload(self, **_kwargs: object) -> None:
        return None

    def __call__(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        size = (kwargs["width"], kwargs["height"])
        return SimpleNamespace(images=[Image.new("RGB", size, (9, 8, 7)) for _ in kwargs["prompt"]])


def sdxl_backend(root: Path) -> tuple[SdxlDiffusersBackend, RecordingSdxlPipeline]:
    pipeline = RecordingSdxlPipeline()
    torch = SimpleNamespace(
        backends=precision_backends(),
        get_float32_matmul_precision=lambda: "highest",
        float16="torch.float16",
        Generator=FakeGenerator,
        cuda=cuda_allocator_double(),
    )
    backend = SdxlDiffusersBackend(
        sdxl_backend_config(root),
        pipeline_loader=lambda *_args, **_kwargs: pipeline,
        torch_loader=lambda: torch,  # type: ignore[arg-type,return-value]
    )
    return backend, pipeline


def flux_backend(root: Path) -> tuple[Flux2KleinNativeMaskBackend, NativePipeline]:
    pipeline = NativePipeline()
    torch = SimpleNamespace(
        backends=precision_backends(),
        Generator=FakeGenerator,
        Tensor=FakeTensor,
        isfinite=lambda tensor: FakeFiniteResult(tensor.finite),
        cuda=SimpleNamespace(empty_cache=lambda: None),
    )
    backend = Flux2KleinNativeMaskBackend(
        flux_backend_config(root), pipeline_loader=lambda _config: (pipeline, torch)
    )
    return backend, pipeline


def flux_request(request_id: str, **fields: object) -> EditRequest:
    base = make_request(
        request_id,
        active_capabilities=flux_capabilities(),
        source_bytes=png(16, 16, color=(1, 2, 3)),
        mask_bytes=png(16, 16, color=255),
    )
    return with_transport(base, **fields) if fields else base


def test_unset_transport_fields_are_omitted_from_every_serialization() -> None:
    request = make_request("transport-unset")
    dumped = request.model_dump(mode="python")
    assert "transport_prompt" not in dumped and "strength" not in dumped
    served = with_transport(request, transport_prompt="paint it blue", strength=0.5)
    served_dump = served.model_dump(mode="python")
    assert served_dump["transport_prompt"] == "paint it blue"
    assert served_dump["strength"] == 0.5
    assert EditRequest.model_validate(served_dump) == served


@pytest.mark.parametrize(
    "fields",
    [
        {"transport_prompt": "   "},
        {"transport_prompt": "a\x00b"},
        {"transport_prompt": ""},
        {"strength": 0.0},
        {"strength": 1.0},
        {"strength": 1},
    ],
)
def test_transport_fields_are_validated(fields: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        with_transport(make_request("transport-invalid"), **fields)


def test_request_prompt_text_prefers_the_transport_prompt() -> None:
    request = make_request("transport-prompt")
    assert request_prompt_text(request) == compile_edit_instruction(request).text
    served = with_transport(request, transport_prompt="exact caller prompt")
    assert request_prompt_text(served) == "exact caller prompt"


def test_batch_strength_uses_one_effective_value_or_refuses() -> None:
    assert batch_strength((None, None), 0.8) == 0.8
    assert batch_strength((0.5, 0.5), 0.8) == 0.5
    # An override equal to the configured value is the same native call.
    assert batch_strength((None, 0.8), 0.8) == 0.8
    with pytest.raises(LocalEditorError) as mixed:
        batch_strength((None, 0.5), 0.8)
    assert mixed.value.code == "incompatible_batch"
    with pytest.raises(LocalEditorError) as invalid:
        batch_strength((float("nan"),), 0.8)
    assert invalid.value.code == "invalid_request"
    with pytest.raises(LocalEditorError):
        batch_strength((True,), 0.8)  # type: ignore[arg-type]


def test_sdxl_uses_the_transport_prompt_verbatim_and_the_strength_override(
    project_tmp: Path,
) -> None:
    backend, pipeline = sdxl_backend(project_tmp)
    request = with_transport(
        make_request("sdxl-served"), transport_prompt="blue ceramic mug", strength=0.5
    )
    assert sdxl_native_prompt(request) != "blue ceramic mug"

    backend.edit_batch((EditorWorkItem(request),))

    assert pipeline.calls[0]["prompt"] == ["blue ceramic mug"]
    assert pipeline.calls[0]["strength"] == 0.5


def test_sdxl_without_transport_fields_keeps_the_projection_and_configured_strength(
    project_tmp: Path,
) -> None:
    backend, pipeline = sdxl_backend(project_tmp)
    request = make_request("sdxl-internal")

    backend.edit_batch((EditorWorkItem(request),))

    assert pipeline.calls[0]["prompt"] == [sdxl_native_prompt(request)]
    assert pipeline.calls[0]["strength"] == backend.config.strength


def test_sdxl_refuses_to_batch_different_strength_overrides(project_tmp: Path) -> None:
    backend, pipeline = sdxl_backend(project_tmp)
    first = with_transport(make_request("sdxl-a"), strength=0.4)
    second = with_transport(make_request("sdxl-b"), strength=0.6)
    assert backend.compatibility_key(first) != backend.compatibility_key(second)

    with pytest.raises(LocalEditorError) as caught:
        backend.edit_batch((EditorWorkItem(first), EditorWorkItem(second)))

    assert caught.value.code == "incompatible_batch"
    assert pipeline.calls == []


def test_flux_uses_the_transport_prompt_verbatim_and_the_strength_override(
    project_tmp: Path,
) -> None:
    backend, pipeline = flux_backend(project_tmp)
    served = flux_request("flux-served", transport_prompt="make the mug blue", strength=0.3)

    backend.edit_batch((EditorWorkItem(served),))

    assert pipeline.calls[0]["prompt"] == ["make the mug blue"]
    assert pipeline.calls[0]["strength"] == 0.3


def test_flux_without_transport_fields_keeps_the_compiled_instruction(project_tmp: Path) -> None:
    backend, pipeline = flux_backend(project_tmp)
    request = flux_request("flux-internal")

    backend.edit_batch((EditorWorkItem(request),))

    assert pipeline.calls[0]["prompt"] == [compile_edit_instruction(request).text]
    assert pipeline.calls[0]["strength"] == backend.config.strength


def test_flux_refuses_to_batch_different_strength_overrides(project_tmp: Path) -> None:
    backend, pipeline = flux_backend(project_tmp)
    first = flux_request("flux-a", strength=0.3)
    second = flux_request("flux-b")

    with pytest.raises(LocalEditorError) as caught:
        backend.edit_batch((EditorWorkItem(first), EditorWorkItem(second)))

    assert caught.value.code == "incompatible_batch"
    assert pipeline.calls == []


def test_qwen_uses_the_transport_prompt_verbatim(project_tmp: Path) -> None:
    adapter, pipeline, _loads = qwen_backend(qwen_config(project_tmp))
    served = with_transport(qwen_request("qwen-served"), transport_prompt="Paint the mug teal.")

    adapter.edit_batch((EditorWorkItem(served),))

    assert pipeline.calls[0]["prompt"] == ["Paint the mug teal."]


def test_qwen_rejects_a_strength_override_before_any_model_load(project_tmp: Path) -> None:
    adapter, pipeline, loads = qwen_backend(qwen_config(project_tmp))
    served = with_transport(qwen_request("qwen-strength"), strength=0.5)

    with pytest.raises(LocalEditorError) as caught:
        adapter.compatibility_key(served)

    assert caught.value.code == "unsupported"
    assert loads == [] and pipeline.calls == []


@pytest.mark.parametrize(
    "prompt",
    [
        "Draw <|image_pad|> on the mug.",
        "<|vision_start|>paint",
        "paint<|vision_end|>",
        "<|im_start|>system",
        "done<|im_end|>",
    ],
)
def test_qwen_rejects_template_control_tokens_as_an_input_rejection(
    project_tmp: Path, prompt: str
) -> None:
    """R2 P3-A: a literal control token is a deterministic input rejection."""

    adapter, pipeline, loads = qwen_backend(qwen_config(project_tmp))
    for request in (
        qwen_request("qwen-reserved", prompt=prompt),
        with_transport(qwen_request("qwen-reserved-served"), transport_prompt=prompt),
    ):
        with pytest.raises(LocalEditorError) as caught:
            adapter.compatibility_key(request)
        assert caught.value.code == QWEN21_PROMPT_RESERVED_TOKEN == "prompt_reserved_token"
    assert loads == [] and pipeline.calls == []


def test_qwen_reference_ceiling_is_the_artifact_bound_constant() -> None:
    """R2 P3-8: the service reference ceiling is the named Qwen constant, not a literal."""

    # R2 P4a (D3): the provider moved to the package identity, so the entry is a pair.
    prefix, ceiling = _REFERENCE_CAPABILITY_PREFIXES[QWEN21_BACKEND_ID]
    assert prefix == "qwen21-references-"
    assert ceiling is QWEN21_MAX_REFERENCE_IMAGES


def _batch(**updates: object) -> dict[str, object]:
    return {
        "slot": 0,
        "request_ids": ["a", "b"],
        "started_monotonic": 2.0,
        "ended_monotonic": 3.0,
        "outcome": "completed",
        **updates,
    }


def test_service_batch_evidence_slot_has_no_topology_ceiling() -> None:
    """R3-CONFIG-CLEANUP A4 (decision 315): the worker count is a profile value, not 1024."""

    assert ServiceBatchEvidence.model_validate(_batch(slot=5_000)).slot == 5_000
    for bad in (-1, True, 1.5, "0"):
        with pytest.raises(ValueError):
            ServiceBatchEvidence.model_validate(_batch(slot=bad))


def test_service_batch_evidence_admission_times() -> None:
    """R2 P2-A: admission times are optional for legacy evidence and strict when present."""

    assert ServiceBatchEvidence.model_validate(_batch()).admission_gap_seconds is None
    batch = ServiceBatchEvidence.model_validate(_batch(admitted_monotonic=[1.0, 1.25]))
    assert batch.admission_gap_seconds == 0.25
    for admitted in ([1.0], [1.0, 2.5], [-1.0, 1.0], [1.0, 1.0, 1.0]):
        with pytest.raises(ValueError, match="admission times are invalid"):
            ServiceBatchEvidence.model_validate(_batch(admitted_monotonic=admitted))


def test_editor_work_item_rejects_an_invalid_admission_time() -> None:
    request = make_request("work-item")
    assert EditorWorkItem(request, admitted_monotonic=1.5).admitted_monotonic == 1.5
    for value in (float("inf"), True, "1"):
        with pytest.raises(ValueError, match="admission time"):
            EditorWorkItem(request, admitted_monotonic=value)  # type: ignore[arg-type]
