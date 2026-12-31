"""CPU replay of the job/plan/verdict binding. All service results are labelled doubles."""

from __future__ import annotations

import asyncio
import hashlib
import json
import runpy
import shutil
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.correction_jobs import CorrectionJobState, correction_request_digest
from image_correction.e2e_job_evidence import KIND_EDIT, edit_record, planned_case, prompt_sha256
from image_correction.edit_e2e_service import (
    EditImage,
    EditJob,
    EditOutputs,
    EditSubmission,
    build_edit_request,
)
from image_correction.generation_pipeline import REQUEST_CONTRACT
from image_correction.paths import ProjectPaths
from scripts.r3_e2e import list_zero_reference_jobs as zero
from scripts.r3_e2e import pm_resolution, pm_verdict, preflight_check
from scripts.r3_e2e import previous_job_gate as gate
from scripts.r3_e2e import run_generation_e2e as driver
from scripts.r3_e2e.resolution_check import CODE_INELIGIBLE, ResolutionRefusal
from scripts.r3_e2e.test_ui_serve import TrackedEdit
from scripts.r3_e2e.tool_config import ToolError, strict_json
from tests.unit.test_r3_e2e_edit_driver import SOURCE, SOURCE_PATH, _edit_case, _edit_plan
from tests.unit.test_r3_e2e_preflight import run as preflight_run
from tests.unit.test_r3_pm_resolution import FakeFix
from tests.unit.test_r3_previous_job_gate import EXAMPLE, gate_config

NOW = datetime(2026, 11, 30, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]
OUT = "runs/e2e-edit"
CASE = "edit-a"
RUN = "old-run"
REQUEST = f"{RUN}-{CASE}"
DELIVERABLE = b"synthetic deliverable bytes"
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()
DIGEST = hashlib.sha256(DELIVERABLE).hexdigest()
REFUSALS = {gate.CODE_RECORD, gate.CODE_MISMATCH, gate.CODE_INVALID}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=True), encoding="utf-8")


def modify(path: Path, callback: Callable[[dict[str, Any]], Any]) -> None:
    data = json.loads(path.read_bytes())
    callback(data)
    write_json(path, data)


def fixture(
    root: Path,
    prompt: str = "café\r\n🪴",
    *,
    early: bool = False,
    image: bool = True,
    legacy: bool = False,
    run: str = RUN,
) -> Path:
    job_dir = root / OUT / run / CASE
    job_dir.mkdir(parents=True)
    source = root / SOURCE_PATH
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(SOURCE)
    prompt_sha = sha(prompt.encode("utf-8", errors="surrogatepass"))
    original = _edit_plan(cases=[_edit_case(CASE, prompt)], output_root=OUT)
    job_id = f"{run}-{CASE}"
    job: dict[str, Any] = {
        "job_id": job_id,
        "actor_id": "synthetic",
        "state": "completed",
        "reason_code": None,
        "version": 2,
        "created_at": NOW.isoformat(),
        "updated_at": NOW.isoformat(),
        "deadline_at": NOW.isoformat(),
        "cancel_requested": False,
        "request_sha256": "a" * 64,
        "candidate_review_mode": "automatic",
    }
    if early:
        original = {
            "schema": driver.PLAN_SCHEMA,
            "cases": [
                {
                    "case_id": CASE,
                    "prompt": prompt,
                    "n": None,
                    "generator_id": None,
                    "seed": None,
                    "allow_cloud": False,
                    "aspect_ratio": None,
                    "size": None,
                }
            ],
            "output_root": OUT,
        }
        job.pop("candidate_review_mode")
        job["record"] = {
            "request": {
                "contract": REQUEST_CONTRACT,
                "prompt_sha256": prompt_sha,
                "request_sha256": "a" * 64,
            }
        }
    elif not legacy:
        job["record"] = {
            "original_prompt_sha256": prompt_sha,
            "source_sha256": SOURCE_SHA,
            "request_id": job_id,
        }
    status = "completed" if image else "completed_unverified"
    job["state"] = status
    terminal: dict[str, Any] = {
        "job_id": job_id,
        "case_id": CASE,
        "state": status,
        "status": status,
        "deliverable_file": "deliverable.png" if image else None,
        "deliverable_sha256": DIGEST if image else None,
        "candidate_files": [],
        "caps": [],
        "reason_code": None,
        "pipeline_passed": image,
        "unverified_reason": None,
        "planner_attribution": None,
        "driver_wall_seconds": 1,
        "gemini_successful_calls": 0,
        "gemini_unfinished_or_failed_calls": 0,
        "claude_job_escalation": None,
        "error": None,
    }
    if image:
        (job_dir / "deliverable.png").write_bytes(DELIVERABLE)
    write_json(job_dir / "job.json", job)
    write_json(job_dir / "terminal.json", terminal)
    write_json(job_dir.parent / "plan.json", {"plan": original, "plan_sha256": "f" * 64})
    return job_dir


class EditReceiptDouble:
    def __init__(self, http: bool, image: bool) -> None:
        self.http, self.image = http, image
        self.submission: EditSubmission | None = None

    async def submit_edit(self, *, actor_id: str, submission: EditSubmission) -> EditJob:
        self.submission = submission
        stamp = None if self.http else NOW
        return EditJob(
            submission.request_id,
            actor_id,
            CorrectionJobState.COMPLETED if self.image else CorrectionJobState.COMPLETED_UNVERIFIED,
            None,
            1,
            "e" * 64,
            stamp,
            stamp,
            stamp,
            False,
            None if self.http else "a" * 64,
            "automatic",
        )

    async def get(self, actor_id: str, job_id: str) -> EditJob:
        raise AssertionError("settled double must not poll")

    async def cancel(self, actor_id: str, job_id: str) -> EditJob:
        raise AssertionError("settled double must not cancel")

    async def outputs(
        self, actor_id: str, job_id: str, *, diagnostics: bool = False
    ) -> EditOutputs:
        return EditOutputs(
            self.image,
            None,
            (),
            DIGEST if self.image else None,
            (EditImage("raw_candidate", DIGEST, "image/png", DELIVERABLE),) if self.image else (),
            (),
            None,
        )

    async def details(self, job_id: str, *, restoration: bool) -> dict[str, Any]:
        return {"job_id": job_id, "restoration": restoration}


def run_edit(
    root: Path, service: driver.EditServiceLike, prompt: str, *, absolute_source: bool = False
) -> dict[str, Any]:
    source = root / SOURCE_PATH
    source.parent.mkdir(parents=True)
    source.write_bytes(SOURCE)
    locator = source.resolve().as_posix() if absolute_source else SOURCE_PATH
    plan = driver.parse_plan(_edit_plan(cases=[_edit_case(CASE, prompt, source_image=locator)]))
    return asyncio.run(
        driver.run_plan(
            plan,
            paths=ProjectPaths(root),
            service=service,
            claude=None,
            run_id=RUN,
            environment={},
            plan_sha256="f" * 64,
        )
    )[1]


def scan(root: Path, *, references: bool = True) -> dict[str, Any]:
    return gate.check_previous_jobs(
        root,
        gate_config(scan_roots=[]),
        output_root=OUT,
        run_id="next-run",
        references_enabled=references,
    )


def cli(root: Path, path: Path, verdict: str, original: str = SOURCE_PATH) -> int:
    return pm_verdict.main(
        [
            "--project-root",
            str(root),
            "--config",
            str(EXAMPLE),
            "--job-dir",
            path.relative_to(root).as_posix(),
            "--verdict",
            verdict,
            "--reason",
            "Checked synthetic evidence.",
            "--opened-original",
            "--original-input",
            original,
        ]
    )


@pytest.mark.parametrize("http", [False, True])
@pytest.mark.parametrize("image", [False, True])
def test_actual_edit_writer_reaches_verdict_and_next_gate(
    tmp_path: Path,
    http: bool,
    image: bool,
) -> None:
    run_edit(tmp_path, EditReceiptDouble(http, image), "café\r\n🪴")
    assert [f["code"] for f in scan(tmp_path)["failures"]] == [gate.CODE_MISSING]
    job_dir = tmp_path / OUT / RUN / CASE
    receipt = json.loads((job_dir / "job.json").read_bytes())
    assert (receipt["created_at"] is None) == http
    assert cli(tmp_path, job_dir, "intent_met" if image else "unverifiable") == 0
    assert scan(tmp_path)["verdict"] == "PASS"


def test_ui_edit_wrapper_keeps_receipt_and_details(tmp_path: Path) -> None:
    service = TrackedEdit(EditReceiptDouble(True, True))
    run_edit(tmp_path, service, "UI submitted café.")
    job = tmp_path / OUT / RUN / CASE
    assert service.details == {REQUEST: {"job_id": REQUEST, "restoration": True}}
    assert cli(tmp_path, job, "intent_met") == 0
    assert scan(tmp_path)["verdict"] == "PASS"


def test_a_project_local_absolute_source_still_binds(tmp_path: Path) -> None:
    run_edit(tmp_path, EditReceiptDouble(False, True), "Edit this image.", absolute_source=True)
    job = tmp_path / OUT / RUN / CASE
    assert cli(tmp_path, job, "intent_met") == 0
    assert scan(tmp_path)["verdict"] == "PASS"


def test_preflight_rejects_markers_that_disagree_with_the_plan(tmp_path: Path) -> None:
    job = fixture(tmp_path)
    modify(
        job / "job.json",
        lambda d: (d.pop("candidate_review_mode"), d.update(record={"prompt": {}})),
    )
    verdict = preflight_run(job)
    assert verdict["kind"] == "unknown"
    assert verdict["failures"][0]["code"] == "job_kind_unknown"
    assert verdict["failures"][0]["detail"]["plan_kind"] == "edit"


def test_legacy_edit_keeps_named_refusal(tmp_path: Path) -> None:
    job = fixture(tmp_path, legacy=True, image=False)
    refusal = gate.check_verdict(job, gate_config())
    assert refusal is not None and refusal.detail["error"] == "record_or_job_id_missing"


def test_kind_downgrade_and_early_generation_s25(tmp_path: Path) -> None:
    edit = fixture(tmp_path)
    modify(edit / "job.json", lambda j: j["record"].update(prompt={}))
    with pytest.raises(gate.RefusalError):
        gate.job_facts(edit, gate_config())

    # Removing every edit marker must also fail when the plan still declares an edit.
    def replace_markers(job: dict[str, Any]) -> None:
        del job["candidate_review_mode"]
        job["record"] = {"prompt": {}, "original_prompt_sha256": sha("café\r\n🪴".encode())}

    modify(edit / "job.json", replace_markers)
    with pytest.raises(gate.RefusalError):
        gate.job_facts(edit, gate_config())
    early = fixture(tmp_path, early=True, run="early-run")
    facts = gate.job_facts(early, gate_config())
    assert facts.is_generation
    verdict = pm_verdict.build_verdict(
        facts,
        gate_config(),
        verdict="intent_met",
        reason="Seen.",
        original_input_sha256=None,
        decided_at=NOW,
    )
    write_json(early / "pm-verdict.json", verdict)
    codes = [f["code"] for f in scan(tmp_path)["failures"] if "early-run" in f["job"]]
    assert codes == [gate.CODE_ZERO]


def corrupt(job: Path, change: str) -> None:
    j, t, p = job / "job.json", job / "terminal.json", job.parent / "plan.json"
    changes = {
        "prompt": (p, lambda d: d["plan"]["cases"][0].update(prompt="another prompt")),
        "nfd": (p, lambda d: d["plan"]["cases"][0].update(prompt="cafe\u0301\r\n🪴")),
        "lf": (p, lambda d: d["plan"]["cases"][0].update(prompt="café\n🪴")),
        "source": (j, lambda d: d["record"].update(source_sha256="b" * 64)),
        "kind": (j, lambda d: d["record"].update(prompt={})),
        "schema": (p, lambda d: d["plan"].update(schema="unrecognized")),
        "wrapper": (p, lambda d: d.update(extra=True)),
        "case_extra": (p, lambda d: d["plan"]["cases"][0].update(extra=True)),
        "source_path": (p, lambda d: d["plan"]["cases"][0].update(source_image="../source.png")),
        "plan_hash": (p, lambda d: d.update(plan_sha256="bad")),
        "duplicate": (p, lambda d: d["plan"]["cases"].extend(d["plan"]["cases"])),
        "missing": (p, lambda d: d["plan"]["cases"].clear()),
        "job_id": (t, lambda d: d.update(job_id="different")),
        "case_id": (t, lambda d: d.update(case_id="different")),
        "status": (t, lambda d: d.update(status="running")),
        "file_digest": (t, lambda d: d.update(deliverable_sha256="b" * 64)),
        "drop_digest": (t, lambda d: d.pop("deliverable_sha256")),
        "drop_prompt": (j, lambda d: d["record"].pop("original_prompt_sha256")),
        "drop_edit_id": (j, lambda d: d["record"].pop("request_id")),
        "drop_source": (j, lambda d: d["record"].pop("source_sha256")),
        "drop_status": (t, lambda d: d.pop("status")),
    }
    path, mutation = changes[change]
    modify(path, mutation)


@pytest.mark.parametrize(
    "change",
    [
        "prompt",
        "nfd",
        "lf",
        "source",
        "kind",
        "schema",
        "wrapper",
        "case_extra",
        "source_path",
        "plan_hash",
        "duplicate",
        "missing",
        "job_id",
        "case_id",
        "status",
        "file_digest",
        "drop_digest",
        "drop_prompt",
        "drop_edit_id",
    ],
)
def test_corrupt_evidence_is_refused(tmp_path: Path, change: str) -> None:
    job = fixture(tmp_path)
    corrupt(job, change)
    with pytest.raises(gate.RefusalError) as failure:
        gate.job_facts(job, gate_config())
    assert failure.value.code in REFUSALS


@pytest.mark.parametrize(
    "name", ["job.json", "terminal.json", "../plan.json", "deliverable.png", "pm-verdict.json"]
)
def test_regular_file_requirement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    job = fixture(tmp_path)
    original = (job / name).resolve()
    if name == "pm-verdict.json":
        assert cli(tmp_path, job, "intent_met") == 0
    # Model an unprivileged Windows junction/link through the shared filesystem predicate.
    from scripts.r3_e2e import resolution_check

    is_link = zero.is_link
    monkeypatch.setattr(
        resolution_check, "is_link", lambda p: p.resolve() == original or is_link(p)
    )
    refusal = gate.check_verdict(job, gate_config())
    assert refusal is not None and refusal.code in REFUSALS


def test_wrong_source_oversize_and_copy_of_a_case(tmp_path: Path) -> None:
    job = fixture(tmp_path)
    wrong = tmp_path / "data" / "wrong.png"
    wrong.write_bytes(b"wrong bytes")
    assert cli(tmp_path, job, "intent_met", "data/wrong.png") == 2
    assert cli(tmp_path, job, "intent_met") == 0
    modify(job / "pm-verdict.json", lambda d: d.update(original_input_sha256="a" * 64))
    refusal = gate.check_verdict(job, gate_config())
    assert refusal is not None and refusal.code == gate.CODE_MISMATCH
    with (job.parent / "plan.json").open("ab") as plan:
        plan.write(b" " * 8192)
    with pytest.raises(gate.RefusalError):
        gate.job_facts(job, gate_config(max_record_bytes=4096))
    clone = tmp_path / OUT / "another-run"
    shutil.copytree(job.parent, clone)
    with pytest.raises(gate.RefusalError):
        gate.job_facts(clone / CASE, gate_config())


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS case-variant lookup")
def test_windows_case_variant_is_refused_or_canonicalized(tmp_path: Path) -> None:
    job = fixture(tmp_path)
    code = cli(tmp_path, job.with_name(CASE.upper()), "intent_met")
    if code == 0:
        assert json.loads((job / "pm-verdict.json").read_bytes())["case_id"] == CASE
    else:
        assert code == 2 and not (job / "pm-verdict.json").exists()


def test_edit_resolution_is_ineligible_and_zero_list_keeps_generation(tmp_path: Path) -> None:
    gen = fixture(tmp_path, early=True, run="early-run")
    edit = fixture(tmp_path)
    modify(edit / "job.json", lambda j: j.update(created_at=None))
    report = zero.summarize(tmp_path / OUT)
    assert [item["job_id"] for item in report["rerun_cases"]] == ["early-run-edit-a"]

    git_double = FakeFix()
    with pytest.raises(ResolutionRefusal) as refused:
        pm_resolution.prepare(
            tmp_path,
            edit,
            gate_config().pm_resolution,
            record_limit=100000,
            fix_commit="a" * 40,
            evidence="unreadable",
            reason="test",
            decided_at=NOW,
            git=git_double,
        )
    assert refused.value.code == CODE_INELIGIBLE
    assert git_double.calls == [] and git_double.tracked_asked == []
    j, t = [json.loads((edit / name).read_bytes()) for name in ("job.json", "terminal.json")]
    assert preflight_check.detect_kind(j, t)[0] == KIND_EDIT
    del j["record"]
    assert preflight_check.detect_kind(j, t)[0] == KIND_EDIT
    modify(gen / "job.json", lambda j: j.update(created_at=None, record={}))
    assert any(f["code"] in REFUSALS for f in scan(tmp_path)["failures"] if "early-run" in f["job"])


def test_imageless_intent_met_refused_in_writer_and_reader(tmp_path: Path) -> None:
    job = fixture(tmp_path, image=False)
    assert cli(tmp_path, job, "intent_met") == 2
    assert cli(tmp_path, job, "unverifiable") == 0
    modify(job / "pm-verdict.json", lambda d: d.update(verdict="intent_met"))
    refusal = gate.check_verdict(job, gate_config())
    assert refusal is not None and refusal.code == gate.CODE_INVALID


@pytest.mark.parametrize("early", [True, False], ids=["generation", "edit"])
def test_settled_incomplete_evidence_can_receive_an_unverifiable_verdict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], early: bool
) -> None:
    job = fixture(tmp_path, early=early, image=False)
    modify(job / "job.json", lambda d: d.update(state="completed"))
    modify(
        job / "terminal.json", lambda d: d.update(state="completed", status="evidence_incomplete")
    )

    failures = scan(tmp_path, references=False)["failures"]
    assert [f["code"] for f in failures] == [gate.CODE_MISSING], failures
    assert cli(tmp_path, job, "intent_met") == 2
    assert "intent_met_requires_deliverable" in capsys.readouterr().out
    assert cli(tmp_path, job, "unverifiable") == 0
    assert scan(tmp_path, references=False)["verdict"] == "PASS"
    modify(job / "pm-verdict.json", lambda d: d.update(verdict="intent_met"))
    refusal = gate.check_verdict(job, gate_config())
    assert refusal is not None and refusal.code == gate.CODE_INVALID


@pytest.mark.parametrize(
    ("early", "state"),
    [(True, "generating"), (False, "candidate_running")],
    ids=["generation", "edit"],
)
def test_matching_nonterminal_state_and_status_cannot_bind(
    tmp_path: Path, early: bool, state: str
) -> None:
    job = fixture(tmp_path, early=early)
    modify(job / "job.json", lambda d: d.update(state=state))
    modify(job / "terminal.json", lambda d: d.update(state=state, status=state))
    with pytest.raises(gate.RefusalError) as failure:
        gate.job_facts(job, gate_config())
    assert failure.value.detail["error"] == "terminal_status_unsettled"


@pytest.mark.parametrize("review_mode", ["automatic", "always_review"])
def test_review_pause_binding_depends_on_review_mode(tmp_path: Path, review_mode: str) -> None:
    job = fixture(tmp_path, early=False)
    modify(
        job / "job.json",
        lambda d: d.update(state="awaiting_plan_review", candidate_review_mode=review_mode),
    )
    modify(
        job / "terminal.json",
        lambda d: d.update(state="awaiting_plan_review", status="awaiting_plan_review"),
    )
    if review_mode == "automatic":
        with pytest.raises(gate.RefusalError) as failure:
            gate.job_facts(job, gate_config())
        assert failure.value.detail["error"] == "terminal_status_unsettled"
    else:
        facts = gate.job_facts(job, gate_config())
        assert facts.job_id == REQUEST


@pytest.mark.parametrize("early", [True, False], ids=["generation", "edit"])
@pytest.mark.parametrize(
    ("status", "binds"),
    [
        ("deadline_cancelled_job", True),
        ("deadline_cancelled_run", True),
        ("deadline_not_terminal_job", True),
        ("deadline_not_terminal_run", True),
        ("deadline_cancelled_job_deadline", False),
        ("deadline_cancelled_run_deadline", False),
        ("submit_refused", False),
        ("service_error", False),
        ("skipped_after_abort", False),
        ("skipped_gemini_budget", False),
        ("skipped_run_deadline", False),
    ],
)
def test_settled_receipt_status_is_limited_to_writer_outcomes(
    tmp_path: Path, early: bool, status: str, binds: bool
) -> None:
    job = fixture(tmp_path, early=early)
    modify(job / "terminal.json", lambda d: d.update(status=status))
    refusal = gate.check_verdict(job, gate_config())
    assert refusal is not None
    assert refusal.code == (gate.CODE_MISSING if binds else gate.CODE_RECORD), refusal.detail
    if not binds:
        assert refusal.detail["error"] == "terminal_status_unsettled"


def test_zero_list_refusal_names_the_nested_job_and_binding_error(tmp_path: Path) -> None:
    fixture(tmp_path, legacy=True)
    with pytest.raises(
        ToolError, match=r"old-run/edit-a.*resolution_job_unreadable.*record_or_job_id_missing"
    ):
        zero.summarize(tmp_path / OUT)


def test_surrogate_refused_before_submit_and_at_read(tmp_path: Path) -> None:
    service = EditReceiptDouble(False, False)
    summary = run_edit(tmp_path / "writer", service, "bad\ud800")
    assert service.submission is None and summary["cases"][0]["status"] == "submit_refused"
    with pytest.raises(gate.RefusalError):
        gate.job_facts(fixture(tmp_path / "reader", "bad\ud800"), gate_config())


@pytest.mark.parametrize(
    "case", ["match", "http_match", "http_mismatch", "wrong_request", "conflicting_scopes"]
)
def test_early_generation_payload_binding(tmp_path: Path, case: str) -> None:
    job = fixture(tmp_path, early=True)
    if case.startswith("http"):
        modify(job / "job.json", lambda d: d.update(request_sha256=None))
    if case == "http_mismatch":
        corrupt(job, "prompt")
    elif case == "wrong_request":
        modify(job / "job.json", lambda d: d["record"]["request"].update(request_sha256="b" * 64))
    elif case == "conflicting_scopes":
        modify(job / "job.json", lambda d: d["record"].update(original_prompt_sha256="b" * 64))
    if case in {"match", "http_match"}:
        assert gate.job_facts(job, gate_config()).is_generation
        if case == "http_match":
            assert scan(tmp_path)["driver_submitted_prompts"] == [f"{OUT}/{RUN}/{CASE}"]
    else:
        with pytest.raises(gate.RefusalError):
            gate.job_facts(job, gate_config())


def test_migration_copies_writer_bytes_and_reports_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    script = ROOT / ".tmp/ejd807/migrate_edit_record.py"
    if not script.is_file():
        pytest.skip("the PM's one-job migration script is delivered in task scratch")
    namespace = runpy.run_path(str(script))
    migrate = namespace["migrate"]
    old_root = tmp_path / "old"
    old = fixture(old_root, image=False, legacy=True)
    new_root = tmp_path / "new"
    service = EditReceiptDouble(False, False)
    run_edit(new_root, service, "café\r\n🪴")
    assert service.submission is not None
    req, _ = build_edit_request(service.submission, max_source_bytes=10000, max_source_pixels=10000)
    anchor = correction_request_digest(req.model_dump_json().encode(), SOURCE, b"")
    modify(old / "job.json", lambda d: d.update(request_sha256=anchor))
    expected = {
        "job.json": sha((old / "job.json").read_bytes()),
        "terminal.json": sha((old / "terminal.json").read_bytes()),
        "plan.json": sha((old.parent / "plan.json").read_bytes()),
    }
    config = gate_config(scan_roots=[])
    kwargs = {
        "config": config,
        "expected": expected,
        "max_source_bytes": 10000,
        "max_source_pixels": 10000,
    }
    profiles = old_root / "configs"
    profiles.mkdir()
    (profiles / "gate.yaml").write_bytes(EXAMPLE.read_bytes())
    service_profile = profiles / "service.yaml"
    service_profile.write_text(
        "correction:\n  service:\n    max_image_bytes: 10000\n    max_image_pixels: 10000\n",
        encoding="utf-8",
    )
    environment = old.parent / "environment.json"
    write_json(
        environment,
        {"config": "configs/service.yaml", "config_file_sha256": sha(service_profile.read_bytes())},
    )
    main = namespace["main"]
    monkeypatch.setitem(main.__globals__, "TARGET", old.relative_to(old_root).as_posix())
    monkeypatch.setitem(main.__globals__, "EXPECTED", expected)
    monkeypatch.setitem(main.__globals__, "ENVIRONMENT_SHA256", sha(environment.read_bytes()))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "migrate_edit_record.py",
            "--project-root",
            str(old_root),
            "--config",
            "configs/gate.yaml",
        ],
    )
    assert main() == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["status"] == "dry_run"
    with capsys.disabled():
        print(f"migration dry run: {dry['old_sha256']} -> {dry['new_sha256']}")
    assert dry["old_sha256"] == expected["job.json"]
    assert not (old / "job.migration.json").exists()
    before = (old / "terminal.json").read_bytes()
    (old / "terminal.json").write_bytes(before + b" ")
    assert main() == 2
    assert "migration_artifact_bytes_changed" in capsys.readouterr().out
    (old / "terminal.json").write_bytes(before)
    (old / "pm-verdict.json").touch()
    assert main() == 2
    assert "migration_existing_pm-verdict.json" in capsys.readouterr().out
    (old / "pm-verdict.json").unlink()
    receipt = json.loads((old / "job.json").read_bytes())
    writer_output = json.loads((new_root / OUT / RUN / CASE / "job.json").read_bytes())
    receipt["record"] = writer_output["record"]
    migrate(tmp_path / "old", old, apply=True, **kwargs)
    assert (old / "job.json").read_bytes() == driver._json_bytes(receipt)
    assert sha((old / "job.json").read_bytes()) == dry["new_sha256"]
    assert cli(tmp_path / "old", old, "unverifiable") == 0
    assert len(scan(tmp_path / "old")["migrations"]) == 1
    (old / "job.migration.json").unlink()
    assert scan(tmp_path / "old")["verdict"] == "PASS"


@given(
    prompt=st.text(alphabet=st.characters(codec="utf-8"), min_size=1),
    source=st.binary(min_size=1),
    mutation=st.sampled_from(
        (
            "none",
            "prompt",
            "source",
            "source_bytes",
            "job_id",
            "kind",
            "case_id",
            "deliverable",
            "drop_prompt",
            "drop_edit_id",
            "drop_source",
            "drop_status",
        )
    ),
)
def test_binding_property(prompt: str, source: bytes, mutation: str) -> None:
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as directory:
        root = Path(directory)
        job = fixture(root, prompt)
        source_sha = sha(source)
        original = root / SOURCE_PATH
        original.write_bytes(source)
        modify(
            job.parent / "plan.json",
            lambda d: d["plan"]["cases"][0].update(source_sha256=source_sha),
        )
        modify(job / "job.json", lambda d: d["record"].update(source_sha256=source_sha))
        if mutation == "source_bytes":
            original.write_bytes(source + b"x")
            config = gate_config()
            facts = gate.job_facts(job, config)
            with pytest.raises(ToolError, match="original_input_differs_from_the_edit_source"):
                pm_verdict.build_verdict(
                    facts,
                    config,
                    verdict="intent_met",
                    reason="Checked.",
                    original_input_sha256=gate.file_sha256(original, config.max_deliverable_bytes),
                    decided_at=NOW,
                )
            return
        if mutation == "deliverable":
            (job / "deliverable.png").write_bytes(DELIVERABLE + b"x")
        elif mutation == "prompt":
            modify(
                job.parent / "plan.json",
                lambda d: d["plan"]["cases"][0].update(prompt=prompt + "x"),
            )
        elif mutation != "none":
            corrupt(job, mutation)
        if mutation == "none":
            assert gate.job_facts(job, gate_config()).original_prompt_sha256 == sha(prompt.encode())
        else:
            with pytest.raises(gate.RefusalError) as failure:
                gate.job_facts(job, gate_config())
            assert failure.value.code in REFUSALS


@given(st.text(alphabet=st.characters(codec="utf-8"), min_size=1))
def test_written_digest_round_trips_exact_utf8(prompt: str) -> None:
    plan = _edit_plan(cases=[_edit_case(CASE, prompt)])
    raw_plan = driver._json_bytes({"plan": plan, "plan_sha256": "f" * 64})
    raw_record = driver._json_bytes(edit_record(REQUEST, prompt_sha256(prompt), SOURCE_SHA))
    assert (
        planned_case(strict_json(raw_plan), CASE).prompt_sha256
        == (strict_json(raw_record)["original_prompt_sha256"])
        == sha(prompt.encode("utf-8"))
    )
