"""Denoising-step progress from an editor backend to its private worker channel.

A backend calls :func:`report_denoise_step` from its Diffusers step callback. Only the
private editor worker installs a reporter (one generation per child process), which
forwards each step as a ``progress`` frame to the parent so a supervisor can observe
live step timing without a private inference transport. Without a reporter the call
is a no-op, so in-process backends and tests are unaffected.

Step times are the host-side callback times. With asynchronous accelerator kernels the
host may run ahead of the device, so a frozen baseline and a live observation must be
measured the same way (both through this seam) before they are compared.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from enum import StrEnum

StepReporter = Callable[[int, int | None], None]


class EditPhase(StrEnum):
    """Start of a native edit phase, in execution order."""

    DENOISE = "denoising"
    DECODE = "decoding"
    ENCODE = "encoding"


PhaseReporter = Callable[[EditPhase], None]

_LOCK = threading.Lock()
_REPORTER: StepReporter | None = None
_PHASE_REPORTER: PhaseReporter | None = None


@contextmanager
def step_reporting(
    reporter: StepReporter, *, phase_reporter: PhaseReporter | None = None
) -> Iterator[None]:
    """Install ``reporter`` for the duration of one worker generation."""

    global _REPORTER, _PHASE_REPORTER
    if not callable(reporter):
        raise TypeError("editor step reporter must be callable")
    with _LOCK:
        if _REPORTER is not None:
            raise RuntimeError("an editor step reporter is already installed")
        _REPORTER = reporter
        _PHASE_REPORTER = phase_reporter
    try:
        yield
    finally:
        with _LOCK:
            _REPORTER = None
            _PHASE_REPORTER = None


def report_edit_phase(phase: EditPhase) -> None:
    with _LOCK:
        reporter = _PHASE_REPORTER
    if reporter is not None:
        reporter(phase)


def report_denoise_step(call_step: int, total_steps: int | None) -> None:
    """Report that denoising step ``call_step`` (1-based) of the current call finished.

    ``total_steps`` is the pipeline's own step count for this call (after strength), or
    ``None`` when the pipeline does not expose it.
    """

    with _LOCK:
        reporter = _REPORTER
    if reporter is None:
        return
    if type(call_step) is not int or call_step < 1:
        raise ValueError("editor denoising step must be a positive integer")
    if total_steps is not None and (type(total_steps) is not int or total_steps < 1):
        raise ValueError("editor denoising step total must be a positive integer")
    reporter(call_step, total_steps)


def pipeline_step_total(pipeline: object) -> int | None:
    """The pipeline's ``num_timesteps`` when it is a positive integer, else ``None``."""

    value = getattr(pipeline, "num_timesteps", None)
    return value if type(value) is int and value >= 1 else None


__all__ = [
    "EditPhase",
    "PhaseReporter",
    "StepReporter",
    "pipeline_step_total",
    "report_denoise_step",
    "report_edit_phase",
    "step_reporting",
]
