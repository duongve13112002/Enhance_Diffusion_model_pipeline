"""Cancellation during a paid D2 dispatch must still leave a complete failure record.

Promoted from the Opus Attempt 8 review probe (NB-1): it kills the mutant that narrows the
call-loop handler from ``BaseException`` to ``Exception``, which no other tracked test covered.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import pytest
from test_gemini_editor import FakeClientFactory, FakeSecretLoader, interaction
from test_gemini_reference_smoke import (
    PaletteFollowingDouble,
    deny_cloud_and_cleanup,  # noqa: F401  (autouse network deny)
    ledger_state,
    options,
    project_root,  # noqa: F401  (isolated project copy)
    reference_profile,
)

import image_correction.gemini_reference_smoke as module
from image_correction.gemini_call_ledger import GeminiCallLedger


class HangOnSecondCall(PaletteFollowingDouble):
    """Test double: the second provider call never returns until it is cancelled."""

    def __init__(self, response: object, entered: asyncio.Event) -> None:
        super().__init__(response)
        self.entered = entered

    async def create(self, **kwargs: object) -> object:
        if len(self.calls) == 1:
            self.calls.append(kwargs)
            self.entered.set()
            await asyncio.Event().wait()
        return await super().create(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("second_cancel_during_record", [False, True])
async def test_cancellation_during_paid_dispatch_records_failure_and_stays_cancelled(
    project_root: Path,  # noqa: F811
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    second_cancel_during_record: bool,
) -> None:
    resolved = reference_profile(project_root)
    lock = module._binding_directory(resolved) / "invocation.lock"
    entered = asyncio.Event()
    in_count = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    original = GeminiCallLedger._used_sync
    gate = {"on": False}

    def count(self: GeminiCallLedger, role: object) -> int:
        if gate["on"]:
            loop.call_soon_threadsafe(in_count.set)
            assert release.wait(10), "test-only bounded guard"
        return original(self, role)  # type: ignore[arg-type]

    monkeypatch.setattr(GeminiCallLedger, "_used_sync", count)
    double = HangOnSecondCall(interaction(), entered)
    task = asyncio.create_task(
        module.run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=FakeClientFactory(double),
            secret_loader=FakeSecretLoader(),
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), 10)
        gate["on"] = second_cancel_during_record
        task.cancel()
        if second_cancel_during_record:
            await asyncio.wait_for(in_count.wait(), 10)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    record = json.loads(
        (project_root / options(project_tmp).output_directory / "failure.json").read_bytes()
    )
    assert record["reason"] == "reference_execution_failed"
    assert record["completed_case_ids"] == ["baseline"]
    assert record["witnessed_dispatch_numbers"] == [1, 2]
    # A second cancellation while the count is read records the count as unavailable (Opus NB-3).
    assert record["ledger_used"] == (None if second_cancel_during_record else 2)
    assert len(ledger_state(resolved)[2]) == 2
    assert not lock.exists()
    assert len(double.calls) == 2
