"""Shared checks of the S2 drain for the per-service wiring tests (test-only helpers)."""

from __future__ import annotations

import asyncio
from typing import Any

from image_correction.service_drain import DRAINING_CODE, DrainController

# Test-only bound on a drain wait; a hang fails the test instead of the run.
DRAIN_WAIT_SECONDS = 20.0


async def drain_finished(drain: DrainController) -> None:
    async def poll() -> None:
        while not drain.finished:
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), DRAIN_WAIT_SECONDS)


def assert_draining_refusal(response: Any, retry_after: int) -> None:
    """A 503 ``service_draining`` (object or correction string shape) with ``Retry-After``."""
    assert response.status_code == 503
    error = response.json()["error"]
    assert (error if isinstance(error, str) else error["code"]) == DRAINING_CODE
    assert response.headers["retry-after"] == str(retry_after)
