"""CPU regressions through the real spend ledgers and labelled SDK doubles."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_reply_capture import ReplyCapture
from tests.support.counter_handoff import HandoffClock
from tests.unit.claude_fixtures import client, request
from tests.unit.test_gemini_vlm_provider import job_digest, make_rig, request_for, response


@pytest.mark.asyncio
@pytest.mark.parametrize("expiry", ["before_send", "after_send"])
async def test_claude_planner_debit_follows_sdk_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expiry: str
) -> None:
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    transport, ledger, factory = client(tmp_path)
    clock = HandoffClock(10.0)

    def active() -> bool:
        return clock() < 70.0

    dispatch = ledger.adispatch

    async def committed(*args: Any) -> None:
        await dispatch(*args)
        if expiry == "before_send":
            clock.now = 80.0

    create = factory.client.create

    async def sent(**kwargs: Any) -> Any:
        reply = await create(**kwargs)
        clock.now = 80.0
        return reply

    monkeypatch.setattr(ledger, "adispatch", committed)
    monkeypatch.setattr(factory.client, "create", sent)
    if expiry == "before_send":
        with pytest.raises(PlannerProviderError) as failure:
            await transport.complete(request(), dict, dispatch_is_active=active)
        assert failure.value.request_sent is False
    else:
        await transport.complete(request(), dict, dispatch_is_active=active)
    assert not active()
    expected = int(expiry == "after_send")
    assert len(factory.client.calls) == ledger.counts()["consumed_or_held"] == expected
    assert factory.client.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("expiry", ["before_send", "after_send"])
async def test_gemini_concept_selector_debit_follows_sdk_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expiry: str
) -> None:
    clock = HandoffClock(10.0)

    def active() -> bool:
        return clock() < 70.0

    async def sent() -> Any:
        clock.now = 80.0
        return response()

    rig = make_rig(tmp_path, behaviour=sent)
    dispatch = rig.ledger.dispatch

    def committed(*args: Any) -> None:
        dispatch(*args)
        if expiry == "before_send":
            clock.now = 80.0

    monkeypatch.setattr(rig.ledger, "dispatch", committed)
    assert (
        rig.provider.admission_refusal(allow_cloud=True, original_prompt_sha256=job_digest(0))
        is None
    )

    async def call() -> None:
        await rig.provider.complete(
            request_for(),
            dict,
            job_id="job-0",
            deadline=asyncio.get_running_loop().time() + 30.0,
            role_cap=None,
            seen=ReplyCapture(),
            is_active=active,
        )

    if expiry == "before_send":
        with pytest.raises(PlannerProviderError):
            await call()
        assert rig.states() == ["cancelled"]
    else:
        await call()
        assert rig.states() == ["succeeded"]
    assert not active()
    assert len(rig.calls) == rig.ledger.stage_calls_under("job-", stage="concept_select")
