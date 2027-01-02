"""Decision 840 (R-262): the non-text ``mark_inventory`` capability, its config and its gate.

Every VLM reply here comes from a labelled test double (``ScriptedJudge``); nothing in this file
is live inference evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import io
import json
import logging
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.candidate_text import (
    CandidateTextChecker,
    MarkScope,
    ShadowSource,
    TextMark,
    TextMarkShadow,
    TextRead,
    TextReads,
    own_text_mark_shadow,
    text_shadow_from_settings,
)
from image_correction.concept_provider_clients import JobCallCounter
from image_correction.config import (
    MARK_INVENTORY_AUTHORITY_CODE,
    MARK_INVENTORY_CLOUD_CODE,
    RuntimeSettings,
    runtime_settings_identity_payload,
)
from image_correction.contracts import ImageSize
from image_correction.correction_pipeline import CorrectionPipeline, PipelineStatus
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.mark_inventory import (
    CODE_CALL_CAP,
    CODE_CALL_FAILED,
    CODE_CHANGED,
    CODE_COMPARE_INVALID,
    CODE_DEADLINE,
    CODE_EMPTY_ATTESTED,
    CODE_FRAME,
    CODE_INCOMPLETE,
    CODE_MATCHED,
    CODE_NOT_ATTESTED,
    CODE_OVER_BOUND,
    CODE_REPLY_INVALID,
    CODE_SCOPE,
    CODE_SOURCE_MISBOUND,
    CODE_UNREADABLE,
    MarkInventoryCapability,
    MarkSourceReading,
    MarkState,
    mark_inventory_from_settings,
    parse_compare_reply,
)
from image_correction.masking import encode_binary_mask
from image_correction.result_gate import FinalResultStatus, apply_result_gate
from image_correction.source_mark_evidence import (
    SOURCE_MARK_CHANGED_REASON,
    SOURCE_MARK_MISBOUND_REASON,
    SOURCE_MARK_MISSING_REASON,
    SOURCE_MARK_UNVERIFIED_REASON,
    SourceMarkGateInput,
    SourceMarkOutcome,
    SourceMarkRecord,
)
from image_correction.technical_verifier import TechnicalOutcome
from tests.support.tracked_profiles import SOURCE_MARKS_ENFORCE_OVERLAY, is_partial_overlay
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit import test_correction_pipeline as pipeline_fixtures
from tests.unit import test_result_gate as gate_fixtures
from tests.unit.test_phase2_text_gate import settings as ocr_settings

ROOT = Path(__file__).resolve().parents[2]
ENFORCE = ROOT / "configs/overlays" / SOURCE_MARKS_ENFORCE_OVERLAY
SIZE = (8, 8)
OUTSIDE_BOX, INSIDE_BOX, OVERLAP_BOX = (0, 0, 2, 2), (5, 5, 8, 8), (3, 3, 6, 6)


# --- configuration -------------------------------------------------------------------------


def _dev() -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _enforce_raw() -> dict[str, Any]:
    raw = _dev()
    overlay = yaml.safe_load(ENFORCE.read_text(encoding="utf-8"))
    raw["correction"].update(copy.deepcopy(overlay["correction"]))
    raw["text_verification"] = copy.deepcopy(overlay["text_verification"])
    return bind_used_roles(raw)


def _inventory(raw: dict[str, Any]) -> dict[str, Any]:
    block = raw["correction"]["source_marks"]["mark_inventory"]
    assert isinstance(block, dict)
    return block


@pytest.mark.parametrize(
    "path",
    ["configs/dev.yaml", "configs/linux-h200.yaml", "configs/services/correction.example.yaml"],
)
def test_committed_profiles_load_with_the_inventory_off(path: str) -> None:
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    loaded = RuntimeSettings.model_validate(raw)
    assert loaded.correction is not None
    assert loaded.correction.source_marks.mode == "off"
    assert loaded.correction.source_marks.mark_inventory.enabled is False
    resolved = SimpleNamespace(settings=loaded)
    assert mark_inventory_from_settings(resolved) is None  # type: ignore[arg-type]
    assert "source_marks" not in runtime_settings_identity_payload(loaded)["correction"]


def test_enforce_overlay_loads_and_its_values_reach_the_capability() -> None:
    assert is_partial_overlay(ENFORCE.as_posix())
    raw = _enforce_raw()
    # Non-default override of every value the capability reads.
    _inventory(raw).update(
        max_marks=3, authority="block_only", timeout_seconds=7.5, max_calls_per_job=1
    )
    loaded = RuntimeSettings.model_validate(raw)
    assert loaded.correction is not None and loaded.correction.source_marks.mode == "enforce"
    judge = ScriptedJudge()
    capability = mark_inventory_from_settings(
        SimpleNamespace(settings=loaded),  # type: ignore[arg-type]
        judge=judge,
    )
    assert capability is not None
    assert (capability.max_marks, capability.authority, capability.timeout_seconds) == (
        3,
        "block_only",
        7.5,
    )
    assert capability.max_response_bytes == _inventory(raw)["max_response_bytes"]
    assert capability.counter.reserve("job") and not capability.counter.reserve("job")
    shadow = text_shadow_from_settings(
        SimpleNamespace(settings=loaded),  # type: ignore[arg-type]
        mark_judge=judge,
    )
    assert shadow is not None and shadow.enforce and shadow.inventory is not None
    marks = runtime_settings_identity_payload(loaded)["correction"]["source_marks"]
    assert marks["mark_inventory"]["max_marks"] == 3


def test_an_explicit_null_cap_is_kept_and_a_disabled_shadow_identity_is_unchanged() -> None:
    raw = _enforce_raw()
    _inventory(raw)["max_calls_per_job"] = None
    loaded = RuntimeSettings.model_validate(raw)
    assert loaded.correction is not None
    dumped = loaded.correction.source_marks.model_dump()
    assert dumped["mark_inventory"]["max_calls_per_job"] is None
    shadow = _enforce_raw()
    shadow["correction"]["source_marks"] = {
        "mode": "shadow",
        "max_marks": 32,
        "mark_inventory": {"enabled": False},
    }
    payload = runtime_settings_identity_payload(RuntimeSettings.model_validate(shadow))
    assert payload["correction"]["source_marks"] == {"mode": "shadow", "max_marks": 32}


def _refuse(raw: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("provider", "match"),
    [
        ("claude", MARK_INVENTORY_CLOUD_CODE),
        ("gemini", MARK_INVENTORY_CLOUD_CODE),
        ("openai", MARK_INVENTORY_CLOUD_CODE),
        ("qwen", "vlm_provider_legacy_id"),
        ("other", "vlm_provider_unknown"),
    ],
)
def test_a_provider_without_its_lane_grant_is_refused(provider: str, match: str) -> None:
    raw = _enforce_raw()
    _inventory(raw)["provider_id"] = provider
    _refuse(raw, match)


@pytest.mark.parametrize(
    "key",
    [
        "timeout_seconds",
        "max_calls_per_job",
        "max_marks",
        "authority",
        "max_response_bytes",
    ],
)
def test_every_enabled_key_is_required(key: str) -> None:
    raw = _enforce_raw()
    del _inventory(raw)[key]
    _refuse(raw, "mark_inventory enabled must state")


@pytest.mark.parametrize("key", ["provider_id", "model_id"])
def test_an_omitted_identity_is_compiled_from_the_role_binding(key: str) -> None:
    # Decision 1011: the identity of the role is the one bound backend, never a default.
    raw = _enforce_raw()
    del _inventory(raw)[key]
    correction = RuntimeSettings.model_validate(raw).correction
    inventory = correction.source_marks.mark_inventory  # type: ignore[union-attr]
    assert (inventory.provider_id, inventory.model_id) == ("local", "qwen35-2b")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("max_calls_per_job", 0),
        ("max_marks", 0),
        ("timeout_seconds", 0.0),
        ("max_response_bytes", 0),
        ("authority", "observe"),
        ("model_id", "Bad Model"),
        ("enabled", "yes"),
    ],
)
def test_invalid_enabled_values_are_refused(key: str, value: object) -> None:
    raw = _enforce_raw()
    _inventory(raw)[key] = value
    _refuse(raw, "mark_inventory")


def test_disabled_block_takes_no_other_key_and_off_mode_refuses_an_enabled_block() -> None:
    raw = _dev()
    raw["correction"]["source_marks"]["mark_inventory"] = {"enabled": False, "max_marks": 3}
    _refuse(raw, "takes no other key")
    raw = _enforce_raw()
    raw["correction"]["source_marks"]["mode"] = "off"
    del raw["correction"]["source_marks"]["max_marks"]
    _refuse(raw, "ignored while mode is off")
    raw = _enforce_raw()
    raw["correction"]["source_marks"]["mark_inventory"] = {"enabled": False}
    _refuse(raw, MARK_INVENTORY_AUTHORITY_CODE)


def test_enforce_needs_a_text_reader_quorum() -> None:
    raw = _enforce_raw()
    del raw["text_verification"]
    _refuse(raw, "source_marks enforce needs text_verification readers")


def test_attest_needs_the_537_listing_and_block_only_does_not() -> None:
    raw = _enforce_raw()
    raw["verification"]["attesting_providers"] = []
    # Decision 1011: the bound edit verifier of a profile that lists no attester is refused at load
    # whatever the inventory authority, before the inventory's own listing rule is reached.
    _refuse(raw, "attesting_providers")
    _inventory(raw)["authority"] = "block_only"
    _refuse(raw, "attesting_providers")
    raw["verification"]["attesting_providers"] = ["local"]
    assert RuntimeSettings.model_validate(raw).correction is not None
    _inventory(raw)["authority"] = "attest"
    assert RuntimeSettings.model_validate(raw).correction is not None


def test_the_local_identity_and_deadlines_are_checked() -> None:
    raw = _enforce_raw()
    _inventory(raw)["model_id"] = "not-an-approved-vlm"
    _refuse(raw, "approved VLM id")
    raw = _enforce_raw()
    _inventory(raw)["timeout_seconds"] = raw["vision"]["request_timeout_seconds"] + 1.0
    _refuse(raw, "cannot exceed vision.request_timeout_seconds")
    raw = _enforce_raw()
    del raw["vision"]
    _refuse(raw, "vision")


# --- capability (labelled doubles) ---------------------------------------------------------


class ScriptedJudge:
    """Labelled test double of the local VLM: scripted replies, never live inference."""

    def __init__(self, *replies: object) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> tuple[str, str]:
        payload = json.loads(kwargs["user_text"])
        self.calls.append({"payload": payload, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            reply = reply(payload)
        assert isinstance(reply, str)
        return reply, hashlib.sha256(reply.encode()).hexdigest()


def inventory_reply(marks: list[tuple[str, tuple[int, int, int, int]]], *, complete: bool = True):
    def reply(payload: dict[str, Any]) -> str:
        return json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "complete": complete,
                "marks": [{"kind": kind, "box": list(box)} for kind, box in marks],
            }
        )

    return reply


def compare_reply(states: list[str]):
    def reply(payload: dict[str, Any]) -> str:
        return json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "marks": [{"index": i, "state": state} for i, state in enumerate(states)],
            }
        )

    return reply


def png(color: tuple[int, int, int], size: tuple[int, int] = SIZE) -> bytes:
    with io.BytesIO() as output:
        Image.new("RGB", size, color).save(output, format="PNG")
        return output.getvalue()


def payload(image_id: str, role: ImageRole, data: bytes, size: tuple[int, int] = SIZE):
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=size[0], height=size[1]),
            byte_count=len(data),
        ),
        data=data,
    )


SOURCE = payload("source-image", ImageRole.SOURCE, png((10, 10, 10)))
CANDIDATE = payload("candidate-1", ImageRole.CANDIDATE, png((20, 20, 20)))


def right_half_mask() -> bytes:
    image = Image.new("L", SIZE, 0)
    for x in range(4, 8):
        for y in range(8):
            image.putpixel((x, y), 255)
    return encode_binary_mask(image)


MASK = right_half_mask()


def capability(
    judge: ScriptedJudge,
    *,
    authority: str = "attest",
    limit: int | None = 4,
    max_marks: int = 4,
    max_response_bytes: int = 4096,
    monotonic: Callable[[], float] = lambda: 0.0,
) -> MarkInventoryCapability:
    return MarkInventoryCapability(
        authority=authority,  # type: ignore[arg-type]
        max_marks=max_marks,
        timeout_seconds=5.0,
        max_response_bytes=max_response_bytes,
        judge=judge,
        counter=JobCallCounter(limit),
        monotonic=monotonic,
    )


THREE = [("logo", OUTSIDE_BOX), ("sticker", INSIDE_BOX), ("frame", OVERLAP_BOX)]


def run(
    judge: ScriptedJudge,
    *,
    candidate: ImagePayload | None = CANDIDATE,
    mask: bytes | None = MASK,
    **options: Any,
):
    tool = capability(judge, **options)
    reading = tool.inventory("job-1", SOURCE, deadline_monotonic=None)
    return reading, tool.judge_candidate(
        "job-1", reading, source=SOURCE, mask_png=mask, candidate=candidate, deadline_monotonic=None
    )


def test_inventory_binds_the_source_and_reads_free_form_kinds() -> None:
    judge = ScriptedJudge(inventory_reply([("a round café emblem", OUTSIDE_BOX)]))
    reading = capability(judge).inventory("job-1", SOURCE, deadline_monotonic=None)
    assert reading.status == "complete" and reading.calls == 1
    assert reading.marks[0].kind == "a round café emblem" and reading.marks[0].box == OUTSIDE_BOX
    call = judge.calls[0]
    assert [image.label for image in call["images"]] == ["SOURCE"]
    assert (
        call["payload"]["width"] == 8
        and call["response_schema"]["properties"]["marks"]["maxItems"] == 5
    )


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        '{"request_sha256": "0", "complete": true, "marks": []}',
        lambda p: (
            f'{{"request_sha256": "{p["request_sha256"]}", "complete": true, '
            '"complete": true, "marks": []}'
        ),
        lambda p: json.dumps(
            {"request_sha256": p["request_sha256"], "complete": True, "marks": [], "extra": 1}
        ),
        inventory_reply([("logo", (0, 0, 9, 2))]),
        inventory_reply([("logo", (2, 0, 2, 2))]),
        inventory_reply([("logo​", OUTSIDE_BOX)]),
        inventory_reply([(" ", OUTSIDE_BOX)]),
        inventory_reply([("logo", OUTSIDE_BOX), ("logo", OUTSIDE_BOX)]),
        lambda p: json.dumps(
            {
                "request_sha256": p["request_sha256"],
                "complete": True,
                "marks": [{"kind": "logo", "box": [0, 0, 2.0, 2]}],
            }
        ),
        lambda p: f'{{"request_sha256": "{p["request_sha256"]}", "complete": NaN, "marks": []}}',
    ],
)
def test_inventory_replies_that_are_not_strictly_valid_are_unverified(reply: object) -> None:
    reading, verdict = run(ScriptedJudge(reply))
    assert reading.status == "failed" and reading.reason == CODE_REPLY_INVALID
    assert verdict.outcome is SourceMarkOutcome.UNVERIFIED and verdict.reason == CODE_REPLY_INVALID


def test_oversize_incomplete_and_over_bound_inventories_are_unverified() -> None:
    _, verdict = run(ScriptedJudge(inventory_reply(THREE)), max_response_bytes=32)
    assert verdict.reason == CODE_REPLY_INVALID
    _, verdict = run(ScriptedJudge(inventory_reply(THREE, complete=False)))
    assert verdict.outcome is SourceMarkOutcome.UNVERIFIED and verdict.reason == CODE_INCOMPLETE
    _, verdict = run(ScriptedJudge(inventory_reply(THREE)), max_marks=2)
    assert verdict.reason == CODE_OVER_BOUND


@pytest.mark.parametrize(
    ("authority", "outcome", "reason"),
    [
        ("attest", SourceMarkOutcome.PASSED, CODE_EMPTY_ATTESTED),
        ("block_only", SourceMarkOutcome.UNVERIFIED, CODE_NOT_ATTESTED),
    ],
)
def test_an_empty_complete_inventory_attests_absence_only_under_attest(
    authority: str, outcome: SourceMarkOutcome, reason: str
) -> None:
    judge = ScriptedJudge(inventory_reply([]))
    _, verdict = run(judge, authority=authority)
    assert (verdict.outcome, verdict.reason, verdict.calls) == (outcome, reason, 1)
    assert len(judge.calls) == 1


@pytest.mark.parametrize(
    ("states", "authority", "outcome", "reason", "advisory"),
    [
        (["missing", "unchanged", "unchanged"], "attest", "failed", CODE_CHANGED, 0),
        (["changed", "unchanged", "unchanged"], "block_only", "failed", CODE_CHANGED, 0),
        (["unchanged", "missing", "changed"], "attest", "passed", CODE_MATCHED, 2),
        (["unchanged", "missing", "unchanged"], "block_only", "unverified", CODE_NOT_ATTESTED, 1),
        (["unreadable", "unchanged", "unchanged"], "attest", "unverified", CODE_UNREADABLE, 0),
        (["unchanged", "unreadable", "unchanged"], "attest", "passed", CODE_MATCHED, 1),
    ],
)
def test_outside_changes_block_and_in_scope_changes_are_only_counted(
    states: list[str], authority: str, outcome: str, reason: str, advisory: int
) -> None:
    judge = ScriptedJudge(inventory_reply(THREE), compare_reply(states))
    _, verdict = run(judge, authority=authority)
    assert (verdict.outcome.value, verdict.reason, verdict.advisory) == (outcome, reason, advisory)
    assert verdict.calls == 2 and verdict.inventory_sha256 is not None
    compare = judge.calls[1]
    assert [image.label for image in compare["images"]] == ["SOURCE", "CANDIDATE"]
    assert [item["kind"] for item in compare["payload"]["marks"]] == ["logo", "sticker", "frame"]


@pytest.mark.parametrize(
    "reply",
    [
        compare_reply(["unchanged", "unchanged"]),
        compare_reply(["Unchanged", "unchanged", "unchanged"]),
        lambda p: json.dumps(
            {
                "request_sha256": p["request_sha256"],
                "marks": [
                    {"index": 0, "state": "unchanged"},
                    {"index": 0, "state": "unchanged"},
                    {"index": 2, "state": "unchanged"},
                ],
            }
        ),
        lambda p: json.dumps(
            {
                "request_sha256": "f" * 64,
                "marks": [{"index": i, "state": "unchanged"} for i in range(3)],
            }
        ),
    ],
)
def test_compare_replies_that_are_not_strictly_valid_are_unverified(reply: object) -> None:
    _, verdict = run(ScriptedJudge(inventory_reply(THREE), reply))
    assert verdict.outcome is SourceMarkOutcome.UNVERIFIED
    assert verdict.reason == CODE_COMPARE_INVALID


def test_the_call_cap_failures_and_deadline_never_attest() -> None:
    _, verdict = run(ScriptedJudge(inventory_reply(THREE)), limit=1)
    assert (verdict.reason, verdict.calls) == (CODE_CALL_CAP, 1)
    _, verdict = run(ScriptedJudge(inventory_reply(THREE), RuntimeError("transport")))
    assert (verdict.reason, verdict.calls) == (CODE_CALL_FAILED, 2)
    judge = ScriptedJudge()
    reading = capability(judge).inventory("job-1", SOURCE, deadline_monotonic=-1.0)
    assert (reading.reason, reading.calls, judge.calls) == (CODE_DEADLINE, 0, [])
    ticks = iter([0.0, 10.0])
    late = capability(ScriptedJudge(inventory_reply(THREE)), monotonic=lambda: next(ticks))
    reading = late.inventory("job-1", SOURCE, deadline_monotonic=None)
    assert (reading.reason, reading.calls) == (CODE_DEADLINE, 1)


def test_scope_frame_and_source_binding_gaps_are_unverified() -> None:
    _, verdict = run(ScriptedJudge(inventory_reply(THREE)), mask=None)
    assert verdict.reason == CODE_SCOPE
    other = payload("candidate-2", ImageRole.CANDIDATE, png((1, 2, 3), (8, 6)), (8, 6))
    _, verdict = run(ScriptedJudge(inventory_reply(THREE)), candidate=other)
    assert verdict.reason == CODE_FRAME
    _, verdict = run(ScriptedJudge(inventory_reply(THREE)), mask=png((0, 0, 0), (4, 4)))
    assert verdict.reason == CODE_FRAME
    reading = MarkSourceReading("0" * 64, SIZE, "complete", "complete")
    verdict = capability(ScriptedJudge()).judge_candidate(
        "job-1", reading, source=SOURCE, mask_png=MASK, candidate=CANDIDATE, deadline_monotonic=None
    )
    assert verdict.reason == CODE_SOURCE_MISBOUND


STATES = st.sampled_from(list(MarkState))
SCOPES = st.sampled_from(list(MarkScope))


@given(
    rows=st.lists(st.tuples(STATES, SCOPES), max_size=8),
    authority=st.sampled_from(["attest", "block_only"]),
)
def test_no_compare_reading_widens_to_a_pass(rows, authority) -> None:
    tool = capability(ScriptedJudge(), authority=authority)
    states = tuple(state for state, _ in rows)
    scopes = tuple(scope for _, scope in rows)

    def verdict(outcome, reason, advisory=0, extra=0):
        return SimpleNamespace(outcome=outcome, reason=reason, advisory=advisory)

    result = tool._decide(states, scopes, verdict, 1)
    outside = [state for state, scope in rows if scope is MarkScope.OUTSIDE]
    changed = any(state in (MarkState.CHANGED, MarkState.MISSING) for state in outside)
    assert (result.outcome is SourceMarkOutcome.FAILED) == changed
    if result.outcome is SourceMarkOutcome.PASSED:
        assert authority == "attest" and all(state is MarkState.UNCHANGED for state in outside)
    assert result.advisory == sum(
        scope is not MarkScope.OUTSIDE and state is not MarkState.UNCHANGED for state, scope in rows
    )


@given(indices=st.lists(st.integers(min_value=-1, max_value=4), max_size=5))
def test_a_compare_reply_must_answer_each_index_exactly_once(indices: list[int]) -> None:
    content = json.dumps(
        {"request_sha256": "a" * 64, "marks": [{"index": i, "state": "unchanged"} for i in indices]}
    )
    parsed = parse_compare_reply(content, request_sha256="a" * 64, count=3, max_bytes=4096)
    assert (parsed is not None) == (sorted(indices) == [0, 1, 2])


# --- result gate ---------------------------------------------------------------------------


def record(outcome: SourceMarkOutcome, **updates: Any) -> SourceMarkRecord:
    technical = gate_fixtures.technical_report()
    values: dict[str, Any] = {
        "outcome": outcome,
        "source_sha256": technical.source_sha256,  # type: ignore[attr-defined]
        "candidate_sha256": technical.candidate_sha256,  # type: ignore[attr-defined]
        "text_outcome": SourceMarkOutcome.PASSED,
        "text_reason": "text_inventory_matched",
        "non_text_outcome": outcome,
        "non_text_reason": "mark_inventory_matched",
        "in_scope_changed": 1,
        "non_text_calls": 2,
    }
    values.update(updates)
    return SourceMarkRecord(**values)


def gated(report: Any, marks: SourceMarkRecord | None, *, cloud_job_sha256: str | None = None):
    return apply_result_gate(
        gate_fixtures.gate(
            report,
            source_marks=SourceMarkGateInput(record=marks, cloud_job_sha256=cloud_job_sha256),
        )
    )


def test_the_gate_maps_enforced_source_marks_fail_closed() -> None:
    passing = gate_fixtures.visual_report()
    baseline = apply_result_gate(gate_fixtures.gate(passing))
    assert baseline.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert "source_marks" not in baseline.model_dump()
    kept = gated(passing, record(SourceMarkOutcome.PASSED))
    assert kept.status is baseline.status and kept.reason_codes == baseline.reason_codes
    assert kept.source_marks is not None and kept.source_marks.in_scope_changed == 1
    failed = gated(passing, record(SourceMarkOutcome.FAILED))
    assert failed.status is FinalResultStatus.NOT_COMPLETED
    assert failed.reason_codes == (SOURCE_MARK_CHANGED_REASON,)
    unverified = gated(passing, record(SourceMarkOutcome.UNVERIFIED))
    assert unverified.status is FinalResultStatus.NEEDS_REVIEW
    assert unverified.reason_codes == (SOURCE_MARK_UNVERIFIED_REASON,)
    missing = gated(passing, None)
    assert (missing.status, missing.reason_codes) == (
        FinalResultStatus.NEEDS_REVIEW,
        (SOURCE_MARK_MISSING_REASON,),
    )
    for field in ("source_sha256", "candidate_sha256"):
        misbound = gated(passing, record(SourceMarkOutcome.PASSED, **{field: "e" * 64}))
        assert misbound.status is FinalResultStatus.NEEDS_REVIEW, field
        assert misbound.reason_codes == (SOURCE_MARK_MISBOUND_REASON,), field


@pytest.mark.parametrize(
    "expected_job", [None, "a" * 64, "b" * 64], ids=["missing", "own", "foreign"]
)
def test_a_stored_cloud_mark_verdict_can_only_block_its_own_job(expected_job: str | None) -> None:
    original = record(
        SourceMarkOutcome.FAILED,
        non_text_cloud_job_sha256="a" * 64,
        non_text_inventory_sha256="c" * 64,
        non_text_compare_sha256="d" * 64,
    )
    restored = SourceMarkRecord.model_validate_json(original.model_dump_json())
    decision = gated(gate_fixtures.visual_report(), restored, cloud_job_sha256=expected_job)
    if expected_job == original.non_text_cloud_job_sha256:
        assert decision.status is FinalResultStatus.NOT_COMPLETED
        assert decision.reason_codes == (SOURCE_MARK_CHANGED_REASON,)
    else:
        assert decision.status is FinalResultStatus.NEEDS_REVIEW
        assert decision.reason_codes == (SOURCE_MARK_MISBOUND_REASON,)


@given(jobs=st.lists(st.binary(min_size=32, max_size=32), min_size=2, max_size=2, unique=True))
def test_cloud_mark_gate_uses_exact_job_hash_equality(jobs: list[bytes]) -> None:
    owner, foreign = (job.hex() for job in jobs)
    actual = record(SourceMarkOutcome.FAILED, non_text_cloud_job_sha256=owner)
    decision = gated(gate_fixtures.visual_report(), actual, cloud_job_sha256=foreign)
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert decision.reason_codes == (SOURCE_MARK_MISBOUND_REASON,)


def test_the_gate_escalates_a_review_and_keeps_other_statuses() -> None:
    review = gate_fixtures.visual_report(mandatory_status="unverifiable")
    base = apply_result_gate(gate_fixtures.gate(review))
    assert base.status is FinalResultStatus.NEEDS_REVIEW
    failed = gated(review, record(SourceMarkOutcome.FAILED))
    assert failed.status is FinalResultStatus.NOT_COMPLETED
    assert failed.reason_codes == (*base.reason_codes, SOURCE_MARK_CHANGED_REASON)
    unverified = gated(review, record(SourceMarkOutcome.UNVERIFIED))
    assert unverified.reason_codes == (*base.reason_codes, SOURCE_MARK_UNVERIFIED_REASON)
    rejected = gate_fixtures.visual_report(mandatory_status="violated")
    base = apply_result_gate(gate_fixtures.gate(rejected))
    after = gated(rejected, record(SourceMarkOutcome.UNVERIFIED))
    assert (after.status, after.reason_codes) == (base.status, base.reason_codes)


def test_a_record_is_the_joint_of_its_halves() -> None:
    with pytest.raises(ValidationError, match="joint"):
        record(SourceMarkOutcome.PASSED, text_outcome=SourceMarkOutcome.UNVERIFIED)


# --- pipeline wiring and the enforce record --------------------------------------------------


class EnforcingShadow:
    """Labelled double of an enforcing ``TextMarkShadow``: returns a scripted record."""

    enforce = True
    inventory = None

    def __init__(self, outcome: SourceMarkOutcome | None) -> None:
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    def start(self, source: ImagePayload, mask: bytes | None) -> ShadowSource:
        from concurrent.futures import Future

        future: Future[TextReads] = Future()
        future.set_result(TextReads(source.descriptor.sha256, None, ()))
        return ShadowSource(future, source.descriptor.sha256, mask)

    def with_marks(self, job_id, source, image, *, deadline_monotonic):
        return source

    def observe(self, *args: Any) -> None:
        # The real enforcing shadow observes nothing after the decision (a no-op).
        return None

    def enforce_record(self, job_id, source, candidate, **kwargs: Any) -> SourceMarkRecord:
        self.calls.append({"job_id": job_id, "candidate": candidate, **kwargs})
        assert self.outcome is not None
        return SourceMarkRecord(
            outcome=self.outcome,
            source_sha256=kwargs["source_sha256"],
            candidate_sha256=kwargs["candidate_sha256"],
            text_outcome=SourceMarkOutcome.PASSED,
            text_reason="text_inventory_matched",
            non_text_outcome=self.outcome,
            non_text_reason="scripted",
            in_scope_changed=0,
            non_text_calls=0,
        )


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        (SourceMarkOutcome.PASSED, PipelineStatus.PASSED_AUTOMATED_CHECKS),
        (SourceMarkOutcome.FAILED, PipelineStatus.NOT_COMPLETED),
        (SourceMarkOutcome.UNVERIFIED, PipelineStatus.NEEDS_REVIEW),
    ],
)
def test_the_pipeline_gates_the_delivered_candidate_with_the_enforced_record(
    outcome: SourceMarkOutcome, status: PipelineStatus
) -> None:
    shadow = EnforcingShadow(outcome)
    result = CorrectionPipeline(
        editor=lambda *_: pipeline_fixtures.editor_result(),
        technical_verifier=lambda *_: pipeline_fixtures.technical_report(),
        visual_verifier=lambda *_: pipeline_fixtures.visual_report(),
        preservation=pipeline_fixtures.NATIVE_ONLY_PRESERVATION,
        monotonic=lambda: 0.0,
        timing_clock=lambda: 0.0,
        text_mark_shadow=shadow,  # type: ignore[arg-type]
    ).run(pipeline_fixtures.pipeline_input())
    assert result.status is status
    assert len(shadow.calls) == 1
    call = shadow.calls[0]
    assert call["candidate"].descriptor.sha256 == pipeline_fixtures.CANDIDATE_SHA256
    assert call["candidate_sha256"] == pipeline_fixtures.CANDIDATE_SHA256
    assert result.final_decision is not None and result.final_decision.source_marks is not None


def test_a_rejected_candidate_makes_no_source_mark_call() -> None:
    shadow = EnforcingShadow(None)
    result = CorrectionPipeline(
        editor=lambda *_: pipeline_fixtures.editor_result(),
        technical_verifier=lambda *_: pipeline_fixtures.technical_report(
            TechnicalOutcome.NOT_COMPLETED
        ),
        visual_verifier=lambda *_: pipeline_fixtures.visual_report(),
        preservation=pipeline_fixtures.NATIVE_ONLY_PRESERVATION,
        monotonic=lambda: 0.0,
        timing_clock=lambda: 0.0,
        text_mark_shadow=shadow,  # type: ignore[arg-type]
    ).run(pipeline_fixtures.pipeline_input())
    assert result.status is PipelineStatus.NOT_COMPLETED and shadow.calls == []


def text_checker(monkeypatch: pytest.MonkeyPatch, rows: dict[str, tuple[TextMark, ...]]):
    """A labelled OCR double: each image digest reads the scripted marks."""

    checker = CandidateTextChecker(ocr_settings(), lambda: ())

    async def read(data: bytes, **_options: Any) -> TextReads:
        digest = hashlib.sha256(data).hexdigest()
        return TextReads(digest, SIZE, (TextRead("reader-1", rows[digest]),))

    monkeypatch.setattr(checker, "read", read)
    return checker


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("states", "outcome"),
    [
        (["unchanged", "changed", "unchanged"], SourceMarkOutcome.PASSED),
        (["missing", "unchanged", "unchanged"], SourceMarkOutcome.FAILED),
    ],
)
async def test_enforce_record_joins_both_halves_in_a_worker_thread(
    monkeypatch: pytest.MonkeyPatch, states: list[str], outcome: SourceMarkOutcome
) -> None:
    exit_mark = (TextMark("EXIT", (0, 4, 3, 7)),)
    checker = text_checker(
        monkeypatch, {SOURCE.descriptor.sha256: exit_mark, CANDIDATE.descriptor.sha256: exit_mark}
    )
    judge = ScriptedJudge(inventory_reply(THREE), compare_reply(states))
    shadow = TextMarkShadow(checker, 8, inventory=capability(judge), enforce=True)
    async with own_text_mark_shadow():
        started = shadow.start(SOURCE, MASK)
        assert started is not None
        source = shadow.with_marks("job-1", started, SOURCE, deadline_monotonic=None)
        assert source.marks is not None
        result = await asyncio.to_thread(
            shadow.enforce_record,
            "job-1",
            source,
            CANDIDATE,
            source_sha256=SOURCE.descriptor.sha256,
            candidate_sha256=CANDIDATE.descriptor.sha256,
            deadline_monotonic=None,
        )
        # On the owner's own loop thread the record never blocks: it is unverified.
        on_loop = shadow.enforce_record(
            "job-1",
            source,
            CANDIDATE,
            source_sha256=SOURCE.descriptor.sha256,
            candidate_sha256=CANDIDATE.descriptor.sha256,
            deadline_monotonic=None,
        )
    assert result.text_outcome is SourceMarkOutcome.PASSED
    assert result.outcome is outcome and result.non_text_calls == 2
    assert len(judge.calls) == 2
    assert on_loop.outcome is SourceMarkOutcome.UNVERIFIED
    assert on_loop.text_reason == "text_source_unavailable"


@pytest.mark.asyncio
async def test_shadow_logs_the_non_text_half_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    exit_mark = (TextMark("EXIT", (0, 4, 3, 7)),)
    checker = text_checker(
        monkeypatch, {SOURCE.descriptor.sha256: exit_mark, CANDIDATE.descriptor.sha256: exit_mark}
    )
    judge = ScriptedJudge(
        inventory_reply(THREE), compare_reply(["missing", "unchanged", "unchanged"])
    )
    shadow = TextMarkShadow(checker, 8, inventory=capability(judge))
    caplog.set_level(logging.INFO, logger="image_correction.candidate_text")
    async with own_text_mark_shadow() as owner:
        started = shadow.start(SOURCE, MASK)
        assert started is not None
        source = shadow.with_marks("job-1", started, SOURCE, deadline_monotonic=None)
        shadow.observe(
            "job-1", source, CANDIDATE, SOURCE.descriptor.sha256, CANDIDATE.descriptor.sha256
        )
        await owner.finish_observations()
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("source_mark_")]
    assert len(lines) == 1 and lines[0].startswith("source_mark_shadow ")
    logged = json.loads(lines[0].split(" ", 1)[1])
    assert logged["non_text_authority"] == "shadow"
    assert (logged["non_text_outcome"], logged["non_text_reason"]) == ("failed", CODE_CHANGED)
