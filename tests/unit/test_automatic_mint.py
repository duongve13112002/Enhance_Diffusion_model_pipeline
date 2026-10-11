"""R3-AUTO-MODE: the runtime mints its own per-job route authorization, and only that.

Requirements: R-070, R-074, PM rule 2 (D-A1: same validated record and store path as a
human grant, actor recorded as automatic, only the configured ordered production-eligible
routes, expiry no later than the job deadline, bound to job, plan, source and config) and
rule 3 (D-A2: refusals before any candidate are terminal). Premortem rows A1, A5, A6, A7
and A8 are mapped in tasks/R3_AUTO_MODE_TASK.md.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import test_correction_runtime as runtime_tests
from hypothesis import given
from hypothesis import strategies as st

import image_correction.correction_review_operator as operator_module
from image_correction.audit_plan import RegionKind, RegionSelection
from image_correction.automatic_review import (
    AUTOMATIC_GATES,
    AutomaticRefusal,
    GateOutcome,
)
from image_correction.candidate_coordinator import CandidateReviewMode
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_review_operator import (
    HumanPlanReview,
    OperatorReviewError,
    OperatorSupportRefusal,
    automatic_route_bound,
    register_automatic_plan,
    register_human_reviewed_plan,
)
from image_correction.reviewed_authorizations import (
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.support_assembly import SupportStatus
from tests.unit.test_reviewed_fork import ROUTE, _planned_parent
from tests.unit.test_support_preview_operator import SamDouble


def automatic_fixture(
    monkeypatch: pytest.MonkeyPatch,
    *,
    evidence: str | None = "deployment_attests_no_masks",
    mode: str = "automatic",
    chain: tuple[str, ...] | None = None,
    pixel_exact: bool = False,
) -> None:
    """Freeze jobs as automatic and resolve the dev profile with the given review keys.

    ``evidence=None`` keeps the committed profile's own declaration (R-192). ``chain``
    replaces the ordered route chain and ``pixel_exact`` freezes the parent request with
    that preservation mode (both labelled test setup for the route-eligibility rows).
    """

    from image_correction.contracts import CorrectionRequestV06
    from tests.unit import test_reviewed_fork as fork_module

    original_candidates = runtime_tests.candidate_settings
    original_resolved = fork_module._resolved
    committed = load_runtime_settings("configs/dev.yaml", Path(__file__).resolve().parents[2])
    committed_evidence = committed.settings.correction.review.automatic_protected_evidence
    assert committed_evidence is not None

    def candidates() -> Any:
        return replace(
            original_candidates(),
            review_mode=CandidateReviewMode(mode),
            automatic_global_pass="completed_unverified_only" if mode == "automatic" else None,
        )

    def resolved(root: Path) -> Any:
        base = original_resolved(root)
        payload = base.settings.model_dump(mode="python")
        review = payload["correction"]["review"]
        review["mode"] = "automatic"
        review["automatic_protected_evidence"] = (
            committed_evidence if evidence is None else evidence
        )
        review["automatic_global_pass"] = "completed_unverified_only"
        if chain is not None:
            payload["correction"]["candidate_policy"]["ordered_service_ids"] = list(chain)
        return resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)

    original_request = fork_module._v06_request

    def frozen_request(source: bytes, *, output_dir: str) -> Any:
        base = original_request(source, output_dir=output_dir)
        payload = base.model_dump(mode="python")
        payload["policy"]["preservation_mode"] = "pixel_exact"
        return CorrectionRequestV06.model_validate(payload)

    monkeypatch.setattr(runtime_tests, "candidate_settings", candidates)
    monkeypatch.setitem(fork_module._planned_parent.__globals__, "_resolved", resolved)
    if pixel_exact:
        monkeypatch.setitem(fork_module._planned_parent.__globals__, "_v06_request", frozen_request)


async def planned(project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, **kw):
    automatic_fixture(monkeypatch, **kw)
    h = await _planned_parent(project_tmp, project_root, monkeypatch)
    h.composition = replace(
        h.composition,
        registry=ReviewedExecutionRegistry(
            h.runtime.store, config_sha256=runtime_config_sha256(h.resolved), resolved=h.resolved
        ),
    )
    job = h.runtime.store.get_job(h.parent_id)
    assert job is not None and job.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    assert job.candidate_review_mode == kw.get("mode", "automatic")
    return h


def mint(h: Any, sam: Any) -> Any:
    return register_automatic_plan(
        h.composition, h.parent_id, evaluated_at=datetime.now(UTC), sam_executor=sam
    )


def routes_of(h: Any) -> list[Any]:
    return [
        item
        for item in h.runtime.store.artifacts_for_job(h.parent_id)
        if item.kind is CorrectionArtifactKind.REVIEWED_AUTHORIZATION
    ]


@pytest.mark.asyncio
async def test_mint_registers_a_bounded_automatic_authorization_idempotently(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await planned(project_tmp, project_root, monkeypatch)
    sam = SamDouble(count=1)
    try:
        result = mint(h, sam)
        job = h.runtime.store.get_job(h.parent_id)
        assert job is not None and job.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        assert result.service_ids == (ROUTE,)
        assert len(result.authorization_ids) == len(result.capability_ids) == 1
        assert result.authorization_ids[0].startswith("auto-")
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        # The actor is automatic, and nothing a person must attest is minted.
        assert evidence.reviewed_by == "automatic-mode"
        assert stored.visual_context.planner_provider_id == "qwen-requirement-planner"
        assert evidence.plural_candidates == {} and evidence.relation_envelopes == ()
        assert evidence.approved_placement_region_ids == frozenset()
        assert evidence.protected_masks == () and evidence.protected_evidence_complete is True
        assert stored.support_request.editor_seed is None
        assert set(evidence.accepted_candidates) == {"region-1"}
        assert evidence.accepted_candidates["region-1"].candidate_id == "c-0"
        # F3/A6: the stored grant expires exactly at the job deadline (no references
        # here, so destination rights are unbounded) and the scope names the route (A7).
        assert stored.expires_at == job.deadline_at
        assert datetime.fromisoformat(result.scope_expires_at) == job.deadline_at
        assert result.scope()["authorized_by"] == "automatic-mode"
        # R-192: the declaration and the config hash it was read from travel with the grant.
        assert result.scope()["protected_evidence"] == "deployment_attests_no_masks"
        assert result.scope()["config_sha256"] == runtime_config_sha256(h.resolved)
        # A second mint reuses the immutable record and spends no further SAM call.
        again = mint(h, sam)
        assert again.authorization_ids == result.authorization_ids
        assert sam.calls == 1 and len(routes_of(h)) == 1
        record = h.runtime.store.authorization_for_job_route(h.parent_id, ROUTE)
        assert record is not None and record.config_sha256 == runtime_config_sha256(h.resolved)
        assert record.expires_at == job.deadline_at
        assert record.request_sha256 == job.request_sha256
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_protected_evidence_is_never_attested_unless_the_deployment_declares_it(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q1: with the committed key (refuse) every automatic job fails closed at the mint."""

    h = await planned(project_tmp, project_root, monkeypatch, evidence="refuse")
    sam = SamDouble(count=1)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, sam)
        assert caught.value.gate_id == "G28"
        assert caught.value.reason_code == "automatic_protected_evidence_unattested"
        assert sam.calls == 0 and routes_of(h) == []
    finally:
        await h.runtime.close()


@pytest.mark.parametrize(
    ("count", "reasons"),
    [
        (0, {"automatic_sam_no_candidates"}),
        (2, {"automatic_sam_selection_ambiguous"}),
        (9, {"automatic_sam_selection_ambiguous", "automatic_sam_review_required"}),
    ],
)
@pytest.mark.asyncio
async def test_sam_selection_is_automatic_only_for_exactly_one_candidate(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    count: int,
    reasons: set[str],
) -> None:
    h = await planned(project_tmp, project_root, monkeypatch)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, SamDouble(count=count))
        assert caught.value.gate_id == "G30"
        assert caught.value.reason_code in reasons
        assert routes_of(h) == []
        assert h.runtime.store.candidates_for_job(h.parent_id) == ()
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_sam_failure_is_a_terminal_refusal_not_a_review(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await planned(project_tmp, project_root, monkeypatch)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, SamDouble(fail=True))
        assert caught.value.gate_id == "G30"
        assert caught.value.reason_code.startswith("automatic_")
        assert routes_of(h) == []
    finally:
        await h.runtime.close()


def _mutated_bundle(original: Any, change: Any) -> Any:
    def patched(*args: Any, **kwargs: Any) -> Any:
        record, bundle = original(*args, **kwargs)
        regions = tuple(change(item) for item in bundle.audit_plan.regions)
        plan = bundle.audit_plan.model_copy(update={"regions": regions})
        return record, bundle.model_copy(update={"audit_plan": plan})

    return patched


@pytest.mark.parametrize(
    ("label", "change", "gate", "reason"),
    [
        (
            "placement",
            lambda region: region.model_copy(update={"kind": RegionKind.PLACEMENT}),
            "G31",
            "automatic_placement_attestation_unavailable",
        ),
        (
            "plural",
            lambda region: region.model_copy(update={"selection": RegionSelection.ALL}),
            "G29",
            "automatic_plural_approval_unavailable",
        ),
    ],
)
@pytest.mark.asyncio
async def test_placement_and_plural_plans_are_refused_before_any_sam_spend(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    label: str,
    change: Any,
    gate: str,
    reason: str,
) -> None:
    """A1/Rule 1(c): the plural and placement attestations are never minted."""

    h = await planned(project_tmp, project_root, monkeypatch)
    sam = SamDouble(count=1)
    monkeypatch.setattr(
        operator_module,
        "_durable_review_bundle",
        _mutated_bundle(operator_module._durable_review_bundle, change),
    )
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, sam)
        assert (caught.value.gate_id, caught.value.reason_code) == (gate, reason), label
        assert sam.calls == 0 and routes_of(h) == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_reviewed_fork_and_placement_lineage_are_not_minted_over(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await planned(project_tmp, project_root, monkeypatch)
    sam = SamDouble(count=1)
    try:
        # A reviewed fork carries a person's plan: its own gate and reason (F2).
        monkeypatch.setattr(operator_module, "_lineage_record", lambda *_args: object())
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, sam)
        assert (caught.value.gate_id, caught.value.reason_code) == (
            "G36",
            "automatic_reviewed_fork_unavailable",
        )
        monkeypatch.undo()
        # A placement child carries a person's attestation: the placement gate.
        monkeypatch.setattr(
            type(h.runtime.store), "placement_for_child", lambda _self, _job_id: object()
        )
        with pytest.raises(AutomaticRefusal) as placement:
            mint(h, sam)
        assert placement.value.gate_id == "G31"
        assert sam.calls == 0 and routes_of(h) == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_only_an_automatic_job_can_be_minted_for(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await planned(project_tmp, project_root, monkeypatch, mode="always_review")
    try:
        with pytest.raises(OperatorReviewError, match="not at the automatic authorization"):
            mint(h, SamDouble(count=1))
        assert routes_of(h) == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_automatic_reviewer_identity_is_closed_to_the_human_path(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A person cannot register a plan as automatic-mode, and the mint cannot be called as one."""

    h = await planned(project_tmp, project_root, monkeypatch)
    try:
        result = mint(h, SamDouble(count=1))
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        job = h.runtime.store.get_job(h.parent_id)
        assert job is not None
        review = HumanPlanReview(
            job_id=h.parent_id,
            actor_id="actor-1",
            reviewer_id="automatic-mode",
            expected_job_etag=job.etag,
            expected_bundle_sha256=stored.review_bundle_sha256,
            approved_plan_sha256=evidence.plan_sha256,
            authorization_id="forged-automatic",
            idempotency_key="forged-automatic",
            service_id=ROUTE,
            capability_id=stored.capability_id,
            reviewed_at=datetime.now(UTC),
            support_evidence=evidence,
            expected_sam_provenance=None,
            editor_seed=None,
        )
        with pytest.raises(OperatorReviewError, match="reserved for automatic mode"):
            register_human_reviewed_plan(h.composition, review, evaluated_at=datetime.now(UTC))
        human = replace(review, reviewer_id="reviewer-1")
        with pytest.raises(OperatorReviewError, match="reserved for automatic mode"):
            register_human_reviewed_plan(
                h.composition, human, evaluated_at=datetime.now(UTC), _route_index=0
            )
        with pytest.raises(OperatorReviewError, match="reserved for automatic mode"):
            register_human_reviewed_plan(
                h.composition, review, evaluated_at=datetime.now(UTC), _automatic_key=object()
            )
    finally:
        await h.runtime.close()


@pytest.mark.parametrize(
    ("status", "reason", "gate", "code"),
    [
        (SupportStatus.UNSUPPORTED, "layout_change_not_permitted", "G34", None),
        (SupportStatus.UNSUPPORTED, "placement_not_permitted", "G34", None),
        (SupportStatus.UNSUPPORTED, "global_edit_not_permitted", "G34", None),
        (
            SupportStatus.NEEDS_REVIEW,
            "protected_evidence_incomplete",
            "G28",
            "automatic_protected_evidence_unattested",
        ),
        (
            SupportStatus.NEEDS_REVIEW,
            "placement_evidence_missing",
            "G31",
            "automatic_placement_attestation_unavailable",
        ),
        (
            SupportStatus.NEEDS_REVIEW,
            "placement_authority_stale",
            "G31",
            "automatic_placement_attestation_unavailable",
        ),
        (
            SupportStatus.NEEDS_REVIEW,
            "relation_envelope_missing",
            "G32",
            "automatic_relation_approval_unavailable",
        ),
        (
            SupportStatus.NEEDS_REVIEW,
            "global_evidence_missing",
            "G36",
            "automatic_global_evidence_missing",
        ),
        (SupportStatus.NEEDS_REVIEW, "some_new_reason", "G36", "automatic_some_new_reason"),
    ],
)
def test_support_refusals_map_to_exactly_one_allowlist_gate(
    status: SupportStatus, reason: str, gate: str, code: str | None
) -> None:
    """A1/A5: permission and capability refusals stay hard refusals; none becomes a review."""

    refusal = operator_module._automatic_refusal(OperatorSupportRefusal(status, reason))
    assert refusal.gate_id == gate
    assert refusal.reason_code == (reason if code is None else code)
    assert AUTOMATIC_GATES[refusal.gate_id].outcome is not GateOutcome.PROCEED


@pytest.mark.asyncio
async def test_a_first_route_support_refusal_is_a_hard_refusal(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A1: layout change without permission halts the job; nothing is registered."""

    h = await planned(project_tmp, project_root, monkeypatch)

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise OperatorSupportRefusal(SupportStatus.UNSUPPORTED, "layout_change_not_permitted")

    monkeypatch.setattr(operator_module, "register_human_reviewed_plan", refuse)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, SamDouble(count=1))
        assert caught.value.gate_id == "G34"
        assert caught.value.reason_code == "layout_change_not_permitted"
        assert routes_of(h) == []
    finally:
        await h.runtime.close()


def test_the_route_bound_covers_the_whole_order_or_fails_naming_both_numbers() -> None:
    assert automatic_route_bound(["a", "b"], 5) == ("a", "b")
    assert automatic_route_bound(["a", "b"], 2) == ("a", "b")
    with pytest.raises(ValueError, match=r"3 candidate routes .* allows 2"):
        automatic_route_bound(["a", "b", "c"], 2)
    with pytest.raises(ValueError, match=r"1 candidate routes .* allows 0"):
        automatic_route_bound(["a"], 0)


@given(
    ordered=st.lists(
        st.text("abcdef", min_size=1, max_size=3), min_size=1, max_size=6, unique=True
    ),
    rounds=st.integers(min_value=0, max_value=8),
)
def test_property_authorization_scope_never_exceeds_the_configured_routes(
    ordered: list[str], rounds: int
) -> None:
    if len(ordered) > rounds:
        with pytest.raises(ValueError, match=r"allows"):
            automatic_route_bound(ordered, rounds)
        return
    assert automatic_route_bound(ordered, rounds) == tuple(ordered)


def _foreign_grant(h: Any) -> Any:
    """A grant for this job and route that the automatic mint did not write (store level)."""

    from datetime import timedelta

    from image_correction.correction_jobs import CorrectionAuthorizationRecord

    store = h.runtime.store
    job = store.get_job(h.parent_id)
    assert job is not None
    bundle = next(
        item
        for item in store.artifacts_for_job(h.parent_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    )
    payload, _ = store.add_artifact(
        h.parent_id,
        CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
        "application/json",
        b'{"reviewed":"foreign-test-grant"}',
    )
    record = CorrectionAuthorizationRecord(
        authorization_id="foreign-grant-1",
        job_id=h.parent_id,
        actor_id=job.actor_id,
        service_id=ROUTE,
        capability_id=h.composition.route_capability_ids[ROUTE],
        request_sha256=job.request_sha256,
        review_bundle_sha256=bundle.sha256,
        config_sha256=runtime_config_sha256(h.resolved),
        payload_artifact_id=payload.artifact_id,
        etag="f" * 64,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        created_at=datetime.now(UTC),
    )
    store.register_authorization(record, idempotency_key="foreign-grant-key")
    return record


@pytest.mark.asyncio
async def test_the_mint_never_reuses_a_grant_it_did_not_write(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-A1: only an earlier mint of this exact plan is reused; any other grant is refused."""

    h = await planned(project_tmp, project_root, monkeypatch)
    foreign = _foreign_grant(h)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, SamDouble(count=1))
        assert (caught.value.gate_id, caught.value.reason_code) == (
            "G36",
            "automatic_authorization_refused",
        )
        stored = h.runtime.store.authorization_for_job_route(h.parent_id, ROUTE)
        assert stored is not None and stored.authorization_id == foreign.authorization_id
        assert not stored.authorization_id.startswith("auto-")
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_mint_refuses_a_route_that_is_not_production_eligible(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-A1: the in-mint production-eligible check refuses before any SAM spend or grant."""

    h = await planned(project_tmp, project_root, monkeypatch)
    sam = SamDouble(count=1)
    services = h.resolved.settings.editor.services
    downgraded = services[ROUTE].model_copy(update={"production_eligible": False})
    monkeypatch.setitem(services, ROUTE, downgraded)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, sam)
        assert caught.value.gate_id == "G34"
        assert caught.value.reason_code == "automatic_route_not_production_eligible"
        assert sam.calls == 0 and routes_of(h) == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_mint_refuses_an_evaluation_only_route(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await planned(project_tmp, project_root, monkeypatch)
    services = h.resolved.settings.editor.services
    monkeypatch.setitem(
        services, ROUTE, services[ROUTE].model_copy(update={"evaluation_only": True})
    )
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, SamDouble(count=1))
        assert caught.value.gate_id == "G34" and routes_of(h) == []
    finally:
        await h.runtime.close()


def _wire_authorizer(h: Any, sam: Any) -> None:
    # Test-only: the shared runtime fixture's coordinator route is a placeholder ("sdxl");
    # align it with the composed route the mint authorizes so the real hand-off is exercised.
    coordinator = h.runtime._candidates
    coordinator._routes = tuple(
        replace(
            route,
            service_id=ROUTE,
            capability_id=h.composition.route_capability_ids[ROUTE],
        )
        for route in coordinator._routes
    )
    h.runtime._automatic_authorizer = lambda job: register_automatic_plan(
        h.composition, job.job_id, evaluated_at=datetime.now(UTC), sam_executor=sam
    )


@pytest.mark.asyncio
async def test_the_real_mint_chains_through_authorize_automatically_to_candidate_queued(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chain: planned parent -> real mint -> stored scope -> CANDIDATE_QUEUED, no person."""

    import json

    h = await planned(project_tmp, project_root, monkeypatch)
    _wire_authorizer(h, SamDouble(count=1))
    try:
        queued = h.runtime.authorize_automatically(h.parent_id)
        assert queued.state is CorrectionJobState.CANDIDATE_QUEUED, queued.reason_code
        assert queued.candidate_review_mode == "automatic"
        scope_records = [
            item
            for item in h.runtime.store.artifacts_for_job(h.parent_id)
            if item.kind is CorrectionArtifactKind.REVIEWED_PLAN
        ]
        assert len(scope_records) == 1
        scope = json.loads(h.runtime.store.read_artifact(scope_records[0].artifact_id))
        assert scope["automatic"]["authorized_by"] == "automatic-mode"
        assert scope["automatic"]["protected_evidence"] == "deployment_attests_no_masks"
        assert scope["automatic"]["config_sha256"] == runtime_config_sha256(h.resolved)
        assert [item["service_id"] for item in scope["automatic"]["routes"]] == [ROUTE]
        assert scope["authorization_id"] == scope["automatic"]["routes"][0]["authorization_id"]
        job = h.runtime.store.get_job(h.parent_id)
        assert job is not None
        stored = h.runtime.store.get_authorization(scope["authorization_id"])
        assert stored is not None and stored.expires_at == job.deadline_at
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_a_committed_profile_declaration_mints_and_queues_the_job(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-192: with the committed profile's own declaration (no override) the mint passes."""

    h = await planned(project_tmp, project_root, monkeypatch, evidence=None)
    review = h.resolved.settings.correction.review
    assert review.mode == "automatic"
    assert review.automatic_protected_evidence == "deployment_attests_no_masks"
    _wire_authorizer(h, SamDouble(count=1))
    try:
        queued = h.runtime.authorize_automatically(h.parent_id)
        assert queued.state is CorrectionJobState.CANDIDATE_QUEUED, queued.reason_code
    finally:
        await h.runtime.close()


@pytest.mark.parametrize(
    "name",
    [
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/services/correction.example.yaml",
        "configs/r1-gemini-planner-e2e.example.yaml",
        "configs/r1-white-mug-e2e.example.yaml",
    ],
)
def test_every_committed_automatic_profile_declares_the_deployment_attestation(
    project_root: Path, name: str
) -> None:
    """R-192 (user decision 215): the five committed profiles no longer say ``refuse``."""

    import yaml

    document = yaml.safe_load((project_root / name).read_text(encoding="utf-8"))
    review = document["correction"]["review"]
    assert review["mode"] == "automatic"
    assert review["automatic_protected_evidence"] == "deployment_attests_no_masks"


@pytest.mark.asyncio
async def test_refuse_still_fails_closed_for_every_automatic_job(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ``refuse`` value stays available and still ends the job at the mint (G28)."""

    h = await planned(project_tmp, project_root, monkeypatch, evidence="refuse")
    _wire_authorizer(h, SamDouble(count=1))
    try:
        settled = h.runtime.authorize_automatically(h.parent_id)
        assert settled.state is CorrectionJobState.FAILED
        assert settled.reason_code == "automatic_protected_evidence_unattested"
        assert routes_of(h) == []
    finally:
        await h.runtime.close()


@pytest.mark.parametrize("rounds", [0, 1, 2, 5])
@pytest.mark.asyncio
async def test_the_real_mint_never_covers_more_than_the_configured_route_bound(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    rounds: int,
) -> None:
    """Scope property over the real mint: grants are a prefix of the configured order, and a
    round budget smaller than the order is refused by name instead of being sliced.

    One planned parent is expensive (a full planning run), so the drawn dimension is the
    round budget swept exhaustively over its relevant values instead of a Hypothesis loop;
    the pure bound function keeps its own property above.
    """

    h = await planned(project_tmp, project_root, monkeypatch)
    original = operator_module.automatic_route_bound
    monkeypatch.setattr(
        operator_module, "automatic_route_bound", lambda ordered, _rounds: original(ordered, rounds)
    )
    ordered = h.resolved.settings.correction.candidate_policy.ordered_service_ids
    try:
        if rounds < len(ordered):
            with pytest.raises(AutomaticRefusal) as refused:
                mint(h, SamDouble(count=1))
            assert f"allows {rounds}" in refused.value.detail
            assert routes_of(h) == []
        else:
            result = mint(h, SamDouble(count=1))
            assert result.service_ids == tuple(ordered)[: len(result.service_ids)]
            assert len(routes_of(h)) == len(result.service_ids)
    finally:
        await h.runtime.close()


# --- F7: the automatic identity namespace is closed on every human path ------------------


@pytest.mark.parametrize(
    "reviewer",
    ["automatic-mode", "auto-reviewer", "AUTO-x", "\uff21uto-fullwidth", " automatic-mode"],
)
@pytest.mark.asyncio
async def test_no_human_path_accepts_a_reserved_reviewer_or_authorization_id(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, reviewer: str
) -> None:
    from image_correction.correction_review_operator import (
        PlacementAcceptancePacket,
        ReviewedForkPacketFile,
        fork_reviewed_child,
        record_placement_final_count,
    )

    h = await planned(project_tmp, project_root, monkeypatch)
    store = h.runtime.store
    now = datetime.now(UTC)
    before = sorted((item.kind.value, item.sha256) for item in store.artifacts_for_job(h.parent_id))
    try:
        # Plan registration: the reviewer id and an auto- authorization id are both reserved.
        job = store.get_job(h.parent_id)
        assert job is not None
        review = HumanPlanReview(
            job_id=h.parent_id,
            actor_id="actor-1",
            reviewer_id=reviewer,
            expected_job_etag=job.etag,
            expected_bundle_sha256="a" * 64,
            approved_plan_sha256="b" * 64,
            authorization_id="authorization-human",
            idempotency_key="human-key",
            service_id=ROUTE,
            capability_id="capability-1",
            reviewed_at=now,
            support_evidence=None,  # type: ignore[arg-type]
            expected_sam_provenance=None,
            editor_seed=None,
        )
        with pytest.raises(OperatorReviewError, match="reserved"):
            register_human_reviewed_plan(h.composition, review, evaluated_at=now)
        with pytest.raises(OperatorReviewError, match="reserved"):
            register_human_reviewed_plan(
                h.composition,
                replace(review, reviewer_id="reviewer-1", authorization_id="auto-forged"),
                evaluated_at=now,
            )
        # Reviewed-fork packet.
        packet = ReviewedForkPacketFile.model_construct(
            planner_provider_id="qwen-requirement-planner",
            reviewed_at=now,
            reviewer_id=reviewer,
            fork_confirmed=True,
            reviewed_plan_confirmed=True,
            rights_confirmed=True,
        )
        with pytest.raises(OperatorReviewError, match="reserved"):
            fork_reviewed_child(h.composition, packet, evaluated_at=now)
        # Placement decision and final count.
        decision = PlacementAcceptancePacket.model_validate(
            {
                "schema_version": "correction-placement-decision-v1",
                "proposal_id": "proposal-1",
                "proposal_sha256": "c" * 64,
                "decision": "reject",
            }
        )
        with pytest.raises(OperatorReviewError, match="reserved"):
            fork_reviewed_child(h.composition, decision, evaluated_at=now, reviewer_id=reviewer)
        with pytest.raises(OperatorReviewError, match="reserved"):
            record_placement_final_count(
                h.composition, b"{}", evaluated_at=now, reviewer_id=reviewer
            )
        after = sorted(
            (item.kind.value, item.sha256) for item in store.artifacts_for_job(h.parent_id)
        )
        assert after == before, "a refused human path wrote nothing"
    finally:
        await h.runtime.close()


# --- F2: reviewed forks under an automatic profile ----------------------------------------


@pytest.mark.asyncio
async def test_the_operator_refuses_a_reviewed_fork_under_an_automatic_profile(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.correction_review_operator import fork_reviewed_child
    from tests.unit.test_reviewed_fork import _packet

    h = await planned(project_tmp, project_root, monkeypatch)
    packet = _packet(h, "automatic-fork")
    try:
        with pytest.raises(OperatorReviewError, match="automatic_reviewed_fork_unavailable"):
            fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
        assert h.runtime.store.get_job(packet.child_job_id) is None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_restart_settles_a_pre_existing_fork_child_without_a_person(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The restart-settle path: a fork child resting at plan review fails with its own reason."""

    from tests.unit.test_correction_jobs_api import reviewed_dispatcher

    h = await planned(project_tmp, project_root, monkeypatch)
    _wire_authorizer(h, SamDouble(count=1))
    monkeypatch.setattr(operator_module, "_lineage_record", lambda *_args: object())
    dispatcher = reviewed_dispatcher(h.runtime, project_tmp)
    try:
        await dispatcher.recover()
        settled = h.runtime.store.get_job(h.parent_id)
        assert settled is not None and settled.state is CorrectionJobState.FAILED
        assert settled.reason_code == "automatic_reviewed_fork_unavailable"
        assert routes_of(h) == []
    finally:
        await dispatcher.close()
        await h.runtime.close()
