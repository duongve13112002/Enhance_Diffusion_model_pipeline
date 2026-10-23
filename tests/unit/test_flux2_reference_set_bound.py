"""R3-Q2-EDITOR P3-5: the finite-value scan descends into the per-reference tensor set."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.flux2_editor import (
    LocalEditorError,
    _bounded_tensors,
    _install_finite_guards,
    _ReferenceSet,
    _require_finite,
)


class _Tensor:
    def __init__(self, *, finite: bool = True, name: str = "") -> None:
        self.finite = finite
        self.name = name


class _Result:
    def __init__(self, value: bool) -> None:
        self.value = value

    def all(self) -> _Result:
        return self

    def item(self) -> bool:
        return self.value


def _torch() -> Any:
    return SimpleNamespace(Tensor=_Tensor, isfinite=lambda tensor: _Result(tensor.finite))


def test_bounded_tensors_descends_reference_set_at_the_conditioning_guard_depth() -> None:
    # The guard checks (args, kwargs): tuple -> kwargs -> images list -> the set -> tensor.
    first, last = _Tensor(name="first"), _Tensor(name="last")
    images = [_ReferenceSet([first, last])]
    found = _bounded_tensors(((), {"images": images}), _torch())
    assert {tensor.name for tensor in found} == {"first", "last"}
    positional = _bounded_tensors(((images,), {}), _torch())
    assert {tensor.name for tensor in positional} == {"first", "last"}


def test_reference_set_non_finite_tensor_is_refused_as_conditioning() -> None:
    images = [_ReferenceSet([_Tensor(), _Tensor(finite=False)])]
    with pytest.raises(LocalEditorError) as caught:
        _require_finite(((images,), {}), _torch(), "conditioning")
    assert caught.value.code == "flux_non_finite_conditioning"


def test_reference_set_is_scanned_up_to_the_existing_entry_bound() -> None:
    # An oversize set: the last scanned slot is checked; the existing 16-entry bound holds.
    entries = [_Tensor(name=str(index)) for index in range(40)]
    found = _bounded_tensors(((), {"images": [_ReferenceSet(entries)]}), _torch())
    assert {tensor.name for tensor in found} == {str(index) for index in range(16)}
    bad_last = [_Tensor() for _ in range(15)] + [_Tensor(finite=False)]
    with pytest.raises(LocalEditorError):
        _require_finite(((), {"images": [_ReferenceSet(bad_last)]}), _torch(), "conditioning")


def test_reference_set_scan_never_exceeds_the_inspection_budget() -> None:
    sets = [_ReferenceSet([_Tensor() for _ in range(16)]) for _ in range(16)]
    found = _bounded_tensors(((), {"images": sets}), _torch())
    assert 0 < len(found) <= 64


def test_installed_guard_checks_a_reference_set_passed_to_prepare_image_latents() -> None:
    calls: list[Any] = []
    pipeline = SimpleNamespace(
        transformer=SimpleNamespace(
            register_forward_hook=lambda _hook: SimpleNamespace(remove=lambda: None)
        ),
        scheduler=SimpleNamespace(step=lambda *a, **k: None, scale_noise=lambda *a, **k: None),
        prepare_image_latents=lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    _install_finite_guards(pipeline, _torch())
    pipeline.prepare_image_latents(images=[_ReferenceSet([_Tensor()])])
    assert len(calls) == 1
    with pytest.raises(LocalEditorError) as caught:
        pipeline.prepare_image_latents(images=[_ReferenceSet([_Tensor(finite=False)])])
    assert caught.value.code == "flux_non_finite_conditioning"
    assert len(calls) == 1
