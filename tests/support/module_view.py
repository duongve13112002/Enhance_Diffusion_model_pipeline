"""Test-only per-module view of a shared stdlib module with explicit overrides."""

from __future__ import annotations

from types import ModuleType
from typing import Any


class ModuleView:
    """Labelled double: one module's view of a stdlib module with selected overrides.

    Patching `target.time.sleep` would replace the shared `time.sleep` for every thread
    in the worker process, so unrelated background threads would be recorded too. Install
    a view on the module under test instead:
    `monkeypatch.setattr(target, "time", ModuleView(target.time, sleep=fake))`.
    Views stack: a view over a view forwards names that it does not override.
    """

    def __init__(self, module: ModuleType | ModuleView, **overrides: Any) -> None:
        self._module = module
        self.__dict__.update(overrides)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._module, name)
