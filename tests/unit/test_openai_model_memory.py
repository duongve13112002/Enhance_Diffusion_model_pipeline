"""Offline model-memory quorum using the ordinary composition and an HTTP double."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction import model_memory_stage
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.generation_pipeline_runtime import model_memory_stage_from_settings
from image_correction.model_memory_pass import Item, _digest
from image_correction.model_memory_stage import CandidateImage, ModelMemoryStage
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_provider import OpenAIVlmProvider
from image_correction.openai_vlm_settings import (
    MODEL_MEMORY_STAGE,
    OpenAIVlmSettings,
    registered_stage,
)
from image_correction.paths import ProjectPaths
from tests.support.counter_handoff import HandoffClock
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_claude_count_attestation import png
from tests.unit.test_model_memory_config import confirmer, memory_block
from tests.unit.test_openai_source_counter import reply
from tests.unit.test_openai_visual_verifier import credential_double, raw_profile  # noqa: F401
from tests.unit.test_openai_vlm import mock_sdk

pytestmark = pytest.mark.usefixtures("no_network", "credential_double")
ORIGINAL = "8" * 64
LEDGER = "7" * 64
JOB = "offline-model-memory"
ITEMS = (Item("identity-1", "Named landmark"), Item("identity-2", "Named garden"))
PICTURE = png(40, (20, 21))
CANDIDATE = CandidateImage(0, PICTURE, hashlib.sha256(PICTURE).hexdigest())


def raw_settings(cap: int = 4, *, chat: bool = False) -> dict[str, Any]:
    raw = raw_profile(edit=False, generate=False, chat=chat)
    local = raw["vlm_role_backends"]["generation_verifier"]
    raw["generation_pipeline"]["model_memory_pass"] = memory_block(
        confirmers=[
            confirmer("local", raw["vlm_backends"][local]["model_id"], "verification"),
            confirmer("openai", raw["openai_vlm"]["model"], None, seconds=5),
        ],
        max_calls_per_job=cap,
    )
    raw["vlm_role_backends"]["model_memory"] = [local, "picture"]
    window = raw["openai_vlm"]["window"]
    window["role_limits"][MODEL_MEMORY_STAGE] = 2
    window["max_calls_per_job"] = sum(window["role_limits"].values()) * (
        raw["openai_vlm"]["max_retries"] + 1
    )
    return raw


def deployed(root: Path, raw: dict[str, Any]) -> ModelMemoryStage:
    openai = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    origin = {"mode": "generate", "original_sha256": ORIGINAL}
    manifest = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": openai.window.authorizing_decision,
        "limits": {
            "variants": [openai.grant_sha256],
            "grants": [
                dict(
                    origin,
                    parent=None,
                    roles=["concept_select", MODEL_MEMORY_STAGE],
                    transfers=[
                        {"role": MODEL_MEMORY_STAGE, "receipts": [{"runtime": "candidate"}]}
                    ],
                )
            ],
        },
        "jobs": [origin],
    }
    data = json.dumps(manifest).encode()
    path = root / openai.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    settings = RuntimeSettings.model_validate(raw)
    assert settings.generation_pipeline is not None
    local = settings.generation_pipeline.model_memory_pass.confirmers[0].model_id

    def local_double(**_: Any) -> Any:
        text = '{"verdict":"recognised"}'
        return SimpleNamespace(
            content=text,
            sha256=hashlib.sha256(text.encode()).hexdigest(),
            model=local,
            image_transfers=(),
        )

    stage = model_memory_stage_from_settings(
        ResolvedRuntimeSettings(settings, ProjectPaths(root), {}, {}, {}),
        stage_contexts={
            "verification": lambda: nullcontext(
                SimpleNamespace(request_inline_completion=local_double)
            )
        },
        ledger=None,
    )
    assert stage is not None
    return stage


def confirm(stage: ModelMemoryStage, **overrides: Any) -> dict[str, Any]:
    return stage.confirm(
        **(
            {
                "job_id": JOB,
                "allow_cloud": True,
                "ledger_sha256": LEDGER,
                "original_prompt_sha256": ORIGINAL,
                "items": ITEMS,
                "candidates": (CANDIDATE,),
                "remaining": lambda: 12.0,
                "cancelled": lambda: False,
            }
            | overrides
        )
    )


@pytest.mark.parametrize("verdict", ["recognised", "not_recognised"])
def test_openai_confirmer_sends_one_candidate_and_dissent_blocks_quorum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    stage = deployed(tmp_path, raw_settings())
    calls = mock_sdk(monkeypatch, [reply(False, {"verdict": verdict})] * 2)
    record = confirm(stage)
    assert record["status"] == ("confirmed" if verdict == "recognised" else "not_confirmed")
    assert len(calls) == (2 if verdict == "recognised" else 1)
    parts = calls[0]["input"][-1]["content"]
    assert [part["type"] for part in parts].count("input_image") == 1
    assert json.loads(parts[0]["text"])["entity"] == ITEMS[0].text


@pytest.mark.parametrize("changes", ["swap_call", "strip_reply", "rename_requirement"])
def test_rehashed_openai_model_memory_row_cannot_move_to_another_cell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: str
) -> None:
    stage = deployed(tmp_path, raw_settings())
    mock_sdk(monkeypatch, [reply(False, {"verdict": "recognised"})] * 2)
    record = confirm(stage)
    expected = {
        "job_id": JOB,
        "ledger_sha256": LEDGER,
        "original_prompt_sha256": ORIGINAL,
        "items": ITEMS,
        "candidate_sha256s": (CANDIDATE.sha256,),
    }
    assert stage.is_bound(record, **expected)
    first, second = (row for row in record["readings"] if row["provider_id"] == "openai")
    if changes == "swap_call":
        first["call_id"], second["call_id"] = second["call_id"], first["call_id"]
    elif changes == "strip_reply":
        del first["reply_text"]
    else:
        first["requirement_id"] = "unregistered"
    record["record_sha256"] = _digest(
        {key: value for key, value in record.items() if key != "record_sha256"}
    )
    assert not stage.is_bound(record, **expected)


def test_missing_grant_or_aggregate_room_prevents_openai_model_memory_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = mock_sdk(monkeypatch, [])
    limited = deployed(tmp_path / "limited", raw_settings(cap=2))
    assert confirm(limited)["reason_code"] == "model_memory_call_cap"
    stage = deployed(tmp_path / "unregistered", raw_settings())
    assert (
        confirm(stage, original_prompt_sha256="a" * 64)["reason_code"]
        == "model_memory_confirmer_refused"
    )
    assert not calls


@pytest.mark.parametrize("timeout", [2, 5])
def test_openai_model_memory_confirmer_timeout_changes_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, timeout: int
) -> None:
    raw = raw_settings()
    raw["generation_pipeline"]["model_memory_pass"]["confirmers"][1]["timeout_seconds"] = timeout
    stage = deployed(tmp_path, raw)
    mock_sdk(monkeypatch, [reply(False, {"verdict": "recognised"})])
    complete = OpenAIVlmProvider.complete
    effective: list[float] = []

    async def measured(provider: OpenAIVlmProvider, *args: Any, **kwargs: Any) -> Any:
        effective.append(kwargs["handoff_timeout_seconds"])
        return await complete(provider, *args, **kwargs)

    monkeypatch.setattr(OpenAIVlmProvider, "complete", measured)
    assert confirm(stage, items=ITEMS[:1])["status"] == "confirmed"
    assert effective == [pytest.approx(timeout, abs=0.5)]


@pytest.mark.parametrize(
    ("end", "expected"), [(1000.0, 173.0), (20.0, 3.0)], ids=["job-time-left", "job-near-end"]
)
def test_a_slow_step_before_the_handoff_is_charged_to_the_job_and_not_to_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: float, expected: float
) -> None:
    stage = deployed(tmp_path, raw_settings())
    clock = HandoffClock(10.0)
    monkeypatch.setattr(model_memory_stage, "time", SimpleNamespace(monotonic=clock))
    reserve = OpenAIVlmProvider.call_id
    left: list[float] = []

    async def slow(provider: OpenAIVlmProvider, *args: Any) -> str:
        found = await reserve(provider, *args)
        clock.now = 17.0  # The last step before the handoff took seven seconds.
        return found

    async def complete(_: OpenAIVlmProvider, *_args: Any, deadline: float, **__: Any) -> None:
        left.append(deadline - asyncio.get_running_loop().time())
        raise RuntimeError("test-only stop before transport")

    monkeypatch.setattr(OpenAIVlmProvider, "call_id", slow)
    monkeypatch.setattr(OpenAIVlmProvider, "complete", complete)
    record = confirm(stage, items=ITEMS[:1], deadline_monotonic=end, remaining=lambda: 500.0)
    assert record["status"] == "not_confirmed"
    assert left == [pytest.approx(expected, abs=0.5)]


@pytest.mark.parametrize("expire", ["before_send", "after_send"])
def test_openai_model_memory_expiry_settles_only_sent_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expire: str
) -> None:
    raw = raw_settings()
    stage = deployed(tmp_path, raw)
    clock = HandoffClock(time.monotonic())
    deadline = clock.now + 10
    monkeypatch.setattr(model_memory_stage, "time", SimpleNamespace(monotonic=clock))
    dispatch = OpenAILedger.dispatch
    complete = OpenAIVlmProvider.complete

    def committed(ledger: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        owner = dispatch(ledger, *args, **kwargs)
        if expire == "before_send":
            clock.now = deadline + 1
        return owner

    async def completed(provider: OpenAIVlmProvider, *args: Any, **kwargs: Any) -> Any:
        result = await complete(provider, *args, **kwargs)
        clock.now = deadline + 1
        return result

    monkeypatch.setattr(OpenAILedger, "dispatch", committed)
    if expire == "after_send":
        monkeypatch.setattr(OpenAIVlmProvider, "complete", completed)
    sent = int(expire == "after_send")
    calls = mock_sdk(monkeypatch, [reply(False, {"verdict": "recognised"})] * sent)
    assert confirm(stage, items=ITEMS[:1], deadline_monotonic=deadline)["status"] == "not_confirmed"
    ledger = OpenAILedger(
        ProjectPaths(tmp_path),
        OpenAIVlmSettings.model_validate(raw["openai_vlm"]),
        stage=registered_stage(MODEL_MEMORY_STAGE, "generate"),
    )
    assert clock.now > deadline
    assert len(calls) == ledger.reservations(JOB) == sent


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("late", [False, True], ids=["within-call-budget", "after-call-budget"])
def test_model_memory_call_budget_starts_after_the_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, late: bool
) -> None:
    raw = raw_settings(chat=chat)
    stage = deployed(tmp_path, raw)
    start = time.monotonic()
    clock = HandoffClock(start)
    monkeypatch.setattr(asyncio.BaseEventLoop, "time", lambda _: clock())
    dispatch = OpenAILedger.dispatch

    def delayed_commit(ledger: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        owner = dispatch(ledger, *args, **kwargs)
        clock.now += 30.0
        return owner

    monkeypatch.setattr(OpenAILedger, "dispatch", delayed_commit)
    answer = reply(chat, {"verdict": "recognised"})
    calls = mock_sdk(
        monkeypatch, [clock.moved(start + 36.0, answer) if late else answer], chat=chat
    )
    record = confirm(
        stage, items=ITEMS[:1], deadline_monotonic=start + 90.0, remaining=lambda: 90.0
    )
    assert record["status"] == ("not_confirmed" if late else "confirmed")
    ledger = OpenAILedger(
        ProjectPaths(tmp_path),
        OpenAIVlmSettings.model_validate(raw["openai_vlm"]),
        stage=registered_stage(MODEL_MEMORY_STAGE, "generate"),
    )
    assert len(calls) == ledger.reservations(JOB) == 1


@pytest.mark.parametrize("missing", ["grant", "attester", "duplicate"])
def test_invalid_openai_model_memory_authority_is_refused(missing: str) -> None:
    raw = raw_settings()
    if missing == "grant":
        del raw["openai_vlm"]["window"]["role_limits"][MODEL_MEMORY_STAGE]
    elif missing == "attester":
        raw["verification"]["attesting_providers"].remove("openai")
    else:
        confirmers = raw["generation_pipeline"]["model_memory_pass"]["confirmers"]
        confirmers.append(dict(confirmers[1]))
    with pytest.raises(ValidationError, match="model_memory"):
        RuntimeSettings.model_validate(raw)
