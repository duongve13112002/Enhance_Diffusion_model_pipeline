"""Bound waits for dispatch and admission in test doubles."""

import asyncio
from collections.abc import Callable

CALL_WAIT_SECONDS = 30


async def wait_for_call(predicate: Callable[[], bool], message: str) -> None:
    clock = asyncio.get_running_loop().time
    deadline = clock() + CALL_WAIT_SECONDS
    while not predicate():
        assert clock() < deadline, message
        await asyncio.sleep(0.01)
