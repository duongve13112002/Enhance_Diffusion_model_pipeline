"""R3-EDIT-BATCHING attempt 2 (decision 303a, R-252, R-073): a batched chain's final count.

A real batched composite chain from the pipeline goes through the real candidate coordinator
and job store. The editor, VLM and pipeline artifact store are the labelled doubles of
``test_reference_pass_execution``; the stored authorization is a test-only plan stand-in and
the count reading is a test-only copy onto the whole verification's check, as in
``test_count_attestation``. No live editor, verifier or count evidence. CPU only.
The combined forms with R3-COUNT-READING: a T2 counted removal (decision 302c) attests
on the whole check against SAM's stored M, and a relative COUNT never attests (F-A4-1).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from count_qualification_doubles import qualified_route
from test_automatic_mode import disposition
from test_candidate_coordinator import composite_route, job_store, queue_candidate, settings
from test_count_attestation import REMOVE_ONE, REMOVE_TWO, V06, t2_evidence
from test_edit_batching_evidence import chain
from test_edit_batching_execution import BoxEditor, BoxVisual, batching, independent_request

from image_correction.audit_plan import RequirementStatus
from image_correction.candidate_coordinator import (
    FINAL_COUNT_VERIFIER_ATTESTED,
    PLACEMENT_FINAL_COUNT_REQUIRED,
    CandidateCoordinator,
    CandidateReviewMode,
    _frozen_count_inapplicable,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.count_observation import CountBound, CountObservation
from image_correction.count_reading_carrier import CountReadingApproval, readings_digest
from image_correction.language_fields import CountReading
from image_correction.verification_contracts import FrozenRequirement, PreservationStatus
from tests.support.field_readings import change_reading, observe_count, total_reading
from tests.unit.test_reference_pass_execution import execute
from tests.unit.test_support_assembly import SOURCE

TEXT = "2 apples"
KEEP = "q3"
APPLES_TOTAL = replace(total_reading(2), noun="apples")
APPLES_ADDED = replace(change_reading(2), noun="apples")
CUP_REMOVED = replace(change_reading(-1), noun="cups")
CUPS_REMOVED = replace(change_reading(-2), noun="cups")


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


def count_reading(text: str = TEXT, observed: int = 2) -> CountObservation:
    # Bound to the plan's ENTITY text as a verifier request carrying the item's plan
    # binding is (``count_bindings``); without it the grammar leaves the reading untyped (I3).
    return observe_count(text, CountBound.EXACT, 2, observed, ("apples",), reading=APPLES_TOTAL)


def counted(
    report: Any,
    *,
    text: str = TEXT,
    observed: int = 2,
    keep: RequirementStatus | None = None,
    preservation: PreservationStatus | None = None,
    reading: CountObservation | None = None,
    revision: str = "OBSERVATION_VERIFY_V12",
) -> Any:
    """``report`` with a count reading on q1 under a count prompt revision (test-only)."""

    if reading is None:
        reading = count_reading(text, observed)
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
            "prompt_revision": revision,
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
    project_tmp: Any,
    result: CorrectionPipelineResult,
    *,
    readings: dict[str, CountReading],
    plan: dict[str, Any] | None = None,
    evidence: Any = None,
    plan_provenance: dict[str, str | bool] | None = None,
) -> tuple[Any, Any]:
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    # Labelled planner answers bind requirement IDs; no prompt-text registry supplies a count.
    approved = tuple(
        CountReadingApproval(
            requirement_id=identifier,
            basis=reading.basis,
            value=reading.value,
            value_high=reading.value_high,
            unit=reading.unit,
            digit_bound=reading.digit_bound,
            noun_quote=reading.noun,
        )
        for identifier, reading in readings.items()
    )
    explicit_evidence = {
        **(evidence or {}),
        "count_readings": [item.model_dump(mode="json") for item in approved],
        "count_languages": ["en"],
        "count_readings_sha256": readings_digest(approved, ("en",)),
    }

    def authorization(service_id: str) -> bytes:
        return json.dumps(
            {
                "service": service_id,
                "support_request": {
                    "reviewed_plan": {
                        "plan": count_plan() if plan is None else plan,
                        **({} if plan_provenance is None else {"provenance": plan_provenance}),
                    },
                    "evidence": explicit_evidence,
                },
            }
        ).encode()

    job = queue_candidate(
        store,
        result.job_id,
        capability_id=selected.capability_id,
        authorization_payload=authorization,
        candidate_review_mode="automatic",
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    # Test-only: the chain's own verifier route stands qualified (R-073).
    assert result.visual_report is not None
    verifier = result.visual_report.provenance
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=replace(
            settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
            automatic_count_pass="count_verified",
            count_route="vlm",
            count_qualification=qualified_route(
                verifier.verifier_provider_id, verifier.verifier_model_id
            ),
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
    store, final = await run(project_tmp, counted_chain(base), readings={"q1": APPLES_TOTAL})
    assert_attested(store, final)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "frozen_carrier",
        "applicable",
        "placer_open",
        "stale_plan",
        "stale_source",
        "incomplete_registry",
        "missing_check",
        "duplicate_check",
        "count_on_carrier",
        "optional_failed",
        "preservation_failed",
        "preservation_registry_mismatch",
        "duplicate_preservation",
        "duplicate_frozen_row",
        "duplicate_planned_row",
        "closed_satisfied",
        "registry_absent",
        "unreviewed",
        "unfrozen",
        "count_mismatch",
    ],
)
async def test_count_on_the_whole_report_with_a_carrier(
    project_tmp: Any, monkeypatch: Any, case: str
) -> None:
    # The authorized plan and post-edit count observation are labelled doubles, as in
    # test_a_whole_verified_chain_attests_its_typed_count. The entire coordinator exit is real.
    result = counted_chain(chain(monkeypatch), observed=1 if case == "count_mismatch" else 2)
    registry, report = result.frozen_registries, result.visual_report
    assert registry is not None and report is not None
    carrier_id = "q4"
    plan = count_plan(
        extra=(
            {
                "id": carrier_id,
                "kind": "entity",
                "text": "hat",
                "status": "not_applicable",
                "depends_on": [],
            },
        )
    )
    if case == "duplicate_planned_row":
        plan["requirements"].append(plan["requirements"][-1])
    plan_sha256 = hashlib.sha256(
        json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    requirements = tuple(
        row.model_copy(update={"mandatory": False, "applicable": case == "optional_failed"})
        if row.requirement_id == KEEP and case in {"optional_failed", "closed_satisfied"}
        else row
        for row in registry.requirements
    )
    carrier = FrozenRequirement(
        requirement_id=carrier_id,
        mandatory=True,
        applicable=case in {"applicable", "placer_open"},
        placer_not_applicable=case == "placer_open",
    )
    if case != "incomplete_registry":
        requirements = (*requirements, carrier)
    if case == "duplicate_frozen_row":
        requirements = (*requirements, carrier)
    checks = tuple(
        check.model_copy(update={"status": RequirementStatus.VIOLATED})
        if check.requirement_id == KEEP and case == "optional_failed"
        else check
        for check in report.payload.checks
    )
    carrier_check = checks[0].model_copy(
        update={
            "requirement_id": carrier_id,
            "status": RequirementStatus.NOT_APPLICABLE,
            "count": count_reading() if case == "count_on_carrier" else None,
        }
    )
    if case != "missing_check":
        checks = (*checks, carrier_check)
    if case == "duplicate_check":
        checks = (*checks, carrier_check)
    preservation = report.payload.preservation_checks
    goals = registry.preservation_goals
    if case == "preservation_registry_mismatch":
        assert goals
        goals = goals[1:]
    if case == "duplicate_preservation":
        assert preservation
        preservation = (*preservation, preservation[0])
    if case == "preservation_failed":
        assert preservation
        preservation = (
            preservation[0].model_copy(update={"status": PreservationStatus.FAILED}),
            *preservation[1:],
        )
    report = report.model_copy(
        update={
            "payload": report.payload.model_copy(
                update={
                    "checks": checks,
                    "preservation_checks": preservation,
                }
            )
        }
    )
    result = whole(result, report).model_copy(
        update={
            "frozen_registries": None
            if case == "registry_absent"
            else registry.model_copy(
                update={"requirements": requirements, "preservation_goals": goals}
            ),
            "replay_key": result.replay_key.model_copy(update={"plan_sha256": plan_sha256}),
        }
    )
    provenance = {
        "plan_sha256": "0" * 64 if case == "stale_plan" else plan_sha256,
        "source_sha256": "0" * 64 if case == "stale_source" else result.replay_key.source_sha256,
        "frozen": case != "unfrozen",
        "reviewed": case != "unreviewed",
    }
    # At the non-chained count boundary, an open placer answer remains for decision 502.
    # An applicable row with no placer flag may never reach that adjudication as N/A.
    if case in {"applicable", "placer_open"}:
        eligible = _frozen_count_inapplicable(
            result, report, {"plan": plan, "provenance": provenance}, chained=False
        )
        assert eligible == (frozenset() if case == "placer_open" else None)
    store, final = await run(
        project_tmp,
        result,
        readings={"q1": APPLES_TOTAL},
        plan=plan,
        plan_provenance=provenance,
    )
    if case == "frozen_carrier":
        assert_attested(store, final)
    else:
        assert_g17(store, final)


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
        lambda result: counted_chain(
            result,
            text="zwei Äpfel",
            reading=observe_count("zwei Äpfel", CountBound.EXACT, 2, 2, ("apples",), reading=None),
        ),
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
    # EDIT-BATCHING N1: a lone pass-level result (no passes, no whole entries) is a chain.
    "lone_pass_result": (
        lambda result: counted_chain(result).model_copy(
            update={
                "multipass": (),
                "multipass_final_verifications": (),
                "multipass_whole_verified": False,
                "chained_support": "pass",
            }
        ),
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
    store, final = await run(
        project_tmp,
        forge(chain(monkeypatch)),
        plan=count_plan(**plan),
        readings={"q1": APPLES_TOTAL},
    )
    assert_g17(store, final)


SOURCE_REVISION = V06["prompt_revision"]


def t2_plan() -> dict[str, Any]:
    """A test-only stored T2 plan (decision 302c): one REMOVE on a ``count`` region of cups.

    The removal names the ATTRIBUTE q1, bound to the ENTITY q2; SAM's target and k = 1 sit
    on the region. q3 is the must-keep item.
    """

    return {
        "requirements": [
            {"id": "q2", "kind": "entity", "text": "cups", "depends_on": []},
            {"id": "q1", "kind": "attribute", "text": REMOVE_ONE, "depends_on": ["q2"]},
            {"id": KEEP, "kind": "attribute", "text": "The jug stays blue.", "depends_on": []},
        ],
        "entities": [{"id": "e1", "visibility": "visible"}],
        "regions": [
            {
                "id": "r1",
                "kind": "existing",
                "target_entity_ids": ["e1"],
                "selection": "count",
                "sam_text": "cups",
                "target_quotes": ["cups"],
                "selection_count": 1,
            }
        ],
        "edits": [
            {
                "operation": "remove",
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "requirement_ids": ["q1"],
            }
        ],
    }


def t2_reading(source: int = 3, observed: int = 2) -> CountObservation:
    # The SOURCE count M is the whole verification's reading of the ORIGINAL image.
    return observe_count(
        REMOVE_ONE, CountBound.RELATIVE, 1, observed, ("cups",), source, reading=CUP_REMOVED
    )


def t2_chain(result: CorrectionPipelineResult, **changes: Any) -> CorrectionPipelineResult:
    assert result.visual_report is not None
    changes = {"reading": t2_reading(), "revision": SOURCE_REVISION, **changes}
    return whole(result, counted(result.visual_report, **changes))


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["plain", "re_edited"])
async def test_a_whole_verified_chain_attests_its_t2_removal(
    project_tmp: Any, monkeypatch: Any, shape: str
) -> None:
    # Decisions 302c and 303a: M - k on the whole check, M equal to SAM's stored M (3 cups).
    base = chain(monkeypatch) if shape == "plain" else re_edited_chain(monkeypatch)
    store, final = await run(
        project_tmp,
        t2_chain(base),
        plan=t2_plan(),
        evidence=t2_evidence(),
        readings={"q1": CUP_REMOVED},
    )
    assert_attested(store, final)


T2_CHAIN_DOUBTS: dict[str, Callable[[Any], Any]] = {
    # The verifier read M from a pass's candidate (2 cups left), not from the original.
    "source_of_an_intermediate_candidate": lambda result: t2_chain(
        result, reading=t2_reading(source=2, observed=1)
    ),
    # Decision 306b: an overlapping removal took a kept cup too, 1 left of M = 3, k = 1.
    "kept_instance_lost": lambda result: t2_chain(result, reading=t2_reading(observed=1)),
    "count_revision_without_source": lambda result: t2_chain(
        result, revision="OBSERVATION_VERIFY_V12"
    ),
    "keep_violated": lambda result: t2_chain(result, keep=RequirementStatus.VIOLATED),
    "partial_chain": lambda result: t2_chain(result).model_copy(
        update={"multipass_whole_verified": False}
    ),
    "pass_reports_only": lambda result: result.model_copy(
        update={
            "multipass": tuple(
                item.model_copy(
                    update={
                        "visual_report": counted(
                            item.visual_report, reading=t2_reading(), revision=SOURCE_REVISION
                        )
                    }
                )
                for item in result.multipass
            )
        }
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(T2_CHAIN_DOUBTS))
async def test_a_chain_t2_removal_short_of_the_whole_stored_m_keeps_g17(
    project_tmp: Any, monkeypatch: Any, name: str
) -> None:
    result = T2_CHAIN_DOUBTS[name](chain(monkeypatch))
    store, final = await run(
        project_tmp, result, plan=t2_plan(), evidence=t2_evidence(), readings={"q1": CUP_REMOVED}
    )
    assert_g17(store, final)


@pytest.mark.asyncio
async def test_a_chain_relative_count_stays_unverifiable(
    project_tmp: Any, monkeypatch: Any
) -> None:
    # F-A4-1: "add two more apples" has no stored SOURCE count bound to its ids, so a whole
    # verified chain reading M = 3 and 5 in CANDIDATE still keeps G17 (method B: METRICS).
    text = "add two more apples"
    reading = observe_count(text, CountBound.RELATIVE, 2, 5, ("apples",), 3, reading=APPLES_ADDED)
    result = t2_chain(chain(monkeypatch), reading=reading)
    store, final = await run(
        project_tmp,
        result,
        plan=count_plan(text=text),
        evidence=t2_evidence(3, 2),
        readings={"q1": APPLES_ADDED},
    )
    assert_g17(store, final)


def merged_plan() -> dict[str, Any]:
    """Decision 306a, a test-only stored plan: the T2 removals q1 and q3 of the cups merged
    into one REMOVE of k = 1 + 2 on r1, with q1 the lead its selection names."""

    plan = t2_plan()
    plan["requirements"][2] = {
        "id": KEEP,
        "kind": "attribute",
        "text": REMOVE_TWO,
        "depends_on": ["q2"],
    }
    plan["regions"][0]["selection_count"] = 3
    plan["regions"][0]["target_quotes"] = ["cups", "cups"]
    plan["edits"][0]["requirement_ids"] = ["q1", KEEP]
    return plan


def merged_readings(
    *, source: int = 5, observed: int = 2, merged: int | None = -3
) -> dict[str, CountObservation]:
    # Each member's reading types its own number; the candidate must show M - (1 + 2).
    return {
        "q1": observe_count(
            REMOVE_ONE,
            CountBound.RELATIVE,
            1,
            observed,
            ("cups",),
            source,
            merged,
            reading=CUP_REMOVED,
        ),
        KEEP: observe_count(
            REMOVE_TWO,
            CountBound.RELATIVE,
            2,
            observed,
            ("cups",),
            source,
            merged,
            reading=CUPS_REMOVED,
        ),
    }


def merged_chain(
    result: CorrectionPipelineResult, readings: dict[str, CountObservation]
) -> CorrectionPipelineResult:
    assert result.visual_report is not None
    report = counted(result.visual_report, reading=readings["q1"], revision=SOURCE_REVISION)
    checks = tuple(
        check.model_copy(update={"count": readings[check.requirement_id]})
        if check.requirement_id in readings
        else check
        for check in report.payload.checks
    )
    payload = report.payload.model_copy(update={"checks": checks})
    return whole(result, report.model_copy(update={"payload": payload}))


@pytest.mark.asyncio
async def test_a_whole_verified_chain_attests_a_merged_removal(
    project_tmp: Any, monkeypatch: Any
) -> None:
    # Decision 306a: both members read M = 5 (SAM's stored M) and 2 = 5 - (1 + 2) left.
    result = merged_chain(chain(monkeypatch), merged_readings())
    store, final = await run(
        project_tmp,
        result,
        plan=merged_plan(),
        evidence=t2_evidence(5, 3),
        readings={"q1": CUP_REMOVED, KEEP: CUPS_REMOVED},
    )
    assert_attested(store, final)


MERGED_DOUBTS: dict[str, tuple[dict[str, CountObservation], Any]] = {
    # An overlapping removal took a kept cup too: 1 left, not 5 - 3.
    "kept_instance_lost": (merged_readings(observed=1), t2_evidence(5, 3)),
    # Only one member's own change shows (4 = 5 - 1), not the merged one.
    "one_member_applied": (merged_readings(observed=4), t2_evidence(5, 3)),
    # A reading built without the merged change cannot attest the merged binding.
    "member_reading_unmerged": (
        {
            "q1": t2_reading(source=5, observed=4),
            KEEP: observe_count(
                REMOVE_TWO, CountBound.RELATIVE, 2, 3, ("cups",), 5, reading=CUPS_REMOVED
            ),
        },
        t2_evidence(5, 3),
    ),
    # The stored selection names the second member, not the lead.
    "selection_not_the_lead": (merged_readings(), t2_evidence(5, 3, requirement_id=KEEP)),
    # The stored selection removes one member's k only.
    "selection_one_member_k": (merged_readings(), t2_evidence(5, 1)),
    # The verifier's M differs from SAM's stored M.
    "source_not_stored_m": (merged_readings(source=6, observed=3), t2_evidence(5, 3)),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(MERGED_DOUBTS))
async def test_a_merged_removal_short_of_the_summed_k_keeps_g17(
    project_tmp: Any, monkeypatch: Any, name: str
) -> None:
    readings, evidence = MERGED_DOUBTS[name]
    result = merged_chain(chain(monkeypatch), readings)
    store, final = await run(
        project_tmp,
        result,
        plan=merged_plan(),
        evidence=evidence,
        readings={"q1": CUP_REMOVED, KEEP: CUPS_REMOVED},
    )
    assert_g17(store, final)
