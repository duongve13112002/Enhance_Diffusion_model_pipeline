"""Decisions 885 and 886 bind the commit resolution to the job's refused Claude reply."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_requirement_provider import planner_call_id_prefix
from image_correction.generation_keyword_evidence import (
    KeywordDecision,
    keyword_decision_record,
    no_request_resolution,
)
from image_correction.generation_references import reference_trim_record
from scripts.r3_e2e import pm_resolution as writer
from scripts.r3_e2e import resolution_check as res
from tests.unit.test_r3_pm_resolution import (
    DECIDED,
    FIX_COMMIT,
    GOOD,
    PLANNER_FILE,
    PROVIDER_FILE,
    FakeFix,
    block,
    cfg,
    claude_planning_abort_job,
    evidence,
    failed_job,
    flip,
    resolution_codes,
    run,
)
from tests.unit.test_r3_previous_job_gate import gate_config, judge

RESPONSE_FAILURE = "claude_response_failure"
JUDGE_FAILURE = "vlm_response_validation_failed"
CALL_RECEIPT = "runs/claude-evidence/response-failure.json"
RESPONSE_SHA256 = "5" * 64
MODEL = "claude-haiku-5-5"


def _write(path: Path, document: dict[str, Any]) -> None:
    path.write_text(json.dumps(document), encoding="utf-8")


def _scenario(
    root: Path,
    *,
    attribution: dict[str, Any] | None = None,
    attempt: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any]]:
    job = claude_planning_abort_job(root)
    document = json.loads((job / "job.json").read_bytes())
    failure = document["record"]["failure_evidence"]
    failure["attribution"].update({"untrusted_reason": RESPONSE_FAILURE} | (attribution or {}))
    failure["attempts"][0].update(
        {
            "attempt": "normal",
            "outcome": "response_failure",
            "provider_failure_detail": None,
            "model_id": MODEL,
            "response_sha256": RESPONSE_SHA256,
        }
        | (attempt or {})
    )
    _write(job / "job.json", document)
    judge(job, cfg())
    call = {
        "schema_version": "claude-call-evidence-v1",
        "role": "planner",
        "state": "succeeded",
        "call_id": planner_call_id_prefix(document["job_id"]) + "normal",
        "request_sha256": "4" * 64,
        "receipt": {
            "provider_id": "claude",
            "model_id": MODEL,
            "response_identity_verified": True,
            "response_sha256": RESPONSE_SHA256,
            "stop_reason": "end_turn",
        },
    }
    evidence(root, CALL_RECEIPT, json.dumps(call).encode())
    return job, call


def _prepare(root: Path, job: Path, git: FakeFix, **fix: Any) -> dict[str, Any]:
    config = cfg()
    return writer.prepare(
        root,
        job,
        config.pm_resolution,
        record_limit=config.max_record_bytes,
        evidence=CALL_RECEIPT,
        reason="The reviewed Claude fix corrects the planner reply form",
        decided_at=DECIDED,
        git=git,
        **fix,
    )


def _sidecar(
    root: Path,
    job: Path,
    sha256: str | None = None,
    *,
    kind: str = "planner_failure",
    failure_code: str = RESPONSE_FAILURE,
) -> dict[str, Any]:
    config = cfg()
    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    document = writer.build_resolution(
        facts,
        fix_commit=FIX_COMMIT,
        evidence_path=CALL_RECEIPT,
        evidence_sha256=sha256 or hashlib.sha256((root / CALL_RECEIPT).read_bytes()).hexdigest(),
        reason="Fixture resolution authorizes exactly the deciding reply-form failure",
        decided_at=DECIDED,
    )
    document.update(kind=kind, failure_code=failure_code)
    _write(job / config.pm_resolution.file_name, document)
    return document


def _assert_refusal(root: Path, code: str) -> None:
    git = FakeFix(error=AssertionError("unproven evidence must not reach Git"))
    report = run(root, cfg(), fix=git)
    assert report["verdict"] == "FAIL"
    assert report["resolutions_applied"] == []
    assert resolution_codes(report) == [code]
    assert not git.tracked_asked and not git.calls


@pytest.mark.parametrize("category", [None, "json_structure"])
def test_bound_claude_reply_failure_lifts_with_a_provider_fix(
    tmp_path: Path, category: str | None
) -> None:
    attempt = {} if category is None else {"schema_error_category": category}
    job, _ = _scenario(tmp_path, attempt=attempt)
    assert run(tmp_path, cfg())["verdict"] == "FAIL"
    git = FakeFix(replace(GOOD, matched_paths=(PROVIDER_FILE,)))
    document = _prepare(tmp_path, job, git, fix_commit=FIX_COMMIT)
    assert document["kind"] == "planner_failure"
    assert document["failure_code"] == RESPONSE_FAILURE
    writer.write_resolution(job / cfg().pm_resolution.file_name, document, replace=False)

    report = run(tmp_path, cfg(), fix=git)
    assert report["verdict"] == "PASS"
    (applied,) = report["resolutions_applied"]
    assert applied["evidence_path"] == CALL_RECEIPT
    assert applied["evidence_sha256"] == document["evidence"]["sha256"]
    assert git.calls == [(FIX_COMMIT, cfg().pm_resolution.planner_provider_fix_paths)] * 2


@pytest.mark.parametrize("path", [PLANNER_FILE, "src/image_correction/claude_client.py.bak"])
def test_reply_resolution_requires_an_exact_provider_fix_path(tmp_path: Path, path: str) -> None:
    job, _ = _scenario(tmp_path)
    _sidecar(tmp_path, job)
    report = run(tmp_path, cfg(), fix=FakeFix(replace(GOOD, matched_paths=(path,))))
    assert report["verdict"] == "FAIL"
    assert resolution_codes(report) == [res.CODE_FIX_PATH]


def test_reply_resolution_uses_the_configured_provider_paths(tmp_path: Path) -> None:
    job, _ = _scenario(tmp_path)
    _sidecar(tmp_path, job)
    custom = "src/image_correction/custom_claude_fix.py"
    config = cfg(planner_provider_fix_paths=[custom])
    git = FakeFix(replace(GOOD, matched_paths=(custom,)))
    assert run(tmp_path, config, fix=git)["verdict"] == "PASS"
    assert git.calls == [(FIX_COMMIT, (custom,))]


def test_reply_failure_is_ineligible_for_config_form_in_writer_and_gate(tmp_path: Path) -> None:
    job, _ = _scenario(tmp_path)
    git = FakeFix(error=AssertionError("configuration form requires no Git"))
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_INELIGIBLE):
        _prepare(
            tmp_path,
            job,
            git,
            fix_config="configs/runtime.yaml",
            archived_config="runs/before.yaml",
        )
    document = _sidecar(tmp_path, job)
    del document["fix_commit"]
    document["fix_config"] = {
        "path": "configs/runtime.yaml",
        "sha256": "1" * 64,
        "key": "claude.response_format_mode",
        "old_value": "json_schema",
        "new_value": "prompt_only",
        "archive": {"path": "runs/before.yaml", "sha256": "2" * 64},
        "environment_sha256": "3" * 64,
    }
    _write(job / cfg().pm_resolution.file_name, document)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)
    assert not git.tracked_asked and not git.calls


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("schema_version", "other", res.CODE_EVIDENCE),
        ("role", "verification", res.CODE_EVIDENCE),
        ("state", "ambiguous", res.CODE_EVIDENCE),
        ("request_sha256", "", res.CODE_EVIDENCE),
        ("call_id", "claude-planner:foreign-job:normal", res.CODE_MISMATCH),
        ("receipt.provider_id", "local", res.CODE_EVIDENCE),
        ("receipt.response_identity_verified", 1, res.CODE_EVIDENCE),
        ("receipt.stop_reason", "max_tokens", res.CODE_EVIDENCE),
        ("receipt.api_error", {}, res.CODE_EVIDENCE),
        ("receipt.model_id", "another-model", res.CODE_MISMATCH),
        ("receipt.response_sha256", "6" * 64, res.CODE_MISMATCH),
    ],
)
def test_reply_resolution_refuses_an_unbound_or_contradictory_receipt_before_git(
    tmp_path: Path, field: str, value: object, code: str
) -> None:
    job, call = _scenario(tmp_path)
    if field.startswith("receipt."):
        call["receipt"][field.removeprefix("receipt.")] = value
    else:
        call[field] = value
    _write(tmp_path / CALL_RECEIPT, call)
    _sidecar(tmp_path, job)
    _assert_refusal(tmp_path, code)


@pytest.mark.parametrize(
    ("problem", "code"),
    [
        ("missing", res.CODE_EVIDENCE_MISSING),
        ("malformed", res.CODE_EVIDENCE),
        ("drift", res.CODE_EVIDENCE_HASH),
    ],
)
def test_reply_resolution_refuses_missing_or_changed_receipt_bytes(
    tmp_path: Path, problem: str, code: str
) -> None:
    job, _ = _scenario(tmp_path)
    path = tmp_path / CALL_RECEIPT
    if problem == "malformed":
        path.write_bytes(b"{invalid")
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    _sidecar(tmp_path, job, flip(sha256) if problem == "drift" else sha256)
    if problem == "missing":
        path.unlink()
    _assert_refusal(tmp_path, code)


def test_writer_checks_the_reply_receipt_before_any_commit_facts(tmp_path: Path) -> None:
    job, call = _scenario(tmp_path)
    call["receipt"]["response_sha256"] = flip(RESPONSE_SHA256)
    _write(tmp_path / CALL_RECEIPT, call)
    git = FakeFix(error=AssertionError("unproven reply must not reach Git"))
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_MISMATCH):
        _prepare(tmp_path, job, git, fix_commit=FIX_COMMIT)
    assert not git.tracked_asked and not git.calls


@pytest.mark.parametrize("problem", ["other_reason", "later_stage", "reference_payload"])
def test_reply_resolution_is_limited_to_a_planning_abort(tmp_path: Path, problem: str) -> None:
    job, _ = _scenario(tmp_path)
    job_file = job / "job.json"
    document = json.loads(job_file.read_bytes())
    if problem == "other_reason":
        terminal_file = job / "terminal.json"
        terminal = json.loads(terminal_file.read_bytes())
        document["reason_code"] = terminal["reason_code"] = "other_planning_reason"
        _write(terminal_file, terminal)
    elif problem == "later_stage":
        document["record"]["timeline"].append({"stage": "generation"})
    else:
        document["record"]["reference_payload"] = None
    _write(job_file, document)
    judge(job, cfg())
    _sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@pytest.mark.parametrize(
    ("attribution", "attempt"),
    [
        ({"untrusted_reason": "claude_deadline_exceeded"}, {}),
        ({"untrusted_reason": "claude_provider_failure"}, {}),
        ({"deciding_provider": "local"}, {}),
        ({"deciding_attempt": True}, {}),
        ({}, {"outcome": "provider_failure"}),
        ({}, {"provider_failure_detail": "TimeoutError"}),
        ({}, {"schema_error_category": "payload_validation"}),
        ({}, {"attempt": "unknown"}),
        ({}, {"model_id": ""}),
        ({}, {"response_sha256": None}),
    ],
)
def test_reply_resolution_refuses_other_deciding_failures(
    tmp_path: Path, attribution: dict[str, Any], attempt: dict[str, Any]
) -> None:
    job, _ = _scenario(tmp_path, attribution=attribution, attempt=attempt)
    _sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@settings(max_examples=12, deadline=None)
@given(suffix=st.text(max_size=12).filter(lambda value: value != "normal"))
def test_reply_resolution_requires_the_exact_job_attempt_id(
    tmp_path_factory: pytest.TempPathFactory, suffix: str
) -> None:
    root = tmp_path_factory.mktemp("other-call")
    job, call = _scenario(root)
    call["call_id"] = call["call_id"].removesuffix("normal") + suffix
    _write(root / CALL_RECEIPT, call)
    _sidecar(root, job)
    _assert_refusal(root, res.CODE_MISMATCH)


def _judge_scenario(
    root: Path,
    *,
    judge_fields: dict[str, Any] | None = None,
    record_fields: dict[str, Any] | None = None,
    retrieval_fields: dict[str, Any] | None = None,
) -> tuple[Path, dict[str, Any]]:
    job_id = "gen-keyword-reader-fixture"
    bundle_sha = "b" * 64
    decisions = keyword_decision_record(
        (KeywordDecision("original", "req-one", "G1", "judge_failed"),),
        job_id=job_id,
        prompt_sha256=hashlib.sha256(b"p").hexdigest(),
        bundle_sha256=bundle_sha,
    )
    job = failed_job(
        root,
        job_id=job_id,
        retrieval={
            "status": "text_only",
            "references": 0,
            "failure": None,
            "bundle_sha256": bundle_sha,
            "reference_trim": reference_trim_record(
                bundle_sha256=bundle_sha, limit=None, sent=[], allocations=()
            ),
            "keyword_decisions": decisions,
            "keyword_resolution": no_request_resolution(decisions, 1),
            "mixed_span_repair": {"reader_calls": 1, "rejudge_reply_sha256": None},
            "keyword_judge": {
                "ledger_mode": "trusted_keyword_judge",
                "asked": 2,
                "requested": 0,
                "judge": {
                    "status": "failed",
                    "failure": JUDGE_FAILURE,
                    "calls": 1,
                    "model": None,
                    "reply_sha256": None,
                    "unknown_policy": "exclude",
                    "verdicts": {},
                    **(judge_fields or {}),
                },
            },
            **(retrieval_fields or {}),
        },
        record={
            "reference_payload": {"sent": 0, "user_sent": 0, "wire_sent": 0},
            **(record_fields or {}),
        },
    )
    judge(job, cfg())
    owner = hashlib.sha256(job_id.encode()).hexdigest()[:32]
    call = {
        "schema_version": "claude-call-evidence-v1",
        "role": "reader",
        "state": "succeeded",
        "call_id": f"audit-claude:{owner}:reader-judgement-{'1' * 32}",
        "request_sha256": "4" * 64,
        "receipt": {
            "provider_id": "claude",
            "model_id": MODEL,
            "response_identity_verified": True,
            "response_sha256": RESPONSE_SHA256,
            "stop_reason": "end_turn",
            "images": [],
        },
    }
    evidence(root, CALL_RECEIPT, json.dumps(call).encode())
    return job, call


def _judge_sidecar(root: Path, job: Path) -> None:
    _sidecar(root, job, kind="keyword_judge_failure", failure_code=JUDGE_FAILURE)


def test_keyword_judge_reply_failure_lifts_with_a_provider_fix(tmp_path: Path) -> None:
    job, _ = _judge_scenario(tmp_path)
    config = cfg()
    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    assert facts.row["zero_reason"] == "no_requestable_keywords"
    assert run(tmp_path, config)["verdict"] == "FAIL"
    git = FakeFix(replace(GOOD, matched_paths=(PROVIDER_FILE,)))
    document = _prepare(tmp_path, job, git, fix_commit=FIX_COMMIT)
    assert document["kind"] == "keyword_judge_failure"
    assert document["failure_code"] == JUDGE_FAILURE
    writer.write_resolution(job / config.pm_resolution.file_name, document, replace=False)

    report = run(tmp_path, config, fix=git)
    assert report["verdict"] == "PASS"
    (applied,) = report["resolutions_applied"]
    assert applied["kind"] == "keyword_judge_failure"
    assert applied["evidence_sha256"] == document["evidence"]["sha256"]
    assert git.calls == [(FIX_COMMIT, config.pm_resolution.planner_provider_fix_paths)] * 2


def test_keyword_judge_uses_exact_configured_provider_paths(tmp_path: Path) -> None:
    job, _ = _judge_scenario(tmp_path)
    _judge_sidecar(tmp_path, job)
    custom = "src/image_correction/custom_claude_fix.py"
    config = cfg(planner_provider_fix_paths=[custom])
    unchanged = FakeFix(replace(GOOD, matched_paths=(PROVIDER_FILE, custom + ".bak")))
    assert resolution_codes(run(tmp_path, config, fix=unchanged)) == [res.CODE_FIX_PATH]
    fixed = FakeFix(replace(GOOD, matched_paths=(custom,)))
    assert run(tmp_path, config, fix=fixed)["verdict"] == "PASS"
    assert fixed.calls == [(FIX_COMMIT, (custom,))]


def test_keyword_judge_provider_fix_paths_are_required() -> None:
    config = block()
    del config["planner_provider_fix_paths"]
    with pytest.raises(ValidationError, match=r"pm_resolution\.planner_provider_fix_paths"):
        gate_config(pm_resolution=config)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("role", "planner"),
        ("role", "verification"),
        ("state", "ambiguous"),
        ("receipt.provider_id", "gemini"),
        ("receipt.stop_reason", "max_tokens"),
        ("receipt.response_identity_verified", 1),
        ("receipt.response_sha256", None),
        ("receipt.images", ["an image"]),
    ],
)
def test_keyword_judge_refuses_other_call_receipts(
    tmp_path: Path, field: str, value: object
) -> None:
    job, call = _judge_scenario(tmp_path)
    if field.startswith("receipt."):
        call["receipt"][field.removeprefix("receipt.")] = value
    else:
        call[field] = value
    _write(tmp_path / CALL_RECEIPT, call)
    _judge_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_EVIDENCE)


@pytest.mark.parametrize(
    ("judge_fields", "record_fields", "retrieval_fields"),
    [
        ({"failure": RESPONSE_FAILURE}, {}, {}),
        ({"failure": "judge_reply_invalid"}, {}, {}),
        ({"calls": True}, {}, {}),
        ({}, {"image_reading": {}}, {}),
        ({}, {"reference_payload": {"sent": 0, "user_sent": 0, "wire_sent": 1}}, {}),
        ({}, {}, {"mixed_span_repair": {"reader_calls": 2}}),
        ({}, {}, {"keyword_decisions": {"sha256": "f" * 64}}),
        ({}, {}, {"reference_trim": {"sent": [], "dropped": [{}]}}),
    ],
)
def test_keyword_judge_refuses_other_job_failures(
    tmp_path: Path,
    judge_fields: dict[str, Any],
    record_fields: dict[str, Any],
    retrieval_fields: dict[str, Any],
) -> None:
    job, _ = _judge_scenario(
        tmp_path,
        judge_fields=judge_fields,
        record_fields=record_fields,
        retrieval_fields=retrieval_fields,
    )
    _judge_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


def test_keyword_judge_refuses_planner_fields_spoofed_as_reader(tmp_path: Path) -> None:
    job, _ = _judge_scenario(tmp_path)
    planner_root = tmp_path / "planner"
    planner_job, planner_call = _scenario(planner_root)
    planner_call["role"] = "reader"
    _write(tmp_path / CALL_RECEIPT, planner_call)
    _judge_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_EVIDENCE)

    _judge_sidecar(planner_root, planner_job)
    _assert_refusal(planner_root, res.CODE_INELIGIBLE)


@settings(max_examples=12, deadline=None)
@given(offset=st.integers(min_value=0, max_value=31))
def test_keyword_judge_requires_the_exact_reader_owner(
    tmp_path_factory: pytest.TempPathFactory, offset: int
) -> None:
    root = tmp_path_factory.mktemp("other-reader")
    job, call = _judge_scenario(root)
    prefix, owner, run_id = call["call_id"].split(":")
    different = "0" if owner[offset] != "0" else "1"
    call["call_id"] = f"{prefix}:{owner[:offset]}{different}{owner[offset + 1 :]}:{run_id}"
    _write(root / CALL_RECEIPT, call)
    _judge_sidecar(root, job)
    _assert_refusal(root, res.CODE_MISMATCH)


# Decision 933: a planner payload refusal is lifted only by a configured planner fix path.
PAYLOAD = "payload_validation"
PAYLOAD_FAILURE = "claude_payload_validation_failure"
OTHER_PLANNER_FILE = "src/image_correction/requirement_ledger.py"


def _facts(job: Path) -> res.JobBytes:
    return res.read_job(
        job, cfg().max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )


def _payload_scenario(
    root: Path,
    *,
    first: dict[str, Any] | None = None,
    deciding: dict[str, Any] | None = None,
    attribution: dict[str, Any] | None = None,
    two_attempts: bool = False,
) -> tuple[Path, dict[str, Any]]:
    """A planning abort whose attempts all failed payload validation (r18: one, r21: two)."""

    base = {"schema_error_category": PAYLOAD, "schema_error_codes": ["binding_kind"]}
    job, call = _scenario(
        root, attribution=attribution, attempt=base | ({} if two_attempts else (deciding or {}))
    )
    if two_attempts:
        document = json.loads((job / "job.json").read_bytes())
        failure = document["record"]["failure_evidence"]
        first_attempt = failure["attempts"][0]
        failure["attempts"].append(
            first_attempt | {"index": 1, "attempt": "repair"} | (deciding or {})
        )
        first_attempt.update(first or {})
        failure["attribution"]["deciding_attempt"] = 1
        _write(job / "job.json", document)
        judge(job, cfg())
        call["call_id"] = planner_call_id_prefix(document["job_id"]) + "repair"
        _write(root / CALL_RECEIPT, call)
    return job, call


def _payload_sidecar(root: Path, job: Path) -> dict[str, Any]:
    return _sidecar(root, job, failure_code=PAYLOAD_FAILURE)


@pytest.mark.parametrize("two_attempts", [False, True])
def test_payload_validation_lifts_with_a_planner_fix(tmp_path: Path, two_attempts: bool) -> None:
    job, _ = _payload_scenario(tmp_path, two_attempts=two_attempts)
    assert _facts(job).planner_failure == PAYLOAD_FAILURE
    assert run(tmp_path, cfg())["verdict"] == "FAIL"
    git = FakeFix(replace(GOOD, matched_paths=(PLANNER_FILE,)))
    document = _prepare(tmp_path, job, git, fix_commit=FIX_COMMIT)
    assert document["kind"] == "planner_failure"
    assert document["failure_code"] == PAYLOAD_FAILURE
    writer.write_resolution(job / cfg().pm_resolution.file_name, document, replace=False)

    report = run(tmp_path, cfg(), fix=git)
    assert report["verdict"] == "PASS"
    (applied,) = report["resolutions_applied"]
    assert applied["failure_code"] == PAYLOAD_FAILURE
    assert applied["evidence_sha256"] == document["evidence"]["sha256"]
    assert git.calls == [(FIX_COMMIT, cfg().pm_resolution.planner_fix_paths)] * 2


@pytest.mark.parametrize(
    "path", [PROVIDER_FILE, "src/image_correction/claude_client.py", PLANNER_FILE + ".bak"]
)
def test_payload_validation_refuses_a_provider_only_fix_commit(tmp_path: Path, path: str) -> None:
    job, _ = _payload_scenario(tmp_path)
    _payload_sidecar(tmp_path, job)
    report = run(tmp_path, cfg(), fix=FakeFix(replace(GOOD, matched_paths=(path,))))
    assert report["verdict"] == "FAIL"
    assert resolution_codes(report) == [res.CODE_FIX_PATH]


def test_payload_validation_uses_the_configured_planner_paths(tmp_path: Path) -> None:
    job, _ = _payload_scenario(tmp_path)
    _payload_sidecar(tmp_path, job)
    custom = "src/image_correction/custom_planner_fix.py"
    config = cfg(planner_fix_paths=[custom])
    unchanged = FakeFix(replace(GOOD, matched_paths=(PLANNER_FILE,)))
    assert resolution_codes(run(tmp_path, config, fix=unchanged)) == [res.CODE_FIX_PATH]
    fixed = FakeFix(replace(GOOD, matched_paths=(custom,)))
    assert run(tmp_path, config, fix=fixed)["verdict"] == "PASS"
    assert fixed.calls == [(FIX_COMMIT, (custom,))]


def test_885_form_still_uses_provider_paths_and_refuses_planner_only_commits(
    tmp_path: Path,
) -> None:
    job, _ = _scenario(tmp_path, attempt={"schema_error_category": "json_structure"})
    assert _facts(job).planner_failure == RESPONSE_FAILURE
    _sidecar(tmp_path, job)
    planner_only = FakeFix(replace(GOOD, matched_paths=(PLANNER_FILE,)))
    assert resolution_codes(run(tmp_path, cfg(), fix=planner_only)) == [res.CODE_FIX_PATH]
    provider = FakeFix(replace(GOOD, matched_paths=(PROVIDER_FILE,)))
    assert run(tmp_path, cfg(), fix=provider)["verdict"] == "PASS"


@pytest.mark.parametrize("payload_job", [True, False])
def test_each_reply_form_refuses_the_other_forms_sidecar_code(
    tmp_path: Path, payload_job: bool
) -> None:
    if payload_job:
        job, _ = _payload_scenario(tmp_path)
        _sidecar(tmp_path, job)
    else:
        job, _ = _scenario(tmp_path, attempt={"schema_error_category": "json_structure"})
        _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@pytest.mark.parametrize(
    "category",
    [
        "contract",
        "other",
        "Payload_Validation",
        "PAYLOAD_VALIDATION",
        " payload_validation",
        "payload_validation ",
        "payload_validation\n",
        "payload-validation",
        "payload" + chr(0x2011) + "validation",
        "payload_validatioN",
        chr(0xFF50) + "ayload_validation",
        "payload_validation" + chr(0x200B),
        "",
        True,
        1,
        ["payload_validation"],
        {"payload_validation": 1},
    ],
)
def test_only_the_exact_typed_payload_category_is_eligible(
    tmp_path: Path, category: object
) -> None:
    job, _ = _scenario(tmp_path, attempt={"schema_error_category": category})
    assert _facts(job).planner_failure is None
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


def test_a_missing_category_stays_on_the_885_form(tmp_path: Path) -> None:
    job, _ = _scenario(tmp_path)
    attempt = json.loads((job / "job.json").read_bytes())["record"]["failure_evidence"]["attempts"]
    assert "schema_error_category" not in attempt[0]
    assert _facts(job).planner_failure == RESPONSE_FAILURE
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@pytest.mark.parametrize(
    ("first", "deciding", "expected"),
    [
        # Decision 941: an unreadable first reply may precede a refused payload; the deciding
        # attempt names the failure.
        ({"schema_error_category": "json_structure"}, {}, PAYLOAD_FAILURE),
        ({"schema_error_category": None}, {}, None),
        ({"schema_error_category": "contract"}, {}, None),
        ({"schema_error_category": PAYLOAD.upper()}, {}, None),
        ({"outcome": "provider_failure"}, {}, None),
        ({"outcome": "schema_failure"}, {}, None),
        ({"provider_failure_detail": "TimeoutError"}, {}, None),
        ({"provider_id": "local"}, {}, None),
        ({}, {}, PAYLOAD_FAILURE),
        # A payload first attempt with a different deciding category belongs to the 885 form.
        ({}, {"schema_error_category": "json_structure"}, RESPONSE_FAILURE),
        ({}, {"schema_error_category": "contract"}, None),
    ],
)
def test_mixed_attempts_are_eligible_only_when_every_attempt_is_a_reply_refusal(
    tmp_path: Path,
    first: dict[str, Any],
    deciding: dict[str, Any],
    expected: str | None,
) -> None:
    job, _ = _payload_scenario(tmp_path, first=first, deciding=deciding, two_attempts=True)
    assert _facts(job).planner_failure == expected
    if expected is None:
        _payload_sidecar(tmp_path, job)
        _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@pytest.mark.parametrize(
    ("attribution", "attempt"),
    [
        ({"untrusted_reason": "claude_provider_failure"}, {}),
        ({"untrusted_reason": "claude_deadline_exceeded"}, {}),
        ({"untrusted_cause": "model"}, {}),
        ({"deciding_provider": "local"}, {}),
        ({"deciding_attempt": True}, {}),
        ({}, {"outcome": "provider_failure"}),
        ({}, {"outcome": "schema_failure"}),
        ({}, {"provider_failure_detail": "BadRequestError:400"}),
        ({}, {"provider_id": "local"}),
        ({}, {"attempt": "unknown"}),
        ({}, {"model_id": ""}),
        ({}, {"response_sha256": None}),
    ],
)
def test_payload_validation_refuses_other_deciding_failures(
    tmp_path: Path, attribution: dict[str, Any], attempt: dict[str, Any]
) -> None:
    job, _ = _payload_scenario(tmp_path, attribution=attribution, deciding=attempt)
    assert _facts(job).planner_failure != PAYLOAD_FAILURE
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@pytest.mark.parametrize("problem", ["other_reason", "later_stage", "reference_payload"])
def test_payload_validation_is_limited_to_a_planning_abort(tmp_path: Path, problem: str) -> None:
    job, _ = _payload_scenario(tmp_path)
    job_file = job / "job.json"
    document = json.loads(job_file.read_bytes())
    if problem == "other_reason":
        terminal_file = job / "terminal.json"
        terminal = json.loads(terminal_file.read_bytes())
        document["reason_code"] = terminal["reason_code"] = "other_planning_reason"
        _write(terminal_file, terminal)
    elif problem == "later_stage":
        document["record"]["timeline"].append({"stage": "generation"})
    else:
        document["record"]["reference_payload"] = None
    _write(job_file, document)
    judge(job, cfg())
    assert _facts(job).planner_failure != PAYLOAD_FAILURE
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, res.CODE_INELIGIBLE)


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("receipt.response_sha256", "6" * 64, res.CODE_MISMATCH),
        ("receipt.model_id", "another-model", res.CODE_MISMATCH),
        ("call_id", "claude-planner:foreign-job:normal", res.CODE_MISMATCH),
        ("receipt.stop_reason", "max_tokens", res.CODE_EVIDENCE),
        ("receipt.response_identity_verified", 1, res.CODE_EVIDENCE),
    ],
)
def test_payload_validation_refuses_an_unbound_receipt_before_git(
    tmp_path: Path, field: str, value: object, code: str
) -> None:
    job, call = _payload_scenario(tmp_path)
    if field.startswith("receipt."):
        call["receipt"][field.removeprefix("receipt.")] = value
    else:
        call[field] = value
    _write(tmp_path / CALL_RECEIPT, call)
    _payload_sidecar(tmp_path, job)
    _assert_refusal(tmp_path, code)


def test_payload_validation_is_ineligible_for_the_config_form(tmp_path: Path) -> None:
    job, _ = _payload_scenario(tmp_path)
    git = FakeFix(error=AssertionError("configuration form requires no Git"))
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_INELIGIBLE):
        _prepare(
            tmp_path,
            job,
            git,
            fix_config="configs/runtime.yaml",
            archived_config="runs/before.yaml",
        )
    assert not git.tracked_asked and not git.calls


_CATEGORIES = st.one_of(
    st.none(),
    st.sampled_from(["json_structure", "contract", "other", PAYLOAD, PAYLOAD.title()]),
    st.text(max_size=24),
)


@settings(max_examples=30, deadline=None)
@given(
    category=_CATEGORIES,
    path=st.sampled_from([PLANNER_FILE, OTHER_PLANNER_FILE, PROVIDER_FILE, PLANNER_FILE + ".x"]),
)
def test_payload_eligibility_property(
    tmp_path_factory: pytest.TempPathFactory, category: str | None, path: str
) -> None:
    """Lifted only for the exact typed category together with a configured planner path."""

    root = tmp_path_factory.mktemp("payload-property")
    job, _ = _scenario(root, attempt={"schema_error_category": category})
    payload = category == PAYLOAD
    assert (_facts(job).planner_failure == PAYLOAD_FAILURE) is payload
    _payload_sidecar(root, job)
    report = run(root, cfg(), fix=FakeFix(replace(GOOD, matched_paths=(path,))))
    planner_paths = cfg().pm_resolution.planner_fix_paths
    assert (report["verdict"] == "PASS") is (payload and path in planner_paths)
