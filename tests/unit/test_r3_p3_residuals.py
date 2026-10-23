"""R3-P3-RESIDUALS: the preflight binds `transmitted`, names unsent references, and reads a
retrieval stage that ran nothing.

Invariant under test (fail-closed): the send plan's `transmitted` flag (outside its digest) equals
`prompt.send_references` in both the prompt and the references check; references the trim and plan
keep but the prompt did not send fail as `prompt_references_not_sent`, never folded into another
code; a retrieval stage with status `off`, `skipped` or `unavailable` binds only an empty roster.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_reference_send import plan_reference_send
from scripts.r3_e2e import preflight_check as pf
from tests.unit.test_generation_reference_send import send_settings
from tests.unit.test_r3_batch4_interplay import SQUARE, A, bundle_of, planned_job, with_plan
from tests.unit.test_r3_e2e_preflight import codes, run, write_json
from tests.unit.test_r3_e2e_preflight_fallback import IDS, failed_with, fallback_dir, prompt_of


def edit_job(job_dir: Path, change: Any) -> None:
    path = job_dir / "job.json"
    job = pf._read_json(path, 1 << 20)
    change(job["record"])
    write_json(path, job)


def unsent_dir(tmp_path: Path, *, transmitted: bool) -> Path:
    """A plain fallback that retrieved two references the prompt did not send (send false)."""

    records, images = bundle_of([A, SQUARE])
    settings = send_settings(size_policy="per_reference")
    plan = plan_reference_send(records, images, settings, family="flux2")
    job_dir = fallback_dir(tmp_path, subjects=(), ids=(), trim_ids=IDS)
    with_plan(job_dir, plan, transmitted=transmitted)
    return job_dir


# --- 1. transmitted ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_plan_transmitted_false_while_the_prompt_sent_references_fails_both_checks(
    tmp_path: Path,
) -> None:
    job_dir, plan = await planned_job(tmp_path / "ok", [A, SQUARE], "per_reference")
    verdict = run(job_dir)
    assert verdict["checks"]["prompt"]["status"] == "pass"
    assert verdict["checks"]["references"]["status"] == "pass"
    assert verdict["checks"]["references"]["detail"]["reference_send"]["transmitted"] is True

    with_plan(job_dir, plan, transmitted=False)
    result = failed_with(job_dir, "prompt_binding_mismatch")
    assert result["detail"]["field"] == "reference_send.transmitted"
    references = run(job_dir)["checks"]["references"]
    assert references["status"] == "fail" and references["code"] == "reference_send_invalid"
    assert references["detail"]["problem"] == "transmitted_differs_from_send_references"


def test_a_plan_transmitted_true_while_the_prompt_sent_nothing_fails_both_checks(
    tmp_path: Path,
) -> None:
    job_dir = unsent_dir(tmp_path, transmitted=True)
    result = failed_with(job_dir, "prompt_binding_mismatch")
    assert result["detail"]["field"] == "reference_send.transmitted"
    references = run(job_dir)["checks"]["references"]
    assert references["code"] == "reference_send_invalid"
    assert references["detail"]["problem"] == "transmitted_differs_from_send_references"


@pytest.mark.parametrize("shown", ["missing", None, "true", 1, 0])
@pytest.mark.asyncio
async def test_the_references_check_refuses_a_plan_without_a_recorded_bool_send_flag(
    tmp_path: Path, shown: Any
) -> None:
    job_dir, _ = await planned_job(tmp_path, [A, SQUARE], "per_reference")

    def change(record: dict[str, Any]) -> None:
        if shown == "missing":
            del record["prompt"]["send_references"]
        else:
            record["prompt"]["send_references"] = shown

    edit_job(job_dir, change)
    references = run(job_dir)["checks"]["references"]
    assert references["code"] == "reference_send_invalid"
    assert references["detail"]["problem"] == "send_references_unrecorded"


@pytest.mark.asyncio
async def test_a_plan_transmitted_false_agrees_with_a_prompt_that_sent_nothing(
    tmp_path: Path,
) -> None:
    # Non-default agreement: both false is consistent; the plan alone is not what fails here.
    job_dir = unsent_dir(tmp_path, transmitted=False)
    references = run(job_dir)["checks"]["references"]
    assert references.get("code") != "reference_send_invalid", references


# --- 2. prompt_references_not_sent ------------------------------------------------------------


def test_references_the_plan_keeps_but_the_prompt_did_not_send_are_their_own_code(
    tmp_path: Path,
) -> None:
    job_dir = unsent_dir(tmp_path, transmitted=False)
    result = failed_with(job_dir, "prompt_references_not_sent")
    assert result["detail"]["references_planned"] == 2
    assert result["detail"]["field"] == "reference_trim.sent"


def test_a_roster_with_an_empty_trim_stays_roster_unbound(tmp_path: Path) -> None:
    failed_with(fallback_dir(tmp_path, trim_ids=()), "prompt_roster_unbound")


# --- 3. a retrieval stage that ran nothing ---------------------------------------------------


@pytest.mark.parametrize(
    ("status", "reference_code"),
    [
        ("off", "retrieval_not_run"),
        ("unavailable", "retrieval_not_run"),
        ("skipped", "retrieval_skipped"),
    ],
)
def test_a_plain_fallback_with_no_retrieval_passes_the_prompt_and_fails_the_references(
    tmp_path: Path, status: str, reference_code: str
) -> None:
    job_dir = fallback_dir(tmp_path, subjects=(), ids=())
    edit_job(job_dir, lambda record: record.update(retrieval={"status": status, "reason": "x"}))
    verdict = run(job_dir)
    prompt = verdict["checks"]["prompt"]
    assert prompt["status"] == "pass", prompt
    assert prompt["detail"]["outcome"] == "prompt_fallback_plain"
    assert prompt["detail"]["retrieval_not_run"] == status
    assert verdict["verdict"] == "FAIL"
    assert ("references", reference_code) in codes(verdict)


def test_a_missing_retrieval_stage_does_not_report_a_status(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, subjects=(), ids=())
    edit_job(job_dir, lambda record: record.pop("retrieval"))
    assert "retrieval_not_run" not in prompt_of(job_dir)["detail"]


@pytest.mark.parametrize("status", ["bogus", "references", "text_only", ["off"], {}, None, 7])
def test_any_other_retrieval_status_without_a_stored_bundle_stays_unbound(
    tmp_path: Path, status: Any
) -> None:
    job_dir = fallback_dir(tmp_path, subjects=(), ids=())
    edit_job(job_dir, lambda record: record.update(retrieval={"status": status}))
    failed_with(job_dir, "prompt_roster_unbound")


@pytest.mark.parametrize("status", ["off", "unavailable", "skipped"])
def test_a_composed_roster_cannot_come_from_a_retrieval_that_ran_nothing(
    tmp_path: Path, status: str
) -> None:
    job_dir = fallback_dir(tmp_path)
    edit_job(job_dir, lambda record: record.update(retrieval={"status": status}))
    failed_with(job_dir, "prompt_roster_unbound")


@pytest.mark.parametrize("status", ["off", "unavailable", "skipped"])
@pytest.mark.asyncio
async def test_a_send_plan_cannot_survive_a_retrieval_that_ran_nothing(
    tmp_path: Path, status: str
) -> None:
    job_dir, _ = await planned_job(tmp_path, [A, SQUARE], "per_reference")
    edit_job(job_dir, lambda record: record.update(retrieval={"status": status}))
    assert prompt_of(job_dir)["code"] == "prompt_roster_unbound"


def test_a_retrieval_that_ran_nothing_still_needs_send_false(
    tmp_path: Path,
) -> None:
    job_dir = fallback_dir(tmp_path, subjects=(), ids=(), send=True)
    edit_job(job_dir, lambda record: record.update(retrieval={"status": "skipped"}))
    result = failed_with(job_dir, "prompt_binding_mismatch")
    assert result["detail"]["field"] == "send_references"
