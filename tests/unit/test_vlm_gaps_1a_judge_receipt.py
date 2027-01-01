"""Decision 555 (1A) part C: the cloud auto-reference judge receipt (pre-mortem C3-C6, C9).

Labelled test doubles only: no provider call is made and no key is read.
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.auto_reference_judge_receipt import (
    JUDGE_RECEIPT_VERSION,
    KIND_AUDIT,
    KIND_NEGATION,
    ConfiguredJudgeIdentity,
    JudgeCallRecord,
    JudgeExecutionReceipt,
    JudgeReceiptError,
    configured_judge_identity,
    verify_judge_receipt,
)

MODEL = "gemini-test-model"
REQUEST = "req-judge-1"


def digest(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


def call(kind: str, index: int, *, outcome: str = "answered", model: str = MODEL) -> dict[str, Any]:
    failed = outcome == "failed"
    return {
        "kind": kind,
        "prompt_revision": "judge-r1",
        "call_id_sha256": digest(f"id-{kind}-{index}"),
        "request_sha256": digest(f"request-{kind}-{index}"),
        "outcome": outcome,
        "response_sha256": None if failed else digest(f"reply-{kind}-{index}"),
        "answering_model_id": None if failed else model,
        "identity_verified": outcome == "answered",
    }


def receipt_payload(calls: list[dict[str, Any]], *, provider: str = "gemini") -> dict[str, Any]:
    return {
        "schema_version": JUDGE_RECEIPT_VERSION,
        "provider_id": provider,
        "evidence_source": f"{provider}_live",
        "request_id": REQUEST,
        "ledger_sha256": digest("ledger"),
        "original_prompt_sha256": digest("prompt"),
        "model_id": MODEL,
        "calls": calls,
    }


def build(calls: list[dict[str, Any]], **kwargs: Any) -> JudgeExecutionReceipt:
    return JudgeExecutionReceipt.model_validate(receipt_payload(calls, **kwargs))


EXPECTED = ConfiguredJudgeIdentity("gemini", "gemini_live", MODEL)


def verify(receipt: object, **overrides: Any) -> JudgeExecutionReceipt:
    arguments: dict[str, Any] = {
        "expected": EXPECTED,
        "request_id": REQUEST,
        "ledger_sha256": digest("ledger"),
        "original_prompt_sha256": digest("prompt"),
        "reply_digests": {
            KIND_NEGATION: [digest(f"reply-{KIND_NEGATION}-0")],
            KIND_AUDIT: [digest(f"reply-{KIND_AUDIT}-1")],
        },
    }
    arguments.update(overrides)
    return verify_judge_receipt(receipt, **arguments)


def planning() -> JudgeExecutionReceipt:
    return build([call(KIND_NEGATION, 0), call(KIND_AUDIT, 1)])


def test_receipt_verifies_for_the_configured_judge() -> None:
    assert verify(planning()).replies(KIND_AUDIT) == (digest(f"reply-{KIND_AUDIT}-1"),)


@pytest.mark.parametrize(
    "overrides",
    [
        {"request_id": "req-other"},
        {"ledger_sha256": digest("other-ledger")},
        {"original_prompt_sha256": digest("other-prompt")},
        {"expected": ConfiguredJudgeIdentity("gemini", "gemini_live", "gemini-other")},
        {"expected": ConfiguredJudgeIdentity("claude", "claude_live", MODEL)},
    ],
)
def test_receipt_spoof_matrix_refuses_a_foreign_binding(overrides: dict[str, Any]) -> None:
    with pytest.raises(JudgeReceiptError):
        verify(planning(), **overrides)


@pytest.mark.parametrize("raw", [None, {}, "x", planning().model_dump(mode="json")])
def test_non_receipt_objects_are_refused(raw: object) -> None:
    with pytest.raises(JudgeReceiptError):
        verify(raw)


def test_subclass_of_the_receipt_is_refused() -> None:
    class Forged(JudgeExecutionReceipt):
        pass

    forged = Forged.model_validate(receipt_payload([call(KIND_NEGATION, 0), call(KIND_AUDIT, 1)]))
    with pytest.raises(JudgeReceiptError):
        verify(forged)


def test_source_must_belong_to_the_provider() -> None:
    payload = receipt_payload([call(KIND_AUDIT, 1)])
    payload["evidence_source"] = "claude_live"
    with pytest.raises(ValidationError):
        JudgeExecutionReceipt.model_validate(payload)


def test_reply_digest_lists_must_match_in_order_per_kind() -> None:
    receipt = build([call(KIND_NEGATION, 0), call(KIND_AUDIT, 1), call(KIND_AUDIT, 2)])
    swapped = {
        KIND_NEGATION: [digest(f"reply-{KIND_NEGATION}-0")],
        KIND_AUDIT: [digest(f"reply-{KIND_AUDIT}-2"), digest(f"reply-{KIND_AUDIT}-1")],
    }
    with pytest.raises(JudgeReceiptError):
        verify(receipt, reply_digests=swapped)
    swapped[KIND_AUDIT].reverse()
    assert verify(receipt, reply_digests=swapped).answered(KIND_AUDIT) == 2


def test_kind_confusion_is_refused() -> None:
    # A negation reply digest listed as an audit reply (C5) does not verify, and a kind outside
    # the vocabulary (the acceptance-time identity call is not a planning kind) cannot be built.
    receipt = build([call(KIND_NEGATION, 0)])
    with pytest.raises(JudgeReceiptError):
        verify(receipt, reply_digests={KIND_AUDIT: [digest(f"reply-{KIND_NEGATION}-0")]})
    with pytest.raises(JudgeReceiptError):
        verify(receipt, reply_digests={"made_up_kind": []})
    with pytest.raises(ValidationError):
        build([call("reference_identity", 0)])


@pytest.mark.parametrize(
    ("kinds", "valid"),
    [
        ([KIND_NEGATION, KIND_AUDIT, KIND_AUDIT], True),
        ([KIND_AUDIT, KIND_AUDIT], True),
        ([KIND_NEGATION], True),
        ([], True),
        ([KIND_AUDIT, KIND_NEGATION], False),
        # C11 fix A: the edit split re-judge is a second negation call (the evidence validator
        # binds it to the recorded repair); a third, or one after an audit, is never produced.
        ([KIND_NEGATION, KIND_NEGATION], True),
        ([KIND_NEGATION, KIND_NEGATION, KIND_AUDIT], True),
        ([KIND_NEGATION, KIND_NEGATION, KIND_NEGATION], False),
        ([KIND_NEGATION, KIND_AUDIT, KIND_NEGATION], False),
    ],
)
def test_call_sequence_grammar(kinds: list[str], valid: bool) -> None:
    calls = [call(kind, index) for index, kind in enumerate(kinds)]
    if valid:
        assert len(build(calls).calls) == len(kinds)
    else:
        with pytest.raises(ValidationError):
            build(calls)


def test_replayed_ledger_call_is_refused() -> None:
    twin = call(KIND_AUDIT, 1)
    with pytest.raises(ValidationError):
        build([twin, dict(twin)])


def test_other_version_cannot_parse_as_a_judge_receipt() -> None:
    # An ``audit-execution-v2`` placement receipt must not pass as a judge receipt (C4).
    payload = receipt_payload([call(KIND_AUDIT, 1)])
    payload["schema_version"] = "audit-execution-v2"
    # The schema version is a Literal of the receipt model: stored evidence parses through it.
    with pytest.raises(ValidationError):
        JudgeExecutionReceipt.model_validate(payload)
    good = JudgeExecutionReceipt.model_validate(receipt_payload([call(KIND_AUDIT, 1)]))
    assert good.provider_id == "gemini"
    with pytest.raises(ValidationError):
        JudgeExecutionReceipt.model_validate(["not", "a", "mapping"])
    broken = receipt_payload([call(KIND_AUDIT, 1)])
    broken["request_id"] = ""
    with pytest.raises(ValidationError):
        JudgeExecutionReceipt.model_validate(broken)


def test_extra_fields_are_refused() -> None:
    payload = receipt_payload([call(KIND_AUDIT, 1)])
    payload["prompt_text"] = "leak"
    with pytest.raises(ValidationError):
        JudgeExecutionReceipt.model_validate(payload)
    entry = call(KIND_AUDIT, 1)
    entry["error_text"] = "leak"
    with pytest.raises(ValidationError):
        build([entry])


@pytest.mark.parametrize(
    "mutation",
    [
        {"outcome": "answered", "identity_verified": False},
        {"outcome": "failed", "identity_verified": True},
        {"outcome": "failed", "response_sha256": digest("x")},
        {"outcome": "rejected", "response_sha256": None},
        {"outcome": "answered", "answering_model_id": None},
        {"outcome": "rejected", "answering_model_id": None},
    ],
)
def test_call_outcome_rules(mutation: dict[str, Any]) -> None:
    entry = call(KIND_AUDIT, 1)
    entry.update(mutation)
    with pytest.raises(ValidationError):
        JudgeCallRecord.model_validate(entry)


def test_failed_call_has_no_reply_and_no_model() -> None:
    failed = JudgeCallRecord.model_validate(call(KIND_AUDIT, 1, outcome="failed"))
    assert failed.response_sha256 is None
    assert failed.answering_model_id is None


def test_rejected_reply_is_kept_as_evidence_but_is_not_answered() -> None:
    receipt = build([call(KIND_AUDIT, 1, outcome="rejected")])
    assert receipt.replies(KIND_AUDIT) == (digest(f"reply-{KIND_AUDIT}-1"),)
    assert receipt.answered(KIND_AUDIT) == 0


def test_reply_from_another_model_is_refused() -> None:
    with pytest.raises(ValidationError):
        build([call(KIND_AUDIT, 1, model="gemini-other")])


@pytest.mark.parametrize("model", ["a\nb", "a\rb", "a\x00b"])
def test_model_identity_with_control_characters_is_refused(model: str) -> None:
    payload = receipt_payload([call(KIND_AUDIT, 1, outcome="failed")])
    payload["model_id"] = model
    with pytest.raises(ValidationError):
        JudgeExecutionReceipt.model_validate(payload)


def test_call_list_follows_the_booked_ledger_rows_not_a_source_ceiling() -> None:
    # Decision 889: the former 160-call ceiling could refuse a run the profile's references per
    # call and extra-call limit admit; the bound is the booked ledger rows, both ways.
    calls = [call(KIND_AUDIT, index) for index in range(161)]
    receipt = build(calls)
    rows = {item.call_id_sha256 for item in receipt.calls}
    replies = {KIND_AUDIT: [item["response_sha256"] for item in calls], KIND_NEGATION: []}
    assert verify(receipt, reply_digests=replies, ledger_call_hashes=rows) is receipt
    unbooked = rows - {calls[-1]["call_id_sha256"]}
    with pytest.raises(JudgeReceiptError):
        verify(receipt, reply_digests=replies, ledger_call_hashes=unbooked)


def test_ledger_row_binding_when_a_row_list_is_given() -> None:
    receipt = planning()
    rows = {item.call_id_sha256 for item in receipt.calls}
    assert verify(receipt, ledger_call_hashes=rows)
    with pytest.raises(JudgeReceiptError):
        verify(receipt, ledger_call_hashes=set(list(rows)[:1]))
    with pytest.raises(JudgeReceiptError):
        verify(receipt, ledger_call_hashes=set())


def resolved(
    provider: str, *, enabled: bool = True, stages: tuple[str, ...] = ("reference_judge",)
) -> SimpleNamespace:
    references = SimpleNamespace(judge_provider_id=provider)
    return SimpleNamespace(
        settings=SimpleNamespace(
            correction=SimpleNamespace(references=references),
            gemini_vlm=SimpleNamespace(enabled=enabled, stages=stages, model="gem-model"),
            claude=SimpleNamespace(
                enabled=enabled,
                model_id="claude-model",
                escalation=SimpleNamespace(allows=lambda role: role == "reference_judge"),
            ),
            openai_vlm=SimpleNamespace(
                model="openai-model",
                window=SimpleNamespace(role_limits={"reference_judge": 2} if enabled else {}),
            ),
        )
    )


def test_configured_identity_follows_the_profile() -> None:
    assert configured_judge_identity(resolved("local")) is None
    assert configured_judge_identity(resolved("gemini")) == ConfiguredJudgeIdentity(
        "gemini", "gemini_live", "gem-model"
    )
    assert configured_judge_identity(resolved("claude")) == ConfiguredJudgeIdentity(
        "claude", "claude_live", "claude-model"
    )
    assert configured_judge_identity(resolved("openai")) == ConfiguredJudgeIdentity(
        "openai", "openai_live", "openai-model"
    )


@pytest.mark.parametrize(
    "profile",
    [
        resolved("gemini", enabled=False),
        resolved("gemini", stages=("count",)),
        resolved("claude", enabled=False),
        resolved("openai", enabled=False),
        resolved("other"),
        SimpleNamespace(settings=SimpleNamespace(correction=SimpleNamespace(references=None))),
        SimpleNamespace(),
    ],
)
def test_configured_identity_never_falls_back(profile: object) -> None:
    with pytest.raises(JudgeReceiptError):
        configured_judge_identity(profile)


@given(kinds=st.lists(st.sampled_from([KIND_AUDIT, KIND_NEGATION]), max_size=6))
def test_property_only_planning_sequences_construct(kinds: list[str]) -> None:
    """Invariant: a receipt builds only if its kinds are a sequence the planning stage produces."""

    calls = [call(kind, index) for index, kind in enumerate(kinds)]
    # C11 fix A: at most two negation calls (the judgement, then the split re-judge), all
    # before the first audit call.
    negations = [index for index, kind in enumerate(kinds) if kind == KIND_NEGATION]
    allowed = len(negations) <= 2 and negations == list(range(len(negations)))
    try:
        build(calls)
    except ValidationError:
        assert not allowed
    else:
        assert allowed


# H7: a valid receipt re-parses to an equal value; any single binding edit is refused.
PLANNING_SEQUENCES = st.sampled_from(
    [
        [KIND_AUDIT],
        [KIND_NEGATION, KIND_AUDIT],
        [KIND_AUDIT, KIND_AUDIT, KIND_AUDIT],
        [KIND_NEGATION, KIND_AUDIT, KIND_AUDIT],
    ]
)


@given(kinds=PLANNING_SEQUENCES)
def test_property_a_valid_receipt_round_trips(kinds: list[str]) -> None:
    receipt = build([call(kind, index) for index, kind in enumerate(kinds)])

    assert JudgeExecutionReceipt.model_validate(receipt.model_dump(mode="json")) == receipt


@given(
    field=st.sampled_from(["request_id", "ledger_sha256", "original_prompt_sha256", "model_id"]),
    value=st.text(min_size=1, max_size=70),
)
def test_property_a_single_binding_edit_is_refused(field: str, value: str) -> None:
    payload = receipt_payload([call(KIND_NEGATION, 0), call(KIND_AUDIT, 1)])
    if payload[field] == value:
        return
    payload[field] = value

    with pytest.raises((JudgeReceiptError, ValidationError)):
        verify(JudgeExecutionReceipt.model_validate(payload))
