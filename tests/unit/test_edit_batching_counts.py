"""R3-EDIT-BATCHING attempt 2 (decision 303a, R-252, R-073): a batched chain's final count.

A real batched composite chain from the pipeline goes through the real candidate coordinator
and job store. The editor, VLM and pipeline artifact store are the labelled doubles of
``test_reference_pass_execution``; the stored authorization is a test-only plan stand-in and
the count reading is a test-only copy onto the whole verification's check, as in
``test_count_attestation``. No live editor, verifier or count evidence. CPU only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from test_automatic_mode import disposition
from test_candidate_coordinator import composite_route, job_store, queue_candidate, settings
from test_count_attestation import payload_for
from test_edit_batching_evidence import chain
from test_edit_batching_execution import BoxEditor, BoxVisual, batching, independent_request

from image_correction.audit_plan import RequirementStatus
from image_correction.candidate_coordinator import (
    FINAL_COUNT_VERIFIER_ATTESTED,
    PLACEMENT_FINAL_COUNT_REQUIRED,
    CandidateCoordinator,
    CandidateReviewMode,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.count_observation import CountBound, observe_count
from image_correction.verification_contracts import PreservationStatus
from tests.unit.test_reference_pass_execution import execute
from tests.unit.test_support_assembly import SOURCE

TEXT = "2 apples"
KEEP = "q3"


def count_plan(*, text: str = TEXT, extra: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    """A test-only stored plan: one ADD bound to the COUNT item q1, which counts q2.

    q1, q2 and q3 are the requirement ids the chain's whole verification checks; q3 is a
    must-keep item no edit names.
    """

    return {
        "requirements": [
            {"id": "q2", "kind": "entity", "text": "apples", "depends_on": []},
            {"id": "q1", "kind": "count", "text": text, "depends_on": ["q2"]},
            {"id": KEEP, "kind": "attribute", "text": "The jug stays blue.", "depends_on": []},
            *extra,
        ],
        "entities": [{"id": "e1", "visibility": "not_observed"}],
        "regions": [{"id": "r1", "kind": "placement", "target_entity_ids": ["e1"]}],
        "edits": [
            {
                "operation": "add",
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "requirement_ids": ["q1"],
            }
        ],
    }


def counted(
    report: Any,
    *,
    text: str = TEXT,
    observed: int = 2,
    keep: RequirementStatus | None = None,
    preservation: PreservationStatus | None = None,
) -> Any:
    """``report`` with a count reading on q1 under a count prompt revision (test-only)."""

    reading = observe_count(text, CountBound.EXACT, 2, observed)
    checks = tuple(
        check.model_copy(update={"count": reading})
        if check.requirement_id == "q1"
        else check.model_copy(update={"status": keep})
        if keep is not None and check.requirement_id == KEEP
        else check
        for check in report.payload.checks
    )
    kept = tuple(
        check if preservation is None else check.model_copy(update={"status": preservation})
        for check in report.payload.preservation_checks
    )
    provenance = type(report.provenance).model_validate(
        {
            **report.provenance.model_dump(exclude={"relation"}),
            "prompt_revision": "OBSERVATION_VERIFY_V04",
        }
    )
    return report.model_copy(
        update={
            "payload": report.payload.model_copy(
                update={"checks": checks, "preservation_checks": kept}
            ),
            "provenance": provenance,
        }
    )


def whole(
    result: CorrectionPipelineResult, report: Any, *, top: Any = None
) -> CorrectionPipelineResult:
    """The chain with ``report`` as every whole verification (and ``top`` on the result)."""

    finals = tuple(
        item.model_copy(update={"visual_report": report})
        for item in result.multipass_final_verifications
    )
    return result.model_copy(
        update={
            "visual_report": report if top is None else top,
            "multipass_final_verifications": finals,
        }
    )


def counted_chain(result: CorrectionPipelineResult, **changes: Any) -> CorrectionPipelineResult:
    assert result.visual_report is not None
    return whole(result, counted(result.visual_report, **changes))


async def run(
    project_tmp: Any, result: CorrectionPipelineResult, *, plan: dict[str, Any] | None = None
) -> tuple[Any, Any]:
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(
        store,
        result.job_id,
        capability_id=selected.capability_id,
        authorization_payload=payload_for(plan or count_plan()),
        candidate_review_mode="automatic",
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=replace(
            settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
            automatic_count_pass="count_verified",
        ),
    )
    return store, await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)


def assert_attested(store: Any, final: Any) -> None:
    assert final.state is CorrectionJobState.COMPLETED, final.reason_code
    record = disposition(store, final.job_id)
    assert record["passed_automated_checks"] is True
    assert FINAL_COUNT_VERIFIER_ATTESTED in record["reason_codes"]


def assert_g17(store: Any, final: Any) -> None:
    # A forged chain its stored evidence no longer delivers ends failed instead of unverified.
    assert final.state in {CorrectionJobState.COMPLETED_UNVERIFIED, CorrectionJobState.FAILED}
    assert final.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    record = disposition(store, final.job_id)
    assert record["gate_id"] == "G17"
    assert record["passed_automated_checks"] is False


def re_edited_chain(monkeypatch: Any) -> CorrectionPipelineResult:
    """A chain whose first pass failed ed2 and passed after one round of its own pass."""

    result, *_ = execute(
        monkeypatch,
        support_override=independent_request(objects=3, references=2),
        edit_batching=batching(maximum=2),
        editor=BoxEditor(skip_first=frozenset({"ed2"})),
        visual=BoxVisual(),
        edit_rounds=2,
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    first, *_ = result.multipass
    assert first.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["plain", "re_edited"])
async def test_a_whole_verified_chain_attests_its_typed_count(
    project_tmp: Any, monkeypatch: Any, shape: str
) -> None:
    base = chain(monkeypatch) if shape == "plain" else re_edited_chain(monkeypatch)
    store, final = await run(project_tmp, counted_chain(base))
    assert_attested(store, final)


def _pass_status(result: CorrectionPipelineResult, index: int, status: PipelineStatus) -> Any:
    passes = list(result.multipass)
    passes[index] = passes[index].model_copy(update={"status": status})
    return result.model_copy(update={"multipass": tuple(passes)})


def _final(result: CorrectionPipelineResult, index: int, **update: Any) -> Any:
    finals = list(result.multipass_final_verifications)
    finals[index] = finals[index].model_copy(update=update)
    return result.model_copy(update={"multipass_final_verifications": tuple(finals)})


def _top_only(result: CorrectionPipelineResult) -> CorrectionPipelineResult:
    # The count sits on the result's report but not on the whole verification it claims.
    assert result.visual_report is not None
    return result.model_copy(update={"visual_report": counted(result.visual_report)})


def _last_pass_report(result: CorrectionPipelineResult) -> CorrectionPipelineResult:
    # The last pass's own report: the final candidate, but checked against the previous one.
    report = result.multipass[-1].visual_report
    assert report is not None
    return whole(result, counted(report))


def _pass_reports_only(result: CorrectionPipelineResult) -> CorrectionPipelineResult:
    passes = tuple(
        item.model_copy(update={"visual_report": counted(item.visual_report)})
        for item in result.multipass
    )
    return result.model_copy(update={"multipass": passes})


FORGERIES: dict[str, tuple[Callable[[Any], Any], dict[str, Any]]] = {
    "wrong_count": (lambda result: counted_chain(result, observed=3), {}),
    "untyped": (
        lambda result: counted_chain(result, text="zwei Äpfel"),
        {"text": "zwei Äpfel"},
    ),
    "keep_violated": (lambda result: counted_chain(result, keep=RequirementStatus.VIOLATED), {}),
    "keep_unverifiable": (
        lambda result: counted_chain(result, keep=RequirementStatus.UNVERIFIABLE),
        {},
    ),
    "keep_unchecked": (
        counted_chain,
        {"extra": ({"id": "q9", "kind": "entity", "text": "a lamp", "depends_on": []},)},
    ),
    "preservation_failed": (
        lambda result: counted_chain(result, preservation=PreservationStatus.FAILED),
        {},
    ),
    "failed_pass": (
        lambda result: _pass_status(counted_chain(result), 1, PipelineStatus.NOT_COMPLETED),
        {},
    ),
    "failed_last_pass": (
        lambda result: _pass_status(counted_chain(result), 2, PipelineStatus.NOT_COMPLETED),
        {},
    ),
    "pass_level_result": (
        lambda result: counted_chain(result).model_copy(update={"chained_support": "pass"}),
        {},
    ),
    "legacy_chain": (
        lambda result: counted_chain(result).model_copy(update={"chained_support": None}),
        {},
    ),
    "partial_chain": (
        lambda result: counted_chain(result).model_copy(update={"multipass_whole_verified": False}),
        {},
    ),
    "short_finals": (
        lambda result: (chained := counted_chain(result)).model_copy(
            update={"multipass_final_verifications": chained.multipass_final_verifications[1:]}
        ),
        {},
    ),
    "failed_final_entry": (
        lambda result: _final(counted_chain(result), 0, status=PipelineStatus.NEEDS_REVIEW),
        {},
    ),
    "pass_shaped_final_entry": (
        lambda result: _final(counted_chain(result), 0, chained_support="pass"),
        {},
    ),
    "pass_shaped_pass": (
        lambda result: (chained := counted_chain(result)).model_copy(
            update={
                "multipass": (
                    chained.multipass[0].model_copy(update={"chained_support": "whole"}),
                    *chained.multipass[1:],
                )
            }
        ),
        {},
    ),
    # Whole entries with no stored passes still mark a chain: never read as a single edit.
    "finals_without_passes": (
        lambda result: counted_chain(result).model_copy(update={"multipass": ()}),
        {},
    ),
    "top_report_not_the_whole_check": (_top_only, {}),
    "last_pass_report": (_last_pass_report, {}),
    "pass_reports_only": (_pass_reports_only, {}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(FORGERIES))
async def test_a_chain_its_whole_check_does_not_attest_keeps_g17(
    project_tmp: Any, monkeypatch: Any, name: str
) -> None:
    forge, plan = FORGERIES[name]
    store, final = await run(project_tmp, forge(chain(monkeypatch)), plan=count_plan(**plan))
    assert_g17(store, final)
