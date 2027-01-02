"""``mark_inventory`` on OpenAI, Claude and Gemini (decisions 840, 1214; R-261, R-267).

Every test enters through ``text_shadow_from_settings`` with a loaded profile, as the correction
routes do. Only the SDK transport is a labelled lane double (``tests/support/cloud_mark_lanes``);
the profile load, codecs, pinned manifests and ledgers are real. Nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from random import Random
from threading import Event
from typing import Any
from uuid import UUID

import pytest
from PIL import Image
from pydantic import ValidationError

from image_correction import mark_inventory
from image_correction.audit_receipt import GeneratedSourceProof, LiveGeneratedSource
from image_correction.candidate_text import (
    CandidateTextChecker,
    TextMark,
    TextMarkShadow,
    TextRead,
    TextReads,
    own_text_mark_shadow,
    text_shadow_from_settings,
)
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.cloud_mark_judge import MarkInventoryCodec, MarkJobScope
from image_correction.config import (
    MARK_INVENTORY_CLOUD_CODE,
    RuntimeSettings,
    load_profile_yaml,
)
from image_correction.editor_contracts import ImageRole
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.image_transfer import encode_png
from image_correction.mark_inventory import (
    _COMPARE_SYSTEM,
    CODE_CALL_CAP,
    CODE_CALL_FAILED,
    CODE_CHANGED,
    CODE_COMPARE_INVALID,
    CODE_DEADLINE,
    CODE_FRAME,
    CODE_GENERATED_SOURCE_PROOF,
    CODE_JOB_MISBOUND,
    CODE_KIND_OVER_LIMIT,
    CODE_MARKS_OVER_LIMIT,
    CODE_NOT_ATTESTED,
    CODE_OVER_BOUND,
    CODE_REPLY_INVALID,
    MARK_COMPARE_TEMPLATE_ID,
    MAX_KIND_CHARACTERS,
    CloudMarkJudge,
    MarkInventoryCapability,
    compare_response_schema,
)
from image_correction.masking import encode_binary_mask
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_provider import OpenAIVlmProvider
from image_correction.openai_vlm_settings import CallAdmission, JobGrant
from image_correction.profile_overlay import merge_overlay
from image_correction.qwen_client import InlineImageAttachment
from image_correction.secrets import SecretLoader
from image_correction.source_mark_evidence import SourceMarkOutcome, source_mark_job_sha256
from image_correction.vlm_providers import ProviderImage, ProviderRequest
from tests.support import cloud_mark_lanes as lanes
from tests.support.cloud_mark_lanes import JOB, LANES, ORIGINAL, PARENT, ROLE, Deployed
from tests.support.counter_handoff import HandoffClock
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.tracked_configs import tracked_configs
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_mark_inventory import (
    ENFORCE,
    compare_reply,
    inventory_reply,
    payload,
    png,
)
from tests.unit.test_openai_audit_enhancement import profile as openai_vision_profile
from tests.unit.test_openai_visual_verifier import credential_double  # noqa: F401
from tests.unit.test_phase2_text_gate import settings as ocr_settings

pytestmark = pytest.mark.usefixtures("no_network", "credential_double")

SIZE = (256, 256)
SOURCE = payload("source-image", ImageRole.SOURCE, png((10, 10, 10), SIZE), SIZE)
CANDIDATE = payload("candidate-1", ImageRole.CANDIDATE, png((20, 20, 20), SIZE), SIZE)
OUTSIDE, INSIDE = (0, 0, 40, 40), (200, 200, 240, 240)
TWO = [("logo", OUTSIDE), ("sticker", INSIDE)]
KEPT = ["unchanged", "unchanged"]
FAR = 1e12  # test-only deadline far in the future (monotonic seconds)
SDK_DOUBLE_WAIT_SECONDS = 30.0
NEAR_IMAGE_LIMIT_BYTES = 10_000
WIRES = [*LANES, "openai-chat"]
# The last step of each lane's debit before its SDK handoff.
DISPATCH = {
    "openai": (OpenAILedger, "dispatch"),
    "claude": (ClaudeCallLedger, "adispatch"),
    "gemini": (GeminiVlmCallLedger, "dispatch"),
}


def right_half() -> bytes:
    image = Image.new("L", SIZE, 0)
    image.paste(255, (128, 0, 256, 256))
    return encode_binary_mask(image)


MASK = right_half()


def scope(**changes: Any) -> MarkJobScope:
    values: dict[str, Any] = {
        "job_id": JOB,
        "allow_cloud": True,
        "original_prompt_sha256": ORIGINAL,
    }
    return MarkJobScope(**(values | changes))


def capability(deployed: Deployed, chosen: MarkJobScope | None = None) -> MarkInventoryCapability:
    """The inventory the ordinary entry point builds for one job."""

    shadow = text_shadow_from_settings(deployed.resolved, mark_scope=lambda: chosen or scope())
    assert shadow is not None and shadow.enforce and shadow.inventory is not None
    return shadow.inventory


def deploy(
    lane: str,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    replies: Sequence[lanes.Reply],
    *,
    raw: dict[str, Any] | None = None,
    **options: Any,
) -> Deployed:
    changes = {
        key: options.pop(key)
        for key in ("max_marks", "max_calls_per_job", "authority", "chat", "max_response_bytes")
        if key in options
    }
    settings = lanes.raw_settings(lane, **changes) if raw is None else raw
    return lanes.deploy(lane, root, monkeypatch, settings, replies, source=SOURCE.data, **options)


def run(tool: MarkInventoryCapability, *, deadline: float | None = FAR) -> tuple[Any, Any]:
    reading = tool.inventory(JOB, SOURCE, deadline_monotonic=deadline)
    verdict = tool.judge_candidate(
        JOB,
        reading,
        source=SOURCE,
        mask_png=MASK,
        candidate=CANDIDATE,
        deadline_monotonic=deadline,
    )
    return reading, verdict


# --- the two calls -----------------------------------------------------------------------------


@pytest.mark.parametrize("lane", WIRES)
def test_one_source_is_read_and_source_and_candidate_are_compared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    provider, _, chat = lane.partition("-")
    deployed = deploy(
        provider,
        tmp_path,
        monkeypatch,
        [inventory_reply(TWO), compare_reply(["missing", "unchanged"])],
        **({"chat": True} if chat else {}),
    )
    reading, verdict = run(capability(deployed))
    assert [(mark.kind, mark.box) for mark in reading.marks] == TWO
    assert (verdict.outcome, verdict.reason) == (SourceMarkOutcome.FAILED, CODE_CHANGED)
    assert verdict.calls == len(deployed.calls) == deployed.debits() == 2
    first, second = deployed.calls
    # One SOURCE, then SOURCE before CANDIDATE, each request with its own binding.
    assert list(lanes.shown(first)) == [SOURCE.data]
    assert list(lanes.shown(second)) == [SOURCE.data, CANDIDATE.data]
    asked = [lanes.question(call)["request_sha256"] for call in (first, second)]
    assert len(set(asked)) == 2
    assert (reading.job_id, reading.request_sha256) == (JOB, asked[0])
    assert [item["kind"] for item in lanes.question(second)["marks"]] == ["logo", "sticker"]


@pytest.mark.parametrize("lane", LANES)
def test_the_mark_bound_changes_the_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    replies = [inventory_reply(TWO), compare_reply(["changed", "unchanged"])]
    wide = deploy(lane, tmp_path / "wide", monkeypatch, replies, max_marks=2)
    assert run(capability(wide))[1].reason == CODE_CHANGED
    narrow = deploy(lane, tmp_path / "narrow", monkeypatch, replies, max_marks=1)
    _, verdict = run(capability(narrow))
    assert (verdict.outcome, verdict.reason) == (SourceMarkOutcome.UNVERIFIED, CODE_OVER_BOUND)


@pytest.mark.parametrize("lane", LANES)
def test_the_call_cap_holds_in_the_process_and_in_the_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    replies = [inventory_reply(TWO), compare_reply(["changed", "unchanged"])] * 2
    wide = deploy(lane, tmp_path / "wide", monkeypatch, replies, max_calls_per_job=2)
    assert run(capability(wide))[1].reason == CODE_CHANGED
    narrow = deploy(lane, tmp_path / "narrow", monkeypatch, replies, max_calls_per_job=1)
    _, verdict = run(capability(narrow))
    assert (verdict.outcome, verdict.reason) == (SourceMarkOutcome.UNVERIFIED, CODE_CALL_CAP)
    assert len(narrow.calls) == narrow.debits() == 1
    # A later round of the same job has a fresh process counter; its ledger still holds the cap.
    reading, _ = run(capability(narrow))
    assert (reading.status, reading.reason, reading.calls) == ("failed", CODE_CALL_FAILED, 0)
    assert len(narrow.calls) == narrow.debits() == 1


@pytest.mark.parametrize("lane", LANES)
def test_boxes_outside_the_frame_and_broken_verdicts_are_no_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    outside = deploy(
        lane,
        tmp_path / "box",
        monkeypatch,
        [inventory_reply([("logo", (0, 0, SIZE[0] + 1, 8))])],
    )
    reading, verdict = run(capability(outside))
    assert (reading.status, reading.reason) == ("failed", CODE_REPLY_INVALID)
    assert verdict.outcome is SourceMarkOutcome.UNVERIFIED
    assert len(outside.calls) == 1
    short = deploy(
        lane,
        tmp_path / "short",
        monkeypatch,
        [inventory_reply(TWO), compare_reply(["unchanged"])],
    )
    _, verdict = run(capability(short))
    assert (verdict.outcome, verdict.reason) == (
        SourceMarkOutcome.UNVERIFIED,
        CODE_COMPARE_INVALID,
    )


@pytest.mark.parametrize("lane", LANES)
def test_a_reply_bound_to_another_request_is_no_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    def foreign(asked: dict[str, Any]) -> str:
        return inventory_reply(TWO)(asked | {"request_sha256": "0" * 64})

    deployed = deploy(lane, tmp_path, monkeypatch, [foreign])
    reading, _ = run(capability(deployed))
    assert (reading.status, reading.reason) == ("failed", CODE_REPLY_INVALID)


# --- the limits of the inventory reply -----------------------------------------------------------


def one_kind(kind: str) -> lanes.Reply:
    return inventory_reply([("logo", OUTSIDE), (kind, INSIDE)])


@pytest.mark.parametrize("wire", WIRES)
def test_every_lane_tells_the_model_the_kind_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str
) -> None:
    lane, _, chat = wire.partition("-")
    deployed = deploy(
        lane,
        tmp_path,
        monkeypatch,
        [inventory_reply([])],
        **({"chat": True} if chat else {}),
    )
    systems: list[str] = []
    judge = capability(deployed).judge
    asked = type(judge).ask

    def ask(self: Any, **options: Any) -> tuple[str, str]:
        systems.append(options["system_text"])
        return asked(self, **options)

    monkeypatch.setattr(type(judge), "ask", ask)
    capability(deployed).inventory(JOB, SOURCE, deadline_monotonic=FAR)
    assert f"at most {MAX_KIND_CHARACTERS} characters" in systems[0]
    if lane == "openai":
        # The sent request itself: the schema lost the limit, the instruction text holds it.
        sent = json.dumps(deployed.calls[0])
        assert "maxLength" not in sent
        assert f"at most {MAX_KIND_CHARACTERS} characters" in sent
        assert f'"maxItems": {4 + 1}' in sent


@pytest.mark.parametrize("wire", WIRES)
# A character outside the BMP counts once, as JSON Schema counts it.
@pytest.mark.parametrize("letter", ["k", "é", "\U0001f985"], ids=["ascii", "accent", "astral"])
def test_a_kind_at_the_limit_is_read_and_a_longer_one_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str, letter: str
) -> None:
    lane, _, chat = wire.partition("-")
    options: dict[str, Any] = {"chat": True} if chat else {}
    limit = letter * MAX_KIND_CHARACTERS
    fits = deploy(
        lane,
        tmp_path / "fits",
        monkeypatch,
        [one_kind(limit), compare_reply(KEPT)],
        **options,
    )
    reading, verdict = run(capability(fits))
    assert (reading.status, reading.marks[1].kind) == ("complete", limit)
    assert verdict.reason == CODE_NOT_ATTESTED
    long = deploy(lane, tmp_path / "long", monkeypatch, [one_kind(limit + letter)], **options)
    reading, verdict = run(capability(long))
    reason = f"{CODE_KIND_OVER_LIMIT}:{MAX_KIND_CHARACTERS + 1}:{MAX_KIND_CHARACTERS}"
    assert (reading.status, reading.reason, reading.marks) == ("failed", reason, ())
    assert (verdict.outcome, verdict.reason) == (SourceMarkOutcome.UNVERIFIED, reason)
    assert verdict.calls == len(long.calls) == long.debits() == 1
    assert letter * 2 not in repr((reading, verdict))


@pytest.mark.parametrize("wire", WIRES)
def test_more_marks_than_the_schema_allows_are_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str
) -> None:
    lane, _, chat = wire.partition("-")
    marks = [("logo", (0, 0, index + 1, 8)) for index in range(6)]
    deployed = deploy(
        lane,
        tmp_path,
        monkeypatch,
        [inventory_reply(marks)],
        max_marks=4,
        **({"chat": True} if chat else {}),
    )
    reading, verdict = run(capability(deployed))
    assert reading.reason == verdict.reason == f"{CODE_MARKS_OVER_LIMIT}:6:5"
    assert verdict.outcome is SourceMarkOutcome.UNVERIFIED


@pytest.mark.parametrize("lane", LANES)
def test_an_over_long_kind_is_named_when_the_reply_is_also_over_the_byte_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    deployed = deploy(lane, tmp_path, monkeypatch, [one_kind("k" * 300)], max_response_bytes=256)
    reading, _ = run(capability(deployed))
    assert reading.reason == f"{CODE_KIND_OVER_LIMIT}:300:{MAX_KIND_CHARACTERS}"


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("broken", ["binding", "json", "box"])
def test_a_reply_refused_for_another_reason_names_no_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str, broken: str
) -> None:
    def reply(asked: dict[str, Any]) -> str:
        if broken == "box":
            # The kind is exactly at its limit; only the box is wrong.
            return inventory_reply([("k" * MAX_KIND_CHARACTERS, (1, 2, 3))])(asked)
        if broken == "binding":
            asked = asked | {"request_sha256": "0" * 64}
        text = one_kind("k" * (MAX_KIND_CHARACTERS + 1))(asked)
        return text[:-1] if broken == "json" else text

    deployed = deploy(lane, tmp_path, monkeypatch, [reply])
    reading, _ = run(capability(deployed))
    assert (reading.status, reading.reason) == ("failed", CODE_REPLY_INVALID)


@pytest.mark.asyncio
@pytest.mark.parametrize("lane", LANES)
async def test_the_gate_record_names_the_over_long_kind_without_its_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    kind = "quokka " * 20
    deployed = deploy(lane, tmp_path, monkeypatch, [one_kind(kind)])
    checker = CandidateTextChecker(ocr_settings(), lambda: ())

    async def read(data: bytes, **_: Any) -> TextReads:
        """Labelled OCR double: both pictures keep the same sign."""
        kept = (TextMark("EXIT", (0, 200, 40, 240)),)
        return TextReads(hashlib.sha256(data).hexdigest(), SIZE, (TextRead("reader-1", kept),))

    monkeypatch.setattr(checker, "read", read)
    shadow = TextMarkShadow(checker, 8, inventory=capability(deployed), enforce=True)
    async with own_text_mark_shadow():
        started = shadow.start(SOURCE, MASK)
        assert started is not None
        source = shadow.with_marks(JOB, started, SOURCE, deadline_monotonic=FAR)
        record = await asyncio.to_thread(
            shadow.enforce_record,
            JOB,
            source,
            CANDIDATE,
            source_sha256=SOURCE.descriptor.sha256,
            candidate_sha256=CANDIDATE.descriptor.sha256,
            deadline_monotonic=FAR,
        )
    assert record.outcome is record.non_text_outcome is SourceMarkOutcome.UNVERIFIED
    assert record.non_text_reason == f"{CODE_KIND_OVER_LIMIT}:{len(kind)}:{MAX_KIND_CHARACTERS}"
    assert "quokka" not in record.model_dump_json()


# --- authority ---------------------------------------------------------------------------------


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("marks", [TWO, []], ids=["marks", "no-marks"])
def test_block_only_never_passes_even_with_a_complete_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str, marks: list[Any]
) -> None:
    replies = [inventory_reply(marks), compare_reply(KEPT)][: 2 if marks else 1]
    deployed = deploy(lane, tmp_path, monkeypatch, replies)
    _, verdict = run(capability(deployed))
    assert (verdict.outcome, verdict.reason) == (SourceMarkOutcome.UNVERIFIED, CODE_NOT_ATTESTED)


@pytest.mark.asyncio
@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize(
    ("states", "outcome"),
    [(KEPT, SourceMarkOutcome.UNVERIFIED), (["missing", "unchanged"], SourceMarkOutcome.FAILED)],
)
async def test_the_gate_record_of_a_block_only_lane_blocks_and_never_passes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    lane: str,
    states: list[str],
    outcome: SourceMarkOutcome,
) -> None:
    deployed = deploy(lane, tmp_path, monkeypatch, [inventory_reply(TWO), compare_reply(states)])
    kept_text = (TextMark("EXIT", (0, 200, 40, 240)),)
    checker = CandidateTextChecker(ocr_settings(), lambda: ())

    async def read(data: bytes, **_: Any) -> TextReads:
        """Labelled OCR double: both pictures keep the same sign."""
        return TextReads(hashlib.sha256(data).hexdigest(), SIZE, (TextRead("reader-1", kept_text),))

    monkeypatch.setattr(checker, "read", read)
    shadow = TextMarkShadow(checker, 8, inventory=capability(deployed), enforce=True)
    async with own_text_mark_shadow():
        started = shadow.start(SOURCE, MASK)
        assert started is not None
        source = shadow.with_marks(JOB, started, SOURCE, deadline_monotonic=FAR)
        record = await asyncio.to_thread(
            shadow.enforce_record,
            JOB,
            source,
            CANDIDATE,
            source_sha256=SOURCE.descriptor.sha256,
            candidate_sha256=CANDIDATE.descriptor.sha256,
            deadline_monotonic=FAR,
        )
    assert record.text_outcome is SourceMarkOutcome.PASSED
    assert (record.non_text_outcome, record.outcome) == (outcome, outcome)
    assert record.non_text_calls == len(deployed.calls) == 2
    assert record.non_text_cloud_job_sha256 == source_mark_job_sha256(JOB)
    assert record.non_text_compare_sha256 is not None
    assert record.non_text_inventory_sha256 != record.non_text_compare_sha256


@pytest.mark.parametrize("wire", WIRES)
@pytest.mark.parametrize("listed", [True, False])
def test_cloud_attest_is_refused_pending_qualification(wire: str, listed: bool) -> None:
    lane, _, chat = wire.partition("-")
    raw = lanes.raw_settings(lane, chat=bool(chat))
    providers = set(raw["verification"]["attesting_providers"])
    providers = providers | {lane} if listed else providers - {lane}
    raw["verification"]["attesting_providers"] = sorted(providers)
    assert RuntimeSettings.model_validate(raw).correction is not None
    raw["correction"]["source_marks"]["mark_inventory"]["authority"] = "attest"
    with pytest.raises(ValidationError, match="cloud mark qualification rule is not decided"):
        RuntimeSettings.model_validate(raw)


# --- refusals before spend ---------------------------------------------------------------------


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize(
    "missing", ["consent", "scope", "manifest", "prompt", "deadline", "cancelled"]
)
def test_a_missing_approval_or_grant_is_refused_before_key_call_and_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str, missing: str
) -> None:
    deployed = deploy(
        lane,
        tmp_path,
        monkeypatch,
        [],
        **({"original": "d" * 64} if missing == "manifest" else {}),
    )
    keys: list[Any] = []
    monkeypatch.setattr(SecretLoader, "load", lambda *args: keys.append(args))
    changes: dict[str, Any] = {
        "consent": {"allow_cloud": False},
        "prompt": {"original_prompt_sha256": "e" * 64},
        "cancelled": {"cancelled": lambda: True},
    }.get(missing, {})
    if missing == "scope":
        shadow = text_shadow_from_settings(deployed.resolved)
        assert shadow is not None and shadow.inventory is not None
        tool = shadow.inventory
    else:
        tool = capability(deployed, scope(**changes))
    reading, verdict = run(tool, deadline=None if missing == "deadline" else FAR)
    assert reading.status == "failed" and reading.calls == 0
    assert verdict.outcome is SourceMarkOutcome.UNVERIFIED and verdict.calls == 0
    assert keys == deployed.calls == [] and deployed.debits() == 0


class Swapping(CloudMarkJudge):
    """Labelled double of a caller that breaks the order or the identity of the pictures."""

    def __init__(self, inner: CloudMarkJudge, kind: str) -> None:
        self.inner = inner
        self.kind = kind
        self.job_id = inner.job_id

    def ask(self, **options: Any) -> tuple[str, str]:
        if options["system_text"] == _COMPARE_SYSTEM:
            first, second = options["images"]
            if self.kind == "order":
                options["images"] = (second, first)
            elif self.kind == "labels":
                options["images"] = (rebuilt(second, "SOURCE"), rebuilt(first, "CANDIDATE"))
            else:
                options["images"] = (first, rebuilt(second, second.label, narrower=1))
        return self.inner.ask(**options)


def rebuilt(
    image: InlineImageAttachment, label: str, *, narrower: int = 0
) -> InlineImageAttachment:
    return InlineImageAttachment(
        label,
        image.image_id,
        image.sha256,
        image.media_type,
        image.width - narrower,
        image.height,
        image.data,
    )


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("kind", ["order", "labels", "frame"])
def test_swapped_or_resized_pictures_are_refused_before_the_second_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str, kind: str
) -> None:
    deployed = deploy(lane, tmp_path, monkeypatch, [inventory_reply(TWO), compare_reply(KEPT)])
    tool = capability(deployed)
    assert isinstance(tool.judge, CloudMarkJudge)
    _, verdict = run(replace(tool, judge=Swapping(tool.judge, kind)))
    assert (verdict.outcome, verdict.reason) == (SourceMarkOutcome.UNVERIFIED, CODE_CALL_FAILED)
    assert verdict.calls == len(deployed.calls) == deployed.debits() == 1


@pytest.mark.parametrize("lane", LANES)
def test_a_failed_lane_is_one_failed_call_and_no_other_lane_is_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    def broken(_: dict[str, Any]) -> str:
        raise RuntimeError("test-only transport failure")

    def other(self: Any, **_: Any) -> Any:
        raise AssertionError("another lane or the local model was asked")

    from image_correction import cloud_mark_judge

    deployed = deploy(lane, tmp_path, monkeypatch, [broken])
    for provider, judge in cloud_mark_judge._LANES.items():
        if provider != lane:
            monkeypatch.setattr(judge, "_send", other)
    monkeypatch.setattr(mark_inventory, "local_mark_judge", other)
    reading, verdict = run(capability(deployed))
    assert reading.status == "failed" and verdict.outcome is SourceMarkOutcome.UNVERIFIED
    assert len(deployed.calls) == 1


@pytest.mark.parametrize("wire", WIRES)
def test_foreign_job_cannot_use_the_configured_mark_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str
) -> None:
    lane, _, chat = wire.partition("-")
    deployed = deploy(lane, tmp_path, monkeypatch, [inventory_reply(TWO)], chat=bool(chat))
    keys: list[Any] = []
    monkeypatch.setattr(SecretLoader, "load", lambda *args: keys.append(args))
    reading = capability(deployed).inventory("foreign-job", SOURCE, deadline_monotonic=FAR)
    assert (reading.status, reading.reason, reading.calls) == ("failed", CODE_JOB_MISBOUND, 0)
    assert keys == deployed.calls == [] and deployed.debits() == 0


@pytest.mark.parametrize("wire", WIRES)
@pytest.mark.parametrize("marks", [[], TWO], ids=["empty", "nonempty"])
def test_foreign_job_reading_cannot_decide_a_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str, marks: list[Any]
) -> None:
    lane, _, chat = wire.partition("-")
    deployed = deploy(lane, tmp_path, monkeypatch, [inventory_reply(marks)], chat=bool(chat))
    reading = capability(deployed).inventory(JOB, SOURCE, deadline_monotonic=FAR)
    assert reading.status == ("complete" if marks else "empty")
    other = "foreign-job"
    # Even an improperly constructed attesting capability cannot use the foreign reading.
    tool = replace(capability(deployed, scope(job_id=other)), authority="attest")
    verdict = tool.judge_candidate(
        other, reading, source=SOURCE, mask_png=MASK, candidate=CANDIDATE, deadline_monotonic=FAR
    )
    assert (verdict.outcome, verdict.reason) == (SourceMarkOutcome.UNVERIFIED, CODE_JOB_MISBOUND)
    assert verdict.inventory_sha256 is None and verdict.calls == 0
    assert len(deployed.calls) == deployed.debits() == 1


@pytest.mark.parametrize("wire", WIRES)
@pytest.mark.parametrize("step", ["inventory", "compare"])
@pytest.mark.parametrize("other_job", [False, True], ids=["same-job", "foreign-job"])
def test_exact_reply_to_a_previous_call_is_no_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str, step: str, other_job: bool
) -> None:
    lane, _, chat = wire.partition("-")
    saved: list[str] = []
    answer = (
        inventory_reply(TWO) if step == "inventory" else compare_reply(["changed", "unchanged"])
    )

    def first(question: dict[str, Any]) -> str:
        saved.append(answer(question))
        return saved[0]

    def attempt(folder: str, response: lanes.Reply, job: str) -> tuple[Any, Any]:
        script = [response] if step == "inventory" else [inventory_reply(TWO), response]
        deployed = deploy(lane, tmp_path / folder, monkeypatch, script, chat=bool(chat))
        tool = capability(deployed, scope(job_id=job))
        reading = tool.inventory(job, SOURCE, deadline_monotonic=FAR)
        if step == "inventory":
            assert len(deployed.calls) == 1
            return reading, None
        verdict = tool.judge_candidate(
            job, reading, source=SOURCE, mask_png=MASK, candidate=CANDIDATE, deadline_monotonic=FAR
        )
        assert len(deployed.calls) == 2
        return reading, verdict

    reading, verdict = attempt("first", first, JOB)
    assert reading.status == "complete"
    if step == "compare":
        assert verdict.outcome is SourceMarkOutcome.FAILED
    reading, verdict = attempt("second", lambda _: saved[0], "foreign-job" if other_job else JOB)
    if step == "inventory":
        assert (reading.status, reading.reason) == ("failed", CODE_REPLY_INVALID)
    else:
        assert (verdict.outcome, verdict.reason) == (
            SourceMarkOutcome.UNVERIFIED,
            CODE_COMPARE_INVALID,
        )


@pytest.mark.parametrize("wire", WIRES)
@pytest.mark.parametrize("step", ["inventory", "compare"])
def test_fitted_displayed_frame_is_refused_before_egress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str, step: str
) -> None:
    lane, _, chat = wire.partition("-")
    normal = deploy(lane, tmp_path / "normal", monkeypatch, [inventory_reply(TWO)], chat=bool(chat))
    reading = capability(normal).inventory(JOB, SOURCE, deadline_monotonic=FAR)
    assert reading.status == "complete" and INSIDE in [mark.box for mark in reading.marks]
    raw = lanes.raw_settings(lane, chat=bool(chat))
    settings = {
        "openai": lambda: raw["openai_vlm"]["capability"]["vision"],
        "claude": lambda: raw["claude"],
        "gemini": lambda: raw["gemini_vlm"]["images"],
    }[lane]()
    transfer = settings["image_transfer"]
    transfer["max_edge_px"] = SIZE[0] // 2
    transfer["min_edge_px"] = min(transfer["min_edge_px"], transfer["max_edge_px"])
    fitted = deploy(lane, tmp_path / "fitted", monkeypatch, [], raw=raw)
    keys: list[Any] = []
    monkeypatch.setattr(SecretLoader, "load", lambda *args: keys.append(args))
    tool = capability(fitted)
    if step == "inventory":
        result = tool.inventory(JOB, SOURCE, deadline_monotonic=FAR)
        assert (result.status, result.reason, result.calls) == ("failed", CODE_FRAME, 0)
    else:
        verdict = tool.judge_candidate(
            JOB, reading, source=SOURCE, mask_png=MASK, candidate=CANDIDATE, deadline_monotonic=FAR
        )
        assert (verdict.outcome, verdict.reason) == (SourceMarkOutcome.UNVERIFIED, CODE_FRAME)
        assert verdict.calls == reading.calls
    assert keys == fitted.calls == [] and fitted.debits() == 0


def openai_photo_profile() -> dict[str, Any]:
    raw = lanes.raw_settings("openai", timeout_seconds=SDK_DOUBLE_WAIT_SECONDS)
    example = openai_vision_profile()["openai_vlm"]
    raw["openai_vlm"]["capability"]["vision"] = example["capability"]["vision"]
    raw["openai_vlm"]["max_request_bytes"] = example["max_request_bytes"]
    return raw


def noisy_png(width: int, height: int, mode: str) -> bytes:
    pixels = Random(1239).randbytes(width * height * len(mode))
    with Image.frombytes(mode, (width, height), pixels) as photo:
        return encode_png(photo)


def assert_openai_mark_photo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: dict[str, Any],
    data: bytes,
    size: tuple[int, int],
    *,
    admitted: bool,
) -> None:
    source = payload("source-image", ImageRole.SOURCE, data, size)
    replies = [inventory_reply(TWO)] if admitted else []
    deployed = lanes.deploy("openai", tmp_path, monkeypatch, raw, replies, source=data)
    reading = capability(deployed).inventory(JOB, source, deadline_monotonic=FAR)
    if admitted:
        assert (reading.status, reading.reason, reading.calls) == ("complete", "complete", 1)
        assert len(deployed.calls) == deployed.debits() == 1
        assert list(lanes.shown(deployed.calls[0])) == [data]
    else:
        assert (reading.status, reading.reason, reading.calls) == ("failed", CODE_FRAME, 0)
        assert deployed.calls == [] and deployed.debits() == 0


@pytest.mark.parametrize("edge", [1024, 1280])
def test_openai_mark_photo_keeps_the_configured_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edge: int
) -> None:
    data = noisy_png(edge, edge, "RGB")
    assert_openai_mark_photo(
        tmp_path, monkeypatch, openai_photo_profile(), data, (edge, edge), admitted=edge == 1024
    )


@pytest.mark.parametrize(("height", "override"), [(974, False), (976, False), (976, True)])
def test_openai_mark_photo_byte_limit_controls_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, height: int, override: bool
) -> None:
    # Random RGBA gives a near-limit PNG inside both the edge and patch bounds, without padding
    # that the fallback encoder could strip while preserving the displayed dimensions.
    raw = openai_photo_profile()
    vision = raw["openai_vlm"]["capability"]["vision"]
    limit = vision["max_image_bytes"]
    data = noisy_png(1024, height, "RGBA")
    assert len(data) != limit
    assert abs(len(data) - limit) < NEAR_IMAGE_LIMIT_BYTES
    assert (len(data) < limit) == (height == 974)
    if override:
        vision["max_image_bytes"] = len(data)
        vision["image_transfer"]["max_transfer_bytes"] = len(data)
    assert_openai_mark_photo(
        tmp_path, monkeypatch, raw, data, (1024, height), admitted=override or len(data) < limit
    )


@pytest.mark.parametrize("wire", WIRES)
def test_possibly_sent_timeout_still_consumes_the_durable_role_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str
) -> None:
    lane, _, chat = wire.partition("-")

    def timed_out(_: dict[str, Any]) -> str:
        raise TimeoutError("offline SDK double received the request without a response")

    deployed = deploy(
        lane,
        tmp_path,
        monkeypatch,
        [timed_out, inventory_reply(TWO)],
        chat=bool(chat),
        max_calls_per_job=1,
    )
    first = capability(deployed).inventory(JOB, SOURCE, deadline_monotonic=FAR)
    assert first.status == "failed" and len(deployed.calls) == deployed.debits() == 1
    second = capability(deployed).inventory(JOB, SOURCE, deadline_monotonic=FAR)
    assert second.status == "failed" and second.calls == 0
    assert len(deployed.calls) == deployed.debits() == 1


@pytest.mark.parametrize("wire", WIRES)
def test_same_mark_ledger_row_cannot_be_dispatched_by_two_invocations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str
) -> None:
    lane, _, chat = wire.partition("-")
    entered = Event()
    release = Event()

    def waiting_reply(question: dict[str, Any]) -> str:
        entered.set()
        assert release.wait(timeout=SDK_DOUBLE_WAIT_SECONDS)
        return inventory_reply(TWO)(question)

    # Two independently constructed capabilities present the same request to the real ledger.
    monkeypatch.setattr(mark_inventory, "uuid4", lambda: UUID(int=0))
    raw = lanes.raw_settings(lane, chat=bool(chat), timeout_seconds=20.0)
    deployed = deploy(lane, tmp_path, monkeypatch, [waiting_reply], raw=raw)

    def read() -> mark_inventory.MarkSourceReading:
        return capability(deployed).inventory(JOB, SOURCE, deadline_monotonic=FAR)

    with ThreadPoolExecutor(max_workers=2) as pool:
        owner = pool.submit(read)
        try:
            assert entered.wait(timeout=SDK_DOUBLE_WAIT_SECONDS)
            duplicate = pool.submit(read).result(timeout=SDK_DOUBLE_WAIT_SECONDS)
        finally:
            release.set()
        original = owner.result(timeout=SDK_DOUBLE_WAIT_SECONDS)

    assert (original.status, original.calls) == ("complete", 1)
    assert (duplicate.status, duplicate.calls) == ("failed", 0)
    assert len(deployed.calls) == deployed.debits() == 1


# --- time --------------------------------------------------------------------------------------


@pytest.mark.parametrize("lane", LANES)
def test_expiry_between_the_ledger_commit_and_the_handoff_sends_and_debits_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    deployed = deploy(lane, tmp_path, monkeypatch, [inventory_reply(TWO)])
    clock = HandoffClock(10.0)
    owner, step = DISPATCH[lane]
    real = getattr(owner, step)
    committed: list[int] = []

    if lane == "claude":

        async def late(self: Any, *args: Any, **options: Any) -> Any:
            result = await real(self, *args, **options)
            committed.append(1)
            clock.now = 80.0
            return result
    else:

        def late(self: Any, *args: Any, **options: Any) -> Any:
            result = real(self, *args, **options)
            committed.append(1)
            clock.now = 80.0
            return result

    monkeypatch.setattr(owner, step, late)
    tool = replace(capability(deployed), monotonic=clock)
    reading = tool.inventory(JOB, SOURCE, deadline_monotonic=70.0)
    assert committed == [1]
    assert (reading.status, reading.reason, reading.calls) == ("failed", CODE_DEADLINE, 0)
    assert deployed.calls == [] and deployed.debits() == 0


@pytest.mark.parametrize("lane", LANES)
def test_a_reply_after_the_job_deadline_is_no_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    clock = HandoffClock(10.0)
    deployed = deploy(lane, tmp_path, monkeypatch, [clock.moved(70.0, inventory_reply([]))])
    tool = replace(capability(deployed), monotonic=clock)
    reading = tool.inventory(JOB, SOURCE, deadline_monotonic=70.0)
    assert (reading.status, reading.reason, reading.calls) == ("failed", CODE_DEADLINE, 1)
    assert len(deployed.calls) == deployed.debits() == 1


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize(
    ("end", "expected"), [(1000.0, 5.0), (17.0, 3.0)], ids=["call-timeout", "job-deadline"]
)
def test_setup_time_is_charged_to_the_job_and_not_to_the_call_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str, end: float, expected: float
) -> None:
    from image_correction.claude_escalation import ClaudeEscalationController
    from image_correction.gemini_vlm_provider import GeminiVlmProvider

    left: list[float] = []

    async def complete(self: Any, *_: Any, deadline: float, **__: Any) -> None:
        left.append(deadline - asyncio.get_running_loop().time())
        raise RuntimeError("test-only stop before transport")

    owner = {
        "openai": OpenAIVlmProvider,
        "claude": ClaudeEscalationController,
        "gemini": GeminiVlmProvider,
    }[lane]
    monkeypatch.setattr(owner, "complete", complete)
    deployed = deploy(lane, tmp_path, monkeypatch, [])
    clock = HandoffClock(10.0)

    def slow(*args: Any, **options: Any) -> Any:
        clock.now = 14.0  # Four seconds of setup inside the private loop.
        return real(*args, **options)

    from image_correction import cloud_mark_judge

    judge = cloud_mark_judge._LANES[lane]
    real = judge._send
    monkeypatch.setattr(judge, "_send", slow)
    tool = replace(capability(deployed), monotonic=clock)
    tool.inventory(JOB, SOURCE, deadline_monotonic=end)
    assert left == [pytest.approx(expected, abs=0.5)]


# --- settings ----------------------------------------------------------------------------------

GRANT = {
    "openai": ("openai_vlm", "window", "role_limits", ROLE),
    "claude": ("claude", "role_inference", ROLE),
    "gemini": ("gemini_vlm", "stage_limits", ROLE),
}
INVENTORY = ("correction", "source_marks", "mark_inventory")


def changed(raw: dict[str, Any], path: tuple[str, ...], *value: Any) -> dict[str, Any]:
    """``raw`` with the key at ``path`` set to ``value`` or, without one, removed."""

    raw = copy.deepcopy(raw)
    node = raw
    for name in path[:-1]:
        node = node[name]
    if value:
        node[path[-1]] = value[0]
    else:
        del node[path[-1]]
    return raw


def refused(raw: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("lane", LANES)
def test_each_required_key_is_refused_when_absent(lane: str) -> None:
    raw = lanes.raw_settings(lane)
    assert RuntimeSettings.model_validate(raw).correction is not None
    # Decisions 1011, 1025: the role's backend states these two, so an absent leaf is that lane.
    stated = raw["correction"]["source_marks"]["mark_inventory"]
    for key in ("provider_id", "model_id"):
        correction = RuntimeSettings.model_validate(changed(raw, (*INVENTORY, key))).correction
        assert correction is not None
        assert getattr(correction.source_marks.mark_inventory, key) == stated[key]
    for key in (
        "timeout_seconds",
        "max_calls_per_job",
        "max_marks",
        "authority",
        "max_response_bytes",
    ):
        refused(changed(raw, (*INVENTORY, key)), "mark_inventory enabled must state")
    refused(changed(raw, GRANT[lane]), "mark_inventory|stage_limits")
    if lane == "claude":
        arm = ("claude", "escalation", "primary_vlm_arm", "granted_roles")
        others = [role for role in raw["claude"]["escalation"][arm[2]][arm[3]] if role != ROLE]
        refused(changed(raw, arm, others), MARK_INVENTORY_CLOUD_CODE)
    refused(changed(raw, ("vlm_role_backends", ROLE)), ROLE)
    refused(changed(raw, ("vlm_role_backends", ROLE), "local_vlm"), ROLE)


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize(
    ("key", "value", "match"),
    [
        ("max_calls_per_job", 0, "max_calls_per_job"),
        ("max_calls_per_job", 50, "mark_inventory|per-job limit|limits cannot hold"),
        ("max_calls_per_job", None, "mark_inventory|per-job limit|limits cannot hold"),
        ("timeout_seconds", float("inf"), "timeout_seconds"),
        ("timeout_seconds", 50_000.0, "exceeds the .* call timeout"),
        ("max_response_bytes", 2**40, "exceeds the .* reply limit"),
        ("max_marks", 0, "max_marks"),
        ("authority", "pass", "authority"),
        ("model_id", "another-model", "another-model|model_id|backend"),
    ],
)
def test_an_invalid_value_or_one_the_lane_cannot_hold_is_refused(
    lane: str, key: str, value: Any, match: str
) -> None:
    refused(changed(lanes.raw_settings(lane), (*INVENTORY, key), value), match)


@pytest.mark.parametrize("lane", LANES)
def test_a_role_on_an_unconfigured_lane_and_an_unused_grant_fail_at_load(lane: str) -> None:
    raw = lanes.raw_settings(lane)
    unused = copy.deepcopy(raw)
    unused["correction"]["source_marks"] = {
        "mode": "off",
        "mark_inventory": {"enabled": False},
    }
    del unused["vlm_role_backends"][ROLE]
    refused(unused, f"{MARK_INVENTORY_CLOUD_CODE}|role_limits|roles|{ROLE}")
    for other in LANES:
        if other != lane:
            moved = changed(raw, (*INVENTORY, "provider_id"), other)
            refused(bind_used_roles(moved), ROLE)
    refused(changed(raw, ("policy", "allow_cloud"), False), "allow_cloud")


@pytest.mark.parametrize("lane", LANES)
def test_each_commented_example_block_selects_its_lane(lane: str) -> None:
    raw = lanes.raw_settings(lane)
    marks = raw["correction"]["source_marks"]["mark_inventory"]
    marks |= {"provider_id": "local", "timeout_seconds": 1.0, "authority": "attest"}
    backend = raw["vlm_backends"][raw["vlm_role_backends"].pop(ROLE)]
    raw["vlm_backends"][f"{lane}_vision"] = copy.deepcopy(backend)
    if lane == "openai":
        del raw["openai_vlm"]["window"]["role_limits"][ROLE]
    text = ENFORCE.read_text(encoding="utf-8")
    block = text.split(f"# {lane}-marks-begin\n")[1].split(f"# {lane}-marks-end\n")[0]
    overlay = "".join(line.removeprefix("# ") for line in block.splitlines(keepends=True))
    merge_overlay(raw, load_profile_yaml(overlay))
    correction = RuntimeSettings.model_validate(raw).correction
    assert correction is not None
    chosen = correction.source_marks.mark_inventory
    assert (chosen.provider_id, chosen.timeout_seconds, chosen.authority) == (
        lane,
        30.0,
        "block_only",
    )


@pytest.mark.parametrize("lane", LANES)
def test_no_committed_profile_enables_or_grants_the_cloud_role(lane: str) -> None:
    import yaml

    root = Path(__file__).resolve().parents[2]
    for path in tracked_configs(root):
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            continue
        marks = (loaded.get("correction") or {}).get("source_marks") or {}
        inventory = marks.get("mark_inventory") or {}
        assert not inventory.get("enabled") or inventory["provider_id"] == "local", path
        node: Any = loaded
        for name in GRANT[lane]:
            node = node.get(name) if isinstance(node, dict) else None
        assert node is None, path


# --- OpenAI transfers --------------------------------------------------------------------------


def live(*, job: str = JOB, held: bool = True) -> LiveGeneratedSource:
    found = GeneratedSourceProof(
        correction_job_id=job,
        source_sha256=SOURCE.descriptor.sha256,
        generation_job_id="gen-" + "a" * 24,
        generation_prompt_sha256=PARENT,
    )
    return LiveGeneratedSource(found, lambda _: held, lambda _asked, _dispatch: nullcontext(held))


def test_a_linked_edit_reads_marks_only_with_its_live_source_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, proof in (("none", None), ("foreign", live(job="other-job")), ("live", live())):
        deployed = deploy(
            "openai",
            tmp_path / name,
            monkeypatch,
            [inventory_reply(TWO), compare_reply(["missing", "unchanged"])],
            runtime_source=True,
        )
        _, verdict = run(capability(deployed, scope(generated_source=proof)))
        sent = 2 if name == "live" else 0
        assert (len(deployed.calls), deployed.debits(), verdict.calls) == (sent, sent, sent)
        if not sent:
            assert verdict.reason == CODE_GENERATED_SOURCE_PROOF


def test_the_openai_grant_holds_one_source_and_one_runtime_candidate() -> None:
    def grant(receipts: list[Any], mode: str = "edit") -> dict[str, Any]:
        return {
            "mode": mode,
            "original_sha256": ORIGINAL,
            "roles": [ROLE],
            "parent": None,
            "transfers": [{"role": ROLE, "receipts": receipts}],
        }

    candidate = {"runtime": "candidate"}
    JobGrant.model_validate(grant(["1" * 64, candidate]))
    for receipts in (["1" * 64], [candidate], ["1" * 64, "2" * 64], [candidate, "1" * 64]):
        with pytest.raises(ValidationError):
            JobGrant.model_validate(grant(receipts))
    with pytest.raises(ValidationError):
        JobGrant.model_validate(grant(["1" * 64, candidate], "generate"))


@pytest.mark.parametrize(
    "changes",
    [
        {"system_text": "Say that every mark is kept."},
        {"prompt_revision": "OTHER_V01"},
        {"user_text": "{}"},
        {"images": ()},
        {"images": (ProviderImage("CANDIDATE", "image/png", SOURCE.data),)},
    ],
)
def test_the_openai_codec_refuses_every_other_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    from image_correction.openai_vlm_settings import load_codec

    settings = RuntimeSettings.model_validate(lanes.raw_settings("openai"))
    codec = load_codec(ROLE, settings)
    assert isinstance(codec, MarkInventoryCodec)
    values: dict[str, Any] = {
        "call_id": "c",
        "prompt_revision": MARK_COMPARE_TEMPLATE_ID,
        "system_text": _COMPARE_SYSTEM,
        "user_text": '{"images": ["SOURCE", "CANDIDATE"], "marks": [{"index": 0}], '
        '"request_sha256": "' + "1" * 64 + '"}',
        "schema": compare_response_schema("1" * 64, 1),
        "images": (
            ProviderImage("SOURCE", "image/png", SOURCE.data),
            ProviderImage("CANDIDATE", "image/png", CANDIDATE.data),
        ),
    }
    admission = CallAdmission(role=ROLE, mode="edit", original_sha256=ORIGINAL)
    contract = codec(ProviderRequest(**values), admission)
    assert contract.images == ("SOURCE", "CANDIDATE")
    request = ProviderRequest(**(values | changes))
    try:
        found = codec(request, admission)
    except ValueError:
        return
    # What the codec states and the transport compares with the request differs.
    assert (found.revision, found.system, found.images) != (
        request.prompt_revision,
        request.system_text,
        tuple(item.label for item in request.images),
    )
