"""R3-A3 Qwen reference audit and identity judgement (D10, D12; ATK-FAIL-03/06, ATK-ID-09).

The judge is a labelled ``ScriptedJudge`` double; no Qwen server is called.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from auto_reference_doubles import ScriptedJudge, inline_png

from image_correction.auto_reference_audit import (
    AUTO_REFERENCE_AUDIT_TEMPLATE_SHA256,
    AUTO_REFERENCE_IDENTITY_TEMPLATE_SHA256,
    JudgedItem,
    qwen_inline_judge,
    run_identity_judgement,
    run_reference_audit,
)

SOURCE = inline_png("SOURCE", "source-1", 1)
CANDIDATE = inline_png("CANDIDATE", "candidate-1", 2)


def _items(count: int) -> tuple[JudgedItem, ...]:
    return tuple(
        JudgedItem(
            keyword_id=f"K{index}",
            description=f"object {index}",
            reference=inline_png(f"REFERENCE K{index}", f"autoref-k{index}", 10 + index),
        )
        for index in range(1, count + 1)
    )


def _audit(  # type: ignore[no-untyped-def]
    judge: ScriptedJudge, items: tuple[JudgedItem, ...], **kwargs: Any
):
    values: dict[str, Any] = {
        "source": SOURCE,
        "items": items,
        "max_references_per_call": 2,
        "max_extra_calls": 1,
        "owner_run_id": "job-1.auto-reference-audit",
    }
    values.update(kwargs)
    return run_reference_audit(judge, **values)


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
        {"keyword_id": "K1", "description": "object 1"},
        {"keyword_id": "K2", "description": "object 2"},
    ]
    verdicts = call["schema"]["properties"]["verdicts"]
    assert verdicts["items"]["properties"]["keyword_id"]["enum"] == ["K1", "K2"]
    assert verdicts["items"]["properties"]["verdict"]["enum"] == ["matches", "mismatch", "absent"]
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


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps({"verdicts": [{"keyword_id": "K1", "verdict": "matches"}] * 2}),
        json.dumps({"verdicts": [{"keyword_id": "K9", "verdict": "matches"}]}),
        json.dumps({"verdicts": [{"keyword_id": "K1", "verdict": "probably"}]}),
        json.dumps({"verdicts": [{"keyword_id": "K1", "verdict": "matches", "why": "x"}]}),
        json.dumps({"verdicts": [], "extra": 1}),
        json.dumps([{"keyword_id": "K1", "verdict": "matches"}]),
        '{"verdicts": [{"keyword_id": "K1", "verdict": "matches"}], "verdicts": []}',
        '{"verdicts": [{"keyword_id": "K1", "verdict": "matches", "x": NaN}]}',
        json.dumps({"verdicts": [{"keyword_id": "K1", "verdict": "matches"}]}) + " " * 70_000,
        json.dumps({"verdicts": [{"keyword_id": "K1", "verdict": "matches"}] * 3}),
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
            return SimpleNamespace(content='{"verdicts": []}', sha256="a" * 64)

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
        _items(3),  # type: ignore[arg-type]
        max_references_per_call=2,
        max_extra_calls=1,
    )
    assert events == ["lease", "call:audit:3", "release", "lease", "call:audit:2", "release"]
    assert run.response_sha256s == ("a" * 64, "a" * 64)
    assert set(run.verdicts.values()) == {"unsupported"}
