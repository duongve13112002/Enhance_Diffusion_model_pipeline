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
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st

import image_correction.correction_review_operator as operator_module
from image_correction.audit_plan import RegionKind, RegionSelection
from image_correction.automatic_review import (
    AUTOMATIC_GATES,
    AutomaticRefusal,
    GateOutcome,
)
from image_correction.candidate_coordinator import CandidateReviewMode
from image_correction.config import RuntimeSettings, resolve_runtime_settings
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
    evidence: str = "deployment_attests_no_masks",
    mode: str = "automatic",
) -> None:
    """Freeze jobs as automatic and resolve the dev profile with the given review keys."""

    from tests.unit import test_reviewed_fork as fork_module

    original_candidates = runtime_tests.candidate_settings
    original_resolved = fork_module._resolved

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
        review["automatic_protected_evidence"] = evidence
        review["automatic_global_pass"] = "completed_unverified_only"
        return resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)

    monkeypatch.setattr(runtime_tests, "candidate_settings", candidates)
    monkeypatch.setitem(fork_module._planned_parent.__globals__, "_resolved", resolved)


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
        # Expiry never outlives the job deadline (A6) and the scope names the route (A7).
        assert datetime.fromisoformat(result.scope_expires_at) <= job.deadline_at
        assert result.scope()["authorized_by"] == "automatic-mode"
        # A second mint reuses the immutable record and spends no further SAM call.
        again = mint(h, sam)
        assert again.authorization_ids == result.authorization_ids
        assert sam.calls == 1 and len(routes_of(h)) == 1
        record = h.runtime.store.authorization_for_job_route(h.parent_id, ROUTE)
        assert record is not None and record.config_sha256 == runtime_config_sha256(h.resolved)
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
    monkeypatch.setattr(operator_module, "_lineage_record", lambda *_args: object())
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, SamDouble(count=1))
        assert caught.value.gate_id == "G31"
        assert routes_of(h) == []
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


def test_the_route_bound_never_exceeds_the_configured_order_or_round_budget() -> None:
    assert automatic_route_bound(["a", "b", "c"], 2) == ("a", "b")
    assert automatic_route_bound(["a", "b"], 5) == ("a", "b")
    assert automatic_route_bound(["a"], 0) == ()


@hypothesis_settings(max_examples=100, deadline=None)
@given(
    ordered=st.lists(
        st.text("abcdef", min_size=1, max_size=3), min_size=1, max_size=6, unique=True
    ),
    rounds=st.integers(min_value=0, max_value=8),
)
def test_property_authorization_scope_never_exceeds_the_configured_routes(
    ordered: list[str], rounds: int
) -> None:
    bound = automatic_route_bound(ordered, rounds)
    assert bound == tuple(ordered)[: len(bound)]
    assert len(bound) <= min(len(ordered), rounds)
    assert set(bound) <= set(ordered)
