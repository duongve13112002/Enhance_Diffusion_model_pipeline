"""C11 fix round 4 (Codex x-c11r5 F1-F3, M2): stored evidence replays only when its identity
is bound (R-261).

Labelled doubles only (the real stage, replay and job store run; the split and negation
services are scripted). Every table below lists the forms the Step 0 probe measured; a forgery
must be refused, never replayed and never raise anything but the replay's refusal.

* F1: each identity field of each call record (call number, model, provider, owner, request,
  reply, code, ledger, kind) and each stored reply (duplicates, request-less copies, relabels).
  Plain edits are refused by the evidence's record digest; edits with the digest recomputed
  (a forger who also rewrites the evidence) are refused by the field checks themselves.
* F2: the record format comes only from the job field the store wrote at creation.
* F3: text that is not UTF-8 (a lone surrogate) in a judge reply is a recorded refusal.
"""

from __future__ import annotations

import dataclasses
import hashlib
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from image_correction.auto_reference_artifacts import StoredReply, StoredReplyError
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_VERSION,
    AutoExcludedRequirement,
    AutoReferenceEvidence,
    cap_reasons_for,
)
from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import (
    NegationJudgeError,
    NegationJudgeReply,
    run_negation_judgement,
)
from tests.unit import test_correction_negation_judgement as negation_doubles
from tests.unit.test_c11_call_records import AFFIRMED, _case
from tests.unit.test_c11_split_replay import CAT_DOG, CAT_DOG_SPLIT, _replay, records, split_run
from tests.unit.test_correction_jobs import create_job, store

CASES = ("equal", "distinct", "budget", "timeout", "rejudge_failed")


def _digest(calls: Any) -> str:
    # The round-4 record digest, computed here so the before/after run needs no new import.
    lines = sorted(hashlib.sha256(item.encode()).hexdigest() for item in calls)
    return hashlib.sha256("\n".join(lines).encode("ascii")).hexdigest()


def _redigest(document: dict[str, Any], calls: Any) -> dict[str, Any]:
    repair = {**document["mixed_span_repair"], "call_records_sha256": _digest(calls)}
    return {**document, "mixed_span_repair": repair}


def _outcome(
    document: dict[str, Any], prompt: str, ledger: Any, stored: Any, fmt: str = "call-v1"
) -> str:
    try:
        evidence = AutoReferenceEvidence.model_validate(document)
    except ValueError:
        return "refused"
    try:
        _replay(fmt)(evidence, prompt=prompt, ledger=ledger, replies=stored)
    except ValueError:
        return "refused"
    return "accepted"


def _field_edits(item: Any) -> dict[str, dict[str, Any]]:
    """One edit per identity field of one call record (the Step 0 probe forms and siblings)."""

    edits: dict[str, dict[str, Any]] = {
        "ledger_other": {"ledger_sha256": "2" * 64},
        "code_other": {"code": "split_not_affirmed" if item.code is None else None},
    }
    if item.call is not None:
        edits["call_plus_1"] = {"call": item.call + 1}
        edits["call_max"] = {"call": 1_000_000}
        edits["request_other"] = {"request_sha256": "3" * 64}
    if item.reply_sha256 is not None:
        edits["reply_other"] = {"reply_sha256": "4" * 64}
        edits["model_other"] = {"model_id": "other-model"}
        if item.kind == "rejudge":
            edits["model_none"] = {"model_id": None}
            edits["reply_dropped"] = {"reply_sha256": None, "model_id": None}
        else:
            edits["provider_other"] = {"provider_id": "other-provider"}
    if item.kind == "split":
        edits["owner_other"] = {"owner": "req_not_disputed"}
    elif item.request_sha256 is not None:
        edits["unsent"] = {"call": None, "request_sha256": None, "reply_sha256": None}
        edits["unsent"]["model_id"] = None
    return edits


def _forms(result: Any) -> dict[str, tuple[Any, ...] | str]:
    calls = list(result.calls)
    forms: dict[str, tuple[Any, ...] | str] = {}
    for index, item in enumerate(calls):
        for name, update in _field_edits(item).items():
            try:
                edited = dataclasses.replace(item, **update)
            except StoredReplyError:
                forms[f"{item.kind}{index}.{name}"] = "refused_at_construction"
                continue
            forms[f"{item.kind}{index}.{name}"] = (*calls[:index], edited, *calls[index + 1 :])
    return forms


@pytest.mark.parametrize("case", CASES)
def test_f1_every_call_record_identity_field_is_bound(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    result, ledger, prompt = _case(project_tmp, monkeypatch, case)
    document = result.evidence.model_dump(mode="json")
    assert _outcome(document, prompt, ledger, records(result)) == "accepted"
    accepted: list[str] = []
    for name, calls in _forms(result).items():
        if isinstance(calls, str):
            continue
        stored = (*result.replies, *calls)
        if _outcome(document, prompt, ledger, stored) != "refused":
            accepted.append(f"{name}:plain")
        redigested = _outcome(_redigest(document, calls), prompt, ledger, stored)
        # A failed re-judge naming another model is a recorded refusal either way: with the
        # digest rewritten too it can only replay as that same refusal (no verdict, no keyword).
        tolerated = case == "rejudge_failed" and name.endswith("model_other")
        if redigested != "refused" and not tolerated:
            accepted.append(f"{name}:redigested")
    assert accepted == []


@pytest.mark.parametrize("case", ["rejudge_failed", "equal"])
def test_m2_a_rejudge_record_that_drops_its_reply_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """M2 (round 3 "equivalent", disproved): evidence and stored reply keep the re-judge reply
    while its record claims none; refused even when the evidence digest is rewritten."""

    result, ledger, prompt = _case(project_tmp, monkeypatch, case)
    document = result.evidence.model_dump(mode="json")
    calls = list(result.calls)
    [index] = [n for n, item in enumerate(calls) if item.kind == "rejudge"]
    assert calls[index].reply_sha256 is not None
    calls[index] = dataclasses.replace(calls[index], reply_sha256=None, model_id=None)
    stored = (*result.replies, *calls)
    assert _outcome(_redigest(document, calls), prompt, ledger, stored) == "refused"


@pytest.mark.parametrize("case", CASES)
def test_f1_every_stored_reply_is_consumed_once(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    result, ledger, prompt = _case(project_tmp, monkeypatch, case)
    document = result.evidence.model_dump(mode="json")
    rows: dict[str, tuple[Any, ...]] = {}
    for index, reply in enumerate(result.replies):
        if reply.stage == "reference_audit":
            continue  # another stage and replay (Q4 residual)
        rows[f"duplicate_{index}"] = (*records(result), reply)
        rows[f"dropped_{index}"] = (
            *result.replies[:index],
            *result.replies[index + 1 :],
            *result.calls,
        )
        if reply.request_sha256 is not None and reply.owner is None:
            copy = StoredReply(stage=reply.stage, sha256=reply.sha256, content=reply.content)
            rows[f"request_less_copy_{index}"] = (*records(result), copy)
        if reply.stage == "negation_judgement" and reply.request_sha256 is None:
            relabel = dataclasses.replace(reply, request_sha256="5" * 64)
            rows[f"first_relabelled_{index}"] = (
                *result.replies[:index],
                relabel,
                *result.replies[index + 1 :],
                *result.calls,
            )
    accepted = [
        name
        for name, stored in rows.items()
        if _outcome(document, prompt, ledger, stored) != "refused"
    ]
    assert rows and accepted == []


def _downgraded(document: dict[str, Any], ledger: Any) -> dict[str, Any]:
    """Codex F2 (R2a): the split repair stripped and every disputed parent left excluded."""

    excluded = [
        AutoExcludedRequirement(requirement_id=item.id, reason="negated")
        for item in ledger.requirements
    ]
    return {
        **document,
        "schema_version": AUTO_REFERENCE_EVIDENCE_VERSION,
        "keywords": [],
        "excluded": [item.model_dump(mode="json") for item in excluded],
        "plan_synthesis": None,
        "cap_reasons": list(cap_reasons_for((), retrieval_failure=None, excluded=excluded)),
        "bundle_id": None,
        "bundle_sha256": None,
        "threshold_set_digest": None,
        "request_sha256": None,
        "audit_calls": 0,
        "audit_response_sha256s": [],
        "audit_template_sha256": None,
        "model_text_reading": None,
        "mixed_span_repair": None,
    }


def test_f2_the_record_format_comes_only_from_the_job_field(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, ledger, prompt = _case(project_tmp, monkeypatch, "equal")
    document = result.evidence.model_dump(mode="json")
    genuine = records(result)
    assert _outcome(document, prompt, ledger, genuine) == "accepted"
    # No field (a row written without it) or an unknown value: refused, never read as legacy.
    for fmt in (None, "", "call-v2", "LEGACY"):
        outcome = _outcome(document, prompt, ledger, genuine, fmt)  # type: ignore[arg-type]
        assert outcome == "refused"
    downgraded = _downgraded(document, ledger)
    AutoReferenceEvidence.model_validate(downgraded)  # shape-valid: only the replay refuses it
    split_only = tuple(item for item in result.replies if item.stage == "requirement_split_span")
    rows = {
        "records_dropped_replies_kept": tuple(result.replies),
        "records_kept": genuine,
        "only_split_replies_kept": (
            *(r for r in result.replies if r.stage != "requirement_split_span"),
            *split_only,
        ),
        "only_call_bound_rejudge_kept": tuple(
            r for r in result.replies if r.stage != "requirement_split_span"
        ),
    }
    accepted = [
        name
        for name, stored in rows.items()
        if _outcome(downgraded, prompt, ledger, stored) != "refused"
    ]
    assert accepted == []
    # Records dropped with the v2 evidence kept: refused under both formats.
    assert _outcome(document, prompt, ledger, tuple(result.replies)) == "refused"
    assert _outcome(document, prompt, ledger, tuple(result.replies), "legacy") == "refused"


def test_f2_an_old_stored_job_is_stamped_legacy_once_and_still_reads(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project_tmp / "store"
    root.mkdir()
    job_store = store(root)
    old = create_job(job_store, "job-old")
    assert job_store.get_job(old.job_id).auto_reference_records == "call-v1"
    # Simulate a database written by the previous binary: the column did not exist.
    with sqlite3.connect(root / "jobs.sqlite3") as connection:
        connection.execute("ALTER TABLE correction_jobs DROP COLUMN auto_reference_records")
    connection.close()
    reopened = store(root)
    assert reopened.get_job(old.job_id).auto_reference_records == "legacy"
    new = create_job(reopened, "job-new")
    assert reopened.get_job(new.job_id).auto_reference_records == "call-v1"
    # Opening again stamps nothing more: a row later written without the field stays NULL.
    with sqlite3.connect(root / "jobs.sqlite3") as connection:
        connection.execute(
            "UPDATE correction_jobs SET auto_reference_records = NULL WHERE job_id = 'job-new'"
        )
    connection.close()
    again = store(root)
    assert again.get_job(old.job_id).auto_reference_records == "legacy"
    assert again.get_job(new.job_id).auto_reference_records is None
    # A round-3 job (call records, evidence without the record digest) reads under ``legacy``;
    # the same bytes under the current format are refused (the digest is required).
    result, ledger, prompt = _case(project_tmp / "run", monkeypatch, "equal")
    document = result.evidence.model_dump(mode="json")
    round3 = {
        **document,
        "mixed_span_repair": {
            key: value
            for key, value in document["mixed_span_repair"].items()
            if key != "call_records_sha256"
        },
    }
    fmt = again.get_job(old.job_id).auto_reference_records
    assert _outcome(round3, prompt, ledger, records(result), fmt) == "accepted"
    assert _outcome(round3, prompt, ledger, records(result)) == "refused"
    nothing = again.get_job(new.job_id).auto_reference_records
    assert _outcome(document, prompt, ledger, records(result), nothing) == "refused"


def _judge(value: Any) -> Any:
    def judge(**_: Any) -> Any:
        if isinstance(value, BaseException):
            raise value
        return value

    return judge


GOOD = "{}"
GOOD_SHA = hashlib.sha256(GOOD.encode()).hexdigest()


@pytest.mark.parametrize(
    ("name", "value", "failure", "kept"),
    [
        (
            "model_high_surrogate",
            NegationJudgeReply(GOOD, GOOD_SHA, "m\ud800"),
            "vlm_reply_unbound",
            0,
        ),
        (
            "model_low_surrogate",
            NegationJudgeReply(GOOD, GOOD_SHA, "m\udfff"),
            "vlm_reply_unbound",
            0,
        ),
        ("content_surrogate", NegationJudgeReply("\ud800", "0" * 64, "m"), "vlm_reply_unbound", 0),
        (
            "error_content_surrogate",
            NegationJudgeError("timeout", (NegationJudgeReply("\ud800", "0" * 64, "m"),)),
            "vlm_timeout",
            0,
        ),
        (
            "error_model_surrogate",
            NegationJudgeError("timeout", (NegationJudgeReply(GOOD, GOOD_SHA, "m\udc80"),)),
            "vlm_timeout",
            0,
        ),
    ],
)
def test_f3_unencodable_judge_text_is_a_recorded_refusal(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: Any,
    failure: str,
    kept: int,
) -> None:
    _, ledger, prompt = _case(project_tmp, monkeypatch, "equal")
    question = NegationQuestion(
        requirement_id=ledger.requirements[0].id, text="cat", excerpts=("cat",)
    )
    run = run_negation_judgement(
        _judge(value),
        questions=(question,),
        request_text=prompt,
        ledger=ledger,
        timeout_seconds=1.0,
        owner_run_id="round4",
    )
    assert (run.failure, len(run.replies), run.verdicts) == (failure, kept, None), name


def _rejudge_reply(monkeypatch: pytest.MonkeyPatch, **update: Any) -> None:
    """The negation double answers the re-judge (its second call) with ``update`` applied."""

    original = negation_doubles.NegationDouble.__call__

    def call(self: Any, **kwargs: Any) -> Any:
        reply = original(self, **kwargs)
        if len(self.calls) < 2:
            return reply
        return dataclasses.replace(reply, **update)

    monkeypatch.setattr(negation_doubles.NegationDouble, "__call__", call)


@pytest.mark.parametrize(
    "update",
    [
        {"model": "another-model"},
        {"model": "m\ud800"},
        {"content": "\ud800", "sha256": "0" * 64},
    ],
    ids=["other_model", "surrogate_model", "surrogate_content"],
)
def test_f3_q2_a_bad_rejudge_reply_records_split_rejudge_failed_and_replays(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, update: dict[str, Any]
) -> None:
    _rejudge_reply(monkeypatch, **update)
    result, ledger, prompt, _ = split_run(
        project_tmp,
        monkeypatch,
        lines=(CAT_DOG,),
        items=CAT_DOG_SPLIT,
        rejudge=AFFIRMED,
        answered=((1, "cat"), (2, "dog")),
    )
    [outcome] = result.evidence.mixed_span_repair.outcomes
    assert outcome.code == "split_rejudge_failed"
    assert not any(item.ledger_requirement_id for item in result.evidence.keywords)
    document = result.evidence.model_dump(mode="json")
    assert _outcome(document, prompt, ledger, records(result)) == "accepted"
    [record] = [item for item in result.calls if item.kind == "rejudge"]
    assert record.code == "split_rejudge_failed"
    if "model" in update and update["model"] == "another-model":
        # The observed model is recorded; relabelling it as answered is refused.
        assert record.model_id == "another-model"
        answered = dataclasses.replace(record, code=None)
        calls = tuple(answered if item is record else item for item in result.calls)
        assert _outcome(_redigest(document, calls), prompt, ledger, (*result.replies, *calls)) == (
            "refused"
        )


def _judge_items() -> list[Any]:
    from image_correction.auto_reference_audit import JudgedItem
    from tests.unit.auto_reference_doubles import inline_png

    return [JudgedItem("k1", "a cat", inline_png("REFERENCE", "r1", 2))]


@pytest.mark.parametrize("stage", ["audit", "identity"])
@pytest.mark.parametrize("raises", [False, True], ids=["returned", "carried_by_error"])
def test_n1_unencodable_judge_reply_is_unbound_not_an_exception(stage: str, raises: bool) -> None:
    """C11 N1: a lone surrogate in a judge reply is dropped as unbound; the call is counted."""

    from image_correction.auto_reference_audit import (
        JudgeReply,
        JudgeReplyError,
        run_identity_judgement,
        run_reference_audit,
    )
    from tests.unit.auto_reference_doubles import inline_png

    bad = JudgeReply(sha256="0" * 64, content="a\ud800")

    def judge(**_: Any) -> tuple[str, str]:
        if raises:
            raise JudgeReplyError("timeout", (bad,))
        return bad.content, bad.sha256

    anchor = inline_png("SOURCE", "s1", 1)
    common: dict[str, Any] = {
        "items": _judge_items(),
        "max_references_per_call": 1,
        "max_extra_calls": 0,
        "owner_run_id": "run",
    }
    if stage == "audit":
        run = run_reference_audit(judge, source=anchor, **common)
    else:
        run = run_identity_judgement(judge, candidate=anchor, **common)
    assert run.replies == ()
    assert run.attempted_calls == 1
    assert run.verdicts == {"k1": "unsupported" if stage == "audit" else "unknown"}


def test_n1_a_valid_judge_reply_is_still_kept() -> None:
    from image_correction.auto_reference_audit import run_reference_audit
    from tests.unit.auto_reference_doubles import inline_png

    text = "café {}"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    run = run_reference_audit(
        lambda **_: (text, digest),
        source=inline_png("SOURCE", "s1", 1),
        items=_judge_items(),
        max_references_per_call=1,
        max_extra_calls=0,
        owner_run_id="run",
    )
    assert [item.content for item in run.replies] == [text]
