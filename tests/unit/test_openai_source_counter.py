"""Method B's SOURCE counter on OpenAI (decisions 317(3), 1210, 1214; R-261, R-267).

The HTTP transport is a labelled double. The SDK serializers, the codec, the pinned job manifest
and the SQLite ledger are real. Nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import openai_source_counter as source_counters
from image_correction.arm_window_store import ArmWindowStore
from image_correction.audit_receipt import GeneratedSourceProof, LiveGeneratedSource
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings, load_profile_yaml
from image_correction.count_source import (
    OPENAI_CROSS_CHECK,
    CounterPicture,
    CountSourceRecord,
    SourceCounterIdentity,
    relative_count_method,
)
from image_correction.count_source_counter import (
    SOURCE_COUNT_SCHEMA,
    SourceImage,
    _record,
    run_counter_sources,
    source_count_user_text,
    source_counter_from_settings,
    source_counter_identity,
)
from image_correction.openai_source_counter import OpenAISourceCounter, SourceCountCodec
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_provider import OpenAIVlmProvider, transfer_receipt
from image_correction.openai_vlm_settings import (
    ATTESTING_ROLES,
    SOURCE_COUNT_STAGE,
    CallAdmission,
    JobGrant,
    registered_stage,
)
from image_correction.profile_overlay import merge_overlay
from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
from image_correction.secrets import SecretLoader
from image_correction.vlm_providers import ProviderImage, ProviderRequest
from tests.support.counter_handoff import (
    HandoffClock,
    delay_handoff,
    pause_at,
    pause_between_handoff_samples,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import test_relative_count_method as relative
from tests.unit.test_claude_count_attestation import png
from tests.unit.test_count_routes import block, bound_block
from tests.unit.test_openai_audit_enhancement import profile as vision_profile
from tests.unit.test_openai_count_route import resolved
from tests.unit.test_openai_reference_profiles import VISION_OVERLAY
from tests.unit.test_openai_visual_verifier import (  # noqa: F401  (credential_double is a fixture)
    _sample,
    credential_double,
    raw_profile,
)
from tests.unit.test_openai_vlm import mock_sdk
from tests.unit.test_rotated_picture_checks import assert_upright, photo, unturnable
from tests.unit.test_support_preview_operator import SamDouble

pytestmark = pytest.mark.usefixtures("no_network", "credential_double")
ORIGINAL = "c" * 64
PARENT = "b" * 64  # The generation key that ``test_openai_count_route.resolved`` registers.
JOB = "offline-source-count-job"
TARGETS = (("q1", "mugs"), ("q2", "red apples"))
FAR = 1e12  # test-only deadline far in the future (monotonic seconds)
PICTURE = png(40, (4, 3))
LIMITS = {"max_calls_per_job": 3, "timeout_seconds": 21.0}


def counter_profile(
    *, chat: bool = False, retries: int = 0, cap: int = 4, **limits: Any
) -> dict[str, Any]:
    raw = raw_profile(edit=False, generate=False, chat=chat)
    raw["count_verification"] = block(
        use="attest",
        qualification=bound_block(),
        relative_count={"method": "cross_check", "source_counter": "openai"},
        sam=None,
        openai_source=LIMITS | limits,
    )
    raw["vlm_role_backends"]["count"] = raw["vlm_role_backends"]["edit_verifier"]
    raw["vlm_role_backends"][SOURCE_COUNT_STAGE] = "picture"
    window = raw["openai_vlm"]["window"]
    raw["openai_vlm"]["max_retries"] = retries
    window["role_limits"][SOURCE_COUNT_STAGE] = cap
    window["max_calls_per_job"] = sum(window["role_limits"].values()) * (1 + retries)
    return raw


def picture(data: bytes = PICTURE, *, generated: LiveGeneratedSource | None = None) -> SourceImage:
    return SourceImage(
        image_id="source-image",
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        width=4,
        height=3,
        path=Path("unused.png"),
        data=data,
        generated_source=generated,
    )


def granted(data: bytes = PICTURE, *, runtime: bool = False) -> list[dict[str, Any]]:
    receipt: Any = {"runtime": "source"}
    if not runtime:
        receipt = transfer_receipt(0, ProviderImage("SOURCE", "image/png", data))
    return [{"role": SOURCE_COUNT_STAGE, "receipts": [receipt]}]


def deployed(
    root: Path, raw: dict[str, Any], jobs: dict[str, Any] | None = None, **options: Any
) -> ResolvedRuntimeSettings:
    return resolved(root, raw, {ORIGINAL: granted()} if jobs is None else jobs, **options)


def counter(profile: ResolvedRuntimeSettings) -> OpenAISourceCounter:
    built = source_counter_from_settings(profile)
    assert isinstance(built, OpenAISourceCounter)
    return built


def ask(
    profile: ResolvedRuntimeSettings, source: SourceImage | None = None, **changes: Any
) -> tuple[CountSourceRecord, ...]:
    options: dict[str, Any] = {
        "targets": TARGETS,
        "job_id": JOB,
        "source": source or picture(),
        "allow_cloud": True,
        "deadline_monotonic": FAR,
        "original_prompt_sha256": ORIGINAL,
    }
    return run_counter_sources(counter(profile), **(options | changes))


def reply(chat: bool, value: Any) -> Callable[[dict[str, Any]], dict[str, Any]]:
    return lambda _body: _sample(chat, json.dumps(value))


def statuses(records: tuple[CountSourceRecord, ...]) -> list[str]:
    return [item.status for item in records]


def source_ledger(profile: ResolvedRuntimeSettings) -> OpenAILedger:
    settings = profile.settings.openai_vlm
    assert settings is not None
    return OpenAILedger(
        profile.project_paths, settings, stage=registered_stage(SOURCE_COUNT_STAGE, "edit")
    )


def debits(profile: ResolvedRuntimeSettings) -> int:
    return source_ledger(profile).reservations(JOB)


# --- the call --------------------------------------------------------------------------------


@pytest.mark.parametrize("chat", [False, True])
def test_each_target_is_one_blind_source_call_on_both_wires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    profile = deployed(tmp_path, counter_profile(chat=chat))
    calls = mock_sdk(
        monkeypatch, [reply(chat, {"count": 3}), reply(chat, {"count": None})], chat=chat
    )
    records = ask(profile)
    assert [(item.status, item.count) for item in records] == [
        ("counted", 3),
        ("counter_unreadable", None),
    ]
    identity = source_counter_identity(profile.settings)
    assert identity is not None and identity.kind == "openai"
    for item in records:
        assert (item.counter, item.counter_identity_sha256) == ("openai", identity.sha256)
        assert item.counter_response_sha256 is not None
        assert item.source_sha256 == hashlib.sha256(PICTURE).hexdigest()
    assert len(calls) == debits(profile) == 2
    for body, (_, entity) in zip(calls, TARGETS, strict=True):
        parts = (body["messages"] if chat else body["input"])[-1]["content"]
        # SOURCE alone with the blind noun: no claim, number, prompt or candidate.
        assert json.loads(parts[0]["text"]) == json.loads(source_count_user_text(entity))
        assert len([part for part in parts if part["type"] in {"image_url", "input_image"}]) == 1
        assert ORIGINAL not in json.dumps(body["messages"] if chat else body["input"])


@pytest.mark.parametrize("value", [{"count": -1}, {"count": "3"}, {"count": 2, "x": 1}, {}, [3]])
def test_a_partial_or_invalid_reply_is_no_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: Any
) -> None:
    profile = deployed(tmp_path, counter_profile())
    calls = mock_sdk(monkeypatch, [reply(False, value), reply(False, {"count": 2})])
    records = ask(profile)
    assert statuses(records) == ["counter_failed", "counted"]
    assert records[0].count is None and len(calls) == 2


def test_a_reply_of_another_model_is_no_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = deployed(tmp_path, counter_profile())
    other = _sample(False, json.dumps({"count": 2})) | {"model": "another-model"}
    mock_sdk(monkeypatch, [other, reply(False, {"count": 2})])
    records = ask(profile)
    assert statuses(records) == ["counter_failed", "counted"] and records[0].count is None


@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat"])
def test_a_rotated_source_is_sent_upright_and_its_record_keeps_both_hashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    data = photo(6)
    profile = deployed(tmp_path, counter_profile(chat=chat), {ORIGINAL: granted(data)})
    calls = mock_sdk(monkeypatch, [reply(chat, {"count": 3}), reply(chat, {"count": 5})], chat=chat)
    (record,) = ask(profile, picture(data), targets=TARGETS[:1])
    parts = (calls[0]["messages"] if chat else calls[0]["input"])[-1]["content"]
    (url,) = [
        part["image_url"]["url"] if chat else part["image_url"]
        for part in parts
        if part["type"] in {"image_url", "input_image"}
    ]
    sent = base64.b64decode(url.partition(",")[2])
    assert_upright(sent, 6)
    assert (record.status, record.count) == ("counted", 3)
    assert record.counter_picture == CounterPicture(
        original_sha256=hashlib.sha256(data).hexdigest(),
        transfer_sha256=hashlib.sha256(sent).hexdigest(),
    )
    # The ledger row keeps no picture digest, so nothing proves the earlier answer's picture.
    (again,) = ask(profile, picture(data), targets=TARGETS[:1], prior=(record,))
    assert (again.reused, again.count, len(calls), debits(profile)) == (False, 5, 2, 2)


@pytest.mark.parametrize("kind", ["broken-pixels", "conflicting-exif"])
def test_a_source_that_cannot_be_turned_is_refused_before_key_call_and_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    data, _ = unturnable(kind)
    profile = deployed(tmp_path, counter_profile(), {ORIGINAL: granted(data)})
    keys: list[Any] = []
    monkeypatch.setattr(SecretLoader, "load", lambda *args: keys.append(args))
    calls = mock_sdk(monkeypatch, [])
    assert statuses(ask(profile, picture(data))) == ["counter_refused"] * 2
    with closing(sqlite3.connect(source_ledger(profile).path)) as db:
        rows = db.execute("SELECT state FROM openai_attempts").fetchall()
    assert keys == calls == rows == []


@pytest.mark.parametrize("shown", [(), ({"original_sha256": "9" * 64},)])
def test_an_answer_whose_transport_does_not_prove_its_source_is_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shown: tuple[Any, ...]
) -> None:
    profile = deployed(tmp_path, counter_profile())
    mock_sdk(monkeypatch, [reply(False, {"count": 3})])
    complete = OpenAIVlmProvider.complete

    async def unproven(self: OpenAIVlmProvider, *args: Any, seen: Any, **options: Any) -> Any:
        answer = await complete(self, *args, seen=seen, **options)
        seen.image_transfers = shown
        return answer

    monkeypatch.setattr(OpenAIVlmProvider, "complete", unproven)
    (record,) = ask(profile, targets=TARGETS[:1])
    assert (record.status, record.count, record.counter_picture) == ("counter_failed", None, None)


def timed(
    profile: ResolvedRuntimeSettings, clock: HandoffClock, *, runtime: bool, end: float
) -> CountSourceRecord:
    """Ask for one target on the injected clock, for an exact or a proved generated SOURCE."""
    built = counter(profile)
    built._monotonic = clock
    (record,) = built.count(
        TARGETS[:1],
        job_id=JOB,
        source=picture(generated=live() if runtime else None),
        allow_cloud=True,
        deadline_monotonic=end,
        original_prompt_sha256=ORIGINAL,
    )
    return record


@pytest.mark.parametrize("runtime", [False, True], ids=["exact", "runtime"])
@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat"])
def test_time_used_up_before_the_private_loop_starts_sends_and_debits_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, runtime: bool
) -> None:
    raw = counter_profile(chat=chat)
    profile = linked(tmp_path, raw) if runtime else deployed(tmp_path, raw)
    calls = mock_sdk(monkeypatch, [reply(chat, {"count": 2})], chat=chat)
    clock = HandoffClock(10.0)
    delay_handoff(monkeypatch, clock, 80.0)
    record = timed(profile, clock, runtime=runtime, end=70.0)
    assert (record.status, record.count) == ("counter_unavailable", None)
    assert not calls and debits(profile) == 0


@pytest.mark.parametrize("runtime", [False, True], ids=["exact", "runtime"])
@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat"])
def test_a_pause_after_any_clock_read_before_the_debit_sends_and_debits_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, runtime: bool
) -> None:
    raw = counter_profile(chat=chat, timeout_seconds=100.0)
    calls = mock_sdk(monkeypatch, [reply(chat, {"count": 2})] * 2, chat=chat)
    clock = HandoffClock(10.0)
    asked: list[int] = []
    write_witness = ArmWindowStore.write_witness

    def counted(self: ArmWindowStore, *args: Any, **options: Any) -> Any:
        asked.append(clock.reads)  # The last step of the debit before its commit.
        return write_witness(self, *args, **options)

    def count(step: str) -> tuple[CountSourceRecord, int]:
        root = tmp_path / step
        profile = linked(root, raw) if runtime else deployed(root, raw)
        return timed(profile, clock, runtime=runtime, end=70.0), debits(profile)

    monkeypatch.setattr(ArmWindowStore, "write_witness", counted)
    record, debited = count("undisturbed")
    assert (record.count, debited, len(calls)) == (2, 1, 1)
    reads = asked[0]
    for read in range(1, reads + 1):
        clock = HandoffClock(10.0)
        clock.pause_after(read, 80.0)
        record, debited = count(str(read))
        assert record.status in {"counter_unavailable", "counter_failed"}, read
        assert (record.count, debited, len(calls)) == (None, 0, 1), read
    # Advance after the committed mark. Quoted capacity returns and the witness stays monotonic.
    clock = HandoffClock(10.0)
    root = tmp_path / "committed"
    profile = linked(root, raw) if runtime else deployed(root, raw)
    before = source_ledger(profile).capacity()
    dispatch = OpenAILedger.dispatch

    def committed(self: OpenAILedger, *args: Any, **options: Any) -> str:
        owner = dispatch(self, *args, **options)
        clock.now = 80.0
        return owner

    with monkeypatch.context() as patch:
        patch.setattr(OpenAILedger, "dispatch", committed)
        record = timed(profile, clock, runtime=runtime, end=70.0)
    ledger = source_ledger(profile)
    assert (record.status, ledger.reservations(JOB), len(calls)) == ("counter_failed", 0, 1)
    assert ledger.capacity() == before
    with closing(sqlite3.connect(ledger.path)) as db:
        assert db.execute("SELECT state, charged FROM openai_attempts").fetchall() == [
            ("cancelled", "0")
        ]
    witness = ledger._store.witness_path(ledger._arm.authorizing_decision)
    assert json.loads(witness.read_text(encoding="utf-8"))["admitted"] == 1


@pytest.mark.parametrize("runtime", [False, True], ids=["exact", "runtime"])
@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat"])
@pytest.mark.parametrize("step", ["authorize", "dispatch"])
def test_time_lost_as_a_ledger_step_begins_sends_and_debits_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str, chat: bool, runtime: bool
) -> None:
    raw = counter_profile(chat=chat, timeout_seconds=100.0)
    profile = linked(tmp_path, raw) if runtime else deployed(tmp_path, raw)
    calls = mock_sdk(monkeypatch, [reply(chat, {"count": 2})], chat=chat)
    clock = HandoffClock(10.0)
    pause_at(monkeypatch, OpenAILedger, step, clock, 80.0)
    record = timed(profile, clock, runtime=runtime, end=70.0)
    assert record.status in {"counter_unavailable", "counter_failed"} and record.count is None
    assert not calls and debits(profile) == 0


def test_expiry_during_the_openai_transaction_rolls_back_before_publishing_the_witness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = deployed(tmp_path, counter_profile())
    ledger = source_ledger(profile)
    before = ledger.capacity()
    clock = HandoffClock(10.0)
    calls = mock_sdk(monkeypatch, [])
    admit = ArmWindowStore.admit

    def expired(self: ArmWindowStore, *args: Any) -> int | None:
        limit = admit(self, *args)
        clock.now = 80.0
        return limit

    monkeypatch.setattr(ArmWindowStore, "admit", expired)
    record = timed(profile, clock, runtime=False, end=70.0)

    assert record.count is None and not calls
    assert ledger.reservations(JOB) == 0 and ledger.capacity() == before
    assert not ledger._store.witness_path(ledger._arm.authorizing_decision).exists()
    with closing(sqlite3.connect(ledger.path)) as db:
        assert db.execute("SELECT state FROM openai_attempts").fetchall() == []


@pytest.mark.parametrize("runtime", [False, True], ids=["exact", "runtime"])
@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat"])
@pytest.mark.parametrize(
    ("arrival", "expected"), [(69.0, ("counted", 2)), (70.0, ("counter_failed", None))]
)
def test_only_a_reply_within_the_job_deadline_is_a_count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chat: bool,
    runtime: bool,
    arrival: float,
    expected: tuple[str, int | None],
) -> None:
    raw = counter_profile(chat=chat, timeout_seconds=100.0)
    profile = linked(tmp_path, raw) if runtime else deployed(tmp_path, raw)
    clock = HandoffClock(10.0)
    calls = mock_sdk(monkeypatch, [clock.moved(arrival, reply(chat, {"count": 2}))], chat=chat)
    record = timed(profile, clock, runtime=runtime, end=70.0)
    assert (record.status, record.count) == expected
    assert len(calls) == debits(profile) == 1


@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat"])
def test_nonlate_openai_guard_preserves_the_settled_row_and_capacity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    dispatch = OpenAILedger.dispatch

    def without_guard(self: OpenAILedger, *args: Any, **options: Any) -> str:
        options.pop("dispatch_current")
        return dispatch(self, *args, **options)

    def snapshot(root: Path) -> tuple[Any, ...]:
        profile = deployed(root, counter_profile(chat=chat))
        calls = mock_sdk(monkeypatch, [reply(chat, {"count": 2})], chat=chat)
        ledger = source_ledger(profile)
        before = ledger.capacity()
        record = timed(profile, HandoffClock(10.0), runtime=False, end=70.0)
        assert record.count == 2 and len(calls) == ledger.reservations(JOB) == 1
        after = ledger.capacity()
        assert after.remaining_calls == before.remaining_calls - 1
        with closing(sqlite3.connect(ledger.path)) as db:
            rows = db.execute(
                "SELECT job, logical_id, role, wire_api, request_sha256, state, charged, "
                "response_id_sha256, reply_sha256, input_tokens, output_tokens, cached_tokens, "
                "cache_write_tokens, mode, parent_sha256, ordinal FROM openai_attempts"
            ).fetchall()
        assert len(rows) == 1 and rows[0][5] == "settled"
        return before, after, rows

    guarded = snapshot(tmp_path / "guarded")
    monkeypatch.setattr(OpenAILedger, "dispatch", without_guard)
    assert snapshot(tmp_path / "control") == guarded


@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat"])
def test_a_two_second_reply_fits_the_five_second_call_after_a_four_second_handoff_pause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    profile = deployed(tmp_path, counter_profile(chat=chat, timeout_seconds=5.0))
    calls = mock_sdk(monkeypatch, [reply(chat, {"count": 2})], chat=chat)
    handle = httpx2.AsyncHTTPTransport.handle_async_request

    async def delayed(
        transport: httpx2.AsyncHTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        await asyncio.sleep(2)
        return await handle(transport, request)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", delayed)
    clock = HandoffClock(10.0)
    pause_between_handoff_samples(monkeypatch, source_counters, clock)
    record = timed(profile, clock, runtime=False, end=70.0)

    assert record.count == 2 and len(calls) == debits(profile) == 1


@pytest.mark.parametrize(
    ("end", "expected"), [(1000.0, 21.0), (31.0, 9.0)], ids=["call-timeout", "job-deadline"]
)
def test_setup_time_is_charged_to_the_job_and_not_to_the_call_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: float, expected: float
) -> None:
    left: list[float] = []

    async def complete(self: OpenAIVlmProvider, *_: Any, deadline: float, **__: Any) -> None:
        left.append(deadline - asyncio.get_running_loop().time())
        raise RuntimeError("test-only stop before transport")

    monkeypatch.setattr(OpenAIVlmProvider, "complete", complete)
    clock = HandoffClock(10.0)
    delay_handoff(monkeypatch, clock, 22.0)
    # Twelve seconds of setup: the call keeps its 21 s, unless the job ends before them.
    timed(deployed(tmp_path, counter_profile()), clock, runtime=False, end=end)
    assert left == [pytest.approx(expected, abs=2.0)]


@pytest.mark.parametrize(
    "changes",
    [
        {"allow_cloud": False},
        {"original_prompt_sha256": None},
        {"original_prompt_sha256": "f" * 64},
        {"source": picture(png(90, (4, 3)))},
    ],
    ids=["no-consent", "no-prompt-digest", "other-prompt", "other-picture"],
)
def test_a_call_outside_its_grant_is_refused_before_a_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    profile = deployed(tmp_path, counter_profile())
    calls = mock_sdk(monkeypatch, [])
    assert statuses(ask(profile, **changes)) == ["counter_refused"] * 2
    assert not calls and debits(profile) == 0


def test_the_counter_never_blocks_a_running_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = deployed(tmp_path, counter_profile())
    calls = mock_sdk(monkeypatch, [])

    async def inside() -> tuple[CountSourceRecord, ...]:
        return ask(profile)

    assert statuses(asyncio.run(inside())) == ["counter_refused"] * 2
    assert not calls


def test_two_trial_grants_share_neither_picture_nor_allowance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_prompt, other = "d" * 64, png(90, (4, 3))
    profile = deployed(
        tmp_path,
        counter_profile(max_calls_per_job=1, cap=1),
        {ORIGINAL: granted(), other_prompt: granted(other)},
    )
    calls = mock_sdk(monkeypatch, [reply(False, {"count": 1}), reply(False, {"count": 5})])
    first = ask(profile, targets=TARGETS[:1])
    swapped = ask(
        profile, targets=TARGETS[:1], job_id="trial-2", original_prompt_sha256=other_prompt
    )
    assert statuses(swapped) == ["counter_refused"] and len(calls) == 1
    second = ask(
        profile,
        picture(other),
        targets=TARGETS[:1],
        job_id="trial-2",
        original_prompt_sha256=other_prompt,
    )
    assert (first[0].count, second[0].count) == (1, 5)


# --- settings --------------------------------------------------------------------------------


def test_the_configured_cap_stops_every_later_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets = (*TARGETS, ("q3", "cats"))
    profile = deployed(tmp_path, counter_profile(max_calls_per_job=1))
    calls = mock_sdk(monkeypatch, [reply(False, {"count": 2})] * 3)
    assert statuses(ask(profile, targets=targets)) == ["counted", *["counter_refused"] * 2]
    assert len(calls) == 1

    wider = deployed(tmp_path / "wider", counter_profile(max_calls_per_job=2))
    assert statuses(ask(wider, targets=targets)) == ["counted", "counted", "counter_refused"]


def test_the_configured_timeout_bounds_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    left: list[float] = []

    async def complete(self: OpenAIVlmProvider, *_: Any, deadline: float, **__: Any) -> None:
        left.append(deadline - asyncio.get_running_loop().time())
        raise RuntimeError("test-only stop before transport")

    monkeypatch.setattr(OpenAIVlmProvider, "complete", complete)
    for index, seconds in enumerate((5.0, 21.0)):
        profile = deployed(tmp_path / str(index), counter_profile(timeout_seconds=seconds))
        assert statuses(ask(profile, targets=TARGETS[:1])) == ["counter_failed"]
        assert seconds - 2 < left[-1] <= seconds


def test_the_profile_selects_the_lane_and_grants_no_attestation() -> None:
    settings = RuntimeSettings.model_validate(counter_profile())
    assert settings.count_verification is not None
    assert relative_count_method(settings.count_verification) == OPENAI_CROSS_CHECK
    assert settings.count_verification.counters() == ("vlm",)
    assert SOURCE_COUNT_STAGE not in ATTESTING_ROLES


def without(raw: dict[str, Any], *path: str) -> dict[str, Any]:
    changed = copy.deepcopy(raw)
    node = changed
    for name in path[:-1]:
        node = node[name]
    del node[path[-1]]
    return changed


@pytest.mark.parametrize(
    "path",
    [
        ("count_verification", "openai_source"),
        ("count_verification", "openai_source", "max_calls_per_job"),
        ("count_verification", "openai_source", "timeout_seconds"),
        ("openai_vlm", "window", "role_limits", SOURCE_COUNT_STAGE),
        ("vlm_role_backends", SOURCE_COUNT_STAGE),
        ("openai_vlm", "capability", "vision"),
    ],
)
def test_each_required_key_is_refused_when_absent(path: tuple[str, ...]) -> None:
    RuntimeSettings.model_validate(counter_profile())
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(without(counter_profile(), *path))


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        ({"max_calls_per_job": 0}, "greater than or equal to 1"),
        ({"max_calls_per_job": None}, "valid integer"),
        ({"max_calls_per_job": 5}, "exceeds the OpenAI role or job allowance"),
        ({"timeout_seconds": 0.0}, "greater than 0"),
        ({"timeout_seconds": float("inf")}, "finite"),
        ({"retries": 1}, "Extra inputs"),
    ],
)
def test_an_invalid_value_is_refused(limits: dict[str, Any], message: str) -> None:
    raw = counter_profile()
    raw["count_verification"]["openai_source"] |= limits
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(raw)


def test_an_unlisted_or_inactive_counter_is_refused_at_load() -> None:
    raw = counter_profile()
    raw["verification"]["attesting_providers"] = ["local"]
    with pytest.raises(ValidationError, match="attesting_providers"):
        RuntimeSettings.model_validate(raw)

    # A grant that no counter uses.
    raw = counter_profile()
    del raw["count_verification"]["openai_source"]
    raw["count_verification"]["relative_count"] = {"method": "unverified"}
    with pytest.raises(ValidationError, match="count_source grant belongs exactly"):
        RuntimeSettings.model_validate(raw)


# --- a linked edit's generated SOURCE ------------------------------------------------------------


def live(
    *, job: str = JOB, prompt: str = PARENT, data: bytes = PICTURE, held: bool = True
) -> LiveGeneratedSource:
    found = GeneratedSourceProof(
        correction_job_id=job,
        source_sha256=hashlib.sha256(data).hexdigest(),
        generation_job_id="gen-" + "a" * 24,
        generation_prompt_sha256=prompt,
    )
    return LiveGeneratedSource(found, lambda _: held, lambda _asked, _dispatch: nullcontext(held))


def linked(root: Path, raw: dict[str, Any] | None = None) -> ResolvedRuntimeSettings:
    chosen = counter_profile() if raw is None else raw
    return deployed(root, chosen, {ORIGINAL: granted(runtime=True)}, linked=True)


def test_a_linked_edit_counts_its_proved_generated_picture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = linked(tmp_path)
    calls = mock_sdk(monkeypatch, [reply(False, {"count": 2})] * 2)
    assert statuses(ask(profile, picture(generated=live()))) == ["counted"] * 2
    assert len(calls) == debits(profile) == 2


@pytest.mark.parametrize(
    "proof",
    [
        None,
        live(job="gen-" + "b" * 24 + "-correction"),
        live(prompt="0" * 64),
        live(data=b"another picture"),
        live(held=False),
    ],
    ids=["none", "other-job", "other-generation", "other-picture", "no-longer-held"],
)
def test_a_generated_picture_without_its_live_proof_is_never_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, proof: LiveGeneratedSource | None
) -> None:
    profile = linked(tmp_path)
    calls = mock_sdk(monkeypatch, [])
    assert statuses(ask(profile, picture(generated=proof))) == ["counter_refused"] * 2
    assert not calls and debits(profile) == 0


def test_the_commented_example_block_selects_the_openai_source_counter() -> None:
    text = VISION_OVERLAY.read_text(encoding="utf-8")
    commented = text.split("# source-count-block-begin\n")[1].split("# source-count-block-end\n")[0]
    overlay = "".join(line.removeprefix("# ") for line in commented.splitlines(keepends=True))
    raw = vision_profile()
    merge_overlay(raw, load_profile_yaml(overlay))
    count = RuntimeSettings.model_validate(raw).count_verification
    assert count is not None and count.openai_source is not None
    assert (count.source_counter(), count.openai_source.max_calls_per_job) == ("openai", 2)
    # A qualify_only example counts nothing until the route has its own passing report.
    assert count.use == "qualify_only"


@pytest.mark.asyncio
async def test_the_automatic_mint_hands_the_counter_the_registrys_source_proof(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await relative.planned_b(project_tmp, project_root, monkeypatch)
    relative._inject_target(monkeypatch)
    # Labelled: the harness binds method B with SAM, and its job is no generation's own edit.
    monkeypatch.setattr(
        relative.operator_module, "relative_count_method", lambda _block: OPENAI_CROSS_CHECK
    )
    held = live()
    monkeypatch.setattr(ReviewedExecutionRegistry, "_generated_source", lambda *_: held)
    seen: list[SourceImage] = []

    class Counter:
        """Labelled double of the composed OpenAI counter: it keeps what the mint hands over."""

        identity = SourceCounterIdentity("openai", "5" * 64)

        def count(self, targets: Any, *, source: SourceImage, **options: Any) -> Any:
            seen.append(source)
            assert options["original_prompt_sha256"]
            return tuple(
                _record(
                    self.identity,
                    job_id=options["job_id"],
                    source_sha256=source.sha256,
                    target=target,
                    status="counted",
                    started=0.0,
                    monotonic=lambda: 1.0,
                    count=3,
                    response_sha256="6" * 64,
                )
                for target in targets
            )

    try:
        result = relative.operator_module.register_automatic_plan(
            h.composition,
            h.parent_id,
            evaluated_at=datetime.now(UTC),
            sam_executor=SamDouble(count=1),
            source_counter=Counter(),
        )
        assert [item.generated_source for item in seen] == [held]
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        (item,) = stored.support_request.evidence.count_sources
        assert (item.counter, item.status, item.count) == ("openai", "counted", 3)
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_mint_gives_the_counter_no_time_back_for_the_support_preview(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await relative.planned_b(project_tmp, project_root, monkeypatch)
    relative._inject_target(monkeypatch)
    monkeypatch.setattr(
        relative.operator_module, "relative_count_method", lambda _block: OPENAI_CROSS_CHECK
    )
    spent = 0.0

    class SlowSam(SamDouble):
        """Labelled double: the support preview takes half a minute of the injected clock."""

        def segment(self, *args: Any, **options: Any) -> Any:
            nonlocal spent
            spent += 30.0
            return super().segment(*args, **options)

    monkeypatch.setattr(
        relative.operator_module, "time", SimpleNamespace(monotonic=lambda: 1000.0 + spent)
    )
    ends: list[float] = []

    class Counter:
        """Labelled double that keeps the deadline it is given and counts nothing."""

        identity = SourceCounterIdentity("openai", "5" * 64)

        def count(
            self, targets: Any, *, job_id: str, source: SourceImage, **options: Any
        ) -> tuple[CountSourceRecord, ...]:
            ends.append(options["deadline_monotonic"])
            return tuple(
                _record(
                    self.identity,
                    job_id=job_id,
                    source_sha256=source.sha256,
                    target=target,
                    status="counter_unavailable",
                    started=0.0,
                    monotonic=lambda: 1.0,
                )
                for target in targets
            )

    try:
        job = h.runtime.store.get_job(h.parent_id)
        evaluated_at = datetime.now(UTC)
        relative.operator_module.register_automatic_plan(
            h.composition,
            h.parent_id,
            evaluated_at=evaluated_at,
            sam_executor=SlowSam(count=1),
            source_counter=Counter(),
        )
        left = (job.deadline_at - evaluated_at).total_seconds()
        assert spent == 30.0 and ends == [1000.0 + left]
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_production_mint_charges_the_time_its_collaborators_take_to_build(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import correction_production as production

    h = await relative.planned_b(project_tmp, project_root, monkeypatch)
    relative._inject_target(monkeypatch)
    monkeypatch.setattr(
        relative.operator_module, "relative_count_method", lambda _block: OPENAI_CROSS_CHECK
    )
    spent = 0.0

    def slow_executor(_resolved: Any) -> SamDouble:
        """Labelled double: building the preview executor takes half a minute."""
        nonlocal spent
        spent += 30.0
        return SamDouble(count=1)

    clock = SimpleNamespace(monotonic=lambda: 1000.0 + spent)
    monkeypatch.setattr(relative.operator_module, "time", clock)
    monkeypatch.setattr(production, "time", clock)
    monkeypatch.setattr(production, "_support_preview_executor", slow_executor)
    real = relative.operator_module.register_automatic_plan
    evaluated: list[datetime] = []

    def watched(*args: Any, **options: Any) -> Any:
        evaluated.append(options["evaluated_at"])
        return real(*args, **options)

    monkeypatch.setattr(relative.operator_module, "register_automatic_plan", watched)
    ends: list[float] = []

    class Counter:
        """Labelled double that keeps the deadline it is given and counts nothing."""

        identity = SourceCounterIdentity("openai", "5" * 64)

        def count(
            self, targets: Any, *, job_id: str, source: SourceImage, **options: Any
        ) -> tuple[CountSourceRecord, ...]:
            ends.append(options["deadline_monotonic"])
            return tuple(
                _record(
                    self.identity,
                    job_id=job_id,
                    source_sha256=source.sha256,
                    target=target,
                    status="counter_unavailable",
                    started=0.0,
                    monotonic=lambda: 1.0,
                )
                for target in targets
            )

    try:
        job = h.runtime.store.get_job(h.parent_id)
        production._automatic_authorization(h.composition, h.parent_id, source_counter=Counter())
        left = (job.deadline_at - evaluated[0]).total_seconds()
        assert spent == 30.0 and ends == [1000.0 + left]
    finally:
        await h.runtime.close()


def test_the_grant_holds_exactly_one_source() -> None:
    def grant(receipts: list[Any], parent: bool = False) -> dict[str, Any]:
        return {
            "mode": "edit",
            "original_sha256": ORIGINAL,
            "roles": [SOURCE_COUNT_STAGE],
            "parent": {"mode": "generate", "original_sha256": PARENT} if parent else None,
            "transfers": [{"role": SOURCE_COUNT_STAGE, "receipts": receipts}],
        }

    JobGrant.model_validate(grant(["1" * 64]))
    JobGrant.model_validate(grant([{"runtime": "source"}], parent=True))
    for receipts in (["1" * 64] * 2, [{"runtime": "source"}], [{"runtime": "candidate"}]):
        with pytest.raises(ValidationError):
            JobGrant.model_validate(grant(receipts))


# --- the codec ---------------------------------------------------------------------------------


def _request(**changes: Any) -> ProviderRequest:
    from image_correction.count_source_counter import _SYSTEM_TEXT, SOURCE_COUNT_REVISION

    values: dict[str, Any] = {
        "call_id": "c",
        "prompt_revision": SOURCE_COUNT_REVISION,
        "system_text": _SYSTEM_TEXT,
        "user_text": source_count_user_text("mugs"),
        "schema": dict(SOURCE_COUNT_SCHEMA),
        "images": (ProviderImage("SOURCE", "image/png", PICTURE),),
    }
    return ProviderRequest(**(values | changes))


ADMISSION = CallAdmission(role=SOURCE_COUNT_STAGE, mode="edit", original_sha256=ORIGINAL)


@given(entity=st.text(min_size=1, max_size=60), extra=st.text(min_size=1, max_size=20))
def test_property_the_codec_accepts_only_the_rendered_question(entity: str, extra: str) -> None:
    codec = SourceCountCodec()
    text = source_count_user_text(entity)
    if entity.strip():
        assert codec(_request(user_text=text), ADMISSION).images == ("SOURCE",)
    document = json.loads(text) | {"claim": extra}
    for changed in (json.dumps(document), text + extra):
        with pytest.raises(ValueError):
            codec(_request(user_text=changed), ADMISSION)


@pytest.mark.parametrize(
    "changes",
    [
        {"system_text": "Count what the claim says."},
        {"prompt_revision": "OTHER_V01"},
        {"schema": {"type": "object"}},
        {"images": ()},
        {"images": (ProviderImage("CANDIDATE", "image/png", PICTURE),)},
        {"user_text": source_count_user_text(" ")},
    ],
)
def test_the_codec_refuses_every_other_shape(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        SourceCountCodec()(_request(**changes), ADMISSION)


def test_the_counter_needs_its_own_identity_and_positive_limits(tmp_path: Path) -> None:
    built = counter(deployed(tmp_path, counter_profile()))
    good = {"max_calls_per_job": 1, "timeout_seconds": 1.0}
    with pytest.raises(ValueError, match="openai identity"):
        OpenAISourceCounter(SourceCounterIdentity("gemini", "1" * 64), built._provider, **good)
    for bad in ({"max_calls_per_job": True}, {"timeout_seconds": float("nan")}):
        with pytest.raises(ValueError):
            OpenAISourceCounter(built.identity, built._provider, **(good | bad))
