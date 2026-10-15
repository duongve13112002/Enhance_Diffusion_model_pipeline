"""R3-AUTO-MODE P3: tracked pins for the AUTO-MODE and NATIVE-ONLY merge resolution (cddbb1a).

Requirements: R-025/R-172 (native_only routes run, ineligible routes are skipped and never
parked), R-190 (a gate before any candidate ends terminal with its own reason), R-070 (an
automatic job never rests in needs_review). Pinned resolutions: the mint covers only the
routes the coordinator would run, from the cursor on, and never transitions the job; a chain
nothing can serve is a G34 hard refusal; a skip after a real attempt takes G25; a person's
review stays bound to the cursor route; the coordinator and the mint read one global fact.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from test_automatic_coordinator import automatic_settings, not_completed
from test_automatic_mint import mint, planned, routes_of
from test_automatic_mode import disposition, visited_states
from test_candidate_coordinator import (
    _authorization_payload,
    composite_route,
    job_store,
    queue_candidate,
)
from test_native_only_routes import (
    COMPOSITE_ONLY,
    NATIVE_ONLY,
    _compose_native,
    _skip_summaries,
    _unused_route,
)

import image_correction.correction_review_operator as operator_module
from image_correction.automatic_review import AutomaticRefusal
from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_review_operator import (
    HumanPlanReview,
    OperatorReviewError,
    register_automatic_plan,
    register_human_reviewed_plan,
)
from image_correction.deterministic_composite import CANDIDATE_ROUTE_UNSUPPORTED
from tests.unit.test_reviewed_fork import ROUTE
from tests.unit.test_support_preview_operator import SamDouble

FLUX = "flux2-klein-images-edit"
LATER_HUMAN = {"needs_review", "awaiting_route_authorization", "awaiting_candidate_review"}


async def chain_harness(
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    chain: tuple[str, ...],
    *,
    pixel_exact: bool,
) -> Any:
    """A planned automatic parent over ``chain``; the stub capability is not pixel-exact."""

    h = await planned(project_tmp, project_root, monkeypatch, chain=chain, pixel_exact=pixel_exact)
    capability_id = h.composition.route_capability_ids[ROUTE]
    h.composition = replace(h.composition, route_capability_ids=dict.fromkeys(chain, capability_id))
    job = h.runtime.store.get_job(h.parent_id)
    assert job is not None and job.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    assert job.effective_preservation_mode == ("pixel_exact" if pixel_exact else "semantic")
    return h


def job_of(h: Any) -> Any:
    job = h.runtime.store.get_job(h.parent_id)
    assert job is not None
    return job


# --- the mint covers exactly the routes the coordinator would run -------------------------


@pytest.mark.asyncio
async def test_the_mint_covers_every_eligible_route_from_the_cursor_in_order(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Semantic: both routes are eligible, so the second is minted at its own chain index."""

    h = await chain_harness(
        project_tmp, project_root, monkeypatch, (FLUX, ROUTE), pixel_exact=False
    )
    before = job_of(h)
    try:
        result = mint(h, SamDouble(count=1))
        assert result.service_ids == (FLUX, ROUTE)
        assert all(item.startswith("auto-") for item in result.authorization_ids)
        for service_id in (FLUX, ROUTE):
            record = h.runtime.store.authorization_for_job_route(h.parent_id, service_id)
            assert record is not None and record.authorization_id in result.authorization_ids
        # The mint never transitions the job; the runtime applies the grants afterwards.
        assert job_of(h).etag == before.etag
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_the_mint_skips_an_ineligible_cursor_route_and_grants_it_nothing(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pixel_exact: the uncertified native route is skipped by the coordinator, so no grant."""

    h = await chain_harness(project_tmp, project_root, monkeypatch, (FLUX, ROUTE), pixel_exact=True)
    before = job_of(h)
    try:
        result = mint(h, SamDouble(count=1))
        assert result.service_ids == (ROUTE,)
        assert h.runtime.store.authorization_for_job_route(h.parent_id, FLUX) is None
        assert len(routes_of(h)) == 1
        assert job_of(h).etag == before.etag, "the mint never transitions the job"
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_a_chain_nothing_can_serve_is_refused_g34_and_settles_failed(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await chain_harness(project_tmp, project_root, monkeypatch, (FLUX,), pixel_exact=True)
    sam = SamDouble(count=1)
    before = job_of(h)
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, sam)
        assert (caught.value.gate_id, caught.value.reason_code) == (
            "G34",
            CANDIDATE_ROUTE_UNSUPPORTED,
        )
        assert sam.calls == 0 and routes_of(h) == [], "refused before any SAM spend or grant"
        assert job_of(h).etag == before.etag, "the mint does not settle; the runtime does"
        h.runtime._automatic_authorizer = lambda job: register_automatic_plan(
            h.composition, job.job_id, evaluated_at=datetime.now(UTC), sam_executor=sam
        )
        settled = h.runtime.authorize_automatically(h.parent_id)
        assert settled.state is CorrectionJobState.FAILED
        assert settled.reason_code == CANDIDATE_ROUTE_UNSUPPORTED
        record = disposition(h.runtime.store, h.parent_id)
        assert (record["gate_id"], record["outcome"]) == ("G34", "hard_refusal")
        assert record["delivered_candidate"] is None and record["passed_automated_checks"] is False
        assert not LATER_HUMAN & set(visited_states(h.runtime.store, h.parent_id))
    finally:
        await h.runtime.close()


def lying_prefilter() -> Any:
    """Test double: the mint's pre-filter claims the route is eligible, the guard does not."""

    original = operator_module._first_eligible_service_id
    seen: list[int] = []

    def replacement(resolved: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["candidate_index"])
        if len(seen) == 1:
            return resolved.settings.correction.candidate_policy.ordered_service_ids[
                kwargs["candidate_index"]
            ]
        return original(resolved, **kwargs)

    return replacement


@pytest.mark.asyncio
async def test_the_mint_guard_never_ends_the_job_it_only_refuses(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``job=None`` for a minted route: a failed guard is a refusal the runtime settles."""

    h = await chain_harness(project_tmp, project_root, monkeypatch, (FLUX,), pixel_exact=True)
    before = job_of(h)
    monkeypatch.setattr(operator_module, "_first_eligible_service_id", lying_prefilter())
    try:
        with pytest.raises(AutomaticRefusal) as caught:
            mint(h, SamDouble(count=1))
        assert caught.value.gate_id == "G36"
        after = job_of(h)
        assert after.state is CorrectionJobState.AWAITING_PLAN_REVIEW
        assert after.etag == before.etag
        assert routes_of(h) == []
    finally:
        await h.runtime.close()


# --- a person's review stays bound to the cursor route and ends an unservable job ----------


@pytest.mark.asyncio
async def test_the_cursor_path_binds_the_guard_to_the_job_and_the_mint_path_does_not(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await chain_harness(project_tmp, project_root, monkeypatch, (FLUX, ROUTE), pixel_exact=True)
    try:
        result = mint(h, SamDouble(count=1))
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        job = job_of(h)

        def review(service_id: str, tag: str) -> HumanPlanReview:
            return HumanPlanReview(
                job_id=h.parent_id,
                actor_id="actor-1",
                reviewer_id="automatic-mode",
                expected_job_etag=job.etag,
                expected_bundle_sha256=stored.review_bundle_sha256,
                approved_plan_sha256=evidence.plan_sha256,
                authorization_id=f"auto-p3-{tag}",
                idempotency_key=f"auto-p3-{tag}",
                service_id=service_id,
                capability_id=stored.capability_id,
                reviewed_at=datetime.now(UTC),
                support_evidence=evidence,
                expected_sam_provenance=None,
                editor_seed=None,
            )

        monkeypatch.setattr(operator_module, "_first_eligible_service_id", lambda *_a, **_k: None)
        # A minted index with no eligible route is refused and the job is left alone.
        with pytest.raises(OperatorReviewError, match="no configured route can serve"):
            register_human_reviewed_plan(
                h.composition,
                review(ROUTE, "mint"),
                evaluated_at=datetime.now(UTC),
                _automatic_key=operator_module._AUTOMATIC_OPERATOR_KEY,
                _route_index=1,
            )
        assert job_of(h).state is CorrectionJobState.AWAITING_PLAN_REVIEW
        # The cursor path (no index) is a person's review: the unservable job ends unsupported.
        with pytest.raises(OperatorReviewError, match="no configured route can serve"):
            register_human_reviewed_plan(
                h.composition,
                review(ROUTE, "cursor"),
                evaluated_at=datetime.now(UTC),
                _automatic_key=operator_module._AUTOMATIC_OPERATOR_KEY,
            )
        ended = job_of(h)
        assert (ended.state, ended.reason_code) == (
            CorrectionJobState.FAILED,
            CANDIDATE_ROUTE_UNSUPPORTED,
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_a_person_cannot_register_a_later_route_by_naming_a_chain_index(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await chain_harness(
        project_tmp, project_root, monkeypatch, (FLUX, ROUTE), pixel_exact=False
    )
    try:
        result = mint(h, SamDouble(count=1))
        stored = h.composition.registry.resolve(result.authorization_ids[0], actor_id="actor-1")
        evidence = stored.support_request.evidence
        assert evidence is not None
        person = HumanPlanReview(
            job_id=h.parent_id,
            actor_id="actor-1",
            reviewer_id="reviewer-1",
            expected_job_etag=job_of(h).etag,
            expected_bundle_sha256=stored.review_bundle_sha256,
            approved_plan_sha256=evidence.plan_sha256,
            authorization_id="human-p3-later",
            idempotency_key="human-p3-later",
            service_id=ROUTE,
            capability_id=stored.capability_id,
            reviewed_at=datetime.now(UTC),
            support_evidence=replace(evidence, reviewed_by="reviewer-1"),
            expected_sam_provenance=None,
            editor_seed=None,
        )
        with pytest.raises(OperatorReviewError, match="reserved for automatic mode"):
            register_human_reviewed_plan(
                h.composition, person, evaluated_at=datetime.now(UTC), _route_index=1
            )
        # Without an index the person is bound to the cursor route, which is the first one.
        with pytest.raises(OperatorReviewError, match="not the first eligible route"):
            register_human_reviewed_plan(h.composition, person, evaluated_at=datetime.now(UTC))
    finally:
        await h.runtime.close()


# --- N-b: the coordinator and the mint read one global fact from the reviewed plan --------


@pytest.mark.asyncio
async def test_the_coordinator_reads_the_scope_facts_the_mint_stored(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_automatic_mint import _wire_authorizer

    h = await chain_harness(project_tmp, project_root, monkeypatch, (FLUX, ROUTE), pixel_exact=True)
    _wire_authorizer(h, SamDouble(count=1))
    try:
        result = mint(h, SamDouble(count=1))
        store = h.runtime.store
        bundle_record = next(
            item
            for item in store.artifacts_for_job(h.parent_id)
            if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        )
        bundle_regions = json.loads(store.read_artifact(bundle_record.artifact_id))["audit_plan"][
            "regions"
        ]
        mint_global = any(item["kind"] == "global" for item in bundle_regions)
        stored = store.authorization_for_job_route(h.parent_id, result.service_ids[0])
        assert stored is not None
        payload = json.loads(store.read_artifact(stored.payload_artifact_id))
        plan_regions = payload["support_request"]["reviewed_plan"]["plan"]["regions"]
        assert [item["kind"] for item in plan_regions] == [item["kind"] for item in bundle_regions]
        facts = h.runtime._candidates._stored_plan_facts(h.parent_id)
        assert facts == (mint_global, "pixel_exact", False)
        # The mint's first eligible route, computed from that same fact, is what it granted.
        assert result.service_ids == (
            operator_module._first_eligible_service_id(
                h.resolved,
                candidate_index=0,
                placement=False,
                preservation_mode="pixel_exact",
                global_edit=facts[0] is True,
            ),
        )
    finally:
        await h.runtime.close()


@pytest.mark.parametrize("region_kind", ["existing", "global"])
@pytest.mark.parametrize("mode", ["semantic", "pixel_exact"])
def test_the_coordinator_reads_the_global_fact_of_any_stored_plan(
    project_tmp: Path, region_kind: str, mode: str
) -> None:
    calls: list[str] = []
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        f"p3-facts-{region_kind}-{mode}",
        "qwen",
        "sdxl",
        authorization_payload=lambda service_id: _authorization_payload(
            service_id, region_kind=region_kind
        ),
        effective_preservation_mode=mode,
        preservation_mode_source="request",
        candidate_review_mode="automatic",
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            _unused_route("qwen", calls, strategy=NATIVE_ONLY),
            _unused_route("sdxl", calls, strategy=COMPOSITE_ONLY),
        ),
        settings=automatic_settings("qwen", "sdxl"),
    )
    assert coordinator._stored_plan_facts(job.job_id) == (region_kind == "global", None, False)
    expected = 0 if mode == "semantic" else (1 if region_kind == "existing" else None)
    assert coordinator.first_eligible_route_index(job.job_id, start=0) == expected


# --- F2: unknown scope facts never skip a route and never run an unauthorized one ----------


@pytest.mark.asyncio
async def test_without_a_stored_authorization_the_facts_are_unknown_and_the_job_fails_g09(
    project_tmp: Path,
) -> None:
    calls: list[str] = []
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "p3-f2",
        "other",
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
        candidate_review_mode="automatic",
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(_unused_route("qwen", calls, strategy=NATIVE_ONLY, certified=True),),
        settings=automatic_settings("qwen"),
    )
    assert coordinator._stored_plan_facts(job.job_id) == (None, None, None)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_route_authorization_required"
    assert calls == [], "an unauthorized route is never dispatched on unknown facts"
    assert disposition(store, job.job_id)["gate_id"] == "G09"


# --- the coordinator's end of chain for an automatic job -----------------------------------


@pytest.mark.asyncio
async def test_an_ineligible_skip_after_a_real_attempt_returns_it_unverified_never_review(
    project_tmp: Path,
) -> None:
    calls: list[str] = []
    qwen = _unused_route(
        "qwen",
        calls,
        strategy=NATIVE_ONLY,
        certified=True,
        result=not_completed("p3-skip-after-attempt"),
    )
    flux = _unused_route("flux", calls, strategy=NATIVE_ONLY)
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "p3-skip-after-attempt",
        "qwen",
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
        candidate_review_mode="automatic",
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(qwen, flux), settings=automatic_settings("qwen", "flux")
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["qwen"], "the ineligible route is never called"
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "candidate_routes_exhausted"
    assert final.candidate_index == 0
    record = disposition(store, job.job_id)
    assert (record["gate_id"], record["outcome"]) == ("G25", "completed_unverified")
    assert record["passed_automated_checks"] is False
    assert [service for _, service, _ in _skip_summaries(store, job.job_id)] == ["flux"]
    assert not LATER_HUMAN & set(visited_states(store, job.job_id))


@pytest.mark.asyncio
async def test_a_chain_of_eligibility_skips_only_is_a_hard_refusal_with_its_disposition(
    project_tmp: Path,
) -> None:
    calls: list[str] = []
    routes = (
        _unused_route("qwen", calls, strategy=NATIVE_ONLY),
        _unused_route("flux", calls, strategy=NATIVE_ONLY),
    )
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "p3-skip-only",
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
        candidate_review_mode="automatic",
        authorization_payload=lambda service_id: _authorization_payload(service_id),
    )
    coordinator = CandidateCoordinator(
        store=store, routes=routes, settings=automatic_settings("qwen", "flux")
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == []
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == CANDIDATE_ROUTE_UNSUPPORTED
    record = disposition(store, job.job_id)
    assert (record["gate_id"], record["outcome"]) == ("G34", "hard_refusal")
    assert record["delivered_candidate"] is None and record["passed_automated_checks"] is False
    assert not LATER_HUMAN & set(visited_states(store, job.job_id))


@pytest.mark.asyncio
async def test_a_backstop_refusal_on_the_last_route_is_a_hard_refusal_for_an_automatic_job(
    project_tmp: Path,
) -> None:
    native_binding, _editor, _ = _compose_native("report", pixel_exact=True)
    refusal = native_binding.runner(native_binding.work)

    def composite_execute(ctx: Any) -> Any:
        return refusal.model_copy(
            update={
                "job_id": ctx.job_id,
                "replay_key": refusal.replay_key.model_copy(update={"job_id": ctx.job_id}),
            }
        )

    sdxl = replace(composite_route(composite_execute), capability_id="sdxl-capability")
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "p3-backstop-last",
        "sdxl",
        authorization_payload=b"not json",
        effective_preservation_mode="pixel_exact",
        preservation_mode_source="request",
        candidate_review_mode="automatic",
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(sdxl,), settings=automatic_settings("sdxl")
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == CANDIDATE_ROUTE_UNSUPPORTED
    record = disposition(store, job.job_id)
    assert (record["gate_id"], record["outcome"]) == ("G34", "hard_refusal")
