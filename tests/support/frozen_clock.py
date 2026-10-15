"""Test-only helper: freeze every `time.monotonic` reader of the modules on a deadline path."""

from __future__ import annotations

import inspect
import sys
import time
from collections.abc import Callable
from types import FunctionType, ModuleType
from typing import Any

import pytest

from tests.support.module_view import ModuleView


def freeze_monotonic(
    monkeypatch: pytest.MonkeyPatch,
    now: float,
    *modules: ModuleType,
    package: str = "image_correction",
) -> None:
    """Make `now` the only monotonic reading on a deadline path.

    Two reader forms exist. A module-level `time.monotonic()` call is frozen by a view on
    the `time` of each given module. A parameter default such as `monotonic=time.monotonic`
    is bound at definition time and ignores that view, so it would keep reading real time
    against a deadline derived from the frozen clock. Such defaults are rebound in every
    loaded module of `package`, so a clock parameter added on the path later is covered
    too. The shared `time` module itself is never patched.
    """

    real = time.monotonic

    def frozen() -> float:
        return now

    for module in modules:
        if isinstance(getattr(module, "time", None), ModuleType):
            monkeypatch.setattr(module, "time", ModuleView(module.time, monotonic=frozen))
    for name, module in list(sys.modules.items()):
        if module is not None and (name == package or name.startswith(f"{package}.")):
            for function in _module_functions(module):
                _rebind_defaults(monkeypatch, function, real, frozen)


def _module_functions(module: ModuleType) -> list[FunctionType]:
    functions: list[FunctionType] = []
    for value in vars(module).values():
        if getattr(value, "__module__", None) != module.__name__:
            continue
        if inspect.isfunction(value):
            functions.append(value)
        elif inspect.isclass(value):
            for member in vars(value).values():
                target = (
                    member.__func__ if isinstance(member, (staticmethod, classmethod)) else member
                )
                if inspect.isfunction(target):
                    functions.append(target)
    return functions


def _rebind_defaults(
    monkeypatch: pytest.MonkeyPatch,
    function: FunctionType,
    real: Callable[[], float],
    frozen: Callable[[], float],
) -> None:
    keyword_defaults: dict[str, Any] = function.__kwdefaults__ or {}
    for name, value in list(keyword_defaults.items()):
        if value is real:
            monkeypatch.setitem(keyword_defaults, name, frozen)
    positional_defaults = function.__defaults__ or ()
    if any(value is real for value in positional_defaults):
        monkeypatch.setattr(
            function,
            "__defaults__",
            tuple(frozen if value is real else value for value in positional_defaults),
        )
