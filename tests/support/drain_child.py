"""Labelled test listener for the S2 signal drain: a real ``serve_listener`` in its own process.

The parent sends a real SIGTERM (Linux) or CTRL_BREAK (Windows) and checks the drain from
outside. ``GET /hold`` sleeps ``hold_seconds`` so the drain has work in flight; ``POST /work``
is new work, refused while draining. Its close only marks the in-memory source closed.
Usage: ``python drain_child.py <port> <hold_seconds> <deadline_seconds>``.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from fastapi import FastAPI  # noqa: E402

from image_correction.service_drain import (  # noqa: E402
    DrainController,
    DrainHooks,
    serve_listener,
)
from image_correction.service_signal_front import (  # noqa: E402
    SignalContext,
    SignalCounters,
    SignalPolicy,
    close_service,
    with_signal_front,
)
from image_correction.service_signals import Replication  # noqa: E402

# Test-only: the Retry-After the parent expects on a refusal.
RETRY_AFTER_SECONDS = 7


class Source:
    def __init__(self) -> None:
        self.active = 0
        self.closed = False

    def counters(self) -> SignalCounters:
        return SignalCounters(
            state="closed" if self.closed else "serving",
            requests_limit=4,
            requests_active=self.active,
            queue_limit=0,
            queue_depth=0,
            slots_total=1,
            slots_busy=0,
            loaded=not self.closed,
            unit="requests",
        )


def main() -> None:
    port, hold_seconds, deadline_seconds = int(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3])
    source = Source()
    drain = DrainController(deadline_seconds=deadline_seconds)
    context = SignalContext(
        SignalPolicy(RETRY_AFTER_SECONDS, False, True), Replication(True, ()), drain
    )
    front = context.front("drain-child", source)

    async def close() -> None:
        source.closed = True

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await close_service(front, close)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    with_signal_front(app, front, drain=DrainHooks(close=close))

    @app.get("/hold")
    async def hold() -> dict[str, bool]:
        source.active += 1
        try:
            await asyncio.sleep(hold_seconds)
        finally:
            source.active -= 1
        return {"held": True}

    @app.post("/work")
    async def work() -> dict[str, bool]:
        return {"worked": True}

    serve_listener(app, drain=drain, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
