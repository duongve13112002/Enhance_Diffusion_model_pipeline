"""The per-requirement verdicts a generation job record keeps (R-261, R-267; decision 575).

Labelled doubles only; nothing is live inference.

Fail-closed invariants: a record row carries ids, never requirement text; the verdict word of a
row follows the verifier status, except that a COUNT row no route attested is ``unknown``; texts
are cut at a code point and fitted to the two ``admission.verdict_*`` profile values without ever
dropping an id, a verdict or a verifier status from a displayed list. When its skeleton cannot
fit, the list is unavailable. A verdict without a verifier report says
``available: false`` and has no ``rows`` key (never an empty list).
"""

from __future__ import annotations

import dataclasses
import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_count_routes import _verdict as count_verdict

from image_correction.audit_plan import RequirementStatus
from image_correction.generation_acceptance import (
    COUNT_ROUTE_NONE,
    COUNT_ROUTE_NOT_ATTESTED,
    COUNT_ROUTE_UNQUALIFIED,
    CandidateVerdict,
    judge_candidate,
)
from image_correction.generation_pipeline import GenerationSubmission
from image_correction.generation_requirement_verdicts import (
    cut_text,
    requirement_verdict_record,
)
from image_correction.verification_contracts import NewIssue, NewIssueSeverity
from image_correction.visual_verifier import GenerationVerificationReport
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    PROMPT_TAGS,
    ScriptedTransport,
    generation_candidate,
    make_report,
    observation_reply,
    tags_ledger,
)
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    make_service,
    pipeline_settings,
)

ACTOR = "actor-1"
OTHER = "actor-2"
REASON_CHARS = 1_024
ROWS_BYTES = 131_072

PROMPT, LEDGER = tags_ledger()
CANDIDATE = generation_candidate()
BASE_REPORT = make_report(LEDGER, CANDIDATE, original_prompt=PROMPT)
BASE_VERDICT = judge_candidate(
    job_id=JOB_ID, candidate=CANDIDATE, ledger=LEDGER, report=BASE_REPORT
)
REQUIREMENT_TEXTS = tuple(item.text for item in LEDGER.requirements)
CARRIERS = LEDGER.negative_carrier_ids()


def _report(
    evidence: list[str] | None = None,
    statuses: list[RequirementStatus] | None = None,
    issues: list[str] | None = None,
) -> GenerationVerificationReport:
    """The base report with other check texts, statuses and new issues (copies are unchecked)."""

    checks = list(BASE_REPORT.payload.checks)
    for index, check in enumerate(checks):
        update: dict[str, Any] = {}
        if evidence is not None:
            update["evidence"] = evidence[index]
        if statuses is not None:
            update["status"] = statuses[index]
        checks[index] = check.model_copy(update=update)
    new_issues = tuple(
        NewIssue.model_construct(
            description=text,
            affected_requirement_ids=(checks[0].requirement_id,),
            severity=NewIssueSeverity.NONBLOCKING,
        )
        for text in (issues or [])
    )
    payload = BASE_REPORT.payload.model_copy(
        update={"checks": tuple(checks), "new_issues": new_issues}
    )
    return BASE_REPORT.model_copy(update={"payload": payload})


def _verdict_with(report: GenerationVerificationReport) -> CandidateVerdict:
    """The verdict of a report with other texts; statuses and counts stay those of the base."""

    return dataclasses.replace(BASE_VERDICT, verification=report)


def _judged(report: GenerationVerificationReport | None) -> CandidateVerdict:
    """The verdict the real judge gives a report (the counts follow the report's statuses)."""

    return judge_candidate(job_id=JOB_ID, candidate=CANDIDATE, ledger=LEDGER, report=report)


def _record(
    verdict: CandidateVerdict, chars: int = REASON_CHARS, size: int = ROWS_BYTES
) -> dict[str, Any]:
    return requirement_verdict_record(verdict, reason_characters=chars, rows_bytes=size) or {}


def _stored_size(value: object) -> int:
    """The bytes the job store writes for ``value``."""

    return len(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


# --- the status mapping ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "word"),
    [
        (RequirementStatus.SATISFIED, "met"),
        (RequirementStatus.VIOLATED, "not_met"),
        (RequirementStatus.UNVERIFIABLE, "unknown"),
        (RequirementStatus.NOT_APPLICABLE, "not_applicable"),
    ],
)
def test_each_verifier_status_has_its_own_verdict_word(
    status: RequirementStatus, word: str
) -> None:
    count = len(BASE_REPORT.payload.checks)
    record = _record(_judged(_report(statuses=[status] * count)))
    assert record["available"] is True
    assert [row["verdict"] for row in record["rows"]] == [word] * count
    assert {row["verifier_status"] for row in record["rows"]} == {status.value}
    assert all(row["reason_codes"] == [] for row in record["rows"])


def test_a_row_carries_the_id_and_the_verifier_text_and_nothing_of_the_requirement() -> None:
    record = _record(BASE_VERDICT)
    assert [row["requirement_id"] for row in record["rows"]] == [
        item.id for item in LEDGER.requirements if item.id not in CARRIERS
    ]
    assert set(record["rows"][0]) == {
        "requirement_id",
        "verdict",
        "verifier_status",
        "reason",
        "reason_truncated",
        "reason_codes",
    }
    assert record["rows"][0]["reason"] == BASE_REPORT.payload.checks[0].evidence
    assert record["candidate_index"] == BASE_VERDICT.candidate_index
    assert record["candidate_sha256"] == BASE_VERDICT.candidate_sha256
    dumped = json.dumps(record)
    for text in REQUIREMENT_TEXTS:
        assert text not in dumped
    assert "new_issues_omitted" not in record


def test_a_verdict_without_a_report_is_unavailable_and_has_no_rows_key() -> None:
    verdict = _judged(None)
    assert verdict.verification is None
    assert _record(verdict) == {
        "candidate_index": verdict.candidate_index,
        "candidate_sha256": verdict.candidate_sha256,
        "available": False,
    }
    record = _record(verdict)
    assert "rows" not in record and "new_issues" not in record


def test_a_report_with_no_new_issues_has_an_empty_list_not_a_missing_one() -> None:
    record = _record(BASE_VERDICT)
    assert record["new_issues"] == []
    assert record.get("rows")


def test_a_new_issue_keeps_its_text_severity_and_affected_ids() -> None:
    first = BASE_REPORT.payload.checks[0].requirement_id
    record = _record(_verdict_with(_report(issues=["Merged legs.", "Soft edge."])))
    assert record["new_issues"] == [
        {
            "description": "Merged legs.",
            "description_truncated": False,
            "severity": "nonblocking",
            "affected_requirement_ids": [first],
        },
        {
            "description": "Soft edge.",
            "description_truncated": False,
            "severity": "nonblocking",
            "affected_requirement_ids": [first],
        },
    ]


# --- a COUNT row nobody attested ---------------------------------------------------------------


def test_an_unattested_count_row_is_unknown_and_keeps_the_verifier_status() -> None:
    verdict, report = count_verdict(None)
    assert verdict.count_unattested == 1 and len(verdict.count_unattested_ids) == 1
    record = _record(dataclasses.replace(verdict, verification=report))
    by_id = {row["requirement_id"]: row for row in record["rows"]}
    held = by_id[verdict.count_unattested_ids[0]]
    assert held["verdict"] == "unknown" and held["verifier_status"] == "satisfied"
    codes = {COUNT_ROUTE_NOT_ATTESTED, COUNT_ROUTE_NONE, COUNT_ROUTE_UNQUALIFIED}
    assert held["reason_codes"] and set(held["reason_codes"]) <= codes
    assert set(held["reason_codes"]) == codes & set(verdict.reason_codes)
    for requirement_id, row in by_id.items():
        if requirement_id != held["requirement_id"]:
            assert row["reason_codes"] == []
            assert row["verdict"] == "met"


# --- the cut and the fit ------------------------------------------------------------------------


def test_cut_text_cuts_at_a_code_point_and_says_so() -> None:
    assert cut_text("abc", 3) == ("abc", False)
    assert cut_text("abcd", 3) == ("abc", True)
    assert cut_text("", 1) == ("", False)
    astral = "\U0001f600" * 5
    assert cut_text(astral, 2) == ("\U0001f600" * 2, True)
    assert cut_text("ạ" * 4, 4) == ("ạ" * 4, False)


@pytest.mark.parametrize(
    "text",
    [
        "\U0001f600" * 40,
        "é" * 40,
        "a\ud800b" * 20,
        "\udfff" * 40,
        "àạ Việt 中文 عربي" * 8,
        "‮" + "x" * 40,
    ],
)
@pytest.mark.parametrize("limit", [1, 2, 3, 7, 40])
def test_unicode_reasons_are_cut_by_code_point_and_stay_storable(text: str, limit: int) -> None:
    evidence = [text] * len(BASE_REPORT.payload.checks)
    record = _record(_verdict_with(_report(evidence=evidence, issues=[text])), chars=limit)
    # The job store writes ASCII-escaped JSON; it must round-trip every code point it kept.
    stored = json.dumps(record, sort_keys=True, allow_nan=False)
    assert json.loads(stored) == record
    for row in record["rows"]:
        assert len(row["reason"]) <= limit and text.startswith(row["reason"])
        assert row["reason_truncated"] is (len(text) > limit)
    issue = record["new_issues"][0]
    assert len(issue["description"]) <= limit and text.startswith(issue["description"])
    assert issue["description_truncated"] is (len(text) > limit)
    if not any("\ud800" <= char <= "\udfff" for char in text):
        assert unicodedata.normalize("NFC", "".join(row["reason"] for row in record["rows"]))


def _long_report(
    reasons: int = 4, length: int = 600, issues: int = 3
) -> GenerationVerificationReport:
    evidence = [chr(ord("a") + index) * length for index in range(reasons)]
    return _report(evidence=evidence, issues=[chr(ord("w") + i) * length for i in range(issues)])


def test_a_generous_bound_changes_nothing() -> None:
    verdict = _verdict_with(_long_report())
    whole = _record(verdict, chars=10_000, size=10_000_000)
    assert all(row["reason_truncated"] is False for row in whole["rows"])
    assert _record(verdict, chars=10_000, size=_stored_size(whole)) == whole


def test_the_fit_blanks_the_new_issues_before_any_reason_and_the_last_row_first() -> None:
    verdict = _verdict_with(_long_report())
    whole = _record(verdict, chars=10_000, size=10_000_000)
    size = _stored_size(whole)
    # One byte short: the last issue loses its text, nothing else changes.
    one = _record(verdict, chars=10_000, size=size - 1)
    assert one["new_issues"][-1]["description"] == ""
    assert one["new_issues"][-1]["description_truncated"] is True
    assert one["new_issues"][0]["description"] == whole["new_issues"][0]["description"]
    assert one["rows"] == whole["rows"]
    assert _stored_size(one) <= size - 1
    # A bound equal to what that result needs gives the very same result (no further blanking).
    assert _record(verdict, chars=10_000, size=_stored_size(one)) == one
    # Room for the first row's reason only: every issue and the later reasons are blank.
    for budget in range(size, 0, -97):
        fitted = _record(verdict, chars=10_000, size=budget)
        if fitted:
            assert _stored_size(fitted) <= budget
        if not fitted.get("available"):
            continue
        blanks = [row["reason"] == "" for row in fitted["rows"]]
        # A blanked reason is never followed by a kept one.
        assert blanks == sorted(blanks)
        if any(blanks):
            assert all(item["description"] == "" for item in fitted["new_issues"]) or (
                fitted.get("new_issues_omitted", 0) > 0
            )
        assert [row["requirement_id"] for row in fitted["rows"]] == [
            row["requirement_id"] for row in whole["rows"]
        ]
        assert [row["verdict"] for row in fitted["rows"]] == [
            row["verdict"] for row in whole["rows"]
        ]
        assert [row["verifier_status"] for row in fitted["rows"]] == [
            row["verifier_status"] for row in whole["rows"]
        ]
        for row, original in zip(fitted["rows"], whole["rows"], strict=True):
            assert row["reason_truncated"] is (row["reason"] != original["reason"])


def test_issues_are_dropped_and_counted_only_when_blanking_is_not_enough() -> None:
    verdict = _verdict_with(_long_report(issues=5))
    assert _record(verdict, chars=1, size=1) == {}
    omitted = _record(verdict, chars=1, size=200)
    assert omitted["available"] is False and omitted["omitted"] == "rows_limit"
    assert "rows" not in omitted and _stored_size(omitted) <= 200
    for size in range(650, 1_600):
        record = _record(verdict, chars=1, size=size)
        if record.get("new_issues_omitted"):
            assert len(record["new_issues"]) + record["new_issues_omitted"] == 5
            assert len(record["rows"]) == len(BASE_REPORT.payload.checks)
            return
    pytest.fail("no budget retained the rows while dropping issues")


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "3", None])
def test_a_bad_bound_is_refused(bad: Any) -> None:
    with pytest.raises(ValueError, match="reason_characters"):
        requirement_verdict_record(BASE_VERDICT, reason_characters=bad, rows_bytes=10)
    with pytest.raises(ValueError, match="rows_bytes"):
        requirement_verdict_record(BASE_VERDICT, reason_characters=10, rows_bytes=bad)


_ANY_TEXT = st.text(st.characters(exclude_categories=()), max_size=120)


@given(
    evidence=st.lists(_ANY_TEXT, min_size=4, max_size=4),
    issues=st.lists(_ANY_TEXT, max_size=4),
    chars=st.integers(min_value=1, max_value=130),
    size=st.integers(min_value=1, max_value=6_000),
)
def test_the_truncation_invariant_holds_for_any_text_and_bound(
    evidence: list[str], issues: list[str], chars: int, size: int
) -> None:
    verdict = _verdict_with(_report(evidence=evidence, issues=issues))
    record = _record(verdict, chars=chars, size=size)
    assert json.loads(json.dumps(record, allow_nan=False)) == record
    if not record:
        assert size < 150
        return
    assert _stored_size(record) <= size
    if not record["available"]:
        assert record["omitted"] == "rows_limit" and "rows" not in record
        return
    rows = record["rows"]
    # Ids, verdicts and verifier statuses are never dropped or reordered.
    assert [row["requirement_id"] for row in rows] == [
        check.requirement_id for check in BASE_REPORT.payload.checks
    ]
    assert {row["verdict"] for row in rows} == {"met"}
    for row, text in zip(rows, evidence, strict=True):
        assert len(row["reason"]) <= chars and text.startswith(row["reason"])
        assert row["reason_truncated"] is (row["reason"] != text)
    kept = record["new_issues"]
    assert len(kept) + record.get("new_issues_omitted", 0) == len(issues)
    for issue, text in zip(kept, issues, strict=False):
        assert len(issue["description"]) <= chars and text.startswith(issue["description"])
        assert issue["description_truncated"] is (issue["description"] != text)


# --- the service: the record, the hold and the owner ----------------------------------------------


def _settings(**admission: int) -> Any:
    settings = pipeline_settings()
    return settings.model_copy(
        update={"admission": settings.admission.model_copy(update=admission)}
    )


async def _run(
    service: Any, stages: ScriptedStages, *, key: str = "k1", actor: str = ACTOR, n: int = 1
) -> Any:
    job, created = await service.submit(
        actor_id=actor, idempotency_key=key, submission=GenerationSubmission(PROMPT_TAGS, n=n)
    )
    assert created
    await service.wait_idle()
    return await service.get(actor, job.job_id)


def _stored_bytes(root: Path) -> bytes:
    return b"".join(path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file())


@pytest.mark.asyncio
async def test_the_record_holds_the_selected_candidates_rows(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await _run(service, stages)
    record = job.record["requirement_verdicts"]
    assert record["available"] is True
    assert record["candidate_index"] == job.record["result"]["selected_candidate"]
    assert [row["requirement_id"] for row in record["rows"]] == [
        item.id for item in LEDGER.requirements if item.id not in CARRIERS
    ]
    assert {row["verdict"] for row in record["rows"]} == {"met"}
    assert record["new_issues"] == []
    await service.aclose()


@pytest.mark.asyncio
async def test_the_rows_follow_the_selection_of_several_candidates(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await _run(service, stages, n=3)
    record = job.record["requirement_verdicts"]
    assert record["candidate_index"] == job.record["result"]["selected_candidate"]
    assert record["available"] is True
    await service.aclose()


@pytest.mark.asyncio
async def test_a_job_that_never_reached_acceptance_has_no_field_at_all(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)

    async def fail(_context: Any, _call: Any) -> None:
        raise RuntimeError("generator down")

    stages.on_generate = fail
    job = await _run(service, stages)
    assert "requirement_verdicts" not in job.record
    assert "requirement_verdicts" not in json.dumps(job.record)
    await service.aclose()


@pytest.mark.asyncio
async def test_the_verifier_text_is_stored_as_given_but_the_requirement_text_never(
    tmp_path: Path,
) -> None:
    marker = "ZQX-verifier-reason-4417"
    stages = ScriptedStages(pipeline_settings())
    stages.transport = ScriptedTransport(
        per_call=lambda call: observation_reply(call).replace("The image shows it", marker)
    )
    service, stages, _ = make_service(tmp_path, stages)
    job = await _run(service, stages)
    rows = job.record["requirement_verdicts"]["rows"]
    assert all(marker in row["reason"] for row in rows)
    blob = _stored_bytes(tmp_path)
    assert marker.encode() in blob
    dumped = json.dumps(job.record)
    for text in REQUIREMENT_TEXTS:
        assert text not in dumped
        assert text.encode() not in blob
    await service.aclose()


@pytest.mark.asyncio
async def test_the_profile_values_bound_the_stored_reasons(tmp_path: Path) -> None:
    long_reason = "r" * 300
    stages = ScriptedStages(pipeline_settings())
    stages.transport = ScriptedTransport(
        per_call=lambda call: observation_reply(call).replace("The image shows it", long_reason)
    )
    settings = _settings(verdict_reason_characters=7)
    service, stages, _ = make_service(tmp_path, stages, settings=settings)
    job = await _run(service, stages)
    for row in job.record["requirement_verdicts"]["rows"]:
        assert len(row["reason"]) <= 7 and row["reason_truncated"] is True
    await service.aclose()

    # A tiny byte value omits only the display block, preserving the pass.
    other = ScriptedStages(pipeline_settings())
    other.transport = ScriptedTransport(
        per_call=lambda call: observation_reply(call).replace("The image shows it", long_reason)
    )
    small = _settings(verdict_rows_bytes=1)
    service, other, _ = make_service(tmp_path / "small", other, settings=small)
    job = await _run(service, other)
    assert "requirement_verdicts" not in job.record
    assert job.state.value == "completed" and job.record["result"]["passed"] is True
    await service.aclose()


@pytest.mark.asyncio
async def test_the_requirement_list_is_held_for_the_owner_only(tmp_path: Path) -> None:
    service, stages, _ = make_service(tmp_path)
    job = await _run(service, stages)
    seen, texts = await service.prompt_text_view(ACTOR, job.job_id)
    assert seen.job_id == job.job_id and texts is not None
    assert texts.requirements == tuple(
        (r.id, r.kind.value, r.text, r.id in CARRIERS) for r in LEDGER.requirements
    )
    assert [text for _, _, text, folded in texts.requirements if folded] == ["spoon"]
    assert "requirements" not in repr(texts) and "brown mane" not in repr(texts)
    # Another actor gets the not-found of an unknown job and learns nothing of the list.
    with pytest.raises(Exception) as foreign:
        await service.prompt_text_view(OTHER, job.job_id)
    assert getattr(foreign.value, "status", None) == 404
    assert "brown mane" not in str(foreign.value)
    # A second owner with the same prompt holds a list of their own.
    mine = await _run(service, stages, key="k1", actor=OTHER)
    _, theirs = await service.prompt_text_view(OTHER, mine.job_id)
    assert theirs is not None and theirs.requirements == texts.requirements
    with pytest.raises(Exception) as crossed:
        await service.prompt_text_view(ACTOR, mine.job_id)
    assert getattr(crossed.value, "status", None) == 404
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restart_has_no_list_but_keeps_the_rows(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path)
    job = await _run(service, stages)
    rows = job.record["requirement_verdicts"]
    await service.aclose()
    restarted, _, _ = make_service(tmp_path, store=store)
    seen, texts = await restarted.prompt_text_view(ACTOR, job.job_id)
    assert texts is None
    assert seen.record["requirement_verdicts"] == rows
    await restarted.aclose()


@pytest.mark.asyncio
async def test_no_hold_means_no_list_and_the_same_rows(tmp_path: Path) -> None:
    settings = _settings(prompt_text_hold_entries=0, prompt_text_hold_bytes=0)
    service, stages, _ = make_service(tmp_path, settings=settings)
    job = await _run(service, stages)
    _, texts = await service.prompt_text_view(ACTOR, job.job_id)
    assert texts is None
    assert job.record["requirement_verdicts"]["available"] is True
    await service.aclose()
