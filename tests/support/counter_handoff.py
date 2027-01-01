"""Test-only clock of a synchronous SOURCE counter, movable at the handoff to its private loop."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest


class HandoffClock:
    """An injected monotonic clock that stands still unless a test moves it."""

    def __init__(self, now: float = 10.0) -> None:
        self.now = now
        self.reads = 0
        self._pause: tuple[int, float] | None = None

    def __call__(self) -> float:
        value = self.now
        self.reads += 1
        if self._pause is not None and self._pause[0] == self.reads:
            self.now = self._pause[1]
        return value

    def pause_after(self, read: int, now: float) -> None:
        """Move to ``now`` just after the given read, so that reader acts on a stale time."""

        self._pause = (read, now)

    def moved(self, now: float, value: Any) -> Callable[[Any], Any]:
        """A scripted reply that arrives at ``now``."""

        def arrive(body: Any) -> Any:
            self.now = now
            return value(body) if callable(value) else value

        return arrive


def pause_at(
    monkeypatch: pytest.MonkeyPatch, owner: type, step: str, clock: HandoffClock, now: float
) -> None:
    """Move the clock to ``now`` as ``owner.step`` begins, whatever was read before it.

    Unlike a pause after a counted read, this does not move along when a check is removed.
    """

    real = getattr(owner, step)

    def late(*args: Any, **options: Any) -> Any:
        clock.now = now
        return real(*args, **options)

    monkeypatch.setattr(owner, step, late)


def delay_handoff(monkeypatch: pytest.MonkeyPatch, clock: HandoffClock, now: float) -> None:
    """Start each private event loop only at ``now``, as on a loaded host."""

    run = asyncio.run

    def late(main: Coroutine[Any, Any, Any], **options: Any) -> Any:
        clock.now = now
        return run(main, **options)

    monkeypatch.setattr(asyncio, "run", late)


def pause_between_handoff_samples(
    monkeypatch: pytest.MonkeyPatch, counter_module: ModuleType, clock: HandoffClock
) -> None:
    """Pause 4 s after the first sample, then carry the real result onto the SDK's event loop."""

    handoff = counter_module._handoff_deadline

    def paused(end: float, timeout: float, monotonic: Callable[[], float]) -> float:
        loop = asyncio.get_running_loop()
        clock.pause_after(clock.reads + 1, clock.now + 4.0)
        with monkeypatch.context() as patch:
            patch.setattr(asyncio, "get_running_loop", lambda: SimpleNamespace(time=clock))
            deadline = handoff(end, timeout, monotonic)
        return loop.time() + (deadline - clock.now)

    monkeypatch.setattr(counter_module, "_handoff_deadline", paused)
