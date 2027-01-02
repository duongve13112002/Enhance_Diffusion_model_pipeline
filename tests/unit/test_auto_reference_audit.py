"""R3-A3 Qwen reference audit and identity judgement (D10, D12; ATK-FAIL-03/06, ATK-ID-09).

The judge is a labelled ``ScriptedJudge`` double; no Qwen server is called.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_audit import (
    AUTO_REFERENCE_AUDIT_TEMPLATE_SHA256,
    AUTO_REFERENCE_IDENTITY_TEMPLATE_SHA256,
    STORE_REFERENCE_IDENTITY_TEMPLATE_ID,
    STORE_REFERENCE_IDENTITY_TEMPLATE_SHA256,
    JudgeCallable,
    JudgedItem,
    JudgementRun,
    JudgeReply,
    JudgeReplyError,
    identity_template_id,
    inline_judgement,
    qwen_inline_judge,
    run_identity_judgement,
    run_reference_audit,
)
from image_correction.auto_references import aggregate_reference_audit
from image_correction.qwen_client import OwnedRawResponse, QwenClientError
from tests.unit.auto_reference_doubles import ScriptedJudge, inline_png

SOURCE = inline_png("SOURCE", "source-1", 1)
CANDIDATE = inline_png("CANDIDATE", "candidate-1", 2)


def test_multiple_references_need_every_bounded_audit_reply_t2() -> None:
    items = (
        JudgedItem("K1", "red hat", inline_png("REFERENCE K1", "ref-1", 10), ("red",)),
        JudgedItem(
            "K1_reference_2",
            "red hat",
            inline_png("REFERENCE K1_reference_2", "ref-2", 20),
            ("red",),
        ),
    )
    owners = {item.keyword_id: "K1" for item in items}
    capped = ScriptedJudge(default="matches")
    run = _audit(capped, items, max_references_per_call=1, max_extra_calls=0)
    assert len(capped.calls) == 1
    assert aggregate_reference_audit(run, owners)["K1"] == ("unsupported", "unknown")
    qualified = ScriptedJudge(default="matches")
    run = _audit(qualified, items, max_references_per_call=1, max_extra_calls=1)
    assert len(qualified.calls) == 2
    assert aggregate_reference_audit(run, owners)["K1"] == ("matches", "consistent")
    contradictory = ScriptedJudge(default="matches", consistency={"K1_reference_2": "contradicts"})
    run = _audit(contradictory, items)
    assert aggregate_reference_audit(run, owners)["K1"] == ("matches", "contradicts")


@pytest.mark.parametrize(("limit", "expected_calls"), [(0, 1), (1, 2), (4, 5), (None, 5)])
def test_none_is_an_unlimited_split_budget_that_still_counts_every_call(
    limit: int | None, expected_calls: int
) -> None:
    judge = ScriptedJudge(default="matches")
    run = _audit(judge, _items(5), max_references_per_call=1, max_extra_calls=limit)
    assert len(judge.calls) == run.attempted_calls == expected_calls


def test_failed_attempts_still_consume_split_budget() -> None:
    judge = ScriptedJudge(fail=True)
    run = _audit(judge, _items(3), max_references_per_call=1, max_extra_calls=1)
    assert len(judge.calls) == run.attempted_calls == 2
    assert run.calls == 0 and run.replies == ()
    assert set(run.verdicts.values()) == {"unsupported"}


def _items(count: int) -> tuple[JudgedItem, ...]:
    return tuple(
        JudgedItem(
            keyword_id=f"K{index}",
            description=f"object {index}",
            reference=inline_png(f"REFERENCE K{index}", f"autoref-k{index}", 10 + index),
        )
        for index in range(1, count + 1)
    )


def _audit(judge: JudgeCallable, items: tuple[JudgedItem, ...], **kwargs: Any) -> JudgementRun:
    values: dict[str, Any] = {
        "source": SOURCE,
        "items": items,
        "max_references_per_call": 2,
        "max_extra_calls": 1,
        "owner_run_id": "job-1.auto-reference-audit",
    }
    values.update(kwargs)
    return run_reference_audit(judge, **values)


_VALID_ENTRY = '{"keyword_id": "K1", "reference_consistency": "consistent", "verdict": "matches"}'


def _entry(**changes: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "keyword_id": "K1",
        "reference_consistency": "consistent",
        "verdict": "matches",
    }
    value.update(changes)
    return value


def test_one_call_carries_the_source_then_labelled_references_in_order() -> None:
    judge = ScriptedJudge(verdicts={"K1": "matches", "K2": "mismatch"})
    run = _audit(judge, _items(2))
    assert dict(run.verdicts) == {"K1": "matches", "K2": "mismatch"}
    assert run.calls == 1 and run.template_sha256 == AUTO_REFERENCE_AUDIT_TEMPLATE_SHA256
    call = judge.calls[0]
    assert [image.label for image in call["images"]] == ["SOURCE", "REFERENCE K1", "REFERENCE K2"]
    assert call["payload"]["images"] == [
        {"position": 1, "label": "SOURCE"},
        {"position": 2, "label": "REFERENCE", "keyword_id": "K1"},
        {"position": 3, "label": "REFERENCE", "keyword_id": "K2"},
    ]
    assert call["payload"]["keywords"] == [
        {"keyword_id": "K1", "description": "object 1", "stated_attributes": []},
        {"keyword_id": "K2", "description": "object 2", "stated_attributes": []},
    ]
    verdicts = call["schema"]["properties"]["verdicts"]
    assert verdicts["items"]["properties"]["keyword_id"]["enum"] == ["K1", "K2"]
    assert verdicts["items"]["properties"]["verdict"]["enum"] == ["matches", "mismatch", "absent"]
    assert verdicts["items"]["required"] == ["keyword_id", "reference_consistency", "verdict"]
    assert verdicts["items"]["properties"]["reference_consistency"]["enum"] == [
        "consistent",
        "contradicts",
        "unknown",
    ]
    assert call["owner_run_id"] == "job-1.auto-reference-audit"
    # Keyword text is data in the JSON payload, never in the code-owned system text.
    assert "object 1" not in call["system_text"]


def test_over_capacity_splits_within_extra_calls_else_unsupported_fail_06() -> None:
    judge = ScriptedJudge(default="absent")
    run = _audit(judge, _items(5), max_references_per_call=2, max_extra_calls=1)
    assert len(judge.calls) == 2
    assert [len(call["images"]) for call in judge.calls] == [3, 3]
    assert dict(run.verdicts) == {
        "K1": "absent",
        "K2": "absent",
        "K3": "absent",
        "K4": "absent",
        "K5": "unsupported",
    }
    none_extra = _audit(
        ScriptedJudge(default="matches"), _items(3), max_references_per_call=1, max_extra_calls=0
    )
    assert dict(none_extra.verdicts) == {"K1": "matches", "K2": "unsupported", "K3": "unsupported"}


def test_an_omitted_keyword_is_never_a_pass_fail_03() -> None:
    run = _audit(ScriptedJudge(verdicts={"K1": "matches"}), _items(2))
    assert dict(run.verdicts) == {"K1": "matches", "K2": "unsupported"}
    identity = run_identity_judgement(
        ScriptedJudge(verdicts={"K1": "match"}),
        candidate=CANDIDATE,
        items=_items(2),
        max_references_per_call=2,
        max_extra_calls=0,
        owner_run_id="job-1.identity",
    )
    assert dict(identity.verdicts) == {"K1": "match", "K2": "unknown"}
    assert identity.template_sha256 == AUTO_REFERENCE_IDENTITY_TEMPLATE_SHA256


@given(st.lists(st.booleans(), min_size=1, max_size=5))
def test_identity_uses_the_recorded_reference_origin_without_reordering_batches(
    store_references: list[bool],
) -> None:
    items = tuple(
        replace(item, store_reference=from_store)
        for item, from_store in zip(_items(len(store_references)), store_references, strict=True)
    )
    judge = ScriptedJudge(default="mismatch")
    run = run_identity_judgement(
        judge,
        candidate=CANDIDATE,
        items=items,
        max_references_per_call=2,
        max_extra_calls=1,
        owner_run_id="job-1.identity",
    )
    assert run.template_sha256 == (
        STORE_REFERENCE_IDENTITY_TEMPLATE_SHA256
        if any(store_references)
        else AUTO_REFERENCE_IDENTITY_TEMPLATE_SHA256
    )
    keywords = [row for call in judge.calls for row in call["payload"]["keywords"]]
    assert [row["keyword_id"] for row in keywords] == [item.keyword_id for item in items[:4]]
    assert tuple(image for call in judge.calls for image in call["images"][1:]) == tuple(
        item.reference for item in items[:4]
    )
    if any(store_references):
        assert [row["store_reference"] for row in keywords] == store_references[:4]
        assert all(
            identity_template_id(call["system_text"]) == STORE_REFERENCE_IDENTITY_TEMPLATE_ID
            and "same kind of item as the reference image with every stated attribute"
            in call["system_text"]
            for call in judge.calls
        )
    else:
        assert all("store_reference" not in row for row in keywords)
    assert all(
        "identity, design and distinguishing details" in call["system_text"] for call in judge.calls
    )
    assert list(run.verdicts.values()) == ["mismatch"] * len(items[:4]) + ["unknown"] * len(
        items[4:]
    )


def test_identity_template_digest_pins() -> None:
    assert AUTO_REFERENCE_IDENTITY_TEMPLATE_SHA256 == (
        "9dcbd5517525c0e58a27442fa74678102aa240aba74846eb283090e7e9dfd3b6"
    )
    assert STORE_REFERENCE_IDENTITY_TEMPLATE_SHA256 == (
        "1f48556a2ccfa2b058e47fcfb6b8e04f30920899f493ef15aa1c58356fd58428"
    )


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps({"verdicts": [_entry()] * 2}),
        json.dumps({"verdicts": [_entry(keyword_id="K9")]}),
        json.dumps({"verdicts": [_entry(verdict="probably")]}),
        json.dumps({"verdicts": [_entry(why="x")]}),
        json.dumps({"verdicts": [], "extra": 1}),
        json.dumps([_entry()]),
        '{"verdicts": [' + _VALID_ENTRY + '], "verdicts": []}',
        '{"verdicts": [{"keyword_id": "K1", "reference_consistency": "consistent", '
        '"verdict": "matches", "x": NaN}]}',
        json.dumps({"verdicts": [_entry()]}) + " " * 70_000,
        json.dumps({"verdicts": [_entry()] * 3}),
        json.dumps({"verdicts": [{"keyword_id": "K1", "verdict": "matches"}]}),
        json.dumps({"verdicts": [_entry(reference_consistency="maybe")]}),
        json.dumps({"verdicts": [_entry(reference_consistency=None)]}),
    ],
    ids=[
        "not-json",
        "repeated-keyword",
        "unknown-keyword",
        "unknown-verdict",
        "extra-item-key",
        "extra-top-key",
        "top-level-array",
        "duplicate-json-key",
        "non-finite",
        "oversized",
        "more-items-than-keywords",
        "missing-consistency",
        "unknown-consistency",
        "null-consistency",
    ],
)
def test_an_invalid_response_invalidates_the_whole_call(raw: str) -> None:
    run = _audit(ScriptedJudge(raw=raw), _items(2))
    assert dict(run.verdicts) == {"K1": "unsupported", "K2": "unsupported"}
    # The call happened, so its response digest is still recorded.
    assert run.response_sha256s == (hashlib.sha256(raw.encode()).hexdigest(),)


def test_a_failed_call_records_no_digest_and_leaves_its_group_unjudged() -> None:
    run = _audit(ScriptedJudge(fail=True), _items(3), max_references_per_call=2, max_extra_calls=1)
    assert set(run.verdicts.values()) == {"unsupported"} and run.calls == 0

    class BadDigest(ScriptedJudge):
        def __call__(self, **kwargs: Any) -> tuple[str, str]:
            content, _ = super().__call__(**kwargs)
            return content, "short"

    run = _audit(BadDigest(default="matches"), _items(1))
    assert dict(run.verdicts) == {"K1": "unsupported"} and run.calls == 0


def test_no_call_without_capacity_time_or_items() -> None:
    judge = ScriptedJudge(default="matches")
    assert dict(_audit(judge, _items(2), max_references_per_call=0).verdicts) == {
        "K1": "unsupported",
        "K2": "unsupported",
    }
    assert dict(_audit(judge, _items(2), remaining_seconds=lambda: 0.0).verdicts) == {
        "K1": "unsupported",
        "K2": "unsupported",
    }
    assert dict(_audit(judge, ()).verdicts) == {}
    assert judge.calls == []


def test_invalid_arguments_are_programming_errors() -> None:
    judge = ScriptedJudge(default="matches")
    with pytest.raises(ValueError, match="non-negative"):
        _audit(judge, _items(1), max_references_per_call=-1)
    with pytest.raises(ValueError, match="non-negative"):
        _audit(judge, _items(1), max_extra_calls=True)
    with pytest.raises(ValueError, match="judged once"):
        _audit(judge, (*_items(1), *_items(1)))


def test_qwen_inline_judge_leases_one_client_per_call_with_its_stage() -> None:
    events: list[str] = []

    class Client:
        def request_inline_completion(self, **kwargs: Any) -> SimpleNamespace:
            events.append(f"call:{kwargs['stage']}:{len(kwargs['images'])}")
            return SimpleNamespace(content=EMPTY, sha256=EMPTY_SHA)

    @contextmanager
    def lease():  # type: ignore[no-untyped-def]
        events.append("lease")
        try:
            yield Client()
        finally:
            events.append("release")

    judge = qwen_inline_judge(lease, stage="audit")
    run = _audit(
        judge,
        _items(3),
        max_references_per_call=2,
        max_extra_calls=1,
    )
    assert events == ["lease", "call:audit:3", "release", "lease", "call:audit:2", "release"]
    assert run.response_sha256s == (EMPTY_SHA, EMPTY_SHA)
    assert set(run.verdicts.values()) == {"unsupported"}


EMPTY = '{"verdicts": []}'
EMPTY_SHA = hashlib.sha256(EMPTY.encode()).hexdigest()


def test_consistency_is_parsed_per_keyword_and_stated_attributes_travel_as_data_t2() -> None:
    items = (
        JudgedItem(
            keyword_id="K1",
            description="hat",
            reference=inline_png("REFERENCE K1", "autoref-k1", 11),
            stated_attributes=("red", "rank: sergeant"),
        ),
        *_items(2)[1:],
    )
    judge = ScriptedJudge(
        default="matches",
        consistency={"K1": "contradicts"},
        default_consistency="unknown",
    )
    run = _audit(judge, items)
    assert dict(run.verdicts) == {"K1": "matches", "K2": "matches"}
    assert dict(run.consistency) == {"K1": "contradicts", "K2": "unknown"}
    payload = judge.calls[0]["payload"]["keywords"]
    assert payload[0]["stated_attributes"] == ["red", "rank: sergeant"]
    # Stated attributes are user data: never inside the code-owned system text.
    assert "sergeant" not in judge.calls[0]["system_text"]
    identity = run_identity_judgement(
        ScriptedJudge(default="match", consistency={"K2": "contradicts"}),
        candidate=CANDIDATE,
        items=items,
        max_references_per_call=2,
        max_extra_calls=0,
        owner_run_id="job-1.identity",
    )
    assert dict(identity.consistency) == {"K1": "consistent", "K2": "contradicts"}


def test_an_unjudged_or_invalid_keyword_has_unknown_consistency() -> None:
    run = _audit(ScriptedJudge(verdicts={"K1": "matches"}), _items(2))
    assert dict(run.consistency) == {"K1": "consistent", "K2": "unknown"}
    invalid = _audit(ScriptedJudge(raw="not json"), _items(2))
    assert dict(invalid.consistency) == {"K1": "unknown", "K2": "unknown"}


def test_a_reply_received_before_a_failure_is_kept_and_the_call_stays_unjudged_t9() -> None:
    judge = ScriptedJudge(default="matches", reply_error=True)
    run = _audit(judge, _items(2))
    assert dict(run.verdicts) == {"K1": "unsupported", "K2": "unsupported"}
    assert run.calls == 1 and len(run.replies) == 1
    reply = run.replies[0]
    assert hashlib.sha256(reply.content.encode()).hexdigest() == reply.sha256
    # A reply whose digest does not bind its text is dropped, never stored.

    def forged(**_kwargs: Any) -> tuple[str, str]:
        raise JudgeReplyError("response_validation_failed", (JudgeReply("0" * 64, "x"),))

    assert _audit(forged, _items(1)).replies == ()
    assert "content=<redacted>" in repr(reply)


def _raw(content: str) -> OwnedRawResponse:
    return OwnedRawResponse(
        owner_run_id="job-1",
        stage="reference_audit",
        content=content,
        sha256=hashlib.sha256(content.encode()).hexdigest(),
        utf8_bytes=len(content.encode()),
        response_id=None,
        model="test-model",
        finish_reason="length",
    )


def test_inline_judgement_keeps_the_replies_a_client_failure_carried_t9() -> None:
    released: list[bool] = []

    def failing(raw_responses: tuple[Any, ...]) -> Any:
        class Client:
            def request_inline_completion(self, **_kwargs: Any) -> Any:
                raise QwenClientError(
                    "response_truncated", "truncated", raw_responses=raw_responses
                )

        @contextmanager
        def lease():  # type: ignore[no-untyped-def]
            try:
                yield Client()
            finally:
                released.append(True)

        return lease

    arguments: dict[str, Any] = {
        "stage": "reference_audit",
        "system_text": "s",
        "user_text": "{}",
        "images": (),
        "owner_run_id": "job-1",
        "response_schema": {},
    }
    with pytest.raises(JudgeReplyError) as caught:
        inline_judgement(failing((_raw(EMPTY), "not-a-response")), **arguments)
    assert caught.value.code == "response_truncated"
    assert [item.sha256 for item in caught.value.replies] == [EMPTY_SHA]
    # Without a received reply the original transport error propagates unchanged.
    with pytest.raises(QwenClientError) as plain:
        inline_judgement(failing(()), **arguments)
    assert not isinstance(plain.value, JudgeReplyError)
    assert released == [True, True]
