"""Integrated generation precision: labelled CPU selectors, no model or CUDA calls."""

from __future__ import annotations

import io
import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image
from test_image_generation import settings
from test_qwen21_editor import _tokenizer_loader, fake_torch, qwen_config

from image_correction import editor_worker, resources
from image_correction.image_generation import (
    GenerationError,
    GenerationWorkItem,
    generation_batch_payload,
    normalize_generation,
)
from image_correction.qwen21_editor import Qwen21ReferenceEditBackend
from tests.support.precision import configured_cudnn


def test_auto_reference_threshold_double_declares_false_precision():
    from tests.unit.auto_reference_doubles import threshold_set

    assert threshold_set(1, 0.5).embedding_identity.allow_tf32 is False


@pytest.mark.parametrize("policy", [False, True])
@pytest.mark.parametrize("failed", [False, True])
def test_generation_compute_scope_restores_exact_selectors(project_tmp, policy, failed):
    backend = Qwen21ReferenceEditBackend(
        replace(
            qwen_config(project_tmp, generation_settings_json=settings().model_dump_json()),
            allow_tf32=policy,
        ),
        tokenizer_loader=_tokenizer_loader,
    )
    torch = fake_torch()
    torch.get_float32_matmul_precision = lambda: "highest"
    torch.backends.cudnn.allow_tf32 = policy
    calls = []

    class PipelineDouble:
        def __call__(self, *, negative_prompt, **kwargs):
            calls.append(resources.torch_precision_ownership(torch, policy))
            assert torch.backends.cuda.matmul.fp32_precision == ("tf32" if policy else "ieee")
            if failed:
                raise ValueError("labelled pipeline failure")
            return SimpleNamespace(images=[Image.new("RGB", (kwargs["width"], kwargs["height"]))])

    backend._pipeline = PipelineDouble()
    backend._torch = torch
    request = normalize_generation({"prompt": "p"}, settings())
    with configured_cudnn(torch, policy):
        before = resources._precision_snapshot(torch)
        if failed:
            with pytest.raises(GenerationError, match="runtime_failed"):
                backend.generate_batch((GenerationWorkItem(request, time.monotonic() + 10),))
        else:
            assert (
                len(backend.generate_batch((GenerationWorkItem(request, time.monotonic() + 10),)))
                == 1
            )
        assert resources._precision_snapshot(torch) == before
        assert resources._TF32_USERS == 0
    assert len(calls) == 1


@pytest.mark.parametrize("policy", [False, True])
@pytest.mark.parametrize("refuse", [False, True])
def test_generation_worker_owns_precision_before_backend(project_tmp, monkeypatch, policy, refuse):
    from image_correction import qwen21_editor

    torch = fake_torch()
    torch.get_float32_matmul_precision = lambda: "highest"
    torch.backends.cudnn.allow_tf32 = policy
    torch.set_num_threads = lambda _: None
    torch.set_num_interop_threads = lambda _: None
    for name, value in {
        "_TF32_OWNER": None,
        "_TF32_STARTED": False,
        "_TF32_POISONED": False,
        "_TF32_BASELINE": None,
        "_TF32_ACTIVE": None,
        "_TF32_LEASES": set(),
        "_TF32_USERS": 0,
        "_TF32_POLICY": None,
        "_TF32_TORCH": None,
    }.items():
        monkeypatch.setattr(resources, name, value)
    monkeypatch.setitem(sys.modules, "torch", torch)
    if refuse:
        torch.backends.fp32_precision = "tf32"
    observed = []

    class BackendReachedError(Exception):
        pass

    def backend_boundary(config):
        observed.append(resources.torch_precision_ownership(torch, policy))
        assert observed[-1]["entrypoint"] == "editor_worker"
        raise BackendReachedError

    monkeypatch.setattr(qwen21_editor, "Qwen21ReferenceEditBackend", backend_boundary)
    config = SimpleNamespace(
        backend=replace(
            qwen_config(project_tmp, generation_settings_json=settings().model_dump_json()),
            allow_tf32=policy,
        ),
        max_batch_size=1,
        cpu_threads=1,
        request_timeout_seconds=1,
    )
    request = normalize_generation({"prompt": "p"}, settings())
    expected = resources.TorchPrecisionError if refuse else BackendReachedError
    with pytest.raises(expected):
        editor_worker._run_text_generation(
            config, generation_batch_payload((request,), 1), 1, io.BytesIO(), 100000
        )
    assert len(observed) == (0 if refuse else 1)
    if refuse:
        assert torch.backends.cudnn.conv.fp32_precision == "none"
        assert torch.backends.cudnn.rnn.fp32_precision == "none"
