"""CPU contracts for the FLUX.2 per-reference size policy (decision 447, R3-MULTIREF-SIZE).

The hook tests run against the real pinned ``Flux2ImageProcessor`` and
``Flux2KleinInpaintPipeline`` classes (built without weights); no model is loaded.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from test_flux2_editor import NativePipeline, backend_config
from test_flux2_multireference import ReferencePipeline, _reference_request, _torch

from image_correction import flux2_editor
from image_correction.flux2_editor import (
    Flux2KleinNativeMaskBackend,
    _ReferenceSet,
    install_per_reference_hook,
    verify_per_reference_hook_points,
)
from image_correction.local_editor import EditorWorkItem, LocalEditorError
from image_correction.runtime_pins import (
    DIFFUSERS_REFERENCE_HOOK_FILES,
    RuntimePinError,
    verify_pinned_diffusers_files,
)

pytest.importorskip("diffusers")
torch = pytest.importorskip("torch")

MULTIPLE = 16
FILL = (200, 40, 40)


def _real_pipeline() -> Any:
    """The pinned inpaint pipeline class without components, as the adapter's hook sees it."""

    from diffusers.pipelines.flux2.image_processor import Flux2ImageProcessor
    from diffusers.pipelines.flux2.pipeline_flux2_klein_inpaint import Flux2KleinInpaintPipeline

    pipeline = object.__new__(Flux2KleinInpaintPipeline)
    pipeline.image_processor = Flux2ImageProcessor(vae_scale_factor=16)
    return pipeline


def _image(size: tuple[int, int]) -> Image.Image:
    return Image.new("RGB", size, FILL)


def _reference_call(pipeline: Any, references: list[Image.Image], first: Image.Image) -> Any:
    """The exact call shape of ``pipeline_flux2_klein_inpaint.py:1051-1056``."""

    width, height = first.size
    return pipeline.image_processor.preprocess(references, height, width, resize_mode="crop")


def test_pinned_files_have_their_approved_digests() -> None:
    verify_pinned_diffusers_files(DIFFUSERS_REFERENCE_HOOK_FILES)
    verify_per_reference_hook_points(_real_pipeline())


def test_a_changed_digest_or_missing_file_refuses_the_pin_check() -> None:
    relative = "diffusers/image_processor.py"
    with pytest.raises(RuntimePinError, match="approved digest"):
        verify_pinned_diffusers_files({relative: "0" * 64})
    with pytest.raises(RuntimePinError, match="unreadable"):
        verify_pinned_diffusers_files({"diffusers/no_such_file.py": "0" * 64})


@pytest.mark.parametrize(
    "sizes",
    [
        ((32, 64), (64, 32)),  # portrait then landscape
        ((64, 32), (32, 64)),  # landscape then portrait
        ((48, 48), (48, 48)),  # same size
        ((48, 80),),  # single
        ((32, 64), (64, 32), (48, 48)),  # three, mixed
        ((16, 256), (64, 64)),  # degenerate aspect beside a square
    ],
)
def test_each_reference_keeps_its_own_tensor_size_without_pad_or_crop(
    sizes: tuple[tuple[int, int], ...],
) -> None:
    pipeline = _real_pipeline()
    install_per_reference_hook(pipeline, multiple=MULTIPLE)
    references = [_image(size) for size in sizes]

    prepared = _reference_call(pipeline, references, references[0])

    assert isinstance(prepared, _ReferenceSet)
    assert [tuple(item.shape) for item in prepared] == [
        (1, 3, height, width) for width, height in sizes
    ]
    expected = FILL[0] / 127.5 - 1.0
    # A black pad or a crop would change these values or the shapes above.
    for item in prepared:
        assert torch.allclose(item[:, 0], torch.full_like(item[:, 0], expected), atol=1e-2)


def test_unhooked_pipeline_forces_the_first_size_which_is_why_the_hook_exists() -> None:
    pipeline = _real_pipeline()
    references = [_image((32, 64)), _image((64, 32))]
    prepared = _reference_call(pipeline, references, references[0])
    assert tuple(prepared.shape) == (2, 3, 64, 32)


def test_the_source_call_is_not_touched_by_the_hook() -> None:
    pipeline = _real_pipeline()
    install_per_reference_hook(pipeline, multiple=MULTIPLE)
    source = pipeline.image_processor.preprocess(_image((64, 32)), 32, 64)
    assert tuple(source.shape) == (1, 3, 32, 64)


def test_prepare_image_latents_receives_one_entry_per_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline = _real_pipeline()
    seen: list[Any] = []

    def recorder(_self: Any, images: Any, *args: Any, **kwargs: Any) -> str:
        seen.append(list(images))
        return "latents"

    # Replace the pinned method (the pipeline has no components, hence no ``config``).
    monkeypatch.setattr(type(pipeline), "prepare_image_latents", recorder)
    install_per_reference_hook(pipeline, multiple=MULTIPLE)
    references = [_image((32, 64)), _image((64, 32))]
    prepared = _reference_call(pipeline, references, references[0])
    plain = torch.zeros(1, 3, 16, 16)

    assert pipeline.prepare_image_latents(prepared, 1, None, "cpu", None) == "latents"
    assert pipeline.prepare_image_latents([plain], 1, None, "cpu", None) == "latents"
    assert [tuple(item.shape) for item in seen[0]] == [(1, 3, 64, 32), (1, 3, 32, 64)]
    assert seen[1] == [plain]


def test_pinned_position_ids_give_each_reference_its_own_time_and_grid() -> None:
    from diffusers.pipelines.flux2.pipeline_flux2_klein_inpaint import Flux2KleinInpaintPipeline

    latents = [torch.zeros(1, 128, 4, 6), torch.zeros(1, 128, 6, 4), torch.zeros(1, 128, 2, 2)]
    ids = Flux2KleinInpaintPipeline._prepare_image_ids(latents, 1)

    assert ids.shape == (1, 24 + 24 + 4, 4)
    times = ids[0, :, 0]
    assert times[:24].unique().tolist() == [10] and times[24:48].unique().tolist() == [20]
    assert times[48:].unique().tolist() == [30]
    assert ids[0, :24, 1].max() == 3 and ids[0, :24, 2].max() == 5
    assert ids[0, 24:48, 1].max() == 5 and ids[0, 24:48, 2].max() == 3
    # Same-size references: the flattened set equals today's entry-per-reference ids.
    same = [torch.zeros(1, 128, 4, 4), torch.zeros(1, 128, 4, 4)]
    assert torch.equal(
        Flux2KleinInpaintPipeline._prepare_image_ids(same, 1),
        Flux2KleinInpaintPipeline._prepare_image_ids([*same], 1),
    )


def test_install_is_idempotent_and_marks_the_pipeline() -> None:
    pipeline = _real_pipeline()
    install_per_reference_hook(pipeline, multiple=MULTIPLE)
    hooked = pipeline.image_processor.preprocess
    install_per_reference_hook(pipeline, multiple=MULTIPLE)
    assert pipeline.image_processor.preprocess is hooked


def test_a_non_multiple_reference_side_is_refused_not_cropped() -> None:
    pipeline = _real_pipeline()
    install_per_reference_hook(pipeline, multiple=MULTIPLE)
    references = [_image((32, 32)), _image((33, 32))]
    with pytest.raises(LocalEditorError) as caught:
        _reference_call(pipeline, references, references[0])
    assert caught.value.code == "reference_size_not_multiple"


@pytest.mark.parametrize(
    "call",
    [
        # Each is a reference-style crop call whose shape the reviewed pipeline code never uses.
        lambda processor, image: processor.preprocess([image], resize_mode="crop"),
        lambda processor, image: processor.preprocess([image], 32, 32, 1, resize_mode="crop"),
        lambda processor, image: processor.preprocess(
            [image], 32, 32, resize_mode="crop", crops_coords=None
        ),
        lambda processor, image: processor.preprocess(image, 32, 32, resize_mode="crop"),
        lambda processor, image: processor.preprocess([], 32, 32, resize_mode="crop"),
        lambda processor, image: processor.preprocess(["not an image"], 32, 32, resize_mode="crop"),
    ],
)
def test_a_changed_reference_call_shape_is_refused(call: Any) -> None:
    pipeline = _real_pipeline()
    install_per_reference_hook(pipeline, multiple=MULTIPLE)
    with pytest.raises(LocalEditorError) as caught:
        call(pipeline.image_processor, _image((32, 32)))
    assert caught.value.code == "unsupported_runtime"


def test_a_digest_mismatch_refuses_the_install_and_leaves_the_pipeline_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline = _real_pipeline()
    original = pipeline.image_processor.preprocess
    changed = dict.fromkeys(DIFFUSERS_REFERENCE_HOOK_FILES, "0" * 64)
    monkeypatch.setattr(flux2_editor, "DIFFUSERS_REFERENCE_HOOK_FILES", changed)

    with pytest.raises(LocalEditorError) as caught:
        install_per_reference_hook(pipeline, multiple=MULTIPLE)

    assert caught.value.code == "unsupported_runtime"
    assert pipeline.image_processor.preprocess == original
    assert not getattr(pipeline, "_image_correction_per_reference", False)


@pytest.mark.parametrize("which", ["pipeline", "processor", "no_prepare", "no_preprocess"])
def test_the_wrong_classes_or_missing_hook_points_are_refused(which: str) -> None:
    pipeline = _real_pipeline()
    if which == "pipeline":
        pipeline = SimpleNamespace(
            image_processor=pipeline.image_processor, prepare_image_latents=lambda *a: None
        )
    elif which == "processor":
        object.__setattr__(
            pipeline, "image_processor", SimpleNamespace(preprocess=lambda *a, **k: None)
        )
    elif which == "no_prepare":
        pipeline = SimpleNamespace(image_processor=pipeline.image_processor)
    else:
        object.__setattr__(pipeline, "image_processor", SimpleNamespace())
    with pytest.raises(LocalEditorError) as caught:
        verify_per_reference_hook_points(pipeline)
    assert caught.value.code == "unsupported_runtime"


def _per_reference_backend(project_tmp: Path, pipeline: Any, **updates: Any) -> Any:
    return Flux2KleinNativeMaskBackend(
        replace(
            backend_config(project_tmp),
            reference_evaluation_enabled=True,
            reference_size_policy="per_reference",
            reference_hard_limit=3,
            reference_soft_limit=3,
            reference_overflow_mode="warning",
            max_total_reference_pixels=16 * 16 * 3,
            **updates,
        ),
        pipeline_loader=lambda _config: (pipeline, _torch()),
    )


def test_a_per_reference_backend_refuses_a_pipeline_that_is_not_the_pinned_one(
    project_tmp: Path,
) -> None:
    """The fake pipelines of the other tests are not the pinned classes: fail closed."""

    backend = _per_reference_backend(project_tmp, ReferencePipeline())
    with pytest.raises(LocalEditorError) as caught:
        backend.edit_batch((EditorWorkItem(_reference_request(2)),))
    assert caught.value.code == "unsupported_runtime"


def test_a_one_size_backend_never_installs_the_hook(project_tmp: Path) -> None:
    pipeline = ReferencePipeline()
    backend = Flux2KleinNativeMaskBackend(
        replace(
            backend_config(project_tmp),
            reference_evaluation_enabled=True,
            reference_size_policy="one_size",
            reference_hard_limit=3,
            reference_soft_limit=3,
            reference_overflow_mode="warning",
            max_total_reference_pixels=16 * 16 * 3,
        ),
        pipeline_loader=lambda _config: (pipeline, _torch()),
    )
    backend.edit_batch((EditorWorkItem(_reference_request(2)),))
    assert not hasattr(pipeline, "_image_correction_per_reference")


@pytest.mark.parametrize(
    ("policy", "sizes", "code"),
    [
        ("one_size", ((16, 16), (16, 32)), "reference_geometry_mismatch"),
        ("one_size", ((16, 16), (16, 16)), None),
        ("per_reference", ((16, 16), (16, 32)), None),
        ("per_reference", ((16, 16), (17, 32)), "reference_size_not_multiple"),
    ],
)
def test_the_adapter_honours_the_policy_before_compute(
    project_tmp: Path, policy: str, sizes: tuple[tuple[int, int], ...], code: str | None
) -> None:
    backend = Flux2KleinNativeMaskBackend(
        replace(
            backend_config(project_tmp),
            reference_evaluation_enabled=True,
            reference_size_policy=policy,
            reference_hard_limit=3,
            reference_soft_limit=3,
            reference_overflow_mode="warning",
            max_total_reference_pixels=16 * 16 * 6,
        ),
        pipeline_loader=lambda _config: (NativePipeline(), _torch()),
    )
    references = [Image.new("RGB", size, FILL) for size in sizes]
    if code is None:
        backend._validate_reference_sizes(references)
        return
    with pytest.raises(LocalEditorError) as caught:
        backend._validate_reference_sizes(references)
    assert caught.value.code == code


def test_the_backend_config_refuses_a_missing_or_unknown_policy(project_tmp: Path) -> None:
    base = backend_config(project_tmp)
    enabled = {
        "reference_evaluation_enabled": True,
        "reference_hard_limit": 1,
        "reference_soft_limit": 1,
        "max_total_reference_pixels": 1_024,
    }
    with pytest.raises(ValueError, match="size policy"):
        replace(base, **enabled, reference_size_policy=None)
    with pytest.raises(ValueError, match="size policy"):
        replace(base, **enabled, reference_size_policy="uniform")
    with pytest.raises(ValueError, match="size policy"):
        replace(base, reference_size_policy="one_size")
    assert replace(base, **enabled, reference_size_policy="per_reference")
