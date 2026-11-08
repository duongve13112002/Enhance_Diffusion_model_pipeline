"""CPU tests for the lazy Transformers SAM 3 adapter boundary."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import torch
from PIL import Image

import image_correction.sam3_adapter as adapter_module
from image_correction.resource_envelope import HostMemory, ResourceProbeError
from image_correction.sam3_adapter import (
    Sam3Adapter,
    Sam3AdapterConfig,
    Sam3AdapterError,
    TransformersSam3RuntimeLoader,
    _binary_mask_png,
    _finite_score,
    _postprocessed_box,
    _select_vision_rows,
    _vision_device,
)
from image_correction.sam3_contracts import SamQuery, SamRequest, SamWorkItem
from tests.support.precision import configured_cudnn


def image_bytes(width: int = 6, height: int = 4) -> bytes:
    image = Image.new("RGB", (width, height), "white")
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def work_item(*queries: SamQuery) -> SamWorkItem:
    data = image_bytes()
    return SamWorkItem(
        request=SamRequest(
            request_id="request-1",
            image_id="image-1",
            image_sha256=hashlib.sha256(data).hexdigest(),
            image_width=6,
            image_height=4,
            queries=queries,
            timeout_seconds=30.0,
        ),
        image_bytes=data,
    )


@dataclass
class FakeVision:
    fpn_hidden_states: tuple[torch.Tensor, ...]
    fpn_position_encoding: tuple[torch.Tensor, ...]
    last_hidden_state: torch.Tensor | None = None
    pooler_output: torch.Tensor | None = None
    hidden_states: tuple[torch.Tensor, ...] | None = None
    attentions: tuple[torch.Tensor, ...] | None = None


@dataclass
class FakeOutput:
    batch_size: int


class FakeProcessor:
    def __init__(self, postprocessed: list[dict[str, torch.Tensor]]) -> None:
        self.postprocessed = postprocessed
        self.calls: list[dict[str, Any]] = []
        self.postprocess_calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> dict[str, torch.Tensor]:
        self.calls.append(kwargs)
        if "images" in kwargs:
            images = kwargs["images"]
            return {
                "pixel_values": torch.ones((len(images), 3, 2, 2), dtype=torch.float32),
                "original_sizes": torch.tensor(
                    [[image.height, image.width] for image in images], dtype=torch.int64
                ),
            }
        count = len(kwargs["text"])
        result = {
            "input_ids": torch.ones((count, 3), dtype=torch.int64),
            "attention_mask": torch.ones((count, 3), dtype=torch.int64),
            "original_sizes": torch.tensor(kwargs["original_sizes"], dtype=torch.int64),
        }
        if "input_boxes" in kwargs:
            max_boxes = max(len(value or []) for value in kwargs["input_boxes"])
            boxes = torch.zeros((count, max_boxes, 4), dtype=torch.float32)
            labels = torch.full((count, max_boxes), -10, dtype=torch.int64)
            for index, (raw_boxes, raw_labels) in enumerate(
                zip(kwargs["input_boxes"], kwargs["input_boxes_labels"], strict=True)
            ):
                if raw_boxes:
                    boxes[index, : len(raw_boxes)] = torch.tensor(raw_boxes)
                    labels[index, : len(raw_labels)] = torch.tensor(raw_labels)
            result["input_boxes"] = boxes
            result["input_boxes_labels"] = labels
        return result

    def post_process_instance_segmentation(self, outputs: FakeOutput, **kwargs: Any) -> Any:
        self.postprocess_calls.append({"outputs": outputs, **kwargs})
        return self.postprocessed


class FakeModel:
    def __init__(self) -> None:
        self.forward_calls: list[dict[str, Any]] = []
        self.vision_calls = 0

    def get_vision_features(self, *, pixel_values: torch.Tensor) -> FakeVision:
        self.vision_calls += 1
        return FakeVision(
            fpn_hidden_states=(pixel_values,),
            fpn_position_encoding=(pixel_values,),
        )

    def __call__(self, **kwargs: Any) -> FakeOutput:
        self.forward_calls.append(kwargs)
        assert kwargs["input_ids"].dtype == torch.int64
        assert kwargs["attention_mask"].dtype == torch.int64
        if "input_boxes_labels" in kwargs:
            assert kwargs["input_boxes_labels"].dtype == torch.int64
        if "vision_embeds" in kwargs:
            image_batch = kwargs["vision_embeds"].fpn_hidden_states[0].shape[0]
        else:
            image_batch = kwargs["pixel_values"].shape[0]
        assert image_batch == kwargs["input_ids"].shape[0]
        return FakeOutput(batch_size=kwargs["input_ids"].shape[0])


def mask(box: tuple[int, int, int, int]) -> torch.Tensor:
    value = torch.zeros((4, 6), dtype=torch.bool)
    value[box[1] : box[3], box[0] : box[2]] = True
    return value


def adapter(
    snapshot: Path,
    processor: FakeProcessor,
    model: FakeModel,
    *,
    reuse_vision_features: bool = True,
    max_response_bytes: int = 128 * 1024 * 1024,
) -> Sam3Adapter:
    return Sam3Adapter(
        Sam3AdapterConfig(
            allow_tf32=False,
            instance_threshold=0.5,
            mask_threshold=0.5,
            snapshot_path=snapshot,
            device="cpu",
            dtype="float32",
            attention_backend="eager",
            reuse_vision_features=reuse_vision_features,
            max_response_bytes=max_response_bytes,
            ram_budget_bytes=4 << 30,
        ),
        runtime_loader=lambda _: (processor, model, torch),
    )


def test_runtime_loader_uses_verified_local_safetensors_arguments(project_tmp: Path) -> None:
    calls: dict[str, Any] = {}

    class ProcessorClass:
        @classmethod
        def from_pretrained(cls, path: Path, **kwargs: Any) -> object:
            calls["processor"] = (path, kwargs)
            return object()

    class LoadedModel:
        def eval(self) -> None:
            calls["eval"] = True

        def to(self, device: str) -> None:
            calls["device"] = device

    class ModelClass:
        @classmethod
        def from_pretrained(cls, path: Path, **kwargs: Any) -> LoadedModel:
            calls["model"] = (path, kwargs)
            return LoadedModel()

    config = Sam3AdapterConfig(
        allow_tf32=False,
        instance_threshold=0.5,
        mask_threshold=0.5,
        max_response_bytes=128 * 1024 * 1024,
        snapshot_path=project_tmp,
        device="cpu",
        dtype="float32",
        attention_backend="sdpa",
        ram_budget_bytes=4 << 30,
    )
    TransformersSam3RuntimeLoader(
        processor_class=ProcessorClass,
        model_class=ModelClass,
        torch_module=torch,
        host_probe=lambda: HostMemory(16 << 30, 8 << 30),
    )(config)

    assert calls["processor"][1] == {
        "local_files_only": True,
        "revision": config.model_revision,
        "trust_remote_code": False,
    }
    assert calls["model"][1]["use_safetensors"] is True
    assert calls["model"][1]["dtype"] == torch.float32
    assert calls["model"][1]["attn_implementation"] == "sdpa"
    assert calls["device"] == "cpu"


def test_text_box_combined_batch_preserves_integer_dtypes_and_source_size(
    project_tmp: Path,
) -> None:
    outputs = [
        {
            "scores": torch.tensor([0.7]),
            "boxes": torch.tensor([[0.0, 0.0, 3.0, 2.0]]),
            "masks": torch.stack((mask((0, 0, 3, 2)),)),
        },
        {
            "scores": torch.tensor([0.8]),
            "boxes": torch.tensor([[1.0, 1.0, 6.0, 4.0]]),
            "masks": torch.stack((mask((1, 1, 6, 4)),)),
        },
    ]
    processor = FakeProcessor(outputs)
    model = FakeModel()
    runtime = adapter(project_tmp, processor, model)
    item = work_item(
        SamQuery(
            query_id="text",
            text="cup",
            max_candidates=32,
        ),
        SamQuery(
            query_id="combined",
            text="cup",
            boxes=({"x0": 0.25, "y0": 0.25, "x1": 1.0, "y1": 1.0},),
            box_labels=(0,),
            max_candidates=32,
        ),
    )

    response = runtime.process_batch((item,))[0]
    assert response.tf32_environment == {
        "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": None,
        "NVIDIA_TF32_OVERRIDE": None,
    }

    assert model.vision_calls == 1
    assert len(model.forward_calls) == 1
    assert "vision_embeds" in model.forward_calls[0]
    assert "pixel_values" not in model.forward_calls[0]
    assert processor.calls[1]["input_boxes"] == [None, [[1.0, 1.0, 6.0, 4.0]]]
    assert processor.calls[1]["input_boxes_labels"] == [None, [0]]
    assert processor.postprocess_calls[0]["target_sizes"] == [(4, 6), (4, 6)]
    assert all(
        candidate.box.x1 <= 6 for result in response.results for candidate in result.candidates
    )


def test_uncached_path_expands_pixels_and_preserves_contract_parity(project_tmp: Path) -> None:
    outputs = [
        {
            "scores": torch.tensor([0.8]),
            "boxes": torch.tensor([[1.0, 1.0, 6.0, 4.0]]),
            "masks": torch.stack((mask((1, 1, 6, 4)),)),
        },
        {
            "scores": torch.tensor([0.7]),
            "boxes": torch.tensor([[0.0, 0.0, 3.0, 2.0]]),
            "masks": torch.stack((mask((0, 0, 3, 2)),)),
        },
    ]
    queries = (
        SamQuery(
            query_id="first",
            text="cup",
            max_candidates=32,
        ),
        SamQuery(
            query_id="second",
            text="handle",
            max_candidates=32,
        ),
    )
    cached_processor = FakeProcessor(outputs)
    cached_model = FakeModel()
    uncached_processor = FakeProcessor(outputs)
    uncached_model = FakeModel()

    cached = adapter(project_tmp, cached_processor, cached_model).process_batch(
        (work_item(*queries),)
    )[0]
    uncached = adapter(
        project_tmp,
        uncached_processor,
        uncached_model,
        reuse_vision_features=False,
    ).process_batch((work_item(*queries),))[0]

    assert cached_model.vision_calls == 1
    assert "vision_embeds" in cached_model.forward_calls[0]
    assert uncached_model.vision_calls == 0
    assert "vision_embeds" not in uncached_model.forward_calls[0]
    assert uncached_model.forward_calls[0]["pixel_values"].shape[0] == 2
    assert uncached == cached


def test_empty_and_multiple_candidates_are_explicit_and_deterministic(project_tmp: Path) -> None:
    processor = FakeProcessor(
        [
            {
                "scores": torch.empty((0,)),
                "boxes": torch.empty((0, 4)),
                "masks": torch.empty((0, 4, 6), dtype=torch.bool),
            },
            {
                "scores": torch.tensor([0.3, 0.9]),
                "boxes": torch.tensor([[3.0, 0.0, 6.0, 2.0], [0.0, 0.0, 2.0, 2.0]]),
                "masks": torch.stack((mask((3, 0, 6, 2)), mask((0, 0, 2, 2)))),
            },
        ]
    )
    response = adapter(project_tmp, processor, FakeModel()).process_batch(
        (
            work_item(
                SamQuery(
                    query_id="none",
                    text="missing",
                    max_candidates=32,
                ),
                SamQuery(
                    query_id="many",
                    text="person",
                    selection="one",
                    max_candidates=32,
                ),
            ),
        )
    )[0]

    assert response.results[0].status == "not_detected"
    assert response.results[1].status == "review_required"
    assert [candidate.score for candidate in response.results[1].candidates] == pytest.approx(
        [0.9, 0.3]
    )
    assert response.results[1].candidates[0].candidate_id.startswith("many-0000-")


@pytest.mark.parametrize("selection", ["one", "all"])
def test_candidate_cap_preserves_raw_ambiguity_as_review(
    project_tmp: Path,
    selection: str,
) -> None:
    processor = FakeProcessor(
        [
            {
                "scores": torch.tensor([0.3, 0.9]),
                "boxes": torch.tensor([[3.0, 0.0, 6.0, 2.0], [0.0, 0.0, 2.0, 2.0]]),
                "masks": torch.stack((mask((3, 0, 6, 2)), mask((0, 0, 2, 2)))),
            }
        ]
    )
    response = adapter(project_tmp, processor, FakeModel()).process_batch(
        (
            work_item(
                SamQuery(
                    query_id="capped",
                    text="person",
                    selection=selection,
                    max_candidates=1,
                )
            ),
        )
    )[0]

    assert response.results[0].status == "review_required"
    assert len(response.results[0].candidates) == 1


def test_mask_collection_is_indexed_without_whole_tensor_tolist(project_tmp: Path) -> None:
    class GuardedMaskCollection:
        def __init__(self) -> None:
            self.values = (mask((0, 0, 3, 2)), mask((3, 2, 6, 4)))

        def detach(self) -> GuardedMaskCollection:
            return self

        def cpu(self) -> GuardedMaskCollection:
            return self

        def __len__(self) -> int:
            return len(self.values)

        def __getitem__(self, index: int) -> torch.Tensor:
            return self.values[index]

        def tolist(self) -> list[object]:
            raise AssertionError("whole mask collection was materialized")

    processor = FakeProcessor(
        [
            {
                "scores": torch.tensor([0.9, 0.8]),
                "boxes": torch.tensor([[0.0, 0.0, 3.0, 2.0], [3.0, 2.0, 6.0, 4.0]]),
                "masks": GuardedMaskCollection(),
            }
        ]
    )

    response = adapter(project_tmp, processor, FakeModel()).process_batch(
        (
            work_item(
                SamQuery(
                    query_id="indexed",
                    text="cup",
                    max_candidates=32,
                )
            ),
        )
    )[0]

    assert response.results[0].status == "detected"
    assert len(response.results[0].candidates) == 2


def test_response_budget_stops_large_candidate_before_base64_accumulation(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    processor = FakeProcessor(
        [
            {
                "scores": torch.tensor([0.9]),
                "boxes": torch.tensor([[0.0, 0.0, 6.0, 4.0]]),
                "masks": torch.stack((mask((0, 0, 6, 4)),)),
            }
        ]
    )
    large_png = b"x" * 1024
    monkeypatch.setattr(adapter_module, "_binary_mask_png", lambda *_: large_png)
    monkeypatch.setattr(
        adapter_module,
        "validate_mask_png",
        lambda *_args, **_kwargs: type(
            "ValidatedMask",
            (),
            {"area_pixels": 24, "sha256": hashlib.sha256(large_png).hexdigest()},
        )(),
    )
    monkeypatch.setattr(
        adapter_module.base64,
        "b64encode",
        lambda _: (_ for _ in ()).throw(AssertionError("oversized candidate was encoded")),
    )

    response = adapter(
        project_tmp,
        processor,
        FakeModel(),
        max_response_bytes=512,
    ).process_batch(
        (
            work_item(
                SamQuery(
                    query_id="large",
                    text="cup",
                    max_candidates=32,
                )
            ),
        )
    )[0]

    assert response.results[0].status == "resource_limited"
    assert response.results[0].candidates == ()


def test_malformed_postprocessor_mask_is_rejected(project_tmp: Path) -> None:
    processor = FakeProcessor(
        [
            {
                "scores": torch.tensor([0.8]),
                "boxes": torch.tensor([[0.0, 0.0, 2.0, 2.0]]),
                "masks": torch.ones((1, 2, 2), dtype=torch.bool),
            }
        ]
    )
    with pytest.raises(Sam3AdapterError, match="mask height") as captured:
        adapter(project_tmp, processor, FakeModel()).process_batch(
            (
                work_item(
                    SamQuery(
                        query_id="q1",
                        text="cup",
                        max_candidates=32,
                    )
                ),
            )
        )
    assert captured.value.code == "malformed_postprocess_output"


def test_missing_snapshot_fails_before_runtime_import(project_tmp: Path) -> None:
    calls = 0

    def loader(_: Sam3AdapterConfig) -> tuple[Any, Any, Any]:
        nonlocal calls
        calls += 1
        raise AssertionError("loader must not run")

    runtime = Sam3Adapter(
        Sam3AdapterConfig(
            allow_tf32=False,
            instance_threshold=0.5,
            mask_threshold=0.5,
            max_response_bytes=128 * 1024 * 1024,
            snapshot_path=project_tmp / "missing",
            device="cpu",
            dtype="float32",
            attention_backend="eager",
            ram_budget_bytes=4 << 30,
        ),
        runtime_loader=loader,
    )
    with pytest.raises(Sam3AdapterError) as captured:
        runtime.process_batch(
            (
                work_item(
                    SamQuery(
                        query_id="q1",
                        text="cup",
                        max_candidates=32,
                    )
                ),
            )
        )
    assert captured.value.code == "setup_required"
    assert calls == 0


@pytest.mark.parametrize(
    "override",
    [
        {"device": "cuda"},
        {"dtype": "int8"},
        {"device": "cpu", "dtype": "float16"},
        {"attention_backend": "flash"},
        {"instance_threshold": float("nan")},
        {"mask_threshold": True},
        {"model_revision": "unverified"},
        {"transformers_version": "0.0"},
        {"local_files_only": False},
        {"use_safetensors": False},
        # B3: the host-RAM budget is required on every device; GPU budgets only on CUDA.
        {"ram_budget_bytes": None},
        {"ram_budget_bytes": 0},
        {"ram_budget_bytes": True},
        {"ram_budget_bytes": float(4 << 30)},
        {"vram_budget_bytes": 3 << 30, "vram_reserve_bytes": 0},
        {"device": "cuda:0", "dtype": "bfloat16"},
        {"device": "cuda:0", "dtype": "bfloat16", "vram_budget_bytes": 0, "vram_reserve_bytes": 0},
        {"device": "cuda:0", "dtype": "bfloat16", "vram_budget_bytes": 1, "vram_reserve_bytes": -1},
        {
            "device": "cuda:0",
            "dtype": "bfloat16",
            "vram_budget_bytes": 1.0,
            "vram_reserve_bytes": 0,
        },
    ],
)
def test_adapter_config_rejects_unsupported_runtime_contracts(
    project_tmp: Path, override: dict[str, object]
) -> None:
    values: dict[str, object] = {
        "allow_tf32": False,
        "instance_threshold": 0.5,
        "mask_threshold": 0.5,
        "max_response_bytes": 128 * 1024 * 1024,
        "snapshot_path": project_tmp,
        "device": "cpu",
        "dtype": "float32",
        "attention_backend": "eager",
        "ram_budget_bytes": 4 << 30,
    }
    Sam3AdapterConfig(**values)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Sam3AdapterConfig(**(values | override))  # type: ignore[arg-type]


class _AllocatorTorch:
    """Labelled CUDA allocator double that records the B3 admission order."""

    def __init__(self, events: list[str], *, free: int, total: int = 8 << 30) -> None:
        self.events = events

        def fraction(value: float, index: int) -> None:
            events.append(f"fraction:{value:.6f}:{index}")

        self.cuda = type(
            "Cuda",
            (),
            {
                "memory_allocated": staticmethod(lambda _index: 0),
                "get_device_properties": staticmethod(
                    lambda _index: type("Props", (), {"total_memory": total})()
                ),
                "set_per_process_memory_fraction": staticmethod(fraction),
                "mem_get_info": staticmethod(
                    lambda _index: (events.append("free-probe"), (free, total))[1]
                ),
            },
        )


def _cuda_sam_config(project_tmp: Path, **changes: Any) -> Sam3AdapterConfig:
    values: dict[str, Any] = {
        "allow_tf32": False,
        "instance_threshold": 0.5,
        "mask_threshold": 0.5,
        "max_response_bytes": 128 * 1024 * 1024,
        "snapshot_path": project_tmp,
        "device": "cuda:0",
        "dtype": "bfloat16",
        "attention_backend": "sdpa",
        "vram_budget_bytes": 3 << 30,
        "vram_reserve_bytes": 1 << 30,
        "ram_budget_bytes": 4 << 30,
    }
    return Sam3AdapterConfig(**(values | changes))


def test_ram_admission_then_allocator_fraction_precede_the_free_check(project_tmp: Path) -> None:
    events: list[str] = []
    probe = lambda: (events.append("ram-probe"), HostMemory(16 << 30, 4 << 30))[1]  # noqa: E731
    config = _cuda_sam_config(project_tmp)

    adapter_module.admit_worker_ram(config, probe)
    adapter_module.cap_worker_allocator(_AllocatorTorch(events, free=4 << 30), config)

    # 3 GiB of 8 GiB: the budget over the device's own total (decision 366(3)).
    assert events == ["ram-probe", "fraction:0.375000:0", "free-probe"]


@pytest.mark.parametrize(
    ("available", "budget", "code"),
    [
        ((4 << 30) - 1, 4 << 30, "out_of_memory"),
        (8 << 30, 9 << 30, "out_of_memory"),
        (8 << 30, 8 << 30, None),
    ],
)
def test_ram_admission_uses_the_configured_budget(
    project_tmp: Path, available: int, budget: int, code: str | None
) -> None:
    config = _cuda_sam_config(project_tmp, ram_budget_bytes=budget)
    probe = lambda: HostMemory(32 << 30, available)  # noqa: E731
    if code is None:
        adapter_module.admit_worker_ram(config, probe)
        return
    with pytest.raises(Sam3AdapterError) as refused:
        adapter_module.admit_worker_ram(config, probe)
    assert refused.value.code == code


def test_ram_probe_failure_is_a_setup_error(project_tmp: Path) -> None:
    def broken() -> HostMemory:
        raise ResourceProbeError("private probe detail")

    with pytest.raises(Sam3AdapterError) as refused:
        adapter_module.admit_worker_ram(_cuda_sam_config(project_tmp), broken)
    assert refused.value.code == "setup_required"
    assert "private" not in str(refused.value)


@pytest.mark.parametrize(
    ("free", "budget", "reserve", "admitted"),
    [
        (4 << 30, 3 << 30, 1 << 30, True),
        ((4 << 30) - 1, 3 << 30, 1 << 30, False),
        (6 << 30, 5 << 30, 1 << 30, True),
        (6 << 30, 5 << 30, 2 << 30, False),
    ],
)
def test_allocator_cap_uses_the_configured_budget_and_reserve(
    project_tmp: Path, free: int, budget: int, reserve: int, admitted: bool
) -> None:
    events: list[str] = []
    config = _cuda_sam_config(project_tmp, vram_budget_bytes=budget, vram_reserve_bytes=reserve)
    torch_double = _AllocatorTorch(events, free=free)
    if admitted:
        adapter_module.cap_worker_allocator(torch_double, config)
        assert events[0] == f"fraction:{budget / (8 << 30):.6f}:0"
        return
    with pytest.raises(Sam3AdapterError) as refused:
        adapter_module.cap_worker_allocator(torch_double, config)
    assert refused.value.code == "out_of_memory"


@pytest.mark.parametrize(
    "failing",
    [
        "memory_allocated",
        "get_device_properties",
        "set_per_process_memory_fraction",
        "mem_get_info",
    ],
)
def test_a_cuda_failure_while_capping_the_allocator_is_a_setup_error(
    project_tmp: Path, failing: str
) -> None:
    torch_double = _AllocatorTorch([], free=4 << 30)

    def broken(*_args: object) -> object:
        raise RuntimeError("CUDA error: private device detail")

    setattr(torch_double.cuda, failing, staticmethod(broken))
    # The loader runs outside the inference error mapping, so a raw RuntimeError would escape.
    with pytest.raises(Sam3AdapterError) as refused:
        adapter_module.cap_worker_allocator(torch_double, _cuda_sam_config(project_tmp))
    assert refused.value.code == "setup_required"
    assert "private" not in str(refused.value)


def test_a_ram_refusal_loads_no_weights(project_tmp: Path) -> None:
    loads: list[str] = []

    class Factory:
        @classmethod
        def from_pretrained(cls, *_args: Any, **_kwargs: Any) -> object:
            loads.append("load")
            return object()

    config = Sam3AdapterConfig(
        allow_tf32=False,
        instance_threshold=0.5,
        mask_threshold=0.5,
        max_response_bytes=128 * 1024 * 1024,
        snapshot_path=project_tmp,
        device="cpu",
        dtype="float32",
        attention_backend="sdpa",
        ram_budget_bytes=4 << 30,
    )
    loader = TransformersSam3RuntimeLoader(
        processor_class=Factory,
        model_class=Factory,
        torch_module=torch,
        host_probe=lambda: HostMemory(8 << 30, (4 << 30) - 1),
    )
    with pytest.raises(Sam3AdapterError) as refused:
        loader(config)
    assert refused.value.code == "out_of_memory"
    assert loads == []


def test_adapter_rejects_invalid_source_bytes_and_unloads_loaded_runtime(project_tmp: Path) -> None:
    processor = FakeProcessor([])
    model = FakeModel()
    runtime = adapter(project_tmp, processor, model)
    item = work_item(
        SamQuery(
            query_id="q1",
            text="cup",
            max_candidates=32,
        )
    )
    invalid = SamWorkItem(
        request=item.request.model_copy(update={"image_sha256": "0" * 64}),
        image_bytes=item.image_bytes,
    )

    with pytest.raises(Sam3AdapterError, match="digest") as captured:
        runtime.process_batch((invalid,))
    assert captured.value.code == "invalid_image"
    assert runtime.loaded
    runtime.unload()
    assert not runtime.loaded


@pytest.mark.parametrize(
    "value",
    [True, "0.5", float("nan"), -0.1, 1.1],
)
def test_postprocessor_score_validation_rejects_non_finite_and_out_of_range(value: object) -> None:
    with pytest.raises(Sam3AdapterError, match="score"):
        _finite_score(value)


@pytest.mark.parametrize(
    "value",
    [None, [0, 0, 0, 1], [7, 0, 8, 1], [0, 0, float("inf"), 1], [0, 0, 1]],
)
def test_postprocessor_box_validation_rejects_empty_outside_and_malformed(value: object) -> None:
    with pytest.raises(Sam3AdapterError):
        _postprocessed_box(value, 6, 4)


def test_postprocessor_mask_and_vision_structure_fail_closed() -> None:
    with pytest.raises(Sam3AdapterError, match="mask width"):
        _binary_mask_png([[1]], 2, 1)
    with pytest.raises(Sam3AdapterError, match="not binary"):
        _binary_mask_png([[2]], 1, 1)
    with pytest.raises(Sam3AdapterError, match="pyramid"):
        _vision_device({})

    class UnsupportedVision:
        fpn_hidden_states = (torch.ones((1, 1)),)

    with pytest.raises(Sam3AdapterError, match="unsupported structure"):
        _select_vision_rows(UnsupportedVision(), (0,), torch)


@pytest.mark.parametrize(
    ("failure", "expected_code"),
    [
        (MemoryError("allocation failed"), "inference_failed"),
        (RuntimeError("out of memory"), "out_of_memory"),
    ],
)
def test_adapter_classifies_runtime_memory_failures_without_model_details(
    project_tmp: Path, failure: Exception, expected_code: str
) -> None:
    class FailingModel(FakeModel):
        def get_vision_features(self, *, pixel_values: torch.Tensor) -> FakeVision:
            raise failure

    runtime = adapter(project_tmp, FakeProcessor([]), FailingModel())
    with pytest.raises(Sam3AdapterError) as captured:
        runtime.process_batch(
            (
                work_item(
                    SamQuery(
                        query_id="q1",
                        text="cup",
                        max_candidates=32,
                    )
                ),
            )
        )
    assert captured.value.code == expected_code
    assert "allocation failed" not in str(captured.value)


@pytest.fixture(autouse=True)
def explicit_cudnn_test_baseline():
    """Test-only legacy baseline; pristine production refusal has separate coverage."""
    with configured_cudnn(torch, False):
        yield
