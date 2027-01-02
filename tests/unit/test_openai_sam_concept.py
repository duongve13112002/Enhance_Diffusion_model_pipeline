"""Offline OpenAI SAM concept translation with the real grant and spend ledger."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction import concept_provider_clients
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.count_qualification import sam_translator_identity
from image_correction.count_source_counter import sam_concept_client
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_provider import OpenAIVlmProvider
from image_correction.openai_vlm_settings import (
    SAM_CONCEPT_STAGE,
    OpenAIVlmSettings,
    registered_stage,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClientError
from image_correction.sam_count_route import parse_concept_reply, render_concept_prompt
from tests.support.counter_handoff import HandoffClock
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_count_routes import block
from tests.unit.test_openai_source_counter import ORIGINAL, reply
from tests.unit.test_openai_visual_verifier import credential_double, raw_profile  # noqa: F401
from tests.unit.test_openai_vlm import mock_sdk

pytestmark = pytest.mark.usefixtures("no_network", "credential_double")
JOB = "offline-sam-concept"


def raw_settings(*, cap: int = 2, timeout: float = 8.0, chat: bool = False) -> dict[str, Any]:
    raw = raw_profile(edit=False, generate=False, chat=chat)
    raw["count_verification"] = block()
    sam = raw["count_verification"]["sam"]
    sam.update(
        concept_provider_id="openai",
        concept_max_calls_per_job=None,
        concept_timeout_seconds=30.0,
        openai_concept={"max_calls_per_job": cap, "timeout_seconds": timeout},
    )
    raw["count_verification"].pop("local_vlm", None)
    raw["vlm_role_backends"].update(
        count=raw["vlm_role_backends"]["edit_verifier"], sam_concept="luna"
    )
    window = raw["openai_vlm"]["window"]
    window["role_limits"][SAM_CONCEPT_STAGE] = 3
    window["max_calls_per_job"] = sum(window["role_limits"].values()) * (
        raw["openai_vlm"]["max_retries"] + 1
    )
    return raw


def deployed(root: Path, raw: dict[str, Any], *, grant: bool = True) -> ResolvedRuntimeSettings:
    openai = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    edit = {"mode": "edit", "original_sha256": ORIGINAL if grant else "d" * 64}
    generation = {"mode": "generate", "original_sha256": "b" * 64}
    grants = [dict(generation, parent=None, roles=["concept_select"], transfers=[])]
    grants.append(dict(edit, parent=None, roles=[SAM_CONCEPT_STAGE], transfers=[]))
    manifest = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": openai.window.authorizing_decision,
        "limits": {"variants": [openai.grant_sha256], "grants": grants},
        "jobs": [generation, edit],
    }
    data = json.dumps(manifest).encode()
    path = root / openai.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    return ResolvedRuntimeSettings(
        RuntimeSettings.model_validate(raw), ProjectPaths(root), {}, {}, {}
    )


def translator(
    profile: ResolvedRuntimeSettings,
    entity: str,
    *,
    allow_cloud: bool = True,
    deadline: float | None = None,
) -> Any:
    make_client = sam_concept_client(profile)
    prompt, schema = render_concept_prompt(entity, frozenset({"vi"}))
    with make_client() as client:
        client.bind_job(
            job_id=JOB,
            allow_cloud=allow_cloud,
            original_prompt_sha256=ORIGINAL,
            deadline_monotonic=deadline,
        )
        return client.request_validated(
            prompt=prompt,
            images=(),
            owner_run_id=JOB,
            validator=parse_concept_reply,
            expected_schema=schema,
            timeout_seconds=20.0,
        )


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("cap", [1, 2])
def test_openai_sam_dispatch_is_text_only_and_honours_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cap: int, chat: bool
) -> None:
    profile = deployed(tmp_path, raw_settings(cap=cap, chat=chat))
    calls = mock_sdk(
        monkeypatch, [reply(chat, {"english_noun_phrase": "red mug"})] * cap, chat=chat
    )
    for index in range(cap):
        response = translator(profile, f"cốc đỏ {index}")
        assert response.value == "red mug"
        assert response.raw_responses[0].provider_id == "openai"
    with pytest.raises(QwenClientError):
        translator(profile, "cốc đỏ")
    assert len(calls) == cap
    payload = calls[0]["messages"][-1]["content"] if chat else calls[0]["input"]
    assert isinstance(payload, str)
    assert json.loads(payload)["languages"] == ["vi"]


@pytest.mark.parametrize("key", ["openai_concept", "max_calls_per_job", "timeout_seconds"])
@pytest.mark.parametrize("invalid", [False, True])
def test_missing_and_invalid_sam_concept_keys_are_refused(key: str, invalid: bool) -> None:
    raw = raw_settings()
    sam = raw["count_verification"]["sam"]
    values = sam if key == "openai_concept" else sam["openai_concept"]
    if invalid:
        values[key] = -1
    else:
        del values[key]
    with pytest.raises(ValidationError, match=key):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("invalid", ["window_grant", "vision_binding", "cap", "timeout"])
def test_openai_sam_profile_rejects_mismatched_grant(invalid: str) -> None:
    raw = raw_settings()
    sam = raw["count_verification"]["sam"]
    role_limits = raw["openai_vlm"]["window"]["role_limits"]
    if invalid == "window_grant":
        del role_limits[SAM_CONCEPT_STAGE]
    elif invalid == "vision_binding":
        raw["vlm_role_backends"]["sam_concept"] = "picture"
    elif invalid == "cap":
        sam["openai_concept"]["max_calls_per_job"] = role_limits[SAM_CONCEPT_STAGE] + 1
    else:
        sam["openai_concept"]["timeout_seconds"] = sam["concept_timeout_seconds"] + 1
    with pytest.raises(ValidationError, match=r"sam_concept|openai_concept"):
        RuntimeSettings.model_validate(raw)


def test_no_openai_sam_grant_or_consent_means_no_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = mock_sdk(monkeypatch, [])
    for index, grant in enumerate([True, False]):
        profile = deployed(tmp_path / str(index), raw_settings(), grant=grant)
        with pytest.raises(QwenClientError):
            translator(profile, "cốc đỏ", allow_cloud=not grant)
    assert not calls


def test_malformed_openai_sam_reply_stays_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = deployed(tmp_path, raw_settings())
    calls = mock_sdk(monkeypatch, [reply(False, {"english_noun_phrase": 1})])
    with pytest.raises(QwenClientError):
        translator(profile, "cốc đỏ")
    settings = profile.settings.openai_vlm
    assert settings is not None
    ledger = OpenAILedger(
        profile.project_paths, settings, stage=registered_stage(SAM_CONCEPT_STAGE, "edit")
    )
    assert len(calls) == ledger.reservations(JOB) == 1


@pytest.mark.parametrize("chat", [False, True])
def test_sam_grant_requires_request_echo_in_the_profile(chat: bool) -> None:
    raw = raw_settings(chat=chat)
    assert RuntimeSettings.model_validate(raw).openai_vlm is not None
    raw["openai_vlm"]["require_metadata"] = False
    with pytest.raises(
        ValidationError, match=r"sam_concept requires openai_vlm.require_metadata=true"
    ):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("missing", [False, True], ids=["foreign-echo", "missing-echo"])
def test_sam_translation_for_another_entity_has_no_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, missing: bool
) -> None:
    profile = deployed(tmp_path, raw_settings(chat=chat))
    translated = reply(chat, {"english_noun_phrase": "red mug"})
    first_echo: dict[str, str] = {}

    def first(body: dict[str, Any]) -> dict[str, Any]:
        first_echo.update(body["metadata"])
        return translated(body)

    def replay(body: dict[str, Any]) -> dict[str, Any]:
        assert body["metadata"] != first_echo
        return translated(body) | ({"omit": "metadata"} if missing else {"metadata": first_echo})

    calls = mock_sdk(monkeypatch, [first, replay], chat=chat)
    assert translator(profile, "cốc đỏ").value == "red mug"
    with pytest.raises(QwenClientError):
        translator(profile, "bánh mì")
    assert len(calls) == 2


def test_sam_qualification_identity_changes_with_the_openai_wire() -> None:
    first = sam_translator_identity(RuntimeSettings.model_validate(raw_settings()))
    second = sam_translator_identity(RuntimeSettings.model_validate(raw_settings(chat=True)))
    assert first["provider_id"] == "openai"
    assert first["label"] == {"role": SAM_CONCEPT_STAGE}
    assert first != second


@pytest.mark.parametrize("timeout", [3.0, 11.0])
def test_openai_sam_concept_timeout_changes_the_provider_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, timeout: float
) -> None:
    profile = deployed(tmp_path, raw_settings(timeout=timeout))
    mock_sdk(monkeypatch, [reply(False, {"english_noun_phrase": "mug"})])
    provider_call = OpenAIVlmProvider.complete
    effective: list[float] = []

    async def measured(provider: OpenAIVlmProvider, *args: Any, **kwargs: Any) -> Any:
        effective.append(kwargs["handoff_timeout_seconds"])
        return await provider_call(provider, *args, **kwargs)

    monkeypatch.setattr(OpenAIVlmProvider, "complete", measured)
    assert translator(profile, "cốc").value == "mug"
    assert effective == [pytest.approx(timeout, abs=0.5)]


@pytest.mark.parametrize(
    ("end", "expected"), [(1000.0, 983.0), (20.0, 3.0)], ids=["job-time-left", "job-near-end"]
)
def test_a_slow_step_before_the_handoff_is_charged_to_the_job_and_not_to_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: float, expected: float
) -> None:
    profile = deployed(tmp_path, raw_settings())
    clock = HandoffClock(10.0)
    monkeypatch.setattr(concept_provider_clients, "time", SimpleNamespace(monotonic=clock))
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
    with pytest.raises(QwenClientError):
        translator(profile, "cốc", deadline=end)
    assert left == [pytest.approx(expected, abs=0.5)]


def test_openai_sam_post_commit_expiry_releases_its_unsent_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = deployed(tmp_path, raw_settings())
    calls = mock_sdk(monkeypatch, [])
    clock = HandoffClock(time.monotonic())
    deadline = clock.now + 30.0
    monkeypatch.setattr(concept_provider_clients, "time", SimpleNamespace(monotonic=clock))
    dispatch = OpenAILedger.dispatch

    def committed(ledger: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        owner = dispatch(ledger, *args, **kwargs)
        clock.now = deadline + 1.0
        return owner

    monkeypatch.setattr(OpenAILedger, "dispatch", committed)
    with pytest.raises(QwenClientError):
        translator(profile, "cốc", deadline=deadline)
    settings = profile.settings.openai_vlm
    assert settings is not None
    ledger = OpenAILedger(
        profile.project_paths, settings, stage=registered_stage(SAM_CONCEPT_STAGE, "edit")
    )
    assert clock.now > deadline
    assert len(calls) == ledger.reservations(JOB) == 0


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("late", [False, True], ids=["within-call-budget", "after-call-budget"])
def test_sam_call_budget_starts_after_the_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, late: bool
) -> None:
    profile = deployed(tmp_path, raw_settings(chat=chat))
    start = time.monotonic()
    clock = HandoffClock(start)
    monkeypatch.setattr(asyncio.BaseEventLoop, "time", lambda _: clock())
    dispatch = OpenAILedger.dispatch

    def delayed_commit(ledger: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        owner = dispatch(ledger, *args, **kwargs)
        clock.now += 30.0
        return owner

    monkeypatch.setattr(OpenAILedger, "dispatch", delayed_commit)
    answer = reply(chat, {"english_noun_phrase": "mug"})
    calls = mock_sdk(
        monkeypatch, [clock.moved(start + 39.0, answer) if late else answer], chat=chat
    )
    if late:
        with pytest.raises(QwenClientError):
            translator(profile, "cốc", deadline=start + 90.0)
    else:
        assert translator(profile, "cốc", deadline=start + 90.0).value == "mug"
    settings = profile.settings.openai_vlm
    assert settings is not None
    ledger = OpenAILedger(
        profile.project_paths, settings, stage=registered_stage(SAM_CONCEPT_STAGE, "edit")
    )
    assert len(calls) == ledger.reservations(JOB) == 1
