"""Decision 885 binds the commit resolution to the job's Claude planner reply."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.claude_requirement_provider import planner_call_id_prefix
from scripts.r3_e2e import pm_resolution as writer
from scripts.r3_e2e import resolution_check as res
from tests.unit.test_r3_pm_resolution import (
    DECIDED,
    FIX_COMMIT,
    GOOD,
    PLANNER_FILE,
    PROVIDER_FILE,
    FakeFix,
    cfg,
    claude_planning_abort_job,
    evidence,
    flip,
    resolution_codes,
    run,
)
from tests.unit.test_r3_previous_job_gate import judge

RESPONSE_FAILURE = "claude_response_failure"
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


def _sidecar(root: Path, job: Path, sha256: str | None = None) -> dict[str, Any]:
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
    document.update(kind="planner_failure", failure_code=RESPONSE_FAILURE)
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
