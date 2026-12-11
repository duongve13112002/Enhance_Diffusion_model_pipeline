"""Decision 941: a Claude planner failure may mix refusal categories over its attempts."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.claude_requirement_provider import planner_call_id_prefix
from scripts.r3_e2e import pm_resolution as writer
from scripts.r3_e2e import resolution_check as res
from tests.unit.test_r3_pm_claude_reply_resolution import (
    CALL_RECEIPT,
    PAYLOAD,
    PAYLOAD_FAILURE,
    RESPONSE_FAILURE,
    RESPONSE_SHA256,
    _assert_refusal,
    _facts,
    _payload_sidecar,
    _prepare,
    _scenario,
    _sidecar,
    _write,
)
from tests.unit.test_r3_pm_resolution import (
    FIX_COMMIT,
    GOOD,
    PLANNER_FILE,
    PROVIDER_FILE,
    FakeFix,
    cfg,
    judge,
    resolution_codes,
    run,
)

JSON = "json_structure"
Step = tuple[str, dict[str, Any]]


def _sequence(root: Path, steps: list[Step], *, call_suffix: str | None = None) -> tuple[Path, str]:
    """A planning abort (the r26 shape) whose attempts are ``steps``; the last one decides.

    Returns the job directory and the call id the receipt carries (the deciding attempt's own,
    or ``call_suffix`` when a test binds the wrong call).
    """

    job, call = _scenario(root, attempt={"schema_error_category": JSON})
    document = json.loads((job / "job.json").read_bytes())
    failure = document["record"]["failure_evidence"]
    template = failure["attempts"][0]
    failure["attempts"] = [
        template | {"index": index, "attempt": kind, "label": kind} | fields
        for index, (kind, fields) in enumerate(steps)
    ]
    failure["attribution"]["deciding_attempt"] = len(steps) - 1
    failure["attribution"]["attempt_sequence"] = [
        f"claude:{kind}:response_failure" for kind, _ in steps
    ]
    _write(job / "job.json", document)
    judge(job, cfg())
    fresh = sum(kind == "fresh" for kind, _ in steps)
    last = steps[-1][0]
    suffix = call_suffix if call_suffix is not None else f"{last}{fresh if last == 'fresh' else ''}"
    call["call_id"] = planner_call_id_prefix(document["job_id"]) + suffix
    _write(root / CALL_RECEIPT, call)
    return job, call["call_id"]


def _payload(**fields: Any) -> dict[str, Any]:
    return {"schema_error_category": PAYLOAD, "schema_error_codes": ["binding_kind"]} | fields


def _json(**fields: Any) -> dict[str, Any]:
    return {"schema_error_category": JSON, "schema_error_codes": []} | fields


R26: list[Step] = [("normal", _json()), ("fresh", _payload())]


def test_normal_json_then_fresh_payload_is_a_payload_failure_bound_to_the_fresh_call(
    tmp_path: Path,
) -> None:
    job, call_id = _sequence(tmp_path, R26)
    facts = _facts(job)
    assert facts.planner_failure == PAYLOAD_FAILURE
    assert facts.claude_reply_failure is not None
    assert facts.claude_reply_failure.call_id == call_id
    assert call_id.endswith(":fresh1")
    assert facts.claude_reply_failure.payload_validation is True
    assert run(tmp_path, cfg())["verdict"] == "FAIL"

    git = FakeFix(replace(GOOD, matched_paths=(PLANNER_FILE,)))
    document = _prepare(tmp_path, job, git, fix_commit=FIX_COMMIT)
    assert document["failure_code"] == PAYLOAD_FAILURE
    writer.write_resolution(job / cfg().pm_resolution.file_name, document, replace=False)
    report = run(tmp_path, cfg(), fix=git)
    assert report["verdict"] == "PASS"
    (applied,) = report["resolutions_applied"]
    assert applied["failure_code"] == PAYLOAD_FAILURE
    assert git.calls == [(FIX_COMMIT, cfg().pm_resolution.planner_fix_paths)] * 2


def test_the_mixed_sequence_is_not_lifted_by_a_provider_only_fix(tmp_path: Path) -> None:
    job, _ = _sequence(tmp_path, R26)
    _payload_sidecar(tmp_path, job)
    report = run(tmp_path, cfg(), fix=FakeFix(replace(GOOD, matched_paths=(PROVIDER_FILE,))))
    assert resolution_codes(report) == [res.CODE_FIX_PATH]


@pytest.mark.parametrize(
    ("steps", "code", "call"),
    [
        ([("normal", _payload()), ("repair", _json())], RESPONSE_FAILURE, "repair"),
        ([("normal", _json()), ("repair", _payload())], PAYLOAD_FAILURE, "repair"),
        ([("normal", _payload()), ("fresh", _payload())], PAYLOAD_FAILURE, "fresh1"),
        ([("normal", _payload()), ("fresh", _json())], RESPONSE_FAILURE, "fresh1"),
        (
            [("normal", _json()), ("repair", _json()), ("fresh", _payload())],
            PAYLOAD_FAILURE,
            "fresh1",
        ),
        (
            [
                ("normal", _payload()),
                ("repair", _json()),
                ("fresh", _json()),
                ("fresh", _payload()),
            ],
            PAYLOAD_FAILURE,
            "fresh2",
        ),
        ([("normal", _json()), ("fresh", _json()), ("fresh", _json())], RESPONSE_FAILURE, "fresh2"),
        ([("fallback", _payload())], PAYLOAD_FAILURE, "fallback"),
    ],
)
def test_every_planner_attempt_sequence_is_classified_from_the_deciding_attempt(
    tmp_path: Path, steps: list[Step], code: str, call: str
) -> None:
    job, call_id = _sequence(tmp_path, steps)
    facts = _facts(job)
    assert facts.planner_failure == code
    assert facts.claude_reply_failure is not None
    assert facts.claude_reply_failure.call_id.endswith(f":{call}")
    assert facts.claude_reply_failure.call_id == call_id
    _sidecar(tmp_path, job, failure_code=code)
    git = FakeFix(replace(GOOD, matched_paths=(PLANNER_FILE, PROVIDER_FILE)))
    assert run(tmp_path, cfg(), fix=git)["verdict"] == "PASS"


@pytest.mark.parametrize(
    "refused",
    [
        {"outcome": "provider_failure"},
        {"outcome": "rate_limited"},
        {"outcome": "safety_blocked"},
        {"outcome": "deadline_exceeded"},
        {"outcome": "schema_failure"},
        {"provider_failure_detail": "TimeoutError"},
        {"provider_failure_detail": "BadRequestError:400"},
        {"provider_id": "local"},
        {"schema_error_category": None},
        {"schema_error_category": "contract"},
        {"schema_error_category": "Json_Structure"},
        {"schema_error_category": JSON + " "},
        {"index": 5},
        {"index": True},
    ],
)
@pytest.mark.parametrize("position", [0, 1])
def test_a_refused_attempt_mixed_into_a_fresh_sequence_is_refused(
    tmp_path: Path, refused: dict[str, Any], position: int
) -> None:
    steps: list[Step] = [("normal", _json()), ("repair", _json()), ("fresh", _payload())]
    steps[position] = (steps[position][0], steps[position][1] | refused)
    job, _ = _sequence(tmp_path, steps)
    assert _facts(job).planner_failure is None
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)
    _sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@pytest.mark.parametrize(
    "deciding",
    [
        {"outcome": "provider_failure"},
        {"outcome": "rate_limited"},
        {"outcome": "deadline_exceeded"},
        {"provider_failure_detail": "TimeoutError"},
        {"provider_id": "local"},
        {"model_id": ""},
        {"response_sha256": None},
    ],
)
def test_a_fresh_deciding_attempt_that_is_not_a_reply_refusal_is_refused(
    tmp_path: Path, deciding: dict[str, Any]
) -> None:
    job, _ = _sequence(tmp_path, [("normal", _json()), ("fresh", _payload(**deciding))])
    assert _facts(job).claude_reply_failure is None
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@pytest.mark.parametrize(
    "suffix",
    ["fresh", "fresh0", "fresh2", "fresh01", "fresh1 ", "normal", "repair", ":fresh1", "Fresh1"],
)
def test_the_fresh_call_id_is_exactly_fresh_with_its_ordinal(tmp_path: Path, suffix: str) -> None:
    job, call_id = _sequence(tmp_path, R26, call_suffix=suffix)
    assert (
        call_id
        != planner_call_id_prefix(json.loads((job / "job.json").read_bytes())["job_id"]) + "fresh1"
    )
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_MISMATCH)


def test_the_second_fresh_call_is_named_fresh2_and_not_fresh1(tmp_path: Path) -> None:
    steps: list[Step] = [("normal", _json()), ("fresh", _json()), ("fresh", _payload())]
    job, _ = _sequence(tmp_path, steps, call_suffix="fresh1")
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_MISMATCH)


@pytest.mark.parametrize(
    "kinds",
    [
        ["repair"],
        ["fresh"],
        ["normal", "fresh", "repair"],
        ["normal", "repair", "repair"],
        ["fallback", "fresh"],
        ["fallback", "repair", "fresh"],
        ["normal", "reevaluation"],
        ["normal", "normal"],
    ],
)
def test_an_attempt_order_the_planner_never_issues_is_not_a_payload_failure(
    tmp_path: Path, kinds: list[str]
) -> None:
    job, _ = _sequence(tmp_path, [(kind, _payload()) for kind in kinds])
    assert _facts(job).planner_failure != PAYLOAD_FAILURE


def test_the_fresh_call_id_helper_needs_the_attempt_in_its_own_evidence(tmp_path: Path) -> None:
    job, call_id = _sequence(tmp_path, R26)
    document = json.loads((job / "job.json").read_bytes())
    failure = document["record"]["failure_evidence"]
    attempt = failure["attempts"][1]
    assert res._claude_attempt_call_id(document["job_id"], failure, attempt) == call_id
    # A copy is not the recorded attempt; a missing list or foreign index never names a call.
    assert res._claude_attempt_call_id(document["job_id"], failure, dict(attempt)) is None
    assert res._claude_attempt_call_id(document["job_id"], {}, attempt) is None
    assert res._claude_attempt_call_id(document["job_id"], failure, attempt | {"index": 0}) is None


_KINDS = ("normal", "repair", "fresh", "fallback", "reevaluation")
_CATEGORIES = (JSON, JSON, PAYLOAD, PAYLOAD, None, "contract")
_OUTCOMES = ("response_failure",) * 6 + ("provider_failure", "rate_limited", "schema_failure")
_ORDER = re.compile(r"^(normal(,repair)?(,fresh)*|fallback(,repair)?)$")


def _model(attempts: list[dict[str, Any]], job_id: str) -> tuple[str, str] | None:
    """The oracle: ``(failure code, call id)`` or ``None`` for a sequence that is not eligible."""

    last = attempts[-1]
    if last["outcome"] != "response_failure" or last["provider_failure_detail"] is not None:
        return None
    fresh = sum(item["attempt"] == "fresh" for item in attempts)
    if last["attempt"] not in ("normal", "repair", "fallback", "fresh"):
        return None
    name = last["attempt"] + (str(fresh) if last["attempt"] == "fresh" else "")
    call_id = planner_call_id_prefix(job_id) + name
    if last["schema_error_category"] == PAYLOAD:
        every = all(
            item["provider_id"] == "claude"
            and item["outcome"] == "response_failure"
            and item["provider_failure_detail"] is None
            and item["schema_error_category"] in (JSON, PAYLOAD)
            for item in attempts
        )
        ordered = _ORDER.match(",".join(item["attempt"] for item in attempts)) is not None
        return (PAYLOAD_FAILURE, call_id) if every and ordered else None
    if last["schema_error_category"] in (None, JSON):
        return RESPONSE_FAILURE, call_id
    return None


@st.composite
def _attempt_lists(draw: st.DrawFn) -> list[dict[str, Any]]:
    size = draw(st.integers(min_value=1, max_value=5))
    return [
        {
            "attempt": draw(st.sampled_from(_KINDS)),
            "index": index,
            "provider_id": "claude",
            "model_id": "claude-haiku-5-5",
            "outcome": draw(st.sampled_from(_OUTCOMES)),
            "provider_failure_detail": draw(st.sampled_from([None] * 8 + ["TimeoutError"])),
            "response_sha256": RESPONSE_SHA256,
            "schema_error_category": draw(st.sampled_from(_CATEGORIES)),
        }
        for index in range(size)
    ]


@settings(max_examples=400, deadline=None)
@given(attempts=_attempt_lists())
def test_attempt_sequence_property_matches_the_independent_model(
    attempts: list[dict[str, Any]],
) -> None:
    """Every kind x category x outcome sequence: the deciding attempt names the failure."""

    job_id = "gen-0123456789abcdef01234567"
    evidence_record = {
        "trusted": False,
        "attempts": attempts,
        "attribution": {
            "standing_ledger": None,
            "untrusted_cause": "prompt_or_system",
            "untrusted_reason": RESPONSE_FAILURE,
            "deciding_attempt": len(attempts) - 1,
            "deciding_provider": "claude",
        },
    }
    result = res._claude_reply_failure(evidence_record, evidence_record["attribution"], job_id)
    expected = _model(attempts, job_id)
    if expected is None:
        assert result is None
    else:
        assert result is not None
        assert (
            CODE_OF[result.payload_validation],
            result.call_id,
        ) == expected


CODE_OF = {True: PAYLOAD_FAILURE, False: RESPONSE_FAILURE}
