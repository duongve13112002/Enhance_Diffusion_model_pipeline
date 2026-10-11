"""The CPU CI profile has no torchvision, so shared test machinery must not import it."""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

import pytest

from tests.support.precision import rebind_loaded_module_attributes


def test_rebind_replaces_bound_names_without_touching_other_modules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original, replacement = object(), object()
    bound, unrelated = ModuleType("rebind_bound"), ModuleType("rebind_unrelated")
    bound.scope = original  # type: ignore[attr-defined]
    unrelated.scope = object()  # type: ignore[attr-defined]
    with monkeypatch.context() as scoped:
        scoped.setitem(sys.modules, "rebind_bound", bound)
        scoped.setitem(sys.modules, "rebind_unrelated", unrelated)
        rebind_loaded_module_attributes(scoped, {"scope": (original, replacement)})
        assert bound.scope is replacement  # type: ignore[attr-defined]
        assert unrelated.scope is not replacement  # type: ignore[attr-defined]
    assert bound.scope is original  # type: ignore[attr-defined]


def test_rebind_never_calls_module_getattr(monkeypatch: pytest.MonkeyPatch) -> None:
    """A lazy module's ``__getattr__`` runs real imports; the scan must not trigger it."""
    tripwire = ModuleType("rebind_lazy")
    reads: list[str] = []

    def lazy_getattr(name: str) -> Any:
        reads.append(name)
        raise AssertionError(f"lazy import triggered for {name}")

    tripwire.__getattr__ = lazy_getattr  # type: ignore[method-assign]
    with monkeypatch.context() as scoped:
        scoped.setitem(sys.modules, "rebind_lazy", tripwire)
        rebind_loaded_module_attributes(scoped, {"scope": (object(), object())})
    assert reads == []


def test_rebind_does_not_import_transformers_image_processors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real alias modules: ``transformers.models.aria`` needs torchvision at import."""
    import transformers  # noqa: F401  # Registers the lazy ``*_fast`` alias modules.

    target = "transformers.models.aria.image_processing_aria"
    alias = target + "_fast"
    assert alias in sys.modules
    monkeypatch.delitem(sys.modules, target, raising=False)
    rebind_loaded_module_attributes(monkeypatch, {"scope": (object(), object())})
    assert target not in sys.modules
