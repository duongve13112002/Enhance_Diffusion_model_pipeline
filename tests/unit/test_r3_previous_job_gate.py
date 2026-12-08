"""T-AUDIT-GATES G2 and the S25 run-level check: the pre-run verdict gate (S08, S25).

Synthetic run directories only; the gate reads records and image bytes, never writes, and makes no
model, network or paid call. CPU only.

Invariant under test (a fail-closed allowlist): an earlier job passes only when a
``pm-verdict.json`` written by ``pm_verdict.py`` is present, has exactly the schema's keys, names
an allowed verdict, says the original was opened and equals the job id, case id, prompt digest and
deliverable bytes read from the job directory; with retrieval on, the latest generation attempt of
each case also sent a reference or proves an allowed reason. Anything else is a named refusal.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.e2e_job_evidence import EDIT_PLAN_SCHEMA, PLAN_SCHEMA, edit_request_id
from image_correction.paths import ProjectPaths
from scripts.r3_e2e import pm_verdict as writer
from scripts.r3_e2e import previous_job_gate as gate
from scripts.r3_e2e.list_zero_reference_jobs import zero_reference_reason
from scripts.r3_e2e.tool_config import ToolError
from tests.unit.test_r3_list_zero_reference_jobs import make_r15_route_a_record

REPOSITORY = Path(__file__).resolve().parents[2]
EXAMPLE = REPOSITORY / "configs" / "evaluation" / "r3-verdict-gate.example.yaml"
OUTPUT_ROOT = "runs/r3-next"
SMOKE_ROOT = "runs/r3-smoke517-gen"
PNG = b"\x89PNG\r\n\x1a\n" + b"deliverable"
NOW = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)


def gate_config(**overrides: Any) -> gate.VerdictGateConfig:
    base: dict[str, Any] = {
        "required": True,
        "verdict_file_name": "pm-verdict.json",
        "allowed_verdicts": ["intent_met", "intent_not_met", "unverifiable"],
        "scan_roots": [SMOKE_ROOT],
        "max_record_bytes": 1_000_000,
        "max_deliverable_bytes": 1_000_000,
        "max_jobs": 100,
        "zero_reference_allowed_reasons": ["no_concept_matched"],
        # Decision 728: the committed example's block (its own tests: test_r3_pm_resolution.py).
        "pm_resolution": yaml.safe_load(EXAMPLE.read_text("utf-8"))["pm_resolution"],
    }
    return gate.VerdictGateConfig.model_validate({**base, **overrides})


SOURCE_SHA256 = "d" * 64


def write_plan(run_dir: Path, item: dict[str, Any], *, generation: bool) -> None:
    """Add one case to the run's typed evidence plan."""

    path = run_dir / "plan.json"
    document = json.loads(path.read_text("utf-8")) if path.exists() else None
    schema = PLAN_SCHEMA if generation else EDIT_PLAN_SCHEMA
    document = document or {"plan_sha256": "e" * 64, "plan": {"schema": schema, "cases": []}}
    assert document["plan"]["schema"] == schema
    if item not in document["plan"]["cases"]:
        document["plan"]["cases"].append(item)
    path.write_text(json.dumps(document), encoding="utf-8")


def make_job(
    root: Path,
    run: str,
    case: str,
    *,
    generation: bool = True,
    deliverable: bytes | None = PNG,
    retrieval: dict[str, Any] | None = None,
    created: str = "2026-10-30T10:00:00Z",
    job_id: str | None = None,
    prompt: str = "p",
    source_sha256: str = SOURCE_SHA256,
) -> Path:
    directory = root / run / case
    directory.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {"original_prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
    plan_case: dict[str, Any] = {"case_id": case, "prompt": prompt}
    if generation:
        record["retrieval"] = retrieval or {"status": "references", "references": 2}
        record["prompt"] = {"lineage": {}}
        plan_case.update(
            n=None, generator_id=None, seed=None, allow_cloud=False, aspect_ratio=None, size=None
        )
        receipt: dict[str, Any] = {}
        job_id = job_id or f"job-{case}"
    else:
        job_id = job_id or edit_request_id(directory.parent.name, case)
        receipt = {"candidate_review_mode": "automatic"}
        record.update(source_sha256=source_sha256, request_id=job_id)
        plan_case.update(source_image="data/s.png", source_sha256=source_sha256)
    write_plan(directory.parent, plan_case, generation=generation)
    state = "completed" if deliverable is not None else "completed_unverified"
    (directory / "job.json").write_text(
        json.dumps(
            {**receipt, "job_id": job_id, "state": state, "created_at": created, "record": record}
        ),
        encoding="utf-8",
    )
    terminal: dict[str, Any] = {"job_id": job_id, "case_id": case, "status": state, "state": state}
    if deliverable is None:
        terminal.update(deliverable_file=None, deliverable_sha256=None)
    else:
        (directory / "deliverable.png").write_bytes(deliverable)
        terminal.update(
            deliverable_file="deliverable.png",
            deliverable_sha256=hashlib.sha256(deliverable).hexdigest(),
        )
    (directory / "terminal.json").write_text(json.dumps(terminal), encoding="utf-8")
    return directory


def judge(
    job_dir: Path,
    config: gate.VerdictGateConfig,
    *,
    verdict: str = "intent_met",
    original: str | None = None,
    **tamper: Any,
) -> Path:
    """Write a verdict through the tool's builder, then overwrite the fields in ``tamper``."""

    facts = gate.job_facts(job_dir, config)
    if original is None and not facts.is_generation:
        original = SOURCE_SHA256
    document = writer.build_verdict(
        facts,
        config,
        verdict=config.allowed_verdicts[0] if facts.deliverable_sha256 else "unverifiable",
        reason="opened the original and compared",
        original_input_sha256=original,
        decided_at=NOW,
    )
    document["verdict"] = verdict
    document.update(tamper)
    path = job_dir / config.verdict_file_name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def check(
    root: Path,
    config: gate.VerdictGateConfig,
    *,
    run_id: str = "run-1",
    references: bool = False,
) -> dict[str, Any]:
    return gate.check_previous_jobs(
        root, config, output_root=OUTPUT_ROOT, run_id=run_id, references_enabled=references
    )


def codes(report: dict[str, Any]) -> list[tuple[str, str]]:
    return [(item["code"], item["job"]) for item in report["failures"]]


# --- S08: the verdict record ----------------------------------------------------------------


def test_an_earlier_job_without_a_verdict_stops_the_next_run(tmp_path: Path) -> None:
    config = gate_config()
    make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-vn-01")
    report = check(tmp_path, config)
    assert report["verdict"] == "FAIL"
    assert codes(report) == [("verdict_missing", f"{SMOKE_ROOT}/run-0/gen-vn-01")]


def test_a_bound_verdict_lets_the_next_run_start(tmp_path: Path) -> None:
    config = gate_config()
    judge(make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-vn-01"), config)
    report = check(tmp_path, config)
    assert report["verdict"] == "PASS" and report["jobs_checked"] == 1
    assert report["failures"] == [] and report["roots_scanned"] == [SMOKE_ROOT]


def test_no_earlier_job_passes_and_the_absent_roots_are_named(tmp_path: Path) -> None:
    report = check(tmp_path, gate_config())
    assert report["verdict"] == "PASS" and report["jobs_checked"] == 0
    assert report["roots_absent"] == [SMOKE_ROOT, OUTPUT_ROOT]


def test_the_run_about_to_start_is_not_its_own_earlier_job(tmp_path: Path) -> None:
    config = gate_config()
    make_job(tmp_path, OUTPUT_ROOT + "/run-1", "gen-vn-01")
    assert check(tmp_path, config, run_id="run-1")["verdict"] == "PASS"
    # A different run in the same output root is an earlier job.
    assert check(tmp_path, config, run_id="run-2")["verdict"] == "FAIL"


def test_an_earlier_job_in_a_configured_scan_root_is_found_from_a_new_output_root(
    tmp_path: Path,
) -> None:
    make_job(tmp_path, "runs/r3-smoke517-gen2/run-0", "gen-vn-02")
    config = gate_config(scan_roots=["runs/r3-smoke517-gen2"])
    assert codes(check(tmp_path, config)) == [
        ("verdict_missing", "runs/r3-smoke517-gen2/run-0/gen-vn-02")
    ]
    # Without the root listed the job is invisible: the list is the PM's pre-declared scope.
    assert check(tmp_path, gate_config(scan_roots=[]))["verdict"] == "PASS"


def test_a_verdict_copied_from_another_job_is_refused(tmp_path: Path) -> None:
    config = gate_config()
    first = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a", deliverable=PNG + b"1")
    second = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-b", deliverable=PNG + b"2")
    path = judge(first, config)
    (second / config.verdict_file_name).write_bytes(path.read_bytes())
    judge(first, config)
    report = check(tmp_path, config)
    assert codes(report) == [("verdict_binding_mismatch", f"{SMOKE_ROOT}/run-0/gen-b")]
    assert set(report["failures"][0]["detail"]["fields"]) >= {"job_id", "case_id"}


def test_a_deliverable_changed_after_the_verdict_is_refused(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    judge(job, config)
    (job / "deliverable.png").write_bytes(PNG + b"edited")
    terminal = json.loads((job / "terminal.json").read_text("utf-8"))
    terminal["deliverable_sha256"] = hashlib.sha256(PNG + b"edited").hexdigest()
    (job / "terminal.json").write_text(json.dumps(terminal), encoding="utf-8")
    report = check(tmp_path, config)
    assert codes(report) == [("verdict_binding_mismatch", f"{SMOKE_ROOT}/run-0/gen-a")]
    assert report["failures"][0]["detail"]["fields"] == ["deliverable_sha256"]


def test_a_deliverable_that_disagrees_with_its_own_terminal_record_is_refused(
    tmp_path: Path,
) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    (job / "deliverable.png").write_bytes(PNG + b"swapped")
    judge_error = gate.check_verdict(job, config)
    assert judge_error is not None and judge_error.code == "verdict_binding_mismatch"


def test_a_prompt_digest_that_changed_is_refused(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    judge(job, config, original_prompt_sha256="c" * 64)
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.detail["fields"] == ["original_prompt_sha256"]


@pytest.mark.parametrize(
    "tamper",
    [
        {"opened_original": False},
        {"opened_original": "true"},
        {"written_by": "agent"},
        {"schema": "pm-verdict/2"},
        {"reason": "   "},
        {"decided_at": "yesterday"},
        {"decided_at": "2026-10-30T12:00:00"},
        {"deliverable_sha256": "xyz"},
    ],
)
def test_a_verdict_that_breaks_the_schema_is_invalid(
    tmp_path: Path, tamper: dict[str, Any]
) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    judge(job, config, **tamper)
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.code == "verdict_invalid"


def test_a_verdict_name_outside_the_configured_list_is_invalid(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    judge(job, config, verdict="great")
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.detail["fields"] == ["verdict"]
    with pytest.raises(ToolError, match="verdict_not_allowed"):
        writer.build_verdict(
            gate.job_facts(job, config),
            config,
            verdict="great",
            reason="r",
            original_input_sha256=None,
            decided_at=NOW,
        )


def test_a_verdict_with_a_missing_or_extra_key_is_invalid(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    path = judge(job, config)
    document = json.loads(path.read_text("utf-8"))
    for broken in ({**document, "note": "x"}, {k: v for k, v in document.items() if k != "reason"}):
        path.write_text(json.dumps(broken), encoding="utf-8")
        refusal = gate.check_verdict(job, config)
        assert refusal is not None and refusal.code == "verdict_invalid"
        assert refusal.detail["error"] == "keys"


@pytest.mark.parametrize(
    "text",
    ['{"verdict": "intent_met", "verdict": "intent_met"}', "[]", "not json", ""],
)
def test_a_verdict_file_that_is_not_one_clean_object_is_invalid(tmp_path: Path, text: str) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    (job / config.verdict_file_name).write_text(text, encoding="utf-8")
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.code == "verdict_invalid"


def test_an_oversized_record_or_image_is_refused_not_cut(tmp_path: Path) -> None:
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    judge(job, gate_config())
    small_record = gate_config(max_record_bytes=50)
    assert gate.check_verdict(job, small_record) is not None
    small_image = gate_config(max_deliverable_bytes=len(PNG) - 1)
    refusal = gate.check_verdict(job, small_image)
    assert refusal is not None and refusal.detail["error"] == "file_too_large"


def test_a_job_without_a_readable_record_is_refused_never_skipped(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    (job / "terminal.json").unlink()
    report = check(tmp_path, config)
    assert codes(report) == [("job_record_unreadable", f"{SMOKE_ROOT}/run-0/gen-a")]


def test_a_failed_job_with_no_deliverable_still_needs_a_verdict(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a", deliverable=None)
    assert codes(check(tmp_path, config)) == [("verdict_missing", f"{SMOKE_ROOT}/run-0/gen-a")]
    judge(job, config, verdict="unverifiable")
    assert check(tmp_path, config)["verdict"] == "PASS"
    # A deliverable file that the terminal record does not name is not accepted silently.
    (job / "deliverable.png").write_bytes(PNG)
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.code == "verdict_binding_mismatch"


def test_an_edit_verdict_needs_the_hash_of_the_original_input(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "edit-a", generation=False)
    with pytest.raises(ToolError, match="original_input_required_for_an_edit"):
        writer.build_verdict(
            gate.job_facts(job, config),
            config,
            verdict="intent_met",
            reason="r",
            original_input_sha256=None,
            decided_at=NOW,
        )
    judge(job, config, original_input_sha256=None)
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.detail["fields"] == ["original_input_sha256"]
    judge(job, config, original="d" * 64)
    assert gate.check_verdict(job, config) is None


def test_an_edit_verdict_must_name_the_source_the_plan_recorded(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "edit-a", generation=False)
    other = "c" * 64
    with pytest.raises(ToolError, match="original_input_differs_from_the_edit_source"):
        judge(job, config, original=other)
    # A hand-written record with another valid hash is refused by the gate.
    judge(job, config, original_input_sha256=other)
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.code == "verdict_binding_mismatch"
    assert refusal.detail["fields"] == ["original_input_sha256"]
    judge(job, config)
    assert gate.check_verdict(job, config) is None


def _plan_of(job: Path) -> Path:
    return job.parent / "plan.json"


def test_an_edit_job_whose_run_plan_cannot_bind_its_source_is_refused(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "edit-a", generation=False)
    judge(job, config)
    plan = json.loads(_plan_of(job).read_text("utf-8"))
    case = plan["plan"]["cases"][0]
    broken: dict[str, Any] = {
        "case missing": [{**case, "case_id": "edit-z"}],
        "case twice": [case, case],
        "digest not a hash": [{**case, "source_sha256": "zz"}],
        "digest missing": [{k: v for k, v in case.items() if k != "source_sha256"}],
        "cases not a list": {"edit-a": case},
        "case not an object": ["edit-a"],
    }
    for name, cases in broken.items():
        _plan_of(job).write_text(json.dumps({"plan": {"cases": cases}}), encoding="utf-8")
        refusal = gate.check_verdict(job, config)
        assert refusal is not None and refusal.code == "job_record_unreadable", name
    for text in ("{", "[]", '{"plan": []}', '{"plan": {}}'):
        _plan_of(job).write_text(text, encoding="utf-8")
        refusal = gate.check_verdict(job, config)
        assert refusal is not None and refusal.code == "job_record_unreadable", text
    _plan_of(job).unlink()
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.code == "job_record_unreadable"
    assert check(tmp_path, config)["failures"][0]["code"] == "job_record_unreadable"


def test_a_generation_job_requires_the_plan_for_kind_and_prompt(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-1")
    assert gate.job_facts(job, config).source_sha256 is None
    _plan_of(job).unlink()
    refusal = gate.check_verdict(job, config)
    assert refusal is not None and refusal.code == gate.CODE_RECORD


def test_required_false_starts_the_run_and_says_so(tmp_path: Path) -> None:
    make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    report = check(tmp_path, gate_config(required=False))
    assert report["verdict"] == "PASS" and report["verdict_gate"] == "not_required"


def test_the_gate_writes_nothing(tmp_path: Path) -> None:
    make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    before = sorted(
        (path.relative_to(tmp_path).as_posix(), path.read_bytes())
        for path in tmp_path.rglob("*")
        if path.is_file()
    )
    check(tmp_path, gate_config(), references=True)
    after = sorted(
        (path.relative_to(tmp_path).as_posix(), path.read_bytes())
        for path in tmp_path.rglob("*")
        if path.is_file()
    )
    assert before == after


@pytest.mark.parametrize("run_id", ["", "../x", "a/b", ".hidden", "x" * 65])
def test_an_unsafe_run_id_is_refused(tmp_path: Path, run_id: str) -> None:
    with pytest.raises(ToolError, match="run_id_invalid"):
        check(tmp_path, gate_config(), run_id=run_id)


@pytest.mark.parametrize("root", ["../elsewhere", "data/x", "runs/../data", ".secrets/x", "/abs"])
def test_a_scan_root_outside_runs_is_refused(tmp_path: Path, root: str) -> None:
    with pytest.raises(ToolError):
        check(tmp_path, gate_config(scan_roots=[root]))


def test_more_jobs_than_the_budget_is_refused_not_cut(tmp_path: Path) -> None:
    for index in range(3):
        make_job(tmp_path, SMOKE_ROOT + "/run-0", f"gen-{index}")
    with pytest.raises(ToolError, match="too_many_jobs"):
        check(tmp_path, gate_config(max_jobs=2))


# --- S25 at run level --------------------------------------------------------------------------


def zero_job(
    root: Path,
    case: str,
    *,
    run: str = "/run-0",
    created: str = "2026-10-30T10:00:00Z",
    retrieval: dict[str, Any] | None = None,
    **extra: Any,
) -> Path:
    job = make_job(
        root,
        SMOKE_ROOT + run,
        case,
        retrieval=retrieval or {"status": "references", "references": 0},
        created=created,
        **extra,
    )
    return job


@pytest.mark.parametrize("references", [None, True, False, -1, "2", 1.5, [2], {"n": 2}], ids=repr)
def test_a_references_count_that_is_not_a_recorded_integer_is_refused_for_s25(
    tmp_path: Path, references: Any
) -> None:
    # Fail closed: a record that does not state how many references went out did not prove any.
    retrieval: dict[str, Any] = {"status": "references"}
    if references is not None:
        retrieval["references"] = references
    config = gate_config(
        zero_reference_allowed_reasons=["no_concept_matched", "all_references_dropped"]
    )
    judge(zero_job(tmp_path, "gen-1", retrieval=retrieval), config)
    report = check(tmp_path, config, references=True)
    assert report["verdict"] == "FAIL"
    (failure,) = report["failures"]
    assert failure["code"] == "references_zero"
    assert failure["detail"]["cause"] == "references_unrecorded"
    assert check(tmp_path, config, references=False)["verdict"] == "PASS"


def test_a_positive_count_passes_and_a_zero_needs_its_reason(tmp_path: Path) -> None:
    config = gate_config()
    judge(zero_job(tmp_path, "gen-1", retrieval={"status": "references", "references": 3}), config)
    assert check(tmp_path, config, references=True)["verdict"] == "PASS"


def test_a_skipped_retrieval_is_refused_whatever_the_allowed_list_says(tmp_path: Path) -> None:
    # The shape of gen-vn-02 (S25): the run sent no reference because retrieval was skipped.
    config = gate_config(
        zero_reference_allowed_reasons=["no_concept_matched", "all_references_dropped"]
    )
    judge(
        zero_job(
            tmp_path, "gen-vn-02", retrieval={"status": "skipped", "reason": "ledger_untrusted"}
        ),
        config,
    )
    report = check(tmp_path, config, references=True)
    assert [code for code, _ in codes(report)] == ["references_zero"]
    assert report["failures"][0]["detail"]["cause"] == "retrieval_skipped"
    # With retrieval off in the upcoming profile the same record is not an S25 matter.
    assert check(tmp_path, config, references=False)["verdict"] == "PASS"


def test_zero_references_with_an_unproven_reason_is_refused(tmp_path: Path) -> None:
    config = gate_config()
    judge(zero_job(tmp_path, "gen-a"), config)
    report = check(tmp_path, config, references=True)
    assert [code for code, _ in codes(report)] == ["references_zero"]
    assert report["failures"][0]["detail"]["zero_reason"] == "reason_unrecorded"


def test_a_recorded_exclusion_shows_in_the_finding_and_never_lets_zero_references_pass(
    tmp_path: Path,
) -> None:
    # Decision 538: ``retrieval.excluded`` explains a missing request; it is no allowed reason.
    config = gate_config(
        zero_reference_allowed_reasons=["no_concept_matched", "all_references_dropped"]
    )
    excluded = [
        {"source": "original", "ledger_requirement_id": "req-1", "reason": "count_zero"},
        {
            "source": "original",
            "ledger_requirement_id": "req-2",
            "reason": "keyword_limit_exceeded",
        },
        {"source": "original", "ledger_requirement_id": "req-3", "reason": "count_zero"},
    ]
    retrieval = {"status": "text_only", "references": 0, "excluded": excluded}
    judge(zero_job(tmp_path, "gen-a", retrieval=retrieval), config)
    report = check(tmp_path, config, references=True)
    assert report["verdict"] == "FAIL"
    (failure,) = report["failures"]
    assert failure["code"] == "references_zero"
    assert failure["detail"]["zero_reason"] == "reason_unrecorded"
    assert failure["detail"]["excluded_reasons"] == ["count_zero", "keyword_limit_exceeded"]
    # Even a profile that lists the exclusion reasons as allowed admits nothing from them.
    listed = gate_config(zero_reference_allowed_reasons=["no_concept_matched"])
    assert check(tmp_path, listed, references=True)["verdict"] == "FAIL"


def test_zero_references_with_a_proven_allowed_reason_passes(tmp_path: Path) -> None:
    config = gate_config()
    job = zero_job(tmp_path, "gen-a")
    document = json.loads((job / "job.json").read_text("utf-8"))
    document["record"]["merged_vlm"] = {"retrieval": {"status": "ok", "sent": 0}}
    (job / "job.json").write_text(json.dumps(document), encoding="utf-8")
    judge(job, config)
    assert zero_reference_reason(document["record"]) == "no_concept_matched"
    assert check(tmp_path, config, references=True)["verdict"] == "PASS"
    # The same proof is refused when the PM's list admits no reason.
    assert (
        check(tmp_path, gate_config(zero_reference_allowed_reasons=[]), references=True)["verdict"]
        == "FAIL"
    )


def test_r15_route_a_picked_none_pool_empty_passes_gate_only_when_allowed(tmp_path: Path) -> None:
    allowed_cfg = gate_config(zero_reference_allowed_reasons=["no_concept_matched"])
    disallowed_cfg = gate_config(zero_reference_allowed_reasons=[])
    r15_record = make_r15_route_a_record(("picked_none", "pool_empty"), job_id="gen-cnt-01")
    job = zero_job(
        tmp_path,
        "gen-cnt-01",
        job_id="gen-cnt-01",
        retrieval=r15_record["retrieval"],
    )
    document = json.loads((job / "job.json").read_text("utf-8"))
    document["record"]["concept_selection"] = r15_record["concept_selection"]
    (job / "job.json").write_text(json.dumps(document), encoding="utf-8")
    judge(job, allowed_cfg)
    assert zero_reference_reason(document["record"], job_id="gen-cnt-01") == "no_concept_matched"
    assert check(tmp_path, allowed_cfg, references=True)["verdict"] == "PASS"
    disallowed = check(tmp_path, disallowed_cfg, references=True)
    assert disallowed["verdict"] == "FAIL"
    assert disallowed["failures"][0]["code"] == "references_zero"
    assert disallowed["failures"][0]["detail"]["zero_reason"] == "no_concept_matched"

    # Any Route-A failure (e.g. reply_invalid) stays reason_unrecorded and is refused.
    failed_record = make_r15_route_a_record(("picked_none", "reply_invalid"), job_id="gen-cnt-02")
    bad_job = zero_job(
        tmp_path,
        "gen-cnt-02",
        job_id="gen-cnt-02",
        retrieval=failed_record["retrieval"],
    )
    bad_doc = json.loads((bad_job / "job.json").read_text("utf-8"))
    bad_doc["record"]["concept_selection"] = failed_record["concept_selection"]
    (bad_job / "job.json").write_text(json.dumps(bad_doc), encoding="utf-8")
    judge(bad_job, allowed_cfg)
    failed_report = check(tmp_path, allowed_cfg, references=True)
    assert failed_report["verdict"] == "FAIL"
    assert [item["job"] for item in failed_report["failures"]] == [f"{SMOKE_ROOT}/run-0/gen-cnt-02"]
    assert failed_report["failures"][0]["detail"]["zero_reason"] == "reason_unrecorded"

    # A foreign stages.job_id fails closed at the gate even with valid Route-A zero outcomes.
    foreign_record = make_r15_route_a_record(("picked_none", "pool_empty"), job_id="gen-cnt-99")
    foreign_job = zero_job(
        tmp_path,
        "gen-cnt-03",
        job_id="gen-cnt-03",
        retrieval=foreign_record["retrieval"],
    )
    foreign_doc = json.loads((foreign_job / "job.json").read_text("utf-8"))
    foreign_doc["record"]["concept_selection"] = foreign_record["concept_selection"]
    (foreign_job / "job.json").write_text(json.dumps(foreign_doc), encoding="utf-8")
    judge(foreign_job, allowed_cfg)
    foreign_report = check(tmp_path, allowed_cfg, references=True)
    assert foreign_report["verdict"] == "FAIL"
    assert any(
        item["job"] == f"{SMOKE_ROOT}/run-0/gen-cnt-03"
        and item["detail"]["zero_reason"] == "reason_unrecorded"
        for item in foreign_report["failures"]
    )


def test_only_the_latest_attempt_of_a_case_counts_for_s25(tmp_path: Path) -> None:
    config = gate_config()
    old = zero_job(tmp_path, "gen-a", run="/run-0", created="2026-10-30T09:00:00Z")
    new = make_job(
        tmp_path, SMOKE_ROOT + "/run-1", "gen-a", created="2026-10-30T11:00:00Z", job_id="job-2"
    )
    judge(old, config)
    judge(new, config)
    assert check(tmp_path, config, references=True)["verdict"] == "PASS"
    # The other order: a newer zero-reference attempt over an older good one is refused.
    for path in (old, new):
        (path / "pm-verdict.json").unlink()
    newer = zero_job(
        tmp_path, "gen-a", run="/run-2", created="2026-10-30T12:00:00Z", job_id="job-3"
    )
    for path in (old, new, newer):
        judge(path, config)
    report = check(tmp_path, config, references=True)
    assert codes(report) == [("references_zero", f"{SMOKE_ROOT}/run-2/gen-a")]


def test_the_newest_attempt_is_chosen_by_utc_instant_not_by_text(tmp_path: Path) -> None:
    # As text "2026-10-30T10:30:00+07:00" sorts AFTER "2026-10-30T09:00:00Z", yet it is the earlier
    # instant (03:30Z): the zero-reference attempt at 09:00Z is the newest and must be judged.
    config = gate_config()
    older = make_job(
        tmp_path,
        SMOKE_ROOT + "/run-0",
        "gen-a",
        created="2026-10-30T10:30:00+07:00",
        job_id="job-old",
    )
    newer = zero_job(
        tmp_path, "gen-a", run="/run-1", created="2026-10-30T09:00:00Z", job_id="job-new"
    )
    judge(older, config)
    judge(newer, config)
    report = check(tmp_path, config, references=True)
    assert codes(report) == [("references_zero", f"{SMOKE_ROOT}/run-1/gen-a")]


def test_equal_instants_are_all_judged_and_an_unorderable_stamp_is_refused(
    tmp_path: Path,
) -> None:
    config = gate_config()
    good = make_job(
        tmp_path, SMOKE_ROOT + "/run-0", "gen-a", created="2026-10-30T10:00:00Z", job_id="job-1"
    )
    tied = zero_job(
        tmp_path, "gen-a", run="/run-1", created="2026-10-30T17:00:00+07:00", job_id="job-2"
    )
    judge(good, config)
    judge(tied, config)
    assert codes(check(tmp_path, config, references=True)) == [
        ("references_zero", f"{SMOKE_ROOT}/run-1/gen-a")
    ]
    for stamp in ("2026-10-30T10:00:00", "2026-10-30", "yesterday", 5, ""):
        job = make_job(
            tmp_path,
            SMOKE_ROOT + "/run-2",
            "gen-b",
            created=stamp,  # type: ignore[arg-type]
            job_id="job-3",
        )
        judge(job, config)
        found = codes(check(tmp_path, config, references=True))
        assert ("job_record_unreadable", f"{SMOKE_ROOT}/run-2/gen-b") in found


def test_a_generation_record_with_no_retrieval_block_is_refused_for_s25(tmp_path: Path) -> None:
    config = gate_config()
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    document = json.loads((job / "job.json").read_text("utf-8"))
    del document["record"]["retrieval"]
    (job / "job.json").write_text(json.dumps(document), encoding="utf-8")
    judge(job, config)
    report = check(tmp_path, config, references=True)
    assert report["failures"][0]["detail"] == {"cause": "retrieval_record_missing"}


def test_an_edit_job_is_not_an_s25_matter(tmp_path: Path) -> None:
    config = gate_config()
    judge(
        make_job(tmp_path, SMOKE_ROOT + "/run-0", "edit-a", generation=False),
        config,
        original="d" * 64,
    )
    assert check(tmp_path, config, references=True)["verdict"] == "PASS"


# --- the config ----------------------------------------------------------------------------------


def example_document() -> dict[str, Any]:
    document = yaml.safe_load(EXAMPLE.read_text("utf-8"))
    assert isinstance(document, dict)
    return document


def test_the_committed_example_config_loads_and_is_complete() -> None:
    config = gate.load_config(EXAMPLE)
    assert config.required is True and config.verdict_file_name == "pm-verdict.json"
    assert set(example_document()) == set(gate.VerdictGateConfig.model_fields)


@pytest.mark.parametrize("name", sorted(gate.VerdictGateConfig.model_fields))
def test_a_missing_field_is_refused(tmp_path: Path, name: str) -> None:
    document = example_document()
    del document[name]
    path = tmp_path / "gate.yaml"
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    with pytest.raises(ToolError, match="verdict_gate_config_invalid"):
        gate.load_config(path)


@pytest.mark.parametrize(
    "change",
    [
        {"required": "yes"},
        {"verdict_file_name": "job.json"},
        {"verdict_file_name": "terminal.json"},
        {"verdict_file_name": "../x.json"},
        {"verdict_file_name": ".."},
        {"verdict_file_name": "NUL"},
        {"verdict_file_name": "x."},
        {"allowed_verdicts": []},
        {"allowed_verdicts": ["a", "a"]},
        {"scan_roots": ["runs/x", "runs/x"]},
        {"max_record_bytes": 0},
        {"max_jobs": 0},
        {"zero_reference_allowed_reasons": ["reason_unrecorded"]},
        {"zero_reference_allowed_reasons": ["x"]},
        {"unknown_field": 1},
    ],
)
def test_an_invalid_value_is_refused(tmp_path: Path, change: dict[str, Any]) -> None:
    path = tmp_path / "gate.yaml"
    path.write_text(yaml.safe_dump({**example_document(), **change}), encoding="utf-8")
    with pytest.raises(ToolError, match="verdict_gate_config_invalid"):
        gate.load_config(path)


def test_a_duplicate_key_or_an_unreadable_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "gate.yaml"
    path.write_text("required: true\nrequired: false\n", encoding="utf-8")
    with pytest.raises(ToolError, match="verdict_gate_config_unreadable"):
        gate.load_config(path)
    with pytest.raises(ToolError, match="verdict_gate_config_unreadable"):
        gate.load_config(tmp_path / "absent.yaml")


def test_a_non_default_config_changes_the_outcome(tmp_path: Path) -> None:
    # The config is the only source of the verdict names and the file name.
    config = gate_config(allowed_verdicts=["ok"], verdict_file_name="verdict.json")
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    judge(job, config, verdict="ok")
    assert (job / "verdict.json").is_file()
    assert check(tmp_path, config)["verdict"] == "PASS"
    assert check(tmp_path, gate_config())["verdict"] == "FAIL"


# pm_verdict.py


def project(tmp_path: Path) -> tuple[Path, Path, Path]:
    (tmp_path / "configs").mkdir()
    config_path = tmp_path / "configs" / "gate.yaml"
    config_path.write_text(EXAMPLE.read_text("utf-8"), encoding="utf-8")
    job = make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    return tmp_path, config_path, job


def cli(root: Path, config_path: Path, job: Path, *extra: str) -> list[str]:
    return [
        "--project-root", str(root),
        "--config", str(config_path),
        "--job-dir", job.relative_to(root).as_posix(),
        "--verdict", "intent_met",
        "--reason", "opened the original",
        *extra,
    ]  # fmt: skip


def test_the_tool_writes_a_record_the_gate_accepts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, config_path, job = project(tmp_path)
    assert writer.main(cli(root, config_path, job, "--opened-original")) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "written"
    config = gate.load_config(config_path)
    assert gate.check_verdict(job, config) is None
    assert json.loads((job / "pm-verdict.json").read_text("utf-8"))["written_by"] == "pm"


def test_the_tool_needs_the_opened_original_statement(tmp_path: Path) -> None:
    root, config_path, job = project(tmp_path)
    with pytest.raises(SystemExit) as raised:
        writer.main(cli(root, config_path, job))
    assert raised.value.code == 2
    assert not (job / "pm-verdict.json").exists()


def test_the_tool_never_overwrites_without_replace(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, config_path, job = project(tmp_path)
    args = cli(root, config_path, job, "--opened-original")
    assert writer.main(args) == 0
    capsys.readouterr()
    assert writer.main(args) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "verdict_exists"
    index = args.index("intent_met")
    assert writer.main([*args[:index], "intent_not_met", *args[index + 1 :], "--replace"]) == 0
    assert json.loads((job / "pm-verdict.json").read_text("utf-8"))["verdict"] == "intent_not_met"
    assert not list(job.glob("*.part"))


@pytest.mark.parametrize(
    "bad",
    [["--verdict", "great"], ["--reason", "  "]],
)
def test_the_tool_refuses_an_unknown_verdict_or_an_empty_reason(
    tmp_path: Path, bad: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    root, config_path, job = project(tmp_path)
    args = cli(root, config_path, job, "--opened-original")
    args[args.index(bad[0]) + 1] = bad[1]
    assert writer.main(args) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "refused"
    assert not (job / "pm-verdict.json").exists()


def test_the_tool_refuses_a_folder_that_is_not_a_job_or_is_outside_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, config_path, job = project(tmp_path)
    (root / "runs" / "empty").mkdir()
    for target in (root / "runs" / "empty", root / "configs"):
        args = cli(root, config_path, job, "--opened-original")
        args[args.index("--job-dir") + 1] = target.relative_to(root).as_posix()
        assert writer.main(args) == 2
        capsys.readouterr()


def test_the_tool_hashes_the_original_input_of_an_edit_and_refuses_one_outside_data_and_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, config_path, _ = project(tmp_path)
    job = make_job(
        root,
        SMOKE_ROOT + "/run-edit",
        "edit-a",
        generation=False,
        source_sha256=hashlib.sha256(PNG).hexdigest(),
    )
    (root / "data").mkdir()
    source = root / "data" / "source.png"
    source.write_bytes(PNG)
    assert writer.main(cli(root, config_path, job, "--opened-original")) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "original_input_required_for_an_edit"
    outside = root / "configs" / "source.png"
    outside.write_bytes(PNG)
    assert (
        writer.main(
            cli(
                root,
                config_path,
                job,
                "--opened-original",
                "--original-input",
                "configs/source.png",
            )
        )
        == 2
    )
    capsys.readouterr()
    assert (
        writer.main(
            cli(root, config_path, job, "--opened-original", "--original-input", "data/source.png")
        )
        == 0
    )
    document = json.loads((job / "pm-verdict.json").read_text("utf-8"))
    assert document["original_input_sha256"] == hashlib.sha256(PNG).hexdigest()
    assert gate.check_verdict(job, gate.load_config(config_path)) is None


# the gate CLI and the driver hook


def test_the_cli_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, config_path, job = project(tmp_path)
    base = [
        "--project-root", str(root), "--config", str(config_path),
        "--output-root", OUTPUT_ROOT, "--run-id", "run-1", "--references", "off",
    ]  # fmt: skip
    assert gate.main(base) == 1
    assert json.loads(capsys.readouterr().out)["failures"][0]["code"] == "verdict_missing"
    assert writer.main(cli(root, config_path, job, "--opened-original")) == 0
    capsys.readouterr()
    assert gate.main(base) == 0
    capsys.readouterr()
    assert gate.main([*base[:-4], "--run-id", "../x", "--references", "off"]) == 2
    assert json.loads(capsys.readouterr().out)["failures"][0]["code"] == "run_id_invalid"


def _load_driver() -> Any:
    name = "gate_test_run_generation_e2e"
    spec = importlib.util.spec_from_file_location(
        name, REPOSITORY / "scripts" / "r3_e2e" / "run_generation_e2e.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


drv = _load_driver()


def set_retrieval_mode(patch: pytest.MonkeyPatch, mode: str) -> None:
    """Labelled double: a temporary root cannot hold a whole runtime profile (data roots,
    secrets), so the settings loader returns only the retrieval mode the gate reads."""

    pipeline = SimpleNamespace(retrieval=SimpleNamespace(mode=mode))
    loaded = SimpleNamespace(settings=SimpleNamespace(generation_pipeline=pipeline))
    patch.setattr("image_correction.config.load_runtime_settings", lambda *_a, **_k: loaded)


def driver_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str = "off"
) -> ProjectPaths:
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "gate.yaml").write_text(EXAMPLE.read_text("utf-8"), encoding="utf-8")
    (tmp_path / "configs" / "profile.yaml").write_text("x: 1\n", encoding="utf-8")
    set_retrieval_mode(monkeypatch, mode)
    return ProjectPaths(tmp_path)


def hook(paths: ProjectPaths, gate_name: str = "gate.yaml") -> None:
    drv.verdict_gate_refusal(
        paths,
        Path("configs") / gate_name,
        output_root=OUTPUT_ROOT,
        run_id="run-1",
        runtime_profile=paths.root / "configs" / "profile.yaml",
    )


def test_the_driver_hook_refuses_with_the_closed_code_and_the_first_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = driver_project(tmp_path, monkeypatch)
    hook(paths)  # nothing earlier: passes
    assert "previous_job_gate:" in capsys.readouterr().err
    make_job(tmp_path, SMOKE_ROOT + "/run-0", "gen-a")
    with pytest.raises(drv.E2EError) as caught:
        hook(paths)
    assert caught.value.code == "verdict_gate_refused"
    assert caught.value.reason == "verdict_missing"
    assert "verdict_missing" in capsys.readouterr().err


def test_the_driver_hook_refuses_a_gate_file_outside_configs_or_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = driver_project(tmp_path, monkeypatch)
    for name in ("absent.yaml", "../runs/gate.yaml"):
        with pytest.raises(drv.E2EError) as caught:
            hook(paths, name)
        assert caught.value.code == "verdict_gate_binding_refused"


def test_the_driver_hook_maps_an_unusable_gate_to_its_own_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = driver_project(tmp_path, monkeypatch)
    (tmp_path / "configs" / "bad.yaml").write_text("required: true\n", encoding="utf-8")
    with pytest.raises(drv.E2EError) as caught:
        hook(paths, "bad.yaml")
    assert caught.value.code == "verdict_gate_unusable"
    assert caught.value.reason == "verdict_gate_config_invalid"


def test_the_driver_hook_applies_s25_only_when_the_profile_turns_retrieval_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = driver_project(tmp_path, monkeypatch, mode="off")
    config = gate_config(scan_roots=[SMOKE_ROOT])
    skipped = {"status": "skipped", "reason": "ledger_untrusted"}
    judge(zero_job(tmp_path, "gen-vn-02", retrieval=skipped), config)
    hook(paths)  # retrieval off in the upcoming profile: no S25 finding
    set_retrieval_mode(monkeypatch, "auto")
    with pytest.raises(drv.E2EError) as caught:
        hook(paths)
    assert caught.value.reason == "references_zero"


def test_the_example_runtime_profile_has_retrieval_off_for_the_gate() -> None:
    profile = REPOSITORY / "configs" / "evaluation" / "r3-gen-8gb.example.yaml"
    assert gate.references_enabled_by(REPOSITORY, profile) is False


# property: a verdict binds exactly the job it was written for


@settings(
    max_examples=60, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None
)
@given(
    field=st.sampled_from(
        ["job_id", "case_id", "original_prompt_sha256", "deliverable_sha256", "written_by",
         "opened_original", "schema"]
    ),
    value=st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=70)),
)  # fmt: skip
def test_property_only_the_exact_bound_values_pass(
    field: str, value: Any, tmp_path_factory: Any
) -> None:
    root = tmp_path_factory.mktemp("prop")
    config = gate_config()
    job = make_job(root, SMOKE_ROOT + "/run-0", "gen-a")
    facts = gate.job_facts(job, config)
    document = json.loads(judge(job, config).read_text("utf-8"))
    original = document[field]
    document[field] = value
    problem = gate.verdict_problem(document, facts, config)
    assert (problem is None) == (value == original and type(value) is type(original))
