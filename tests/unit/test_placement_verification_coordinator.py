"""Decision 502 (R-261): the coordinator passes an automatic placement only after the gate.

The stored evidence is real (a job store holding the AUTOMATIC_PLACEMENT record and the
PLANNING_EVIDENCE it binds); the route, the verifier report and the count qualification are the
labelled doubles of the coordinator suite. No live editor, verifier or VLM evidence.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from count_qualification_doubles import fixture_carrier_fields, suite_route
from test_automatic_add_selection import LIMITS
from test_automatic_coordinator import automatic_settings
from test_automatic_mode import disposition
from test_candidate_coordinator import _with_job, job_store, queue_candidate, route
from test_count_attestation import counted_result
from test_missing_object_placement import make_ledger

from image_correction import placement_verification as pv
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.automatic_placement import (
    AUTOMATIC_PLACEMENT_MEDIA_TYPE,
    AUTOMATIC_PLACEMENT_SCHEMA,
    AutomaticPlacementRecord,
    encode_record,
)
from image_correction.candidate_coordinator import (
    FINAL_COUNT_VERIFIER_ATTESTED,
    PLACEMENT_FINAL_COUNT_REQUIRED,
    CandidateCoordinator,
    CandidateExecutionContext,
)
from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.language_fields import CountReading
from image_correction.verification_contracts import FrozenRequirement
from tests.support.field_readings import fielded_ledger

SERVICE = "route0"
PLACER_MODEL = "qwen3.5-2b"  # the planner model of the suite's visual report
VERIFIER = ("gemini", "judge-model")  # the verifier of the suite's visual report
LISTED = pv.PlacementVerificationPolicy("independent", (pv.ListedVerifier(*VERIFIER),))


def ledger() -> Any:
    """A real minted ledger relabelled q0 (entity) and q1 (count), as in the suite reports."""

    minted = make_ledger(
        "add 2 lamps", [("entity", "lamps"), ("count", "2 lamps")], max_excerpt_units=8
    )
    # The fixture carries the served planner's checked total of two, not a word-reader result.
    document = fielded_ledger(
        minted,
        ("en",),
        readings={
            minted.requirements[1].id: CountReading("total", 2, None, "single", False, "lamps")
        },
        max_quote_characters=64,
    ).model_dump(mode="json")
    names = {
        item["id"]: "q0" if item["kind"] == "entity" else "q1" for item in document["requirements"]
    }
    for item in document["requirements"]:
        item["id"] = names[item["id"]]
        item["depends_on"] = [names[reference] for reference in item["depends_on"]]
    return type(minted).model_validate(document)


def stored_plan(led: Any) -> dict[str, Any]:
    ids = {item.kind.value: item.id for item in led.requirements}
    return {
        "requirements": [
            {
                "id": ids["entity"],
                "kind": "entity",
                "text": "lamps",
                "status": "satisfied",
                "depends_on": [],
            },
            {
                "id": ids["count"],
                "kind": "count",
                "text": "2 lamps",
                "status": "violated",
                "depends_on": [ids["entity"]],
            },
        ],
        "entities": [{"id": "e1", "visibility": "not_observed"}],
        "regions": [{"id": "r1", "kind": "placement", "target_entity_ids": ["e1"]}],
        "edits": [
            {
                "operation": "add",
                "target_entity_ids": ["e1"],
                "region_ids": ["r1"],
                "requirement_ids": [ids["count"]],
            }
        ],
    }


def result_for(led: Any, **provenance: Any) -> Any:
    """The suite's passed result for the count q1, plus a satisfied entity check for q0."""

    entity = next(item.id for item in led.requirements if item.kind.value == "entity")
    result = counted_result(
        "j",
        text="2 lamps",
        entities=("lamps",),
        provenance=provenance or None,
        extra_checks=((entity, None),),
        model_reading=CountReading("total", 2, None, "single", False, "lamps"),
    )
    registries = result.frozen_registries
    frozen = registries.model_copy(
        update={
            "requirements": (
                FrozenRequirement(requirement_id=entity, mandatory=True),
                *registries.requirements,
            )
        }
    )
    return result.model_copy(update={"frozen_registries": frozen})


def planning_bytes(
    led: Any,
    *,
    answerers: tuple[str, ...] | None = (PLACER_MODEL,),
    receipt_model: str = PLACER_MODEL,
    stopped: str = "9" * 64,
) -> bytes:
    receipt = QwenAuditExecutionReceipt(
        request_id="req-1",
        source_sha256="1" * 64,
        original_prompt_sha256="2" * 64,
        plan_sha256=stopped,
        model_id=receipt_model,
        response_stage="audit_plan",
        response_sha256="3" * 64,
        response_artifact_relative_path="raw/1",
    )
    document: dict[str, Any] = {
        "status": "needs_review",
        "ledger": led.model_dump(mode="json"),
        "ledger_sha256": led.sha256,
        "audit_plan_sha256": stopped,
        "placement_receipt": receipt.model_dump(mode="json"),
    }
    if answerers is not None:
        document["placement_answerers"] = list(answerers)
    return json.dumps(document).encode()


def seed(
    store: Any,
    job: Any,
    led: Any,
    evidence: bytes,
    *,
    stopped: str = "9" * 64,
    planning_digest: str | None = None,
) -> None:
    record = AutomaticPlacementRecord(
        schema_version=AUTOMATIC_PLACEMENT_SCHEMA,
        actor_id="automatic-mode",
        job_id=job.job_id,
        job_actor_id=job.actor_id,
        request_sha256=job.request_sha256,
        planning_evidence_sha256=planning_digest or hashlib.sha256(evidence).hexdigest(),
        stopped_plan_sha256=stopped,
        plan_sha256="4" * 64,
        reply_sha256="5" * 64,
        source_sha256="1" * 64,
        source_width=64,
        source_height=64,
        config_sha256="6" * 64,
        policy_sha256="7" * 64,
        ledger_sha256=led.sha256,
        boxes=((100, 100, 300, 300),),
        host_region_id=None,
        service_id=SERVICE,
        capability_id=f"{SERVICE}-capability",
        editor_seed=None,
        limits=LIMITS,
    )
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.PLANNING_EVIDENCE, "application/json", evidence
    )
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
        AUTOMATIC_PLACEMENT_MEDIA_TYPE,
        encode_record(record),
    )


def payload_for(plan: dict[str, Any], *, provenance: dict[str, Any] | None = None):
    def build(service_id: str) -> bytes:
        reviewed = {"plan": plan}
        if provenance is not None:
            reviewed["provenance"] = provenance
        request = {
            "reviewed_plan": reviewed,
            "evidence": fixture_carrier_fields(
                plan,
                ("en",),
                readings={"q1": CountReading("total", 2, None, "single", False, "lamps")},
            ),
        }
        return json.dumps({"service": service_id, "support_request": request}).encode()

    return build


async def run(
    project_tmp: Path,
    job_id: str,
    *,
    policy: pv.PlacementVerificationPolicy | None = LISTED,
    answerers: tuple[str, ...] | None = (PLACER_MODEL,),
    provenance: dict[str, Any] | None = None,
    seeded: bool = True,
    mutate_result: Any = None,
    plan_changes: Any = None,
    allow_partial: bool = False,
) -> tuple[Any, Any]:
    led = ledger()
    plan = stored_plan(led)
    if plan_changes is not None:
        plan_changes(plan)
    result = result_for(led, **(provenance or {}))
    plan_sha256 = hashlib.sha256(
        json.dumps(
            plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()
    plan_provenance = {
        "reviewed": True,
        "frozen": True,
        "plan_sha256": plan_sha256,
        "source_sha256": result.replay_key.source_sha256,
    }
    result = result.model_copy(
        update={"replay_key": result.replay_key.model_copy(update={"plan_sha256": plan_sha256})}
    )
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        job_id,
        SERVICE,
        authorization_payload=payload_for(plan, provenance=plan_provenance),
        candidate_review_mode="automatic",
    )
    if allow_partial:
        store.add_artifact(
            job_id,
            CorrectionArtifactKind.REQUEST,
            "application/json",
            json.dumps({"policy": {"allow_partial_result": True}}).encode(),
        )
    if seeded:
        seed(store, job, led, planning_bytes(led, answerers=answerers))
    if mutate_result is not None:
        result = mutate_result(result)

    def execute(ctx: CandidateExecutionContext):
        return _with_job(result, ctx.job_id)

    chosen = replace(
        automatic_settings(SERVICE),
        automatic_count_pass="count_verified",
        count_qualification=suite_route(),
        count_route="vlm",
        placement_verification=policy,
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(route(SERVICE, execute, lambda: None),), settings=chosen
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    return store, final


def assert_refused(store: Any, final: Any, reason: str) -> None:
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED, disposition(store, final.job_id)
    assert final.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    record = disposition(store, final.job_id)
    assert record["gate_id"] == "G17"
    assert record["passed_automated_checks"] is False
    assert reason in record["reason_codes"]
    assert pv.PLACEMENT_INDEPENDENTLY_VERIFIED not in record["reason_codes"]
    assert "placement_verification" not in record


@pytest.mark.asyncio
async def test_e1_an_independent_listed_verifier_lets_an_automatic_placement_pass(
    project_tmp: Path,
) -> None:
    store, final = await run(project_tmp, "p502-pass")
    assert final.state is CorrectionJobState.COMPLETED
    assert final.reason_code == "candidate_accepted_automatically"
    record = disposition(store, final.job_id)
    assert record["gate_id"] == "automatic_pass"
    assert record["passed_automated_checks"] is True
    assert FINAL_COUNT_VERIFIER_ATTESTED in record["reason_codes"]
    assert pv.PLACEMENT_INDEPENDENTLY_VERIFIED in record["reason_codes"]
    bound = record["placement_verification"]
    assert bound["schema"] == pv.PLACEMENT_VERIFICATION_SCHEMA
    assert bound["placers"] == [["local", PLACER_MODEL]]
    assert bound["verifier"] == list(VERIFIER) and bound["listed_as"] == list(VERIFIER)
    assert bound["relation"] == "different_provider"
    assert len(bound["checked_requirement_ids"]) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "policy",
    [None, pv.PlacementVerificationPolicy("unverified", ())],
    ids=["no_policy", "unverified"],
)
async def test_without_an_independent_policy_an_automatic_placement_never_passes(
    project_tmp: Path, policy: Any
) -> None:
    store, final = await run(project_tmp, "p502-policy", policy=policy)
    assert_refused(store, final, pv.REASON_POLICY_UNVERIFIED)


@pytest.mark.asyncio
async def test_an_unlisted_verifier_does_not_attest(project_tmp: Path) -> None:
    other = pv.PlacementVerificationPolicy(
        "independent", (pv.ListedVerifier("claude", "claude-haiku-5-5"),)
    )
    store, final = await run(project_tmp, "p502-unlisted", policy=other)
    assert_refused(store, final, pv.REASON_VERIFIER_NOT_LISTED)


@pytest.mark.asyncio
async def test_the_placer_cannot_verify_its_own_placement(project_tmp: Path) -> None:
    # The report's verifier is the placer itself (E3); even a profile that lists it is refused.
    own = {
        "verifier_provider_id": "qwen",
        "verifier_model_id": PLACER_MODEL,
    }
    policy = pv.PlacementVerificationPolicy(
        "independent", (pv.ListedVerifier("local", PLACER_MODEL),)
    )
    store, final = await run(project_tmp, "p502-own", policy=policy, provenance=own)
    assert_refused(store, final, pv.REASON_NOT_INDEPENDENT)


@pytest.mark.asyncio
@pytest.mark.parametrize("answerers", [None, ()], ids=["legacy_evidence", "empty_set"])
async def test_evidence_without_a_frozen_answerer_set_is_unbound(
    project_tmp: Path, answerers: Any
) -> None:
    store, final = await run(project_tmp, "p502-legacy", answerers=answerers)
    assert_refused(store, final, pv.REASON_IDENTITY_UNBOUND)


@pytest.mark.asyncio
async def test_a_later_call_answered_by_the_verifier_model_blocks_the_pass(
    project_tmp: Path,
) -> None:
    # PL-1/PL-2: the receipt names the planner, but a second call of the same placement was
    # answered by the listed verifier's model: the frozen set holds both, so no pass.
    store, final = await run(project_tmp, "p502-two-calls", answerers=(PLACER_MODEL, VERIFIER[1]))
    assert_refused(store, final, pv.REASON_NOT_INDEPENDENT)


@pytest.mark.asyncio
async def test_a_report_built_for_another_planner_is_unbound(project_tmp: Path) -> None:
    # E9 / PL-17: the report names planner ``other-planner``; this job's frozen set does not.
    forged = {"planner_provider_id": "local", "planner_model_id": "other-planner"}
    store, final = await run(project_tmp, "p502-forged", provenance=forged)
    assert_refused(store, final, pv.REASON_IDENTITY_UNBOUND)


@pytest.mark.asyncio
async def test_a_placement_record_without_planning_evidence_is_unbound(project_tmp: Path) -> None:
    # The pinned double of the old suite: an empty record is no stored identity at all.
    led = ledger()
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "p502-empty-record",
        SERVICE,
        authorization_payload=payload_for(stored_plan(led)),
        candidate_review_mode="automatic",
    )
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.AUTOMATIC_PLACEMENT, "application/json", b"{}"
    )
    result = result_for(led)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, lambda ctx: _with_job(result, ctx.job_id), lambda: None),),
        settings=replace(
            automatic_settings(SERVICE),
            automatic_count_pass="count_verified",
            count_qualification=suite_route(),
            count_route="vlm",
            placement_verification=LISTED,
        ),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert_refused(store, final, pv.REASON_IDENTITY_UNBOUND)


@pytest.mark.asyncio
@pytest.mark.parametrize("index", [0, 1], ids=["entity", "count"])
async def test_a_requirement_the_placer_calls_not_applicable_passes_once_the_verifier_confirms_it(
    project_tmp: Path, index: int
) -> None:
    # F4: the stored plan says ``not_applicable`` (a "cozy mood" clause), the frozen registry keeps
    # the id applicable and the independent report says ``satisfied``: still every id checked.
    def mark(plan: dict[str, Any]) -> None:
        plan["requirements"][index]["status"] = "not_applicable"

    store, final = await run(project_tmp, f"p502-na-{index}", plan_changes=mark)
    assert final.state is CorrectionJobState.COMPLETED
    record = disposition(store, final.job_id)
    assert record["passed_automated_checks"] is True
    assert pv.PLACEMENT_INDEPENDENTLY_VERIFIED in record["reason_codes"]
    assert len(record["placement_verification"]["checked_requirement_ids"]) == 2


@pytest.mark.asyncio
async def test_a_requirement_the_placer_dismissed_is_refused_from_gate_to_settlement(
    project_tmp: Path,
) -> None:
    # F1 end to end: the placer marks the entity not applicable in its plan; the frozen registry
    # and the report follow, and the REAL result gate still gives the full pass. The job must end
    # G17 completed_unverified, because nobody independent checked that requirement.
    from test_result_gate import BLOCK_OPTIONAL_CHECKS

    from image_correction.result_gate import (
        CandidateExecutionStatus,
        FinalResultStatus,
        ResultGateInput,
        apply_result_gate,
    )

    def dismiss(result: Any) -> Any:
        visual = result.visual_report
        status = type(visual.payload.checks[0].status).NOT_APPLICABLE
        checks = tuple(
            item.model_copy(update={"status": status}) if item.requirement_id == "q0" else item
            for item in visual.payload.checks
        )
        report = visual.model_copy(
            update={"payload": visual.payload.model_copy(update={"checks": checks})}
        )
        registries = result.frozen_registries
        registries = registries.model_copy(
            update={
                "requirements": tuple(
                    item.model_copy(update={"applicable": False})
                    if item.requirement_id == "q0"
                    else item
                    for item in registries.requirements
                )
            }
        )
        decision = apply_result_gate(
            ResultGateInput(
                execution_status=CandidateExecutionStatus.READY,
                requirements=registries.requirements,
                preservation_goals=registries.preservation_goals,
                preservation_mode="semantic",
                optional_policy=BLOCK_OPTIONAL_CHECKS,
                technical_report=result.technical_report,
                visual_report=report,
            )
        )
        assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
        return result.model_copy(
            update={
                "visual_report": report,
                "frozen_registries": registries,
                "final_decision": decision,
            }
        )

    def mark_entity_not_applicable(plan: dict[str, Any]) -> None:
        plan["requirements"][0]["status"] = "not_applicable"

    store, final = await run(
        project_tmp,
        "p502-dismissed",
        mutate_result=dismiss,
        plan_changes=mark_entity_not_applicable,
    )
    assert_refused(store, final, pv.REASON_UNCONFIRMED_NOT_APPLICABLE)


@pytest.mark.asyncio
async def test_a_report_that_omits_a_requirement_does_not_pass(project_tmp: Path) -> None:
    def drop_entity(result: Any) -> Any:
        visual = result.visual_report
        checks = visual.payload.checks[:1]
        report = visual.model_copy(
            update={"payload": visual.payload.model_copy(update={"checks": checks})}
        )
        # The frozen registries shrink with it, so the report ranks and only the gate can refuse.
        registries = result.frozen_registries.model_copy(
            update={"requirements": result.frozen_registries.requirements[1:]}
        )
        return result.model_copy(update={"visual_report": report, "frozen_registries": registries})

    store, final = await run(project_tmp, "p502-omit", mutate_result=drop_entity)
    assert_refused(store, final, pv.REASON_VERIFICATION_INCOMPLETE)


@pytest.mark.asyncio
async def test_a_requested_partial_with_a_failing_gate_stays_unverified_and_not_passed(
    project_tmp: Path,
) -> None:
    # PL-13 (decision 321(3)): asking for a partial result never turns a refused gate into a
    # pass; the label carries ``passed: false`` and the job stays completed_unverified.
    store, final = await run(
        project_tmp,
        "p502-partial",
        policy=pv.PlacementVerificationPolicy("unverified", ()),
        allow_partial=True,
    )
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record = disposition(store, final.job_id)
    assert record["passed_automated_checks"] is False
    partial = record.get("partial_result")
    assert partial is None or partial["passed"] is False


@pytest.mark.asyncio
async def test_an_f4_child_keeps_its_present_behaviour(project_tmp: Path) -> None:
    # PL-14: a human-attested F4 child holds no AUTOMATIC_PLACEMENT record, so the 502 gate
    # does not apply (its count still needs the qualified route, as before).
    led = ledger()
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "p502-f4",
        SERVICE,
        authorization_payload=payload_for(stored_plan(led)),
        candidate_review_mode="automatic",
    )
    seed(store, job, led, planning_bytes(led))
    store.placement_for_child = (  # type: ignore[method-assign]
        lambda _job_id: SimpleNamespace(parent_job_id="parent")
    )
    store.placement_parent_reference_revoked = lambda _job_id: False  # type: ignore[method-assign]
    result = result_for(led)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, lambda ctx: _with_job(result, ctx.job_id), lambda: None),),
        settings=replace(
            automatic_settings(SERVICE),
            automatic_count_pass="count_verified",
            count_qualification=suite_route(),
            count_route="vlm",
            placement_verification=None,
        ),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED
    assert "placement_verification" not in disposition(store, final.job_id)


@pytest.mark.asyncio
async def test_the_scope_is_the_stored_placement_record_not_a_result_flag(
    project_tmp: Path,
) -> None:
    # PL-15: a result carrying editor-placed flags does not move a boxes job out of the gate.
    led = ledger()
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "p502-flag",
        SERVICE,
        authorization_payload=payload_for(stored_plan(led)),
        candidate_review_mode="automatic",
    )
    seed(store, job, led, planning_bytes(led))
    flagged = SimpleNamespace(
        final_decision=SimpleNamespace(editor_placed_policy=object()),
        technical_report=SimpleNamespace(editor_placed=True),
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, lambda ctx: None, lambda: None),),
        settings=automatic_settings(SERVICE),
    )
    assert coordinator._is_editor_placed(job.job_id, flagged) is False  # type: ignore[arg-type]
    assert coordinator._holds_automatic_placement(job.job_id) is True


# The stored reader.


def stored(project_tmp: Path, name: str, evidence: bytes | None, *, stopped: str = "9" * 64) -> Any:
    led = ledger()
    store = job_store(project_tmp)
    job = queue_candidate(store, name, SERVICE, candidate_review_mode="automatic")
    seed(store, job, led, planning_bytes(led) if evidence is None else evidence, stopped=stopped)
    return store, job, led


def read(store: Any, job: Any) -> Any:
    return pv.stored_placer_identities(store, job.job_id, route_index=0, service_id=SERVICE)


def test_the_reader_returns_the_frozen_set_and_the_ledger_kinds(project_tmp: Path) -> None:
    led = ledger()
    store, job, _ = stored(
        project_tmp, "p502-read", planning_bytes(led, answerers=(PLACER_MODEL, "qwen3.5-2b-b"))
    )
    found = read(store, job)
    assert found is not None
    assert found.placers == frozenset({("local", PLACER_MODEL), ("local", "qwen3.5-2b-b")})
    assert sorted(found.ledger_kinds.values()) == ["count", "entity"]


@pytest.mark.parametrize(
    "answerers",
    [None, (), (PLACER_MODEL, PLACER_MODEL), ("another-model",), (PLACER_MODEL, 3)],
    ids=["absent", "empty", "duplicate", "receipt_model_missing", "non_string"],
)
def test_a_missing_duplicated_or_inconsistent_answerer_set_is_unbound(
    project_tmp: Path, answerers: Any
) -> None:
    led = ledger()
    store, job, _ = stored(project_tmp, "p502-bad-set", planning_bytes(led, answerers=answerers))
    assert read(store, job) is None


def test_a_record_naming_another_planning_evidence_digest_is_unbound(project_tmp: Path) -> None:
    # F2: the artifact digests are intact, but the stored record binds other planning bytes.
    led = ledger()
    store = job_store(project_tmp)
    job = queue_candidate(store, "p502-digest", SERVICE, candidate_review_mode="automatic")
    seed(store, job, led, planning_bytes(led), planning_digest="a" * 64)
    assert read(store, job) is None
    good = queue_candidate(store, "p502-digest-ok", SERVICE, candidate_review_mode="automatic")
    seed(store, good, led, planning_bytes(led))
    assert read(store, good) is not None


def test_planning_evidence_not_bound_to_the_record_is_unbound(project_tmp: Path) -> None:
    led = ledger()
    store = job_store(project_tmp)
    job = queue_candidate(store, "p502-swap", SERVICE, candidate_review_mode="automatic")
    seed(store, job, led, planning_bytes(led))
    # A second PLANNING_EVIDENCE for the same job is ambiguous, never picked by order.
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        planning_bytes(led, answerers=("someone-else",), receipt_model="someone-else"),
    )
    assert read(store, job) is None


def test_a_stopped_plan_digest_that_differs_from_the_receipt_is_unbound(project_tmp: Path) -> None:
    led = ledger()
    store, job, _ = stored(project_tmp, "p502-stopped", planning_bytes(led), stopped="8" * 64)
    assert read(store, job) is None


@pytest.mark.parametrize("route_index", [-1, 1, True, "0"])
def test_an_unknown_route_index_is_unbound(project_tmp: Path, route_index: Any) -> None:
    store, job, _ = stored(project_tmp, "p502-route", None)
    assert (
        pv.stored_placer_identities(store, job.job_id, route_index=route_index, service_id=SERVICE)
        is None
    )


# The planning outcome freezes the set.


def outcome_fields(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "status": PreEditorStatus.NO_OP,
        "reason_codes": ("no_edit_needed",),
        "request_id": "req-1",
    }
    values.update(changes)
    return values


def receipt(model: str = PLACER_MODEL) -> QwenAuditExecutionReceipt:
    return QwenAuditExecutionReceipt(
        request_id="req-1",
        source_sha256="1" * 64,
        original_prompt_sha256="2" * 64,
        plan_sha256="9" * 64,
        model_id=model,
        response_stage="audit_plan",
        response_sha256="3" * 64,
        response_artifact_relative_path="raw/1",
    )


def test_the_planning_outcome_omits_an_empty_set_and_keeps_a_set_in_its_bytes() -> None:
    plain = PreEditorOutcome(**outcome_fields())
    assert "placement_answerers" not in plain.model_dump(mode="json")
    frozen = PreEditorOutcome(
        **outcome_fields(
            placement_receipt=receipt(), placement_answerers=(PLACER_MODEL, "other-model")
        )
    )
    assert frozen.model_dump(mode="json")["placement_answerers"] == [PLACER_MODEL, "other-model"]


@pytest.mark.parametrize(
    "answerers",
    [
        (PLACER_MODEL, PLACER_MODEL),
        ("other-model",),
        (PLACER_MODEL, ""),
        (PLACER_MODEL, "bad\nid"),
        (PLACER_MODEL, "x" * 257),
    ],
    ids=["duplicate", "receipt_model_missing", "empty_id", "control_character", "too_long"],
)
def test_a_planning_outcome_refuses_an_inconsistent_answerer_set(
    answerers: tuple[str, ...],
) -> None:
    with pytest.raises(ValueError, match="placement answerers"):
        PreEditorOutcome(
            **outcome_fields(placement_receipt=receipt(), placement_answerers=answerers)
        )


def test_an_answerer_set_without_a_receipt_is_refused() -> None:
    with pytest.raises(ValueError, match="placement answerers"):
        PreEditorOutcome(**outcome_fields(placement_answerers=(PLACER_MODEL,)))


def test_a_placement_verification_record_belongs_to_a_pass_only(project_tmp: Path) -> None:
    from image_correction.automatic_review import AutomaticReviewError, write_disposition

    store = job_store(project_tmp)
    job = queue_candidate(store, "p502-key", SERVICE, candidate_review_mode="automatic")
    with pytest.raises(AutomaticReviewError, match="belongs to a pass"):
        write_disposition(
            store,
            job,
            gate_id="G17",
            outcome="completed_unverified",
            pool=None,
            delivered=None,
            reason_codes=("x",),
            passed_automated_checks=False,
            placement_verification={"schema": pv.PLACEMENT_VERIFICATION_SCHEMA},
        )
