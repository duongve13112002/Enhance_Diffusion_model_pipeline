"""Decision 728: the bound ``pm-resolution.json`` of ``previous_job_gate`` (R-261, S25).

Invariant under test (a fail-closed allowlist): a final zero-reference attempt is lifted only when
the job's OWN record names an infrastructure failure code that the config lists, the resolution
binds the bytes of ``job.json`` and ``terminal.json`` and the job identity, the fix commit is a
single-parent ancestor of HEAD that changed a configured fix path (files committed and clean), the
times are ordered ``terminal_at <= commit <= decided_at <= now + skew`` and the evidence is a
regular, non-empty file in a configured root outside the job directory. Everything else is a named
refusal that leaves the original ``references_zero`` finding. Pre-mortem rows are cited as ``#n``
(``.tmp/gate728/PREMORTEM.md``). Synthetic run folders and tiny temporary git repositories only;
git is read-only in the gate, no network, CPU only.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from scripts.r3_e2e import pm_resolution as writer
from scripts.r3_e2e import preflight_check as preflight
from scripts.r3_e2e import previous_job_gate as gate
from scripts.r3_e2e import resolution_check as res
from scripts.r3_e2e.tool_config import ToolError
from tests.unit.test_r3_previous_job_gate import (
    EXAMPLE,
    OUTPUT_ROOT,
    SMOKE_ROOT,
    codes,
    gate_config,
    judge,
    make_job,
    zero_job,
)

FAILURE = "knowledge_timeout"
PLANNER_CODE = "planner_binding_ambiguous"
PLANNER_FILE = "src/image_correction/requirement_planner.py"
PROVIDER_CODE = "claude_provider_failure"
PROVIDER_FILE = "src/image_correction/claude_schema.py"
FIX_FILE = "src/image_correction/embedding_server.py"
FIX_COMMIT = "a" * 40
EVIDENCE = ".tmp/pm-state/timing.json"
CREATED = "2026-10-30T10:00:00Z"
TERMINAL_AT = "2026-10-30T10:05:00Z"
COMMIT_AT = datetime(2026, 10, 30, 11, 0, tzinfo=UTC)
DECIDED = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
CLOCK = datetime(2026, 10, 30, 13, 0, tzinfo=UTC)
GOOD = res.FixFacts(
    head="f" * 40, committer_seconds=int(COMMIT_AT.timestamp()), matched_paths=(FIX_FILE,)
)


class FakeFix:
    """A test double of the git side (never live git evidence); counts its calls."""

    def __init__(
        self,
        facts: res.FixFacts | None = GOOD,
        error: Exception | None = None,
        tracked: bool = False,
    ) -> None:
        self.facts, self.error, self.tracked = facts, error, tracked
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.tracked_asked: list[str] = []

    def is_tracked(self, path: str) -> bool:
        self.tracked_asked.append(path)
        return self.tracked

    def fix_facts(self, commit: str, fix_paths: Any) -> res.FixFacts:
        self.calls.append((commit, tuple(fix_paths)))
        if self.error is not None:
            raise self.error
        assert self.facts is not None
        return self.facts


def block(**overrides: Any) -> dict[str, Any]:
    base = yaml.safe_load(EXAMPLE.read_text("utf-8"))["pm_resolution"]
    return {**base, **overrides}


def cfg(**overrides: Any) -> gate.VerdictGateConfig:
    return gate_config(pm_resolution=block(**overrides))


def failed_job(
    root: Path,
    *,
    case: str = "gen-1",
    run: str = "/run-0",
    created: str = CREATED,
    terminal_at: Any = TERMINAL_AT,
    job_id: str = "job-gen-1",
    retrieval: dict[str, Any] | None = None,
    record: dict[str, Any] | None = None,
) -> Path:
    base = {
        "status": "text_only",
        "references": 0,
        "failure": FAILURE,
        "cap_reasons": ["retrieval_unavailable"],
    }
    job = zero_job(
        root,
        case,
        run=run,
        created=created,
        job_id=job_id,
        retrieval=base if retrieval is None else retrieval,
    )
    document = json.loads((job / "job.json").read_text("utf-8"))
    if terminal_at is not None:
        document["terminal_at"] = terminal_at
    document["record"].update(record or {})
    (job / "job.json").write_text(json.dumps(document), encoding="utf-8")
    return job


def planner_job(
    root: Path,
    *,
    retrieval_fields: dict[str, Any] | None = None,
    record_fields: dict[str, Any] | None = None,
) -> Path:
    attribution = {
        "standing_ledger": None,
        "untrusted_cause": "model",
        "untrusted_reason": PLANNER_CODE,
    }
    return failed_job(
        root,
        retrieval={
            "status": "unavailable",
            "ledger_mode": "untrusted_prompt_segments",
            "cause": "model_reading_missing",
            **(retrieval_fields or {}),
        },
        record={
            "planner_attribution": attribution,
            "planner_evidence": {"trusted": False, "attribution": attribution},
            "reference_payload": {"sent": 0, "wire_sent": 0, "user_sent": 0},
            **(record_fields or {}),
        },
    )


def claude_planner_job(
    root: Path,
    *,
    attribution_fields: dict[str, Any] | None = None,
    attempt_fields: dict[str, Any] | None = None,
    record_fields: dict[str, Any] | None = None,
    retrieval_fields: dict[str, Any] | None = None,
) -> Path:
    """Synthetic S25 receipt with r5's typed Claude attempt and recorded zero-send proof."""
    attribution = {
        "standing_ledger": None,
        "untrusted_cause": "prompt_or_system",
        "untrusted_reason": PROVIDER_CODE,
        "deciding_attempt": 0,
        "deciding_provider": "claude",
        **(attribution_fields or {}),
    }
    attempt = {
        "index": 0,
        "provider_id": "claude",
        "outcome": "provider_failure",
        "provider_failure_detail": "BadRequestError:400",
        **(attempt_fields or {}),
    }
    return planner_job(
        root,
        retrieval_fields=retrieval_fields,
        record_fields={
            "planner_attribution": attribution,
            "planner_evidence": {
                "trusted": False,
                "attribution": attribution,
                "attempts": [attempt],
            },
            **(record_fields or {}),
        },
    )


def claude_planning_abort_job(root: Path, *, retain: str | None = None) -> Path:
    """Synthetic r5 receipt with a failed planning stage and embedded attempt evidence."""

    job = claude_planner_job(root)
    job_path = job / "job.json"
    document = json.loads(job_path.read_text("utf-8"))
    record = document["record"]
    for key in ("retrieval", "reference_payload"):
        if key != retain:
            del record[key]
    record["failure_evidence"] = record.pop("planner_evidence")
    del record["planner_attribution"]
    record["timeline"] = [{"stage": "planning"}]
    document.update(state="failed", reason_code="planner_identity_missing")
    job_path.write_text(json.dumps(document), encoding="utf-8")
    terminal_path = job / "terminal.json"
    terminal = json.loads(terminal_path.read_text("utf-8"))
    terminal.update(state="failed", status="failed", reason_code="planner_identity_missing")
    terminal_path.write_text(json.dumps(terminal), encoding="utf-8")
    return job


def evidence(root: Path, name: str = EVIDENCE, data: bytes = b'{"cold_seconds": 20.7}') -> str:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return name


def resolve(
    root: Path,
    job: Path,
    config: gate.VerdictGateConfig,
    *,
    fix: res.FixSource | None = None,
    decided: datetime = DECIDED,
    check_it: bool = True,
    **tamper: Any,
) -> dict[str, Any]:
    """Write a resolution through the tool's builder (checked with ``fix``), then ``tamper``."""

    name = evidence(root)
    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    located = root / name
    document = writer.build_resolution(
        facts,
        fix_commit=FIX_COMMIT,
        evidence_path=name,
        evidence_sha256=hashlib.sha256(located.read_bytes()).hexdigest(),
        reason="fixed the embedding service and measured the cold request",
        decided_at=decided,
    )
    if check_it:
        res.check_resolution(
            document,
            facts,
            root=root,
            job_dir=job,
            config=config.pm_resolution,
            git=fix or FakeFix(),
            now_seconds=decided.timestamp(),
        )
    document = {**document, **tamper}
    (job / config.pm_resolution.file_name).write_text(json.dumps(document), encoding="utf-8")
    return document


def run(
    root: Path,
    config: gate.VerdictGateConfig,
    *,
    fix: res.FixSource | None = None,
    now: datetime = CLOCK,
    references: bool = True,
) -> dict[str, Any]:
    return gate.check_previous_jobs(
        root,
        config,
        output_root=OUTPUT_ROOT,
        run_id="run-1",
        references_enabled=references,
        now=now,
        git_source=fix,
    )


def scenario(
    tmp_path: Path, config: gate.VerdictGateConfig | None = None
) -> tuple[Path, gate.VerdictGateConfig]:
    config = config or cfg()
    job = failed_job(tmp_path)
    judge(job, config)
    return job, config


def resolution_codes(report: dict[str, Any]) -> list[str]:
    return [code for code, _ in codes(report) if code.startswith("resolution_")]


def flip(digest: str) -> str:
    return digest[:-1] + ("0" if digest[-1] != "0" else "1")


# the lift


def test_a_bound_resolution_lifts_the_zero_reference_finding_and_is_reported(
    tmp_path: Path,
) -> None:
    job, config = scenario(tmp_path)
    assert codes(run(tmp_path, config)) == [("references_zero", f"{SMOKE_ROOT}/run-0/gen-1")]
    fix = FakeFix()
    resolve(tmp_path, job, config, fix=fix)
    fix.calls.clear()  # the writer's own check is not the gate's
    report = run(tmp_path, config, fix=fix)
    assert report["verdict"] == "PASS" and report["failures"] == []
    (applied,) = report["resolutions_applied"]
    assert "kind" not in applied
    assert applied["failure_code"] == FAILURE and applied["fix_commit"] == FIX_COMMIT
    assert applied["matched_fix_paths"] == [FIX_FILE] and applied["head"] == "f" * 40
    assert applied["evidence_path"] == EVIDENCE and len(applied["evidence_sha256"]) == 64
    assert fix.calls == [(FIX_COMMIT, config.pm_resolution.eligible_failures[FAILURE])]


@pytest.mark.parametrize("cause", ["model_reading_missing", "no_mentions", "model_quote_unbound"])
def test_planner_resolution_binds_the_r4_shape_and_lifts_only_the_next_run_gate(
    tmp_path: Path, cause: str
) -> None:
    config = cfg()
    job = planner_job(tmp_path, retrieval_fields={"cause": cause})
    judge(job, config)
    assert codes(run(tmp_path, config)) == [("references_zero", f"{SMOKE_ROOT}/run-0/gen-1")]
    fix = FakeFix(res.FixFacts(GOOD.head, GOOD.committer_seconds, (PLANNER_FILE,)))
    document = writer.prepare(
        tmp_path,
        job,
        config.pm_resolution,
        record_limit=config.max_record_bytes,
        fix_commit=FIX_COMMIT,
        evidence=evidence(tmp_path),
        reason="fixed the planner binding and measured the replay",
        decided_at=DECIDED,
        git=fix,
    )
    writer.write_resolution(job / config.pm_resolution.file_name, document, replace=False)
    report = run(tmp_path, config, fix=fix)
    assert report["verdict"] == "PASS"
    (applied,) = report["resolutions_applied"]
    assert document["kind"] == applied["kind"] == "planner_failure"
    assert document["failure_code"] == applied["failure_code"] == PLANNER_CODE
    assert applied["matched_fix_paths"] == [PLANNER_FILE]
    assert fix.calls == [(FIX_COMMIT, config.pm_resolution.planner_fix_paths)] * 2
    original = json.loads((job / "job.json").read_text("utf-8"))
    with pytest.raises(preflight._CheckError) as caught:
        preflight.check_references(
            original,
            {},
            lambda _: pytest.fail("unavailable retrieval has no assets"),
            (),
            retrieval_mode="auto",
        )
    assert caught.value.code == "retrieval_not_run"


def test_planner_fix_paths_override_changes_the_applied_resolution(tmp_path: Path) -> None:
    job = planner_job(tmp_path)
    override = "src/image_correction/replacement_planner.py"
    custom = cfg(planner_fix_paths=[override])
    judge(job, custom)
    fix = FakeFix(res.FixFacts(GOOD.head, GOOD.committer_seconds, (override,)))
    resolve(tmp_path, job, custom, fix=fix)
    assert resolution_codes(run(tmp_path, cfg(), fix=fix)) == [res.CODE_FIX_PATH]
    report = run(tmp_path, custom, fix=fix)
    assert report["resolutions_applied"][0]["matched_fix_paths"] == [override]
    assert fix.calls[-1] == (FIX_COMMIT, (override,))


@pytest.mark.parametrize("fix_path", [PROVIDER_FILE, "src/image_correction/replacement_schema.py"])
@pytest.mark.parametrize("job_factory", [claude_planner_job, claude_planning_abort_job])
def test_claude_planner_resolution_uses_the_configured_provider_fix_paths(
    tmp_path: Path, fix_path: str, job_factory: Any
) -> None:
    config = cfg() if fix_path == PROVIDER_FILE else cfg(planner_provider_fix_paths=[fix_path])
    job = job_factory(tmp_path)
    judge(job, config)
    fix = FakeFix(res.FixFacts(GOOD.head, GOOD.committer_seconds, (fix_path,)))
    document = writer.prepare(
        tmp_path,
        job,
        config.pm_resolution,
        record_limit=config.max_record_bytes,
        fix_commit=FIX_COMMIT,
        evidence=evidence(tmp_path),
        reason="fixed the Claude planner schema and measured the replay",
        decided_at=DECIDED,
        git=fix,
    )
    writer.write_resolution(job / config.pm_resolution.file_name, document, replace=False)
    report = run(tmp_path, config, fix=fix)
    assert report["verdict"] == "PASS"
    (applied,) = report["resolutions_applied"]
    assert document["kind"] == applied["kind"] == "planner_failure"
    assert document["failure_code"] == applied["failure_code"] == PROVIDER_CODE
    assert fix.calls == [(FIX_COMMIT, config.pm_resolution.planner_provider_fix_paths)] * 2
    if fix_path != PROVIDER_FILE:
        assert resolution_codes(run(tmp_path, cfg(), fix=fix)) == ["resolution_fix_path_untouched"]


@pytest.mark.parametrize(
    "timeline",
    [
        [],
        [{"stage": "retrieval"}],
        [None],
        *(
            [{"stage": "planning"}, {"stage": stage}]
            for stage in ("retrieval", "generation", "verification", "planning", None)
        ),
    ],
)
def test_claude_planning_abort_requires_exactly_one_planning_stage(
    tmp_path: Path, timeline: object
) -> None:
    config = cfg()
    job = claude_planning_abort_job(tmp_path)
    job_path = job / "job.json"
    document = json.loads(job_path.read_text("utf-8"))
    document["record"]["timeline"] = timeline
    job_path.write_text(json.dumps(document), encoding="utf-8")
    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    assert facts.planner_failure is None


@pytest.mark.parametrize("retain", ["retrieval", "reference_payload"])
@pytest.mark.parametrize("null_value", [False, True])
def test_claude_planning_abort_refuses_one_present_reference_block(
    tmp_path: Path, retain: str, null_value: bool
) -> None:
    config = cfg()
    job = claude_planning_abort_job(tmp_path, retain=retain)
    if null_value:
        job_path = job / "job.json"
        document = json.loads(job_path.read_text("utf-8"))
        document["record"][retain] = None
        job_path.write_text(json.dumps(document), encoding="utf-8")
    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    assert facts.planner_failure is None


@pytest.mark.parametrize("field", ["job_id", "case_id"])
def test_claude_planning_abort_refuses_an_unbound_terminal(tmp_path: Path, field: str) -> None:
    config = cfg()
    job = claude_planning_abort_job(tmp_path)
    terminal_path = job / "terminal.json"
    terminal = json.loads(terminal_path.read_text("utf-8"))
    terminal[field] = "other"
    terminal_path.write_text(json.dumps(terminal), encoding="utf-8")
    with pytest.raises(res.ResolutionRefusal) as caught:
        res.read_job(
            job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
        )
    assert caught.value.code == res.CODE_MISMATCH
    assert caught.value.detail == {"fields": [f"terminal.{field}"]}


@pytest.mark.parametrize(
    ("cause", "reason", "detail"),
    [
        ("model", PLANNER_CODE, "BadRequestError:400"),
        ("prompt_or_system", PROVIDER_CODE, "RateLimitError:429"),
        ("prompt_or_system", PROVIDER_CODE, "InternalServerError:500"),
    ],
)
def test_claude_planning_abort_requires_the_typed_claude_bad_request(
    tmp_path: Path, cause: str, reason: str, detail: str
) -> None:
    config = cfg()
    job = claude_planning_abort_job(tmp_path)
    job_path = job / "job.json"
    document = json.loads(job_path.read_text("utf-8"))
    failure = document["record"]["failure_evidence"]
    failure["attribution"].update(untrusted_cause=cause, untrusted_reason=reason)
    failure["attempts"][0]["provider_failure_detail"] = detail
    job_path.write_text(json.dumps(document), encoding="utf-8")
    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    assert facts.planner_failure is None


@pytest.mark.parametrize(
    "changes",
    [
        {"attempt_fields": {"provider_failure_detail": "RateLimitError:429"}},
        {"attempt_fields": {"provider_failure_detail": "InternalServerError:500"}},
        {"attempt_fields": {"provider_failure_detail": "APITimeoutError"}},
        {"attempt_fields": {"provider_failure_detail": None}},
        {"attempt_fields": {"provider_id": "gemini"}},
        {"attempt_fields": {"outcome": "provider_timeout"}},
        {"attempt_fields": {"index": False}},
        {"attribution_fields": {"deciding_attempt": False}},
        {"attribution_fields": {"deciding_provider": "gemini"}},
        {"attribution_fields": {"untrusted_cause": "model"}},
        {"attribution_fields": {"untrusted_reason": "claude_rate_limited"}},
        {"record_fields": {"reference_payload": None}},
        {"record_fields": {"reference_payload": {"sent": 0, "user_sent": 0, "wire_sent": 1}}},
        {"record_fields": {"retrieval": None}},
        {"retrieval_fields": {"status": "skipped"}},
        {"retrieval_fields": {"cause": "other_cause"}},
        {"retrieval_fields": {"ledger_mode": "other_mode"}},
        {"retrieval_fields": {"references": 1}},
    ],
)
def test_claude_planner_resolution_refuses_sibling_receipts(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    config = cfg()
    job = claude_planner_job(tmp_path, **changes)
    document = resolve(
        tmp_path, job, config, check_it=False, kind="planner_failure", failure_code=PROVIDER_CODE
    )
    assert direct(tmp_path, job, config, document) == "resolution_not_eligible"


@pytest.mark.parametrize(
    ("job_factory", "wrong_path"),
    [(claude_planner_job, PLANNER_FILE), (planner_job, PROVIDER_FILE)],
)
def test_planner_fix_lists_cannot_substitute_for_each_other(
    tmp_path: Path, job_factory: Any, wrong_path: str
) -> None:
    config = cfg()
    job = job_factory(tmp_path)
    judge(job, config)
    resolve(tmp_path, job, config, check_it=False)
    fix = FakeFix(res.FixFacts(GOOD.head, GOOD.committer_seconds, (wrong_path,)))
    assert resolution_codes(run(tmp_path, config, fix=fix)) == ["resolution_fix_path_untouched"]


@pytest.mark.parametrize("path", [FIX_FILE, f"{PLANNER_FILE}/child.py"])
def test_a_planner_commit_must_touch_an_exact_listed_file(tmp_path: Path, path: str) -> None:
    config = cfg()
    job = planner_job(tmp_path)
    judge(job, config)
    resolve(tmp_path, job, config, check_it=False)
    fix = FakeFix(res.FixFacts(GOOD.head, GOOD.committer_seconds, (path,)))
    report = run(tmp_path, config, fix=fix)
    assert resolution_codes(report) == [res.CODE_FIX_PATH]
    assert report["resolutions_applied"] == []


@pytest.mark.parametrize("seconds_after_gate", [0, 1])
@pytest.mark.parametrize(
    ("job_factory", "path"), [(planner_job, PLANNER_FILE), (claude_planner_job, PROVIDER_FILE)]
)
def test_a_planner_commit_must_precede_the_rerun_even_with_clock_skew(
    tmp_path: Path, seconds_after_gate: int, job_factory: Any, path: str
) -> None:
    config = cfg()
    job = job_factory(tmp_path)
    judge(job, config)
    decided = CLOCK + timedelta(seconds=2)
    resolve(tmp_path, job, config, decided=decided, check_it=False)
    commit_time = int(CLOCK.timestamp()) + seconds_after_gate
    fix = FakeFix(res.FixFacts(GOOD.head, commit_time, (path,)))
    report = run(tmp_path, config, fix=fix)
    assert resolution_codes(report) == [res.CODE_TIME]
    assert report["failures"][-1]["detail"] == {"error": "commit_does_not_precede_rerun"}


def test_resolution_kinds_cannot_substitute_even_with_the_same_configured_code(
    tmp_path: Path,
) -> None:
    config = cfg(eligible_failures={PLANNER_CODE: [FIX_FILE], FAILURE: [FIX_FILE]})
    job = planner_job(tmp_path, retrieval_fields={"references": 0})
    document = resolve(tmp_path, job, config, check_it=False)
    assert document.pop("kind") == "planner_failure"
    assert direct(tmp_path, job, config, document) == res.CODE_INELIGIBLE
    infra = failed_job(tmp_path)
    document = resolve(tmp_path, infra, config, kind="planner_failure", check_it=False)
    assert direct(tmp_path, infra, config, document) == res.CODE_INELIGIBLE
    mixed = planner_job(tmp_path, retrieval_fields={"references": 0, "failure": FAILURE})
    document = resolve(tmp_path, mixed, config, check_it=False, failure_code=FAILURE)
    assert direct(tmp_path, mixed, config, document) == res.CODE_INELIGIBLE


@pytest.mark.parametrize(
    ("retrieval_fields", "record_fields"),
    [
        ({"cause": "window_limit_exceeded"}, {}),
        ({"status": "skipped"}, {}),
        ({"ledger_mode": "trusted_keyword_judge"}, {}),
        ({"references": 1}, {}),
        ({"failure": FAILURE}, {}),
        ({}, {"planner_attribution": None}),
        ({}, {"planner_evidence": {"trusted": True}}),
        ({}, {"planner_evidence": {"trusted": False, "attribution": {"different": "claim"}}}),
        ({}, {"reference_payload": None}),
    ],
)
def test_planner_resolution_refuses_missing_or_contradictory_job_evidence(
    tmp_path: Path, retrieval_fields: dict[str, Any], record_fields: dict[str, Any]
) -> None:
    config = cfg()
    job = planner_job(tmp_path, retrieval_fields=retrieval_fields, record_fields=record_fields)
    document = resolve(
        tmp_path, job, config, check_it=False, kind="planner_failure", failure_code=PLANNER_CODE
    )
    assert direct(tmp_path, job, config, document) == res.CODE_INELIGIBLE


def test_the_pm_verdict_is_still_required_beside_a_resolution(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    (job / "pm-verdict.json").unlink()
    report = run(tmp_path, config, fix=FakeFix())
    assert codes(report) == [("verdict_missing", f"{SMOKE_ROOT}/run-0/gen-1")]
    assert len(report["resolutions_applied"]) == 1  # S25 is lifted, S08 is not


def test_without_references_enabled_no_resolution_is_read_and_git_is_never_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, config = scenario(tmp_path, cfg(git_command=["no-such-git-binary-xyz"]))
    resolve(tmp_path, job, config)

    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a process was started")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    assert run(tmp_path, config, references=False)["verdict"] == "PASS"


def test_a_utf8_bom_resolution_is_accepted_and_the_writer_emits_none(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    document = resolve(tmp_path, job, config)
    path = job / "pm-resolution.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(document).encode("utf-8"))
    assert run(tmp_path, config, fix=FakeFix())["verdict"] == "PASS"
    writer.write_resolution(path, document, replace=True)
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf") and b"\r" not in path.read_bytes()


# binding: one test per bound field


@pytest.mark.parametrize(
    ("tamper", "code"),
    [
        ({"job_id": "job-other"}, "resolution_binding_mismatch"),
        ({"case_id": "gen-2"}, "resolution_binding_mismatch"),
        ({"original_prompt_sha256": "c" * 64}, "resolution_binding_mismatch"),
        ({"job_record_sha256": "c" * 64}, "resolution_binding_mismatch"),
        ({"terminal_sha256": "c" * 64}, "resolution_binding_mismatch"),
        ({"failure_code": "other_failure"}, "resolution_not_eligible"),
        ({"failure_code": FAILURE + " "}, "resolution_not_eligible"),
        ({"failure_code": 5}, "resolution_invalid"),
        ({"fix_commit": "abcdef1"}, "resolution_invalid"),
        ({"fix_commit": "A" * 40}, "resolution_invalid"),
        ({"fix_commit": "a" * 64}, "resolution_invalid"),
        ({"fix_commit": None}, "resolution_invalid"),
        ({"schema": "pm-resolution/2"}, "resolution_invalid"),
        ({"resolves": "verdict"}, "resolution_invalid"),
        ({"kind": "infrastructure"}, "resolution_invalid"),
        ({"kind": None}, "resolution_invalid"),
        ({"written_by": "agent"}, "resolution_invalid"),
        ({"reason": "  "}, "resolution_invalid"),
        ({"reason": 7}, "resolution_invalid"),
        ({"decided_at": "2026-10-30T12:00:00"}, "resolution_invalid"),
        ({"decided_at": "2026-10-30"}, "resolution_invalid"),
        ({"decided_at": 5}, "resolution_invalid"),
        ({"unexpected": 1}, "resolution_invalid"),
        ({"evidence": {"path": EVIDENCE}}, "resolution_invalid"),
        ({"evidence": {"path": EVIDENCE, "sha256": "c" * 64, "extra": 1}}, "resolution_invalid"),
        ({"evidence": {"path": 5, "sha256": "c" * 64}}, "resolution_invalid"),
        ({"evidence": {"path": EVIDENCE, "sha256": "C" * 64}}, "resolution_invalid"),
        ({"evidence": [EVIDENCE]}, "resolution_invalid"),
    ],
    ids=repr,
)
def test_a_resolution_that_does_not_bind_the_job_is_refused_and_the_finding_stays(
    tmp_path: Path, tamper: dict[str, Any], code: str
) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config, **tamper)
    report = run(tmp_path, config, fix=FakeFix())
    assert resolution_codes(report) == [code]
    assert (
        "references_zero" in [c for c, _ in codes(report)] and report["resolutions_applied"] == []
    )


@pytest.mark.parametrize("key", sorted(res.RESOLUTION_KEYS))
def test_a_resolution_with_a_missing_key_is_invalid(tmp_path: Path, key: str) -> None:
    job, config = scenario(tmp_path)
    document = resolve(tmp_path, job, config)
    del document[key]
    (job / "pm-resolution.json").write_text(json.dumps(document), encoding="utf-8")
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_invalid"]


@pytest.mark.parametrize("file", ["job.json", "terminal.json"])
def test_a_job_record_edited_after_the_resolution_is_refused(tmp_path: Path, file: str) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    document = json.loads((job / file).read_text("utf-8"))
    document["edited_later"] = True
    (job / file).write_text(json.dumps(document), encoding="utf-8")
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_binding_mismatch"]


def test_a_resolution_copied_to_a_rerun_of_the_same_case_is_refused(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    document = resolve(tmp_path, job, config)
    rerun = failed_job(tmp_path, run="/run-1", job_id="job-gen-1b", created="2026-10-30T10:30:00Z")
    judge(rerun, config)
    (rerun / "pm-resolution.json").write_text(json.dumps(document), encoding="utf-8")
    report = run(tmp_path, config, fix=FakeFix())
    assert codes(report)[0] == ("references_zero", f"{SMOKE_ROOT}/run-1/gen-1")
    assert resolution_codes(report) == ["resolution_binding_mismatch"]


# eligibility: the cause comes from the job's own record

ODD_COUNTS = [None, True, False, -1, "0", 0.0, [0], {"n": 0}]


def forced(root: Path, job: Path, config: gate.VerdictGateConfig, code: object = FAILURE) -> None:
    """A syntactically bound resolution for a job the gate must still refuse (bypasses the tool)."""

    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    name = evidence(root)
    document = writer.build_resolution(
        facts,
        fix_commit=FIX_COMMIT,
        evidence_path=name,
        evidence_sha256=hashlib.sha256((root / name).read_bytes()).hexdigest(),
        reason="forced",
        decided_at=DECIDED,
    )
    document["failure_code"] = code if isinstance(code, str) else FAILURE
    (job / "pm-resolution.json").write_text(json.dumps(document), encoding="utf-8")


def ineligible(
    tmp_path: Path, config: gate.VerdictGateConfig | None = None, **job: Any
) -> dict[str, Any]:
    config = config or cfg()
    path = failed_job(tmp_path, **job)
    judge(path, config)
    forced(tmp_path, path, config)
    return run(tmp_path, config, fix=FakeFix())


@pytest.mark.parametrize("count", ODD_COUNTS, ids=repr)
def test_a_count_that_is_not_a_recorded_integer_zero_is_not_resolvable(
    tmp_path: Path, count: Any
) -> None:
    retrieval = {"status": "text_only", "failure": FAILURE, "references": count}
    report = ineligible(tmp_path, retrieval=retrieval)
    assert resolution_codes(report) == ["resolution_not_eligible"]


def test_a_skipped_retrieval_is_not_resolvable(tmp_path: Path) -> None:
    report = ineligible(
        tmp_path, retrieval={"status": "skipped", "failure": FAILURE, "references": 0}
    )
    assert resolution_codes(report) == ["resolution_not_eligible"]


def test_a_size_refusal_fails_the_gate_without_a_resolution_and_unlisted_is_not_waivable(
    tmp_path: Path,
) -> None:
    """Review F4: a size refusal is waivable only through the decision-728 evidence path."""
    size = "bundle_exceeds_client_bound"
    retrieval = {"status": "text_only", "failure": size, "references": 0}
    config = cfg()
    assert size not in config.pm_resolution.eligible_failures
    job = failed_job(tmp_path, retrieval=retrieval)
    judge(job, config)
    report = run(tmp_path, config, fix=FakeFix())
    assert codes(report) == [("references_zero", f"{SMOKE_ROOT}/run-0/gen-1")]
    assert report["resolutions_applied"] == []
    # Even a resolution document does not lift it while the operator config does not list it.
    forced(tmp_path, job, config)
    refused = run(tmp_path, config, fix=FakeFix())
    assert resolution_codes(refused) == ["resolution_not_eligible"]
    assert refused["resolutions_applied"] == []


def test_a_no_concept_job_is_not_resolvable_even_with_a_failure_code(tmp_path: Path) -> None:
    # The merged retrieval answered with zero concepts: that has its own allowlist, never this one.
    config = gate_config(zero_reference_allowed_reasons=[])
    report = ineligible(
        tmp_path, config, record={"merged_vlm": {"retrieval": {"status": "ok", "sent": 0}}}
    )
    assert resolution_codes(report) == ["resolution_not_eligible"]
    # Decision 740: a recorded failure beside no-concept evidence is a contradicted failure,
    # never the allowed no-concept zero and never resolvable.
    assert report["failures"][0]["detail"]["zero_reason"].startswith(
        "retrieval_failed_contradicted:"
    )


def test_dropped_references_are_not_resolvable(tmp_path: Path) -> None:
    retrieval = {
        "status": "text_only",
        "references": 0,
        "failure": FAILURE,
        "reference_trim": {"dropped": [{"id": "x"}]},
    }
    assert resolution_codes(ineligible(tmp_path, retrieval=retrieval)) == [
        "resolution_not_eligible"
    ]


@pytest.mark.parametrize(
    "recorded",
    [
        None,
        "other_failure",
        "Knowledge_Timeout",
        FAILURE + " ",
        FAILURE + "\x00",
        "\N{FULLWIDTH LATIN SMALL LETTER K}nowledge_timeout",
        True,
        5,
        [FAILURE],
        {"c": FAILURE},
        "",
    ],
    ids=repr,
)
def test_a_failure_code_the_job_did_not_record_exactly_is_not_resolvable(
    tmp_path: Path, recorded: Any
) -> None:
    retrieval: dict[str, Any] = {"status": "text_only", "references": 0}
    if recorded is not None:
        retrieval["failure"] = recorded
    report = ineligible(tmp_path, retrieval=retrieval)
    assert resolution_codes(report) == ["resolution_not_eligible"]


def test_a_job_with_no_recorded_cause_stays_refused_for_a_made_up_code(tmp_path: Path) -> None:
    # The resolution names a code the record never had: only the record decides (item 2).
    report = ineligible(tmp_path, retrieval={"status": "text_only", "references": 0})
    assert resolution_codes(report) == ["resolution_not_eligible"]


# final attempt only


def test_only_the_final_attempt_is_read_and_a_superseded_one_costs_no_git_call(
    tmp_path: Path,
) -> None:
    job, config = scenario(tmp_path)
    for index in range(30):
        old = failed_job(
            tmp_path,
            run=f"/old-{index}",
            job_id=f"job-old-{index}",
            created=f"2026-10-29T10:{index:02d}:00Z",
        )
        judge(old, config)
        (old / "pm-resolution.json").write_text("{corrupt", encoding="utf-8")
    fix = FakeFix()
    # The corrupt resolutions of 30 superseded attempts are ignored; the final one is resolved.
    resolve(tmp_path, job, config, fix=fix)
    fix.calls.clear()  # the writer's own check is not the gate's
    report = run(tmp_path, config, fix=fix)
    assert report["verdict"] == "PASS" and len(fix.calls) == 1


def test_a_good_final_attempt_over_corrupt_older_resolutions_needs_no_git(tmp_path: Path) -> None:
    config = cfg(git_command=["no-such-git-binary-xyz"])
    old = failed_job(tmp_path, created="2026-10-29T10:00:00Z")
    judge(old, config)
    (old / "pm-resolution.json").write_text("{corrupt", encoding="utf-8")
    good = zero_job(tmp_path, "gen-1", run="/run-1", job_id="job-new")
    document = json.loads((good / "job.json").read_text("utf-8"))
    document["record"]["retrieval"]["references"] = 3
    (good / "job.json").write_text(json.dumps(document), encoding="utf-8")
    judge(good, config)
    assert run(tmp_path, config)["verdict"] == "PASS"


def test_an_older_resolved_attempt_does_not_hide_a_newer_unresolved_one(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    newer = failed_job(
        tmp_path, run="/run-1", job_id="job-gen-1c", created="2026-10-30T09:00:00-02:00"
    )
    judge(newer, config)
    report = run(tmp_path, config, fix=FakeFix())
    assert codes(report) == [("references_zero", f"{SMOKE_ROOT}/run-1/gen-1")]


def test_equal_instants_are_both_judged(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    twin = failed_job(
        tmp_path, run="/run-1", job_id="job-gen-1d", created="2026-10-30T17:00:00+07:00"
    )
    judge(twin, config)
    report = run(tmp_path, config, fix=FakeFix())
    assert codes(report) == [("references_zero", f"{SMOKE_ROOT}/run-1/gen-1")]
    assert len(report["resolutions_applied"]) == 1


# time


@pytest.mark.parametrize(
    "terminal",
    [
        None,
        "2026-10-30T10:05:00",
        "2026-10-30",
        "soon",
        5,
        "",
        "0001-01-01T00:00:00+23:59",
        "2026-10-30T09:00:00Z",
    ],
    ids=repr,
)
def test_a_terminal_time_that_is_not_proven_is_refused(tmp_path: Path, terminal: Any) -> None:
    config = cfg()
    job = failed_job(tmp_path, terminal_at=terminal)
    judge(job, config)
    forced(tmp_path, job, config)
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == [
        "resolution_terminal_unproven"
    ]


@pytest.mark.parametrize(
    ("decided", "commit_at", "ok"),
    [
        (DECIDED, COMMIT_AT, True),
        (DECIDED, datetime(2026, 10, 30, 10, 5, tzinfo=UTC), True),  # commit == terminal_at
        (DECIDED, datetime(2026, 10, 30, 10, 4, 59, tzinfo=UTC), False),
        (DECIDED, DECIDED, True),  # commit == decided_at
        (DECIDED, DECIDED + timedelta(seconds=1), False),
        (CLOCK, COMMIT_AT, True),  # decided_at == now
        (CLOCK + timedelta(seconds=299), COMMIT_AT, True),  # inside the 300 s skew
        (CLOCK + timedelta(seconds=301), COMMIT_AT, False),
        (datetime(2099, 1, 1, tzinfo=UTC), COMMIT_AT, False),
        (datetime(2026, 10, 30, 10, 0, tzinfo=UTC), COMMIT_AT, False),  # before terminal_at
    ],
)
def test_the_time_order_is_inclusive_at_each_end_and_bounded_by_the_clock(
    tmp_path: Path, decided: datetime, commit_at: datetime, ok: bool
) -> None:
    job, config = scenario(tmp_path)
    facts = res.FixFacts("f" * 40, int(commit_at.timestamp()), (FIX_FILE,))
    resolve(tmp_path, job, config, fix=FakeFix(facts), decided=decided, check_it=False)
    report = run(tmp_path, config, fix=FakeFix(facts))
    assert (report["verdict"] == "PASS") is ok
    if not ok:
        assert resolution_codes(report) == ["resolution_time_invalid"]


@pytest.mark.parametrize(
    "decided_at",
    [
        "0001-01-01T00:00:00+23:59",
        "9999-12-31T23:59:59-23:59",
        "9999-12-31T23:59:59+00:00",
        "0001-01-01T00:00:00Z",
    ],
)
def test_overflow_dates_are_named_refusals_never_an_escaped_exception(
    tmp_path: Path, decided_at: str
) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config, decided_at=decided_at)
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_time_invalid"]


def test_an_absurd_commit_time_is_a_named_refusal(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    huge = FakeFix(res.FixFacts("f" * 40, 2**62, (FIX_FILE,)))
    resolve(tmp_path, job, config, check_it=False)
    assert resolution_codes(run(tmp_path, config, fix=huge)) == ["resolution_time_invalid"]


def test_the_skew_key_changes_the_outcome(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config, decided=CLOCK + timedelta(seconds=100), check_it=False)
    assert run(tmp_path, config, fix=FakeFix())["verdict"] == "PASS"  # 100 s ahead, 300 s allowed
    strict = cfg(max_future_skew_seconds=0)
    assert resolution_codes(run(tmp_path, strict, fix=FakeFix())) == ["resolution_time_invalid"]


# evidence


def test_missing_empty_drifted_and_misplaced_evidence_is_refused(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    target = tmp_path / EVIDENCE

    def outcome() -> list[str]:
        return resolution_codes(run(tmp_path, config, fix=FakeFix()))

    target.write_bytes(b"{}")  # hash drift
    assert outcome() == ["resolution_evidence_hash_mismatch"]
    target.write_bytes(b"")  # a non-empty regular file is required even with a matching digest
    document = json.loads((job / "pm-resolution.json").read_text("utf-8"))
    document["evidence"]["sha256"] = hashlib.sha256(b"").hexdigest()
    (job / "pm-resolution.json").write_text(json.dumps(document), encoding="utf-8")
    assert outcome() == ["resolution_evidence_invalid"]
    target.unlink()
    assert outcome() == ["resolution_evidence_missing"]
    target.mkdir()
    assert outcome() == ["resolution_evidence_invalid"]


@pytest.mark.parametrize(
    "path",
    [
        "data/timing.json",
        "../timing.json",
        ".secrets/x.json",
        "/etc/hosts",
        "a\x00b",
        ".tmp/pm-state-evil/x.json",
    ],
)
def test_evidence_outside_the_configured_roots_is_refused(tmp_path: Path, path: str) -> None:
    job, config = scenario(tmp_path)
    document = resolve(tmp_path, job, config)
    document["evidence"]["path"] = path
    (job / "pm-resolution.json").write_text(json.dumps(document), encoding="utf-8")
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_evidence_invalid"]


@pytest.mark.parametrize(
    "file",
    ["job.json", "terminal.json", "pm-verdict.json", "pm-resolution.json", "deliverable.png"],
)
def test_a_file_of_the_job_directory_is_no_evidence(tmp_path: Path, file: str) -> None:
    job, config = scenario(tmp_path)
    document = resolve(tmp_path, job, config)
    inside = (job / file).relative_to(tmp_path).as_posix()
    document["evidence"] = {
        "path": inside,
        "sha256": hashlib.sha256((job / file).read_bytes()).hexdigest(),
    }
    (job / "pm-resolution.json").write_text(json.dumps(document), encoding="utf-8")
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_evidence_invalid"]


def test_a_linked_evidence_file_or_directory_is_refused(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    document = resolve(tmp_path, job, config)
    real = tmp_path / ".tmp" / "pm-state" / "real.json"
    real.write_bytes(b"x")
    link = tmp_path / ".tmp" / "pm-state" / "link.json"
    try:
        os.symlink(real, link)
    except OSError:
        pytest.skip("symlinks are not available here")
    document["evidence"] = {
        "path": ".tmp/pm-state/link.json",
        "sha256": hashlib.sha256(b"x").hexdigest(),
    }
    (job / "pm-resolution.json").write_text(json.dumps(document), encoding="utf-8")
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_evidence_invalid"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs a POSIX fifo")
def test_a_fifo_evidence_is_refused_without_blocking(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    document = resolve(tmp_path, job, config)
    fifo = tmp_path / ".tmp" / "pm-state" / "pipe"
    if sys.platform != "win32":
        os.mkfifo(fifo)
    document["evidence"] = {"path": ".tmp/pm-state/pipe", "sha256": "c" * 64}
    (job / "pm-resolution.json").write_text(json.dumps(document), encoding="utf-8")
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_evidence_invalid"]


def test_the_evidence_keys_change_the_outcome(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    assert run(tmp_path, config, fix=FakeFix())["verdict"] == "PASS"
    assert resolution_codes(run(tmp_path, cfg(max_evidence_bytes=5), fix=FakeFix())) == [
        "resolution_evidence_invalid"
    ]
    narrow = cfg(evidence_roots=["runs"])
    assert resolution_codes(run(tmp_path, narrow, fix=FakeFix())) == ["resolution_evidence_invalid"]


# the resolution file


def test_a_resolution_file_that_is_not_one_clean_object_is_invalid(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    path = job / "pm-resolution.json"
    good = json.dumps(resolve(tmp_path, job, config))
    for text in (
        "",
        "[]",
        "{",
        "1",
        '{"a":1,"a":2}',
        "NaN",
        good.replace("{", '{"x":NaN,', 1),
        "[" * 5000,
    ):
        path.write_text(text, encoding="utf-8")
        assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_invalid"], (
            text[:20]
        )
    path.write_text(good + " " * 1_100_000, encoding="utf-8")  # larger than max_record_bytes
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_invalid"]
    path.unlink()
    path.mkdir()
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_invalid"]


def test_a_linked_resolution_file_is_invalid(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    document = resolve(tmp_path, job, config)
    (job / "elsewhere.json").write_text(json.dumps(document), encoding="utf-8")
    (job / "pm-resolution.json").unlink()
    try:
        os.symlink(job / "elsewhere.json", job / "pm-resolution.json")
    except OSError:
        pytest.skip("symlinks are not available here")
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == ["resolution_invalid"]


def test_the_file_name_key_is_the_only_source_of_the_name(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    other = cfg(file_name="resolution-b.json")
    assert resolution_codes(run(tmp_path, other, fix=FakeFix())) == []
    assert codes(run(tmp_path, other, fix=FakeFix())) == [
        ("references_zero", f"{SMOKE_ROOT}/run-0/gen-1")
    ]


def test_a_huge_reason_never_reaches_the_report(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config, reason="r" * 500_000)
    report = run(tmp_path, config, fix=FakeFix())
    assert report["verdict"] == "PASS" and len(json.dumps(report)) < 5000


# one guarded boundary


@pytest.mark.parametrize("error", [RuntimeError("boom"), OverflowError("big"), KeyError("k")])
def test_an_unexpected_exception_is_a_named_finding_never_a_crash(
    tmp_path: Path, error: Exception
) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    report = run(tmp_path, config, fix=FakeFix(error=error))
    assert resolution_codes(report) == ["resolution_internal_error"]
    assert report["verdict"] == "FAIL" and "boom" not in json.dumps(report)


def test_a_named_git_refusal_keeps_its_own_code(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)
    fake = FakeFix(error=res.ResolutionRefusal(res.CODE_COMMIT_ANCESTRY))
    assert resolution_codes(run(tmp_path, config, fix=fake)) == [res.CODE_COMMIT_ANCESTRY]


def test_the_gate_writes_nothing(tmp_path: Path) -> None:
    job, config = scenario(tmp_path)
    resolve(tmp_path, job, config)

    def snapshot() -> dict[str, tuple[int, int]]:
        return {
            str(p): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*")
            if p.is_file()
        }

    before = snapshot()
    run(tmp_path, config, fix=FakeFix())
    assert snapshot() == before


# config


def test_the_committed_example_block_loads_and_lists_every_field() -> None:
    config = gate.load_config(EXAMPLE)
    assert set(block()) == set(res.PmResolutionConfig.model_fields)
    assert FAILURE in config.pm_resolution.eligible_failures


def write_config(tmp_path: Path, document: dict[str, Any]) -> Path:
    path = tmp_path / "gate.yaml"
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    return path


@pytest.mark.parametrize("name", sorted(res.PmResolutionConfig.model_fields))
def test_a_missing_block_field_is_refused_and_named(
    tmp_path: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    document = yaml.safe_load(EXAMPLE.read_text("utf-8"))
    del document["pm_resolution"][name]
    with pytest.raises(ToolError, match="verdict_gate_config_invalid"):
        gate.load_config(write_config(tmp_path, document))
    assert f"pm_resolution.{name}" in capsys.readouterr().err


def test_a_config_without_the_block_is_refused_and_the_block_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = yaml.safe_load(EXAMPLE.read_text("utf-8"))
    del document["pm_resolution"]
    with pytest.raises(ToolError, match="verdict_gate_config_invalid"):
        gate.load_config(write_config(tmp_path, document))
    assert "pm_resolution" in capsys.readouterr().err


BAD_CODES = [
    "no_concept_matched", "all_references_dropped", "reason_unrecorded", "no_reference_sent",
    "has_references", "retrieval_skipped", "references_unrecorded", "", " x", "x\n", "é", "x" * 65,
]  # fmt: skip
BAD_PATHS = [
    "src", ".", "src/image_correction", "/abs/a/b", "../a/b/c", "a/b/../c", "a\\b\\c.py",
    ":(glob)src/**/x", "src/*/x.py", "src/[a]/x.py", "-x/a/b", ".git/a/b", "src//a/b", "a/b/c.",
    "a/b/c ", "src/a/b:stream", "a/b/", "", "./a/b/c",
]  # fmt: skip


@pytest.mark.parametrize(
    "change",
    [
        *({"eligible_failures": {code: [FIX_FILE]}} for code in BAD_CODES),
        *({"eligible_failures": {FAILURE: [path]}} for path in BAD_PATHS),
        {"eligible_failures": {}},
        {"eligible_failures": {FAILURE: []}},
        {"eligible_failures": {FAILURE: [FIX_FILE, FIX_FILE]}},
        {"eligible_failures": [FAILURE]},
        *({"planner_fix_paths": [path]} for path in BAD_PATHS),
        {"planner_fix_paths": []},
        {"planner_fix_paths": [1]},
        {"planner_fix_paths": PLANNER_FILE},
        {"planner_fix_paths": [PLANNER_FILE, PLANNER_FILE.upper()]},
        {"planner_fix_paths": [".tmp/pm-state/replacement_planner.py"]},
        {"planner_provider_fix_paths": []},
        {"planner_provider_fix_paths": ["../src/claude_schema.py"]},
        {"planner_provider_fix_paths": [PROVIDER_FILE, PROVIDER_FILE.upper()]},
        {"planner_provider_fix_paths": [".tmp/pm-state/claude_schema.py"]},
        {"file_name": "job.json"},
        {"file_name": "Terminal.JSON"},
        {"file_name": "deliverable.json"},
        {"file_name": "pm-verdict.json"},
        {"file_name": "PM-Verdict.json"},
        {"file_name": "../x.json"},
        {"file_name": "a b.json"},
        # F6: a name that is a directory, a device, an alias or too short to be a plain name.
        *({"file_name": name} for name in ("..", ".", "NUL", "nul.json", "COM1.txt", "x.", ".x")),
        {"git_timeout_seconds": threading.TIMEOUT_MAX * 2},
        {"git_timeout_seconds": 1e10},
        # F1: a root that is the project, outside it, an alias, or holds the fixed source.
        *(
            {"evidence_roots": [root]}
            for root in (
                ".",
                "..",
                "/",
                "../x",
                "/abs/x",
                "a/../b",
                "src",
                "src/image_correction",
                "SRC",
                "src/image_correction/embedding_server.py",
                "x:y",
                "a//b",
                "-x",
            )
        ),
        {"evidence_roots": [".tmp/pm-state", ".TMP/pm-state"]},
        # R-2 F4: the depth is a required validated key and the fix paths must reach it.
        *({"min_fix_path_depth": depth} for depth in (0, -1, True, "3", 3.0, 4)),
        {"eligible_failures": {FAILURE: ["src/image_correction"]}},
        # F2: a configured spelling of a cause or reason name, however it is cased or separated.
        *(
            {"eligible_failures": {code: [FIX_FILE]}}
            for code in (
                "No-Concept-Matched",
                "NO_CONCEPT_MATCHED",
                "no concept matched",
                "Reason.Unrecorded",
                "retrieval-skipped",
                "HAS_REFERENCES",
            )
        ),
        {"evidence_roots": []},
        {"evidence_roots": [""]},
        {"evidence_roots": ["runs", "runs"]},
        {"max_evidence_bytes": 0},
        {"max_evidence_bytes": True},
        {"max_evidence_bytes": "5"},
        {"git_command": []},
        {"git_command": [""]},
        {"git_command": ["-c"]},
        {"git_command": ["git", "--exec-path=x"]},
        {"git_timeout_seconds": 0},
        {"git_timeout_seconds": -1},
        {"git_timeout_seconds": True},
        {"git_timeout_seconds": float("nan")},
        {"git_timeout_seconds": float("inf")},
        {"max_git_output_bytes": 0},
        {"max_git_output_bytes": False},
        {"max_future_skew_seconds": -1},
        {"max_future_skew_seconds": True},
        {"unknown_key": 1},
    ],
    ids=repr,
)
def test_an_invalid_block_value_is_refused(tmp_path: Path, change: dict[str, Any]) -> None:
    document = yaml.safe_load(EXAMPLE.read_text("utf-8"))
    document["pm_resolution"] = {**document["pm_resolution"], **change}
    with pytest.raises(ToolError, match="verdict_gate_config_invalid"):
        gate.load_config(write_config(tmp_path, document))


def test_the_eligible_failures_key_changes_the_outcome(tmp_path: Path) -> None:
    other = cfg(eligible_failures={"embedding_http_504": ["src/pkg/sub/fix.py"]})
    job = failed_job(
        tmp_path,
        retrieval={"status": "text_only", "references": 0, "failure": "embedding_http_504"},
    )
    judge(job, other)
    facts = res.FixFacts("f" * 40, int(COMMIT_AT.timestamp()), ("src/pkg/sub/fix.py",))
    fix = FakeFix(facts)
    resolve(tmp_path, job, other, fix=fix)
    assert run(tmp_path, other, fix=fix)["verdict"] == "PASS"
    assert fix.calls[-1][1] == ("src/pkg/sub/fix.py",)
    assert resolution_codes(run(tmp_path, cfg(), fix=FakeFix())) == ["resolution_not_eligible"]


# property: only the exact bound values lift

PROPERTY = settings(
    max_examples=80, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None
)
JSON_VALUES = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.text(max_size=70),
    st.lists(st.integers(), max_size=2),
)


@PROPERTY
@pytest.mark.parametrize(
    ("job_factory", "key_name", "code"),
    [
        (planner_job, "planner_fix_paths", PLANNER_CODE),
        (claude_planner_job, "planner_provider_fix_paths", PROVIDER_CODE),
    ],
)
@given(key=st.sampled_from(["sent", "wire_sent", "user_sent"]), count=JSON_VALUES)
def test_property_planner_resolution_needs_strict_zero_send_counts(
    job_factory: Any, key_name: str, code: str, key: str, count: Any, tmp_path_factory: Any
) -> None:
    root = tmp_path_factory.mktemp("planner")
    config = cfg(**{key_name: [FIX_FILE]})
    payload = {"sent": 0, "wire_sent": 0, "user_sent": 0, key: count}
    job = job_factory(root, record_fields={"reference_payload": payload})
    document = resolve(root, job, config, check_it=False, kind="planner_failure", failure_code=code)
    assert (direct(root, job, config, document) is None) == (type(count) is int and count == 0)


def direct(
    root: Path, job: Path, config: gate.VerdictGateConfig, document: dict[str, Any]
) -> str | None:
    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    try:
        res.check_resolution(
            document,
            facts,
            root=root,
            job_dir=job,
            config=config.pm_resolution,
            git=FakeFix(),
            now_seconds=CLOCK.timestamp(),
        )
    except res.ResolutionRefusal as refusal:
        return refusal.code
    return None


@PROPERTY
@given(
    field=st.sampled_from(
        [
            *sorted(res.RESOLUTION_KEYS - {"reason", "decided_at", "evidence"}),
            "evidence.path",
            "evidence.sha256",
        ]
    ),
    value=JSON_VALUES,
)
def test_property_only_the_exact_bound_values_resolve(
    field: str, value: Any, tmp_path_factory: Any
) -> None:
    root = tmp_path_factory.mktemp("prop")
    job, config = scenario(root)
    document = resolve(root, job, config)
    changed = json.loads(json.dumps(document))
    target, _, leaf = field.partition(".")
    holder = changed["evidence"] if leaf else changed
    holder[leaf or target] = value
    outcome = direct(root, job, config, changed)
    assert (outcome is None) == (
        json.dumps(changed, sort_keys=True) == json.dumps(document, sort_keys=True)
    )


@PROPERTY
@given(reason=st.one_of(st.none(), st.integers(), st.text(max_size=40)))
def test_property_a_reason_is_any_non_empty_string(reason: Any, tmp_path_factory: Any) -> None:
    root = tmp_path_factory.mktemp("prop")
    job, config = scenario(root)
    document = {**resolve(root, job, config), "reason": reason}
    outcome = direct(root, job, config, document)
    assert (outcome is None) == (isinstance(reason, str) and bool(reason.strip()))


@PROPERTY
@given(
    status=st.sampled_from(["skipped", "text_only", "references"]),
    count=st.sampled_from([0, 1, 2, *ODD_COUNTS]),
    failure=st.sampled_from([FAILURE, "other", None, "Knowledge_Timeout", 5, True]),
    no_concept=st.booleans(),
    dropped=st.booleans(),
)
def test_property_a_zero_reference_job_resolves_iff_the_record_proves_the_cause(
    status: str, count: Any, failure: Any, no_concept: bool, dropped: bool, tmp_path_factory: Any
) -> None:
    root = tmp_path_factory.mktemp("prop")
    retrieval: dict[str, Any] = {"status": status, "references": count}
    if failure is not None:
        retrieval["failure"] = failure
    if dropped:
        retrieval["reference_trim"] = {"dropped": [{"id": "x"}]}
    record = {"merged_vlm": {"retrieval": {"status": "ok", "sent": 0}}} if no_concept else None
    config = cfg()
    job = failed_job(root, retrieval=retrieval, record=record)
    judge(job, config)
    forced(root, job, config)
    document = json.loads((job / "pm-resolution.json").read_text("utf-8"))
    document["failure_code"] = FAILURE
    expected = (
        status != "skipped"
        and type(count) is int
        and count == 0
        and failure == FAILURE
        and type(failure) is str
        and not no_concept
        and not dropped
    )
    assert (direct(root, job, config, document) is None) == expected


# the writer


def test_the_writer_takes_the_failure_code_from_the_record_and_has_no_option_for_it() -> None:
    with pytest.raises(SystemExit):
        writer.main(["--failure-code", "x"])


def test_the_writer_refuses_an_ineligible_job_before_writing(tmp_path: Path) -> None:
    config = cfg()
    job = failed_job(tmp_path, retrieval={"status": "skipped", "failure": FAILURE, "references": 0})
    evidence(tmp_path)
    with pytest.raises(res.ResolutionRefusal) as caught:
        writer.prepare(
            tmp_path,
            job,
            config.pm_resolution,
            record_limit=config.max_record_bytes,
            fix_commit=FIX_COMMIT,
            evidence=EVIDENCE,
            reason="x",
            decided_at=DECIDED,
            git=FakeFix(),
        )
    assert caught.value.code == "resolution_not_eligible"
    assert not (job / "pm-resolution.json").exists()


def test_the_writer_record_is_accepted_by_the_gate_and_never_overwrites_silently(
    tmp_path: Path,
) -> None:
    job, config = scenario(tmp_path)
    evidence(tmp_path)
    document = writer.prepare(
        tmp_path,
        job,
        config.pm_resolution,
        record_limit=config.max_record_bytes,
        fix_commit=FIX_COMMIT,
        evidence=EVIDENCE,
        reason="  fixed and measured  ",
        decided_at=DECIDED,
        git=FakeFix(),
    )
    path = job / "pm-resolution.json"
    writer.write_resolution(path, document, replace=False)
    assert run(tmp_path, config, fix=FakeFix())["verdict"] == "PASS"
    with pytest.raises(ToolError, match="resolution_exists"):
        writer.write_resolution(path, document, replace=False)
    first = path.read_bytes()
    writer.write_resolution(path, {**document, "reason": "second"}, replace=True)
    kept = [p for p in job.iterdir() if ".superseded-" in p.name]
    assert len(kept) == 1 and kept[0].read_bytes() == first
    assert json.loads(path.read_text("utf-8"))["reason"] == "second"


@pytest.mark.parametrize("failing", ["link", "replace"])
def test_a_failed_write_leaves_no_record_and_no_temporary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    job, _ = scenario(tmp_path)
    path = job / "pm-resolution.json"

    def broken(*args: Any, **kwargs: Any) -> None:
        raise OSError("disk")

    monkeypatch.setattr(os, failing, broken)
    with pytest.raises(OSError, match="disk"):
        writer.write_resolution(path, {"a": 1}, replace=failing == "replace")
    assert not path.exists() and not [p for p in job.iterdir() if p.name.endswith(".part")]


# real git (tiny temporary repositories; the gate only reads)

GIT_ENV = {
    **{k: os.environ[k] for k in res.INHERITED_ENV if k in os.environ},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}  # fmt: skip
BASE_AT = "2026-10-30T08:00:00+00:00"
FIX_AT = "2026-10-30T11:00:00+00:00"


def git(root: Path, *args: str, at: str | None = None) -> str:
    env = dict(GIT_ENV)
    if at:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = at
    done = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
        cwd=root,
        env=env,
        capture_output=True,
        check=True,
        timeout=60,
    )
    return done.stdout.decode("utf-8").strip()


def commit(root: Path, files: dict[str, bytes | None], at: str = FIX_AT, message: str = "m") -> str:
    for name, data in files.items():
        target = root / name
        if data is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        git(root, "add", "-A", "--", name)
    git(root, "commit", "-q", "-m", message, at=at)
    return git(root, "rev-parse", "HEAD")


def init_repo(root: Path) -> str:
    git(root, "init", "-q", "-b", "main")
    return commit(
        root,
        {
            FIX_FILE: b"v0\n",
            FIX_FILE + ".bak": b"b0\n",
            "src/image_correction/other.py": b"o\n",
            "docs/readme.md": b"d\n",
        },
        at=BASE_AT,
    )


def real_scenario(
    tmp_path: Path, **block_overrides: Any
) -> tuple[Path, gate.VerdictGateConfig, str]:
    init_repo(tmp_path)
    fix = commit(tmp_path, {FIX_FILE: b"v1 fixed\n"})
    config = cfg(**block_overrides)
    job = failed_job(tmp_path)
    judge(job, config)
    return job, config, fix


def real_resolution(
    root: Path, job: Path, config: gate.VerdictGateConfig, commit_id: str, **tamper: Any
) -> None:
    name = evidence(root)
    facts = res.read_job(
        job, config.max_record_bytes, job_file="job.json", terminal_file="terminal.json"
    )
    document = writer.build_resolution(
        facts,
        fix_commit=commit_id,
        evidence_path=name,
        evidence_sha256=hashlib.sha256((root / name).read_bytes()).hexdigest(),
        reason="fixed and measured",
        decided_at=DECIDED,
    )
    (job / "pm-resolution.json").write_text(json.dumps({**document, **tamper}), encoding="utf-8")


def real_run(root: Path, config: gate.VerdictGateConfig) -> dict[str, Any]:
    return run(root, config)


def tree_snapshot(root: Path) -> dict[str, tuple[int, int]]:
    return {
        str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in root.rglob("*")
        if p.is_file()
    }


def test_real_git_accepts_the_fix_and_changes_nothing(tmp_path: Path) -> None:
    job, config, fix = real_scenario(tmp_path)
    real_resolution(tmp_path, job, config, fix)
    before = tree_snapshot(tmp_path)
    report = real_run(tmp_path, config)
    assert report["verdict"] == "PASS", report["failures"]
    (applied,) = report["resolutions_applied"]
    assert applied["head"] == git(tmp_path, "rev-parse", "HEAD")
    assert applied["matched_fix_paths"] == [FIX_FILE]
    assert tree_snapshot(tmp_path) == before  # also .git: no index refresh, no lock, no gc


def test_a_later_commit_editing_the_fix_file_does_not_void_the_resolution(tmp_path: Path) -> None:
    job, config, fix = real_scenario(tmp_path)
    commit(tmp_path, {FIX_FILE: b"v2 later change\n"}, at="2026-10-30T11:30:00+00:00")
    real_resolution(tmp_path, job, config, fix)
    assert real_run(tmp_path, config)["verdict"] == "PASS"


def test_an_uncommitted_edit_staged_or_not_of_a_fix_file_is_refused(tmp_path: Path) -> None:
    job, config, fix = real_scenario(tmp_path)
    real_resolution(tmp_path, job, config, fix)
    (tmp_path / FIX_FILE).write_bytes(b"dirty\n")
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_WORKTREE]
    git(tmp_path, "add", "--", FIX_FILE)
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_WORKTREE]


def test_a_later_commit_that_deletes_the_fix_file_is_refused(tmp_path: Path) -> None:
    job, config, fix = real_scenario(tmp_path)
    commit(tmp_path, {FIX_FILE: None}, at="2026-10-30T11:30:00+00:00")
    real_resolution(tmp_path, job, config, fix)
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_WORKTREE]


def test_a_commit_that_is_not_an_ancestor_of_head_is_refused(tmp_path: Path) -> None:
    init_repo(tmp_path)
    git(tmp_path, "checkout", "-q", "-b", "side")
    side = commit(tmp_path, {FIX_FILE: b"side fix\n"})
    git(tmp_path, "checkout", "-q", "main")
    config = cfg()
    job = failed_job(tmp_path)
    judge(job, config)
    real_resolution(tmp_path, job, config, side)
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_COMMIT_ANCESTRY]


def test_ids_that_are_not_the_commit_itself_are_refused(tmp_path: Path) -> None:
    job, config, fix = real_scenario(tmp_path)
    git(tmp_path, "tag", "-a", "-m", "t", "v1", fix, at=FIX_AT)
    candidates = {
        "unknown": "b" * 40,
        "annotated tag object": git(tmp_path, "rev-parse", "v1"),
        "tree": git(tmp_path, "rev-parse", f"{fix}^{{tree}}"),
        "blob": git(tmp_path, "rev-parse", f"{fix}:{FIX_FILE}"),
    }
    for label, candidate in candidates.items():
        real_resolution(tmp_path, job, config, candidate)
        assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_COMMIT_UNKNOWN], label


def test_a_ref_named_like_a_commit_id_does_not_redirect_the_id(tmp_path: Path) -> None:
    job, config, fix = real_scenario(tmp_path)
    decoy = "c" * 40
    git(tmp_path, "update-ref", f"refs/heads/{decoy}", fix + "~1")
    real_resolution(tmp_path, job, config, decoy)
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_COMMIT_UNKNOWN]


def test_a_merge_and_a_root_commit_are_not_single_parent_fixes(tmp_path: Path) -> None:
    base = init_repo(tmp_path)
    git(tmp_path, "checkout", "-q", "-b", "side")
    commit(tmp_path, {FIX_FILE: b"side\n"})
    git(tmp_path, "checkout", "-q", "main")
    commit(tmp_path, {"docs/readme.md": b"d2\n"})
    git(tmp_path, "merge", "-q", "--no-ff", "-m", "merge", "side", at=FIX_AT)
    merge = git(tmp_path, "rev-parse", "HEAD")
    config = cfg()
    job = failed_job(tmp_path)
    judge(job, config)
    for commit_id in (merge, base):
        real_resolution(tmp_path, job, config, commit_id)
        assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_COMMIT_PARENTS]


def test_a_replace_ref_cannot_turn_a_merge_into_a_single_parent_commit(tmp_path: Path) -> None:
    init_repo(tmp_path)
    git(tmp_path, "checkout", "-q", "-b", "side")
    commit(tmp_path, {FIX_FILE: b"side\n"})
    git(tmp_path, "checkout", "-q", "main")
    other = commit(tmp_path, {"docs/readme.md": b"d2\n"})
    git(tmp_path, "merge", "-q", "--no-ff", "-m", "merge", "side", at=FIX_AT)
    merge = git(tmp_path, "rev-parse", "HEAD")
    git(tmp_path, "replace", merge, other)
    config = cfg()
    job = failed_job(tmp_path)
    judge(job, config)
    real_resolution(tmp_path, job, config, merge)
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_COMMIT_PARENTS]


def test_delete_only_mode_only_and_unrelated_commits_do_not_touch_the_fix_path(
    tmp_path: Path,
) -> None:
    init_repo(tmp_path)
    config = cfg()
    job = failed_job(tmp_path)
    judge(job, config)
    deleted = commit(tmp_path, {FIX_FILE + ".bak": None})
    # A real deletion of a configured fix file is no fix either (and the file is gone from HEAD).
    removable = "src/image_correction/qwen_embedding_backend.py"
    commit(tmp_path, {removable: b"x\n"})
    removed = commit(tmp_path, {removable: None})
    git(tmp_path, "update-index", "--chmod=+x", "--", FIX_FILE)
    git(tmp_path, "commit", "-q", "-m", "mode", at=FIX_AT)
    moded = git(tmp_path, "rev-parse", "HEAD")
    docs = commit(tmp_path, {"docs/readme.md": b"d2\n"})
    prefix = commit(tmp_path, {"src/image_correction/embedding_server.pyc": b"x\n"})
    for label, commit_id in {
        "delete": deleted,
        "removed fix file": removed,
        "mode": moded,
        "docs": docs,
        "prefix": prefix,
    }.items():
        real_resolution(tmp_path, job, config, commit_id)
        assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_FIX_PATH], label


def test_fix_paths_match_at_a_path_boundary_and_case_sensitively(tmp_path: Path) -> None:
    init_repo(tmp_path)
    fix = commit(tmp_path, {"src/image_correction/sub dir/mô đun.py": b"x\n"})
    job = failed_job(tmp_path)
    for paths, ok in (
        (["src/image_correction/sub dir"], True),  # a directory, with a space
        (["src/image_correction/sub dir/mô đun.py"], True),  # non-ASCII file
        (["src/image_correction/sub"], False),  # string prefix, not a path boundary
        (["src/Image_Correction/sub dir"], False),  # wrong case
        (["src/image_correction/sub dir/mô đun.py/x"], False),
    ):
        config = cfg(eligible_failures={FAILURE: paths})
        judge(job, config)
        real_resolution(tmp_path, job, config, fix)
        report = real_run(tmp_path, config)
        assert (report["verdict"] == "PASS") is ok, paths
        if not ok:
            assert resolution_codes(report) == [res.CODE_FIX_PATH]


def test_a_shallow_checkout_is_refused(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    init_repo(source)
    fix = commit(source, {FIX_FILE: b"v1\n"})
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--depth", "1", source.as_uri(), str(clone))
    config = cfg()
    job = failed_job(clone)
    judge(job, config)
    real_resolution(clone, job, config, fix)
    assert resolution_codes(real_run(clone, config)) == [res.CODE_GIT_SHALLOW]


def test_a_root_inside_another_repository_is_refused(tmp_path: Path) -> None:
    _, config, fix = real_scenario(tmp_path)
    inner = tmp_path / "inner"
    inner.mkdir()
    inner_job = failed_job(inner)
    judge(inner_job, config)
    real_resolution(inner, inner_job, config, fix)
    assert resolution_codes(real_run(inner, config)) == [res.CODE_GIT_TOPLEVEL]


def test_decoy_git_environment_variables_change_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    init_repo(decoy)
    root = tmp_path / "real"
    root.mkdir()
    init_repo(root)
    fix = commit(root, {FIX_FILE: b"v1 fixed\n"})
    config = cfg()
    job = failed_job(root)
    judge(job, config)
    real_resolution(root, job, config, fix)
    trace = tmp_path / "trace.log"
    decoys = {
        "GIT_DIR": decoy / ".git",
        "GIT_WORK_TREE": decoy,
        "GIT_INDEX_FILE": decoy / "idx",
        "GIT_OBJECT_DIRECTORY": decoy / ".git" / "objects",
        "GIT_NAMESPACE": "x",
        "GIT_REPLACE_REF_BASE": "refs/nothing/",
        "GIT_SHALLOW_FILE": decoy / "shallow",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.worktree",
        "GIT_CONFIG_VALUE_0": decoy,
        "GIT_EXEC_PATH": decoy,
        "GIT_TRACE": trace,
        "GIT_EXTERNAL_DIFF": "false",
        "HOME": decoy,
        "XDG_CONFIG_HOME": decoy,
        "USERPROFILE": decoy,
    }
    for name, value in decoys.items():
        monkeypatch.setenv(name, str(value))
    environment = res._git_env()
    assert set(environment) <= {*res.INHERITED_ENV, *res.GIT_ENV, "GIT_CONFIG_GLOBAL"}
    assert real_run(root, config)["verdict"] == "PASS"
    assert not trace.exists() and not (decoy / "idx").exists()


# git failures with a scripted fake git (never live evidence)

FAKE_GIT = """
import pathlib, sys, time
here = pathlib.Path(__file__).parent
mode = (here / "mode.txt").read_text().strip()
args = sys.argv[1:]
while args and args[0] in {"-C", "-c", "--no-replace-objects", "--literal-pathspecs"}:
    args = args[2:] if args[0] in {"-C", "-c"} else args[1:]
sub = args[0] if args else ""
with (here / "calls.txt").open("a") as log:
    log.write(sub + "\\n")
sys.stdout.reconfigure(newline="\\n")  # git prints LF on every platform
out = sys.stdout
if sub == "--version":
    versions = {"old": "git version 2.10.0", "garbage": "not git"}
    out.write(versions.get(mode, "git version 2.55.0") + "\\n")
elif sub == "rev-parse" and args[1] == "--show-toplevel":
    out.write((here / "root.txt").read_text())
elif sub == "rev-parse" and args[1] == "--is-shallow-repository":
    if mode == "sleep":
        for _ in range(300):
            (here / "beat.txt").write_text(str(time.time()))
            time.sleep(0.1)
    out.write("false\\n")
elif sub == "rev-parse":
    asked = args[-1].replace("^{commit}", "")
    out.write(("f" * 40 if asked == "HEAD" else asked) + "\\n")
elif sub == "show":
    out.write(args[-1] + "\\n" + "9" * 40 + "\\n" + (here / "ct.txt").read_text() + "\\n")
elif sub == "merge-base":
    sys.exit({"anc1": 1, "anc128": 128}.get(mode, 0))
elif sub == "diff-tree":
    fixed = "src/image_correction/embedding_server.py"
    row = ":100644 100644 " + "1" * 40 + " " + "2" * 40 + " M\\0" + fixed + "\\0"
    out.write("x" * 3_000_000 if mode == "huge" else row)
elif sub == "ls-tree":
    out.write("src/image_correction/embedding_server.py\\0")
elif sub == "ls-files":
    if "-v" in args:
        flag = "h" if mode == "assume" else "H"
        out.write(flag + " src/image_correction/embedding_server.py\\0")
"""


def fake_git(tmp_path: Path, mode: str) -> tuple[Path, gate.VerdictGateConfig]:
    folder = tmp_path / "fakegit"
    folder.mkdir()
    (folder / "fake_git.py").write_text(FAKE_GIT, encoding="utf-8")
    (folder / "mode.txt").write_text(mode, encoding="utf-8")
    (folder / "root.txt").write_text(str(tmp_path.resolve()) + "\n", encoding="utf-8")
    (folder / "ct.txt").write_text(str(int(COMMIT_AT.timestamp())), encoding="utf-8")
    config = cfg(
        git_command=[sys.executable, str(folder / "fake_git.py")],
        git_timeout_seconds=2,
        max_git_output_bytes=100_000,
    )
    job = failed_job(tmp_path)
    judge(job, config)
    resolve(tmp_path, job, config, check_it=False)
    return folder, config


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("ok", None),
        ("anc1", res.CODE_COMMIT_ANCESTRY),
        ("anc128", res.CODE_GIT_FAILED),  # an infrastructure failure is not "not an ancestor"
        ("huge", res.CODE_GIT_OUTPUT),
        ("old", res.CODE_GIT_OLD),
        ("garbage", res.CODE_GIT_FAILED),
        ("assume", res.CODE_WORKTREE),  # an index flag on the fix file hides edits from status
    ],
)
def test_a_scripted_git_maps_each_failure_to_its_own_code(
    tmp_path: Path, mode: str, expected: str | None
) -> None:
    _, config = fake_git(tmp_path, mode)
    report = run(tmp_path, config)
    assert resolution_codes(report) == ([] if expected is None else [expected])
    assert (report["verdict"] == "PASS") is (expected is None)


def test_a_hanging_git_is_killed_at_the_configured_timeout(tmp_path: Path) -> None:
    folder, config = fake_git(tmp_path, "sleep")
    started = time.monotonic()
    assert resolution_codes(run(tmp_path, config)) == [res.CODE_GIT_TIMEOUT]
    assert time.monotonic() - started < 20
    beat = folder / "beat.txt"
    time.sleep(1.0)
    first = beat.read_text(encoding="utf-8")
    time.sleep(1.0)
    assert beat.read_text(encoding="utf-8") == first  # the child no longer runs


def test_a_missing_or_relative_git_is_unavailable(tmp_path: Path) -> None:
    commands = (["no-such-git-binary-xyz"], ["./git"], ["sub/git"], [str(tmp_path / "absent-git")])
    for index, command in enumerate(commands):
        root = tmp_path / f"case{index}"
        root.mkdir()
        job, config = scenario(root, cfg(git_command=command))
        resolve(root, job, config, check_it=False)
        assert resolution_codes(run(root, config)) == [res.CODE_GIT_UNAVAILABLE], command


# the CLI against real git


def test_the_cli_writes_a_record_the_gate_accepts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    job, config, fix = real_scenario(tmp_path)
    evidence(tmp_path)
    (tmp_path / "configs").mkdir()
    path = tmp_path / "configs" / "gate.yaml"
    path.write_text(EXAMPLE.read_text("utf-8"), encoding="utf-8")

    def argv(job_dir: str, *extra: str) -> list[str]:
        return [
            *("--project-root", str(tmp_path), "--config", str(path)),
            *("--job-dir", job_dir, "--fix-commit", fix),
            *("--evidence", EVIDENCE, "--reason", "fixed and measured"),
            *extra,
        ]

    relative = job.relative_to(tmp_path).as_posix()
    assert writer.main(argv(relative)) == 0
    document = json.loads((job / "pm-resolution.json").read_text("utf-8"))
    assert document["failure_code"] == FAILURE and document["fix_commit"] == fix
    # The writer stamps the real clock, so the gate is asked at the real time.
    assert run(tmp_path, config, now=datetime.now(UTC))["verdict"] == "PASS"
    assert writer.main(argv(relative)) == 2  # exists, no --replace
    assert "resolution_exists" in capsys.readouterr().out
    assert writer.main(argv(relative, "--replace")) == 0
    assert len([p for p in job.iterdir() if ".superseded-" in p.name]) == 1
    assert writer.main(argv("runs/absent")) == 2


# fix round (review notes F1-F6)


def test_a_near_name_that_is_no_known_cause_is_matched_exactly_like_any_code(
    tmp_path: Path,
) -> None:
    # `no_concept` only resembles `no_concept_matched`: records are never normalised, so it is
    # eligible for a job recording exactly it and for no other (a PM declaration, reported).
    job = failed_job(tmp_path)
    judge(job, cfg())
    resolve(tmp_path, job, cfg(), fix=FakeFix())
    other = cfg(eligible_failures={"no_concept": [FIX_FILE]})
    fix = FakeFix()
    assert resolution_codes(run(tmp_path, other, fix=fix)) == ["resolution_not_eligible"]
    assert fix.calls == []


def test_evidence_that_git_tracks_is_refused_and_the_path_is_asked_once(tmp_path: Path) -> None:
    job = failed_job(tmp_path)
    config = cfg()
    judge(job, config)
    resolve(tmp_path, job, config, fix=FakeFix())
    fix = FakeFix(tracked=True)
    assert resolution_codes(run(tmp_path, config, fix=fix)) == [res.CODE_EVIDENCE]
    assert fix.tracked_asked == [EVIDENCE] and fix.calls == []
    assert run(tmp_path, config, fix=FakeFix())["verdict"] == "PASS"


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_an_index_flag_on_the_fix_file_is_refused_even_when_status_is_clean(
    tmp_path: Path, flag: str
) -> None:
    job, config, fix = real_scenario(tmp_path)
    real_resolution(tmp_path, job, config, fix)
    git(tmp_path, "update-index", flag, "--", FIX_FILE)
    (tmp_path / FIX_FILE).write_bytes(b"edited behind the index\n")
    assert git(tmp_path, "status", "--porcelain", "--untracked-files=no") == ""  # status is blind
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_WORKTREE]
    git(tmp_path, "update-index", "--no-assume-unchanged", "--no-skip-worktree", "--", FIX_FILE)
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_WORKTREE]  # now plainly dirty


def test_real_git_refuses_tracked_evidence(tmp_path: Path) -> None:
    job, config, fix = real_scenario(tmp_path)
    real_resolution(tmp_path, job, config, fix)
    assert real_run(tmp_path, config)["verdict"] == "PASS"
    commit(tmp_path, {EVIDENCE: (tmp_path / EVIDENCE).read_bytes()})
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_EVIDENCE]


def test_a_grafts_file_is_refused_because_no_replace_objects_does_not_disable_it(
    tmp_path: Path,
) -> None:
    # Pre-mortem row 20, measured: `.git/info/grafts` rewrites the parents of the fix commit even
    # under `--no-replace-objects`, so the gate refuses a checkout that has the file.
    job, config, fix = real_scenario(tmp_path)
    commit(tmp_path, {"docs/readme.md": b"d2\n"})
    real_resolution(tmp_path, job, config, fix)
    info = tmp_path / ".git" / "info"
    info.mkdir(exist_ok=True)
    assert real_run(tmp_path, config)["verdict"] == "PASS"
    (info / "grafts").write_text(fix + "\n", encoding="utf-8")
    # Measured on this git: the graft hides the parent even with the flag the gate passes.
    flagged = git(tmp_path, "--no-replace-objects", "rev-list", "--parents", "-n", "1", fix)
    assert flagged.split() == [fix]
    assert resolution_codes(real_run(tmp_path, config)) == [res.CODE_GIT_GRAFTS]
    (info / "grafts").unlink()
    assert real_run(tmp_path, config)["verdict"] == "PASS"


# fix round 2 (review-2 notes F1-F5)


def test_a_terminal_record_naming_another_job_is_refused_even_when_its_hash_is_bound(
    tmp_path: Path,
) -> None:
    job = failed_job(tmp_path)
    config = cfg()
    judge(job, config)
    document = resolve(tmp_path, job, config, fix=FakeFix())
    terminal = job / "terminal.json"
    other = {**json.loads(terminal.read_text("utf-8")), "job_id": "job-another"}
    terminal.write_text(json.dumps(other), encoding="utf-8")
    # The resolution is re-bound to the new bytes, so only the job-id check can refuse it.
    bound = {**document, "terminal_sha256": hashlib.sha256(terminal.read_bytes()).hexdigest()}
    (job / "pm-resolution.json").write_text(json.dumps(bound), encoding="utf-8")
    fix = FakeFix()
    mismatch = [
        f for f in run(tmp_path, config, fix=fix)["failures"] if f["code"] == gate.CODE_MISMATCH
    ]
    assert [f["detail"]["fields"] for f in mismatch] == [["terminal.job_id"]]
    assert fix.calls == []


def test_the_checkout_is_verified_before_the_tracked_file_check_runs_git(tmp_path: Path) -> None:
    folder, config = fake_git(tmp_path, "old")
    assert resolution_codes(run(tmp_path, config)) == [res.CODE_GIT_OLD]
    assert (folder / "calls.txt").read_text("utf-8").split() == ["--version"]


def test_a_job_without_created_at_is_refused_instead_of_sorting_first(tmp_path: Path) -> None:
    config = cfg()
    dated = make_job(
        tmp_path, SMOKE_ROOT + "/run-0", "gen-a", created="2026-10-30T09:00:00Z", job_id="j-1"
    )
    no_created: Any = None  # the job record carries no created_at at all
    undated = zero_job(tmp_path, "gen-a", run="/run-1", created=no_created, job_id="j-2")
    judge(dated, config)
    judge(undated, config)
    report = run(tmp_path, config)
    found = [(f["code"], f["job"], f["detail"]) for f in report["failures"]]
    assert found == [
        ("job_record_unreadable", f"{SMOKE_ROOT}/run-1/gen-a", {"error": "created_at_missing"})
    ]
    assert report["verdict"] == "FAIL"


def test_the_fix_path_depth_is_a_required_key_with_an_effect(tmp_path: Path) -> None:
    short = {FAILURE: ["src/image_correction"]}
    loaded = cfg(min_fix_path_depth=2, eligible_failures=short)
    assert loaded.pm_resolution.eligible_failures == {FAILURE: ("src/image_correction",)}
    with pytest.raises(ValueError, match="enough depth"):
        cfg(min_fix_path_depth=3, eligible_failures=short)
    document = yaml.safe_load(EXAMPLE.read_text("utf-8"))
    del document["pm_resolution"]["min_fix_path_depth"]
    path = tmp_path / "gate.yaml"
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    with pytest.raises(ToolError, match="verdict_gate_config_invalid"):
        gate.load_config(path)


def test_a_stale_resolution_is_listed_but_never_read_or_applied(tmp_path: Path) -> None:
    config = cfg()
    old = failed_job(tmp_path, run="/run-0", created="2026-10-30T09:00:00Z", job_id="job-old")
    new = make_job(
        tmp_path, SMOKE_ROOT + "/run-1", "gen-1", created="2026-10-30T11:00:00Z", job_id="job-new"
    )
    judge(old, config)
    judge(new, config)
    resolve(tmp_path, old, config, fix=FakeFix())
    (new / "pm-resolution.json").write_text("not even json", encoding="utf-8")  # never parsed
    fix = FakeFix()
    report = run(tmp_path, config, fix=fix)
    assert report["verdict"] == "PASS" and report["resolutions_applied"] == []
    assert report["resolutions_ignored"] == [
        {"job": f"{SMOKE_ROOT}/run-0/gen-1", "reason": "superseded_attempt"},
        {"job": f"{SMOKE_ROOT}/run-1/gen-1", "reason": "no_zero_reference_finding"},
    ]
    assert fix.calls == [] and fix.tracked_asked == []


class _Stand:
    """A process stand-in whose ``poll`` is scripted (never a live process)."""

    def __init__(self, returncode: int | None) -> None:
        self._returncode = returncode

    def poll(self) -> int | None:
        return self._returncode


def test_the_timer_does_not_signal_a_process_that_already_exited(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    killed: list[object] = []
    monkeypatch.setattr(res, "_kill_tree", killed.append)
    event = threading.Event()
    res._expire(_Stand(0), event)  # type: ignore[arg-type]
    assert killed == [] and not event.is_set()
    running = _Stand(None)
    res._expire(running, event)  # type: ignore[arg-type]
    assert killed == [running] and event.is_set()
