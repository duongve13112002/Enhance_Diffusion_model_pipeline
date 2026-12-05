"""T-PLANNER-OBS: every parsed planner attempt records what the reply said and where it failed.

Invariants (R-261, R-259, R-263; pre-mortem Gemini 2026-10-29, items cited as PM-n.m):
- the detail holds offsets, enums, counts and indices only: no prompt, excerpt, reply or
  parser-message text (PM-4.1 to 4.4); an unlocated excerpt keeps a length and a sha256;
- items keep the reply's own numbering before deduplication, so ``depends_on`` stays aligned
  (PM-3.4); the declared change kind and edit flag are kept as declared (PM-3.5);
- a parsed attempt without detail or a closed reason is refused at write and at the job record
  (PM-2.1, 2.2); an attempt that parsed nothing is never refused and has no detail (PM-2.3);
- nothing is cut silently: over a bound the attempt records ``truncation`` and is a domain
  failure (PM-2.6); stored attempts without the new fields still load (PM-5.1);
- digests do not move: the ledger digest ignores attempts and a repair prompt never renders the
  item index (PM-5.3, 5.4); the serialisation is deterministic and shallow (PM-6.1, 6.3).

CPU only; every provider is a scripted in-process double.
"""

from __future__ import annotations

import asyncio
import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction
import image_correction.requirement_ledger as ledger_module
from image_correction.generation_planning import planner_evidence
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    PlannerAttemptDetail,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerDetailItem,
    PlannerEvidenceIncompleteError,
    PlannerIssue,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
    require_attempt_evidence,
    resolve_planner_payload,
    unparsed_domain_reason,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerProviderKind,
    RequirementPlannerService,
    bind_merged_plan,
    render_requirement_planner_prompt,
)
from tests.unit.test_haiku_escalation import MISSING_COUNT
from tests.unit.test_requirement_planner import (
    ScriptedProvider,
    descriptor,
    invocation,
    valid_payload,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "planner_obs"
PROMPT = "A red fox with exactly two tails and no hat."
UNITS = 4


def envelope(raw: str) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def reply(*items: tuple[str, str] | tuple[str, str, dict[str, Any]], **extra: Any) -> Any:
    """A planner payload for segment 0 with (kind, excerpt[, extra fields]) items."""

    requirements = [
        {"segment": 0, "kind": item[0], "excerpt": item[1], **(item[2] if len(item) == 3 else {})}
        for item in items
    ]
    return RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "stage": "requirement_planning",
            "requirements": requirements,
            **extra,
        }
    )


def analyse(raw: str, payload: Any) -> Any:
    return analyse_planner_reply(envelope(raw), payload)


def strings_of(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [
            text for key, item in value.items() for text in (*strings_of(key), *strings_of(item))
        ]
    if isinstance(value, list | tuple):
        return [text for item in value for text in strings_of(item)]
    return []


def depth(value: Any) -> int:
    if isinstance(value, dict):
        return 1 + max((depth(item) for item in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((depth(item) for item in value), default=0)
    return 0


def test_the_import_origin_is_the_worktree() -> None:
    # The checkout under test, not an installed copy; holds in any worktree and in CI.
    root = Path(__file__).resolve().parents[2]
    assert Path(image_correction.__file__).resolve().parent == root / "src" / "image_correction"


# Items: reply order, duplicates, declared values, unlocated excerpts (PM-3.1, 3.4, 3.5, 4.3).


def test_items_keep_reply_numbering_and_flag_a_merged_duplicate() -> None:
    payload = reply(
        ("entity", "fox"),
        ("entity", "fox"),
        ("attribute", "red fox", {"depends_on": [1]}),
    )
    detail = analyse(PROMPT, payload).detail
    assert [item.index for item in detail.items] == [0, 1, 2]
    assert [item.duplicate_of for item in detail.items] == [None, 0, None]
    # The binding still points at reply item 1, which was merged into item 0 by the resolver.
    assert detail.items[2].depends_on == (1,)
    assert (detail.items[0].start, detail.items[0].end) == (
        PROMPT.index("fox"),
        PROMPT.index("fox") + 3,
    )
    assert detail.item_count == 3 and detail.truncation is None


def test_the_declared_change_kind_and_edit_flag_are_kept_as_declared() -> None:
    payload = reply(("entity", "hat"), ("negative", "no hat", {"change_kind": "object_remove"}))
    detail = analyse(PROMPT, payload).detail
    # The resolver drops this kind (a negative is not flagged as an edit); the record keeps it.
    assert detail.items[1].change_kind.value == "object_remove"
    assert detail.items[1].requested_edit is False
    flagged = reply(
        ("entity", "hat"),
        ("negative", "no hat", {"change_kind": "object_remove", "requested_edit": True}),
    )
    assert analyse(PROMPT, flagged).detail.items[1].requested_edit is True


def test_an_unlocated_excerpt_keeps_only_a_length_and_a_hash() -> None:
    payload = reply(("entity", "blue collar"), ("entity", "fox"))
    detail = analyse(PROMPT, payload).detail
    unlocated, located = detail.items
    assert (unlocated.start, unlocated.end) == (None, None)
    assert unlocated.excerpt_length == len("blue collar")
    assert len(unlocated.excerpt_sha256 or "") == 64
    assert located.excerpt_length is None and located.excerpt_sha256 is None
    dumped = json.dumps(detail.model_dump(mode="json"))
    assert "blue collar" not in dumped and "collar" not in dumped
    issue = next(item for item in detail.issues if item.code == "excerpt_not_found")
    assert issue.item == 0 and not issue.blocking


def test_the_item_model_has_no_text_field() -> None:
    assert set(PlannerDetailItem.model_fields) == {
        "index",
        "segment",
        "kind",
        "start",
        "end",
        "excerpt_length",
        "excerpt_sha256",
        "change_kind",
        "requested_edit",
        "depends_on",
        "negative_target",
        "covered_by",
        "duplicate_of",
    }
    with pytest.raises(ValidationError):
        PlannerDetailItem.model_validate(
            {"index": 0, "segment": 0, "kind": "entity", "start": 0, "end": 3, "excerpt": "fox"}
        )


# Issues and uncovered runs: codes, indices, spans (PM-1.1, 3.2, 4.1, 4.2).


def test_issues_name_the_item_the_segment_and_the_span() -> None:
    payload = reply(
        ("entity", "fox", {"atomic": True}),
        ("attribute", "red fox", {"atomic": True, "depends_on": [0], "change_kind": "attribute"}),
        ("attribute", "red fox", {"atomic": True, "depends_on": [0], "change_kind": "pose"}),
        coverage_complete=True,
    )
    analysis = analyse(PROMPT, payload)
    conflict = next(i for i in analysis.detail.issues if i.code == "binding_duplicate_conflict")
    assert conflict.blocking and conflict.item == 2 and conflict.segment == 0
    assert (conflict.start, conflict.end) == (PROMPT.index("red fox"), PROMPT.index("red fox") + 7)
    assert analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE


def test_incomplete_model_coverage_has_no_item_and_carries_the_segment_span() -> None:
    catch_all = reply(("global", PROMPT, {"atomic": True}), coverage_complete=False)
    detail = analyse(PROMPT, catch_all).detail
    issue = next(i for i in detail.issues if i.code == "segment_uncovered")
    assert issue.item is None and (issue.start, issue.end) == (0, len(PROMPT))
    assert detail.blocking_issue_count == 1


def test_missing_model_coverage_never_generates_width_based_uncovered_runs() -> None:
    payload = reply(
        ("entity", "fox", {"atomic": True}),
        ("attribute", "red fox", {"atomic": True, "depends_on": [0]}),
        coverage_complete=False,
    )
    detail = analyse(PROMPT, payload).detail
    assert detail.uncovered_count == 0 and detail.uncovered == ()
    # The legacy durable record remains readable, but no width reading is generated.
    assert set(ledger_module.PlannerDetailUncovered.model_fields) == {
        "segment",
        "start",
        "end",
        "units",
    }
    issue = next(i for i in detail.issues if i.code == "segment_uncovered")
    assert issue.blocking and issue.item is None
    assert (issue.start, issue.end) == (0, len(PROMPT))


def test_the_recorded_issues_follow_explicit_model_atomicity() -> None:
    incomplete = reply(("global", PROMPT, {"atomic": False}), coverage_complete=True)
    complete = reply(("global", PROMPT, {"atomic": True}), coverage_complete=True)
    tight = analyse_planner_reply(envelope(PROMPT), incomplete)
    loose = analyse_planner_reply(envelope(PROMPT), complete)
    issue = next(i for i in tight.detail.issues if i.code == "segment_not_atomic")
    assert issue.blocking and issue.item == 0
    assert loose.detail.issues == () and loose.detail.blocking_issue_count == 0


def test_complete_model_coverage_leaves_the_outcome_succeeded() -> None:
    tiles = reply(
        ("entity", "fox", {"atomic": True}),
        ("attribute", "red fox", {"atomic": True, "depends_on": [0]}),
        coverage_complete=True,
    )
    analysis = analyse(PROMPT, tiles)
    assert analysis.detail.blocking_issue_count == 0
    assert analysis.outcome is PlannerAttemptOutcome.SUCCEEDED
    assert analysis.detail.issues == () and analysis.detail.uncovered == ()


SECRET = "Zxqv jkwy pplm wvqz xkjq."


def test_no_three_character_prompt_substring_reaches_the_record() -> None:
    """PM checkpoint 1: scan every string value of the detail and of the job-record evidence."""

    payload = reply(
        ("entity", "Zxqv jkwy"),
        ("entity", "Zxqv jkwy"),
        ("attribute", "pplm", {"depends_on": [0]}),
        ("entity", "wholly absent text"),
        ("global", SECRET),
    )
    analysis = analyse(SECRET, payload)
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=analysis.outcome,
        response_sha256="a" * 64,
        **analysis.evidence_fields(),
    )
    texts = strings_of(attempt.detail.model_dump(mode="json"))  # type: ignore[union-attr]
    texts += strings_of(attempt.model_dump(mode="json"))
    leaked = {SECRET[i : i + 3] for i in range(len(SECRET) - 2) if SECRET[i : i + 3].strip()}
    for text in texts:
        for gram in leaked:
            assert gram.lower() not in text.lower(), (gram, text)


# Unicode: offsets are code-point indices into the prompt, whatever the normal form (PM-3.2).


@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_vietnamese_spans_slice_the_prompt_in_either_normal_form(form: str) -> None:
    raw = unicodedata.normalize(form, "Một bát phở bò nóng có hành lá.")
    bowl = unicodedata.normalize(form, "bát phở bò")
    onion = unicodedata.normalize(form, "hành lá")
    payload = reply(("entity", bowl), ("entity", onion))
    detail = analyse(raw, payload).detail
    for item, expected in zip(detail.items, (bowl, onion), strict=True):
        assert item.start is not None and item.end is not None
        assert raw[item.start : item.end] == expected
    for run in detail.uncovered:
        assert 0 <= run.start < run.end <= len(raw)


# Determinism, shape and bounds (PM-6.1, 6.3, 2.6).


def test_the_same_reply_serialises_to_the_same_bytes() -> None:
    payload = reply(("entity", "fox"), ("attribute", "red fox"), ("entity", "blue collar"))
    first = analyse(PROMPT, payload).detail.model_dump_json()
    second = analyse(PROMPT, payload).detail.model_dump_json()
    assert first == second


def test_the_detail_json_is_shallow() -> None:
    payload = reply(
        ("entity", "fox", {"atomic": True}),
        ("attribute", "red fox", {"depends_on": [0], "atomic": True}),
        coverage_complete=True,
    )
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        **analyse(PROMPT, payload).evidence_fields(),
    )
    assert depth(attempt.model_dump(mode="json")) <= 6


def test_a_maximal_detail_stays_under_the_stored_json_depth() -> None:
    count = ledger_module.MAX_LEDGER_REQUIREMENTS
    items = [
        PlannerDetailItem(
            index=i, segment=0, kind="entity", excerpt_length=3, excerpt_sha256="b" * 64
        )
        for i in range(count)
    ]
    issues = tuple(
        ledger_module.PlannerDetailIssue(
            code="excerpt_not_found", blocking=False, item=i, segment=0
        )
        for i in range(count)
    )
    detail = PlannerAttemptDetail(
        items=tuple(items),
        issues=issues,
        uncovered=(),
        item_count=count,
        issue_count=count,
        blocking_issue_count=0,
        uncovered_count=0,
    )
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        unmatched_excerpt_count=count,
        detail=detail,
    )
    assert depth(attempt.model_dump(mode="json")) <= 16 < MAX_STORED_JSON_DEPTH
    restored = validate_json_bounded(
        PlannerAttemptEvidence, attempt.model_dump_json(), max_depth=MAX_STORED_JSON_DEPTH
    )
    assert restored == attempt


def test_a_bound_overrun_is_recorded_as_truncation_and_is_a_domain_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ledger_module, "DETAIL_MAX_ISSUES", 1)
    payload = reply(("entity", "blue collar"), ("entity", "green hat"), ("entity", "fox"))
    analysis = analyse(PROMPT, payload)
    detail = analysis.detail
    assert detail.truncation is not None and detail.truncation.omitted_issues >= 1
    assert len(detail.issues) == 1 and detail.issue_count == 1 + detail.truncation.omitted_issues
    assert analysis.outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=analysis.outcome,
        **analysis.evidence_fields(),
    )
    require_attempt_evidence(attempt)
    with pytest.raises(ValidationError):
        PlannerAttemptEvidence.model_validate(
            {**attempt.model_dump(mode="json"), "outcome": "succeeded"}
        )


async def run_service(
    outputs: list[Any], *, raw: str = PROMPT, provider_class: Any = ScriptedProvider
) -> Any:
    from tests.config_factories import make_requirement_planner_service

    provider = provider_class(PlannerProviderKind.LOCAL, outputs)
    service = make_requirement_planner_service(
        qwen=provider,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        escalation=None,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    plain = invocation(raw=raw).model_copy(update={"enhanced_prompt": None})
    return await service.plan(plain)


def test_an_overrun_through_the_service_keeps_the_ledger_untrusted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ledger_module, "DETAIL_MAX_ISSUES", 1)
    over = json.dumps(
        {
            "contract_version": "5",
            "source_selectors": [],
            "coverage_complete": True,
            "stage": "requirement_planning",
            "requirements": [
                {"segment": 0, "kind": "entity", "excerpt": "blue collar", "atomic": True},
                {"segment": 0, "kind": "entity", "excerpt": "green hat", "atomic": True},
            ],
        }
    )
    result = asyncio.run(run_service([over, over]))
    attempts = result.ledger.planner_attempts
    assert attempts and attempts[0].outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
    assert attempts[0].detail is not None and attempts[0].detail.truncation is not None
    assert result.ledger.status.value != "complete"
    assert planner_evidence(result.ledger)["trusted"] is False


# The model contract (PM-2.1, 2.3, 5.1).


def attempt_of(outcome: PlannerAttemptOutcome, **fields: Any) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=outcome,
        **fields,
    )


@pytest.mark.parametrize(
    "outcome",
    [
        PlannerAttemptOutcome.SUCCEEDED,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        PlannerAttemptOutcome.DOMAIN_FAILURE,
    ],
)
def test_a_parsed_attempt_without_detail_or_reason_is_refused(
    outcome: PlannerAttemptOutcome,
) -> None:
    with pytest.raises(PlannerEvidenceIncompleteError):
        require_attempt_evidence(attempt_of(outcome))


@pytest.mark.parametrize(
    "outcome",
    [
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        PlannerAttemptOutcome.PROVIDER_FAILURE,
        PlannerAttemptOutcome.RATE_LIMITED,
        PlannerAttemptOutcome.SAFETY_BLOCKED,
        PlannerAttemptOutcome.DEADLINE_EXCEEDED,
    ],
)
def test_an_attempt_that_parsed_nothing_is_never_refused_and_has_no_detail(
    outcome: PlannerAttemptOutcome,
) -> None:
    attempt = attempt_of(outcome)
    require_attempt_evidence(attempt)
    dumped = attempt.model_dump(mode="json")
    assert "detail" not in dumped and "no_detail_reason" not in dumped
    with pytest.raises(ValidationError):
        attempt_of(outcome, **analyse(PROMPT, reply(("entity", "fox"))).evidence_fields())


def test_a_reason_stands_in_for_detail_only_where_it_fits() -> None:
    require_attempt_evidence(
        attempt_of(PlannerAttemptOutcome.SUCCEEDED, no_detail_reason="no_plan_requested")
    )
    require_attempt_evidence(
        attempt_of(PlannerAttemptOutcome.DOMAIN_FAILURE, no_detail_reason="identity_mismatch")
    )
    with pytest.raises(ValidationError):
        attempt_of(PlannerAttemptOutcome.SUCCEEDED, no_detail_reason="identity_mismatch")
    with pytest.raises(ValidationError):
        attempt_of(PlannerAttemptOutcome.SCHEMA_FAILURE, no_detail_reason="no_plan_requested")
    assert unparsed_domain_reason(PlannerAttemptOutcome.RATE_LIMITED) is None
    assert unparsed_domain_reason(PlannerAttemptOutcome.DOMAIN_FAILURE) == "provider_reported"


def test_the_outcome_and_the_counters_must_agree_with_the_detail() -> None:
    blocking = analyse(PROMPT, reply(("global", PROMPT)))
    clean = analyse(PROMPT, reply(("entity", "fox", {"atomic": True}), coverage_complete=True))
    with pytest.raises(ValidationError):
        attempt_of(PlannerAttemptOutcome.SUCCEEDED, **blocking.evidence_fields())
    with pytest.raises(ValidationError):
        attempt_of(PlannerAttemptOutcome.INCOMPLETE_COVERAGE, **clean.evidence_fields())
    fields = blocking.evidence_fields()
    with pytest.raises(ValidationError):
        attempt_of(
            PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
            **{**fields, "unmatched_excerpt_count": 3},
        )


def test_a_detail_with_inconsistent_counts_or_a_text_field_is_refused() -> None:
    good = analyse(PROMPT, reply(("entity", "blue collar"))).detail.model_dump(mode="json")
    PlannerAttemptDetail.model_validate(good)
    with pytest.raises(ValidationError):
        PlannerAttemptDetail.model_validate({**good, "issue_count": good["issue_count"] + 1})
    with pytest.raises(ValidationError):
        PlannerAttemptDetail.model_validate({**good, "note": "text"})
    wrong_flag = json.loads(json.dumps(good))
    next(issue for issue in wrong_flag["issues"] if issue["code"] == "excerpt_not_found")[
        "blocking"
    ] = True
    with pytest.raises(ValidationError):
        PlannerAttemptDetail.model_validate(wrong_flag)


def test_stored_attempts_without_the_new_fields_still_load_and_keep_their_bytes() -> None:
    stored = json.loads((FIXTURES / "pre_detail_attempts.json").read_text(encoding="utf-8"))
    assert stored["planner_attempts"]
    for record in stored["planner_attempts"]:
        restored = PlannerAttemptEvidence.model_validate(record)
        assert restored.detail is None and restored.no_detail_reason is None
        assert restored.model_dump(mode="json") == record
    ledger = RequirementLedger.model_validate(stored["ledger"])
    assert ledger.model_dump(mode="json") == stored["ledger"]


def test_old_attempts_are_not_a_job_record_fixture_error() -> None:
    """A legacy parsed attempt is refused at the record, not silently reported as clean."""

    stored = json.loads((FIXTURES / "pre_detail_attempts.json").read_text(encoding="utf-8"))
    ledger = RequirementLedger.model_validate(stored["ledger"])
    assert any(
        a.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE for a in ledger.planner_attempts
    )
    with pytest.raises(PlannerEvidenceIncompleteError):
        planner_evidence(ledger)


# The job record (PM-2.1, 2.5).


def test_a_service_attempt_carries_its_detail_into_the_job_record() -> None:
    result = asyncio.run(
        run_service([valid_payload(complete=False), valid_payload(complete=False)])
    )
    record = planner_evidence(result.ledger)
    first = record["attempts"][0]
    assert (first["index"], first["label"], first["outcome"]) == (0, "first", "incomplete_coverage")
    codes = [item["code"] for item in first["detail"]["issues"]]
    assert "segment_not_atomic" in codes
    assert first["detail"]["blocking_issue_count"] == first["detail"]["issue_count"] - codes.count(
        "words_uncovered"
    ) - codes.count("excerpt_not_found")
    assert [item["label"] for item in record["attempts"]] == ["first", "repair"]


def test_the_record_refuses_a_parsed_attempt_that_lost_its_detail() -> None:
    result = asyncio.run(
        run_service([valid_payload(complete=False), valid_payload(complete=False)])
    )
    stripped = result.ledger.planner_attempts[0].model_copy(update={"detail": None})
    broken = result.ledger.model_copy(
        update={"planner_attempts": (stripped, *result.ledger.planner_attempts[1:])}
    )
    with pytest.raises(PlannerEvidenceIncompleteError):
        planner_evidence(broken)


def test_a_domain_failure_after_parsing_still_records_its_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.requirement_planner as planner_module

    def refuse(**_: Any) -> Any:
        raise ValueError("synthetic ledger refusal")

    monkeypatch.setattr(planner_module, "ledger_from_planner_payload", refuse)
    result = asyncio.run(run_service([valid_payload(), valid_payload()]))
    parsed = [
        a
        for a in result.ledger.planner_attempts
        if a.outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
    ]
    assert parsed and all(a.detail is not None for a in parsed)
    sent = json.loads(valid_payload())
    assert planner_evidence(result.ledger)["attempts"][0]["detail"]["item_count"] == len(
        sent["requirements"]
    )


def test_an_identity_mismatch_is_a_domain_failure_with_a_closed_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.requirement_planner import PlannerProviderCompletion

    class Mismatched(ScriptedProvider):
        async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
            real = await super().complete(**kwargs)
            return real.model_copy(update={"model_id": "someone-else"})

    # A provider that is not Qwen-like (a Claude or Gemini member) reports a domain failure.
    monkeypatch.setattr(RequirementPlannerService, "_is_qwen_like", lambda self, provider: False)
    result = asyncio.run(run_service([valid_payload(), valid_payload()], provider_class=Mismatched))
    first = result.ledger.planner_attempts[0]
    assert first.outcome is PlannerAttemptOutcome.DOMAIN_FAILURE
    assert first.detail is None and first.no_detail_reason == "identity_mismatch"
    assert planner_evidence(result.ledger)["attempts"][0]["no_detail_reason"] == "identity_mismatch"


def test_a_provider_refusal_records_its_code_and_no_detail() -> None:
    from image_correction.requirement_ledger import PlannerEscalationFailureCode

    failure = PlannerProviderError(
        PlannerAttemptOutcome.RATE_LIMITED,
        escalation_failure_code=PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
    )
    result = asyncio.run(run_service([failure]))
    record = planner_evidence(result.ledger)["attempts"][0]
    assert record["outcome"] == "rate_limited" and "detail" not in record
    assert record["escalation_failure_code"] == "budget_exhausted"


# Digest pins (PM-3.3, 5.3, 5.4).


def test_the_ledger_digest_ignores_the_attempts_and_their_detail() -> None:
    result = asyncio.run(run_service([MISSING_COUNT, MISSING_COUNT]))
    ledger = result.ledger
    bare = [
        a.model_copy(update={"detail": None, "no_detail_reason": None})
        for a in ledger.planner_attempts
    ]
    reduced = RequirementLedger.model_validate(
        {**ledger.model_dump(mode="python", exclude={"planner_attempts"}), "planner_attempts": ()}
    )
    assert any(a.detail is not None for a in ledger.planner_attempts)
    assert ledger.sha256 == reduced.sha256 and bare


def test_the_planner_issue_keeps_its_three_positional_fields() -> None:
    issue = PlannerIssue("segment_invalid", 0, "text")
    assert (issue.code, issue.segment, issue.detail, issue.item) == (
        "segment_invalid",
        0,
        "text",
        None,
    )
    assert PlannerIssue("binding_unbound", 1, "x", 4).item == 4


def test_the_repair_prompt_renders_the_item_index_and_its_excerpt() -> None:
    # Defect 4 (decision 533): the repair feedback names the reply item, with its excerpt read
    # from the previous reply; without a readable previous reply it names the index alone.
    blocking = PlannerIssue("binding_fan_out", 0, "fixed sentence", 1)
    plain = PlannerIssue("binding_fan_out", 0, "fixed sentence")
    previous = json.dumps({"requirements": [{"excerpt": "fox"}, {"excerpt": "red hat"}]})
    common: dict[str, Any] = {
        "attempt": PlannerAttemptKind.REPAIR,
        "schema_error_codes": (),
        "include_source_image": False,
    }
    with_item = render_requirement_planner_prompt(
        invocation(), feedback=(blocking,), previous_content=previous, **common
    )
    without = render_requirement_planner_prompt(
        invocation(), feedback=(plain,), previous_content=previous, **common
    )
    unreadable = render_requirement_planner_prompt(
        invocation(), feedback=(blocking,), previous_content="{}", **common
    )
    assert "item 1 ('red hat')" in with_item.user_text
    assert "item 1" not in without.user_text
    assert "item 1" in unreadable.user_text
    assert "('red hat')" not in unreadable.user_text


def test_merged_binding_records_the_same_detail_as_the_standalone_path() -> None:
    payload = reply(("entity", "fox"), ("global", PROMPT))
    binding = bind_merged_plan(
        edit_instruction=False,
        order_check=None,
        original=envelope(PROMPT),
        enhanced=None,
        payload=payload,
        extraction_method=ledger_module.ExtractionMethod.LOCAL,
        descriptor=descriptor(PlannerProviderKind.LOCAL),
        attempt=PlannerAttemptKind.NORMAL,
        response_sha256="c" * 64,
        previous_attempts=(),
    )
    standalone = analyse(PROMPT, payload)
    assert binding.attempt.detail == standalone.detail
    assert binding.attempt.outcome is standalone.outcome


# Property: the detail is a faithful, bounded projection of the resolver's issues (PM-3.x, 6.3).

WORDS = [
    "fox",
    "red fox",
    "two tails",
    "exactly two tails",
    "no hat",
    "hat",
    "A red fox",
    "tails and",
    "ghost",
]
KINDS = ["entity", "attribute", "count", "negative", "global", "relation", "identity"]


@settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(st.tuples(st.sampled_from(KINDS), st.sampled_from(WORDS)), min_size=1, max_size=8),
)
def test_property_the_detail_projects_the_resolver_issues(items: list[tuple[str, str]]) -> None:
    payload = reply(*items)
    analysis = analyse(PROMPT, payload)
    _bound, issues = resolve_planner_payload(envelope(PROMPT), payload)
    detail = analysis.detail
    assert sorted(i.code for i in detail.issues) == sorted(i.code for i in issues)
    assert detail.blocking_issue_count == sum(i.blocking for i in issues)
    assert [i.index for i in detail.items] == list(range(len(items)))
    for item in detail.items:
        if item.start is not None:
            assert PROMPT[item.start : item.end] == items[item.index][1]
    for issue in detail.issues:
        assert issue.blocking == (issue.code in BLOCKING_PLANNER_ISSUES)
        if issue.start is not None and issue.end is not None:
            assert 0 <= issue.start < issue.end <= len(PROMPT)
    assert analysis.detail == analyse(PROMPT, payload).detail
    assert PlannerAttemptDetail.model_validate(detail.model_dump(mode="json")) == detail
