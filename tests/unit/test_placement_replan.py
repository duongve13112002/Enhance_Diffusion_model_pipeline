"""R3-ADD-OPTIONS option 1 (decision 287a): placement re-plan on a fallback route.

Requirements: R-193 (automatic ADD placement), R-218 (route-bound evidence), R-075 (no false
pass). Pre-mortem rows (tasks/R3_ADD_OPTIONS_PREMORTEM_GEMINI.md) are named per test.

The planning replies are the labelled CPU fixture of a stopped Qwen placement plan; the job
store, registry, acceptors and coordinator are the real implementations.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.automatic_placement import (
    PLACEMENT_REPLAN_UNAVAILABLE,
    PLACEMENT_ROUTE_BINDING_MISMATCH,
    PLACEMENT_ROUTE_KEY,
    AutomaticPlacementError,
    PlacementRoute,
    accept_replanned_placement,
    active_placement_route,
    decode_record,
    planning_route,
    replan_artifacts,
    replan_bundle_artifact,
    replan_evidence_bytes,
    stored_replan_evidence,
)
from image_correction.automatic_review import AutomaticRefusal, settle_automatic_exit
from image_correction.candidate_coordinator import (
    PLACEMENT_FALLBACK_NOT_APPLICABLE,
    CandidateCoordinator,
    CandidateCoordinatorSettings,
    candidate_settings_from_runtime,
)
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_jobs import (
    PLACEMENT_REPLAN_REQUIRED,
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
)
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
)
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, PlacementFixture
from tests.unit.test_automatic_add_record import CONFIG_SHA, AutomaticJob, automatic_job
from tests.unit.test_automatic_add_runtime import event_reasons, planning_job
from tests.unit.test_automatic_coordinator import automatic_settings, behaviour
from tests.unit.test_automatic_dispatch import automatic_runtime
from tests.unit.test_automatic_mode import disposition
from tests.unit.test_candidate_coordinator import (
    _authorization_payload,
    job_store,
    queue_candidate,
    route,
)

ROOT = Path(__file__).resolve().parents[2]
PRIMARY = "flux2-klein-images-edit"
# A route the committed dev profile defines but neither orders nor falls back to.
FALLBACK = "sdxl-images-edit"
FALLBACK_CAPABILITY = "fallback-capability"


def dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def with_fallback(payload: dict[str, Any], policy: str = "replan") -> dict[str, Any]:
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = [FALLBACK]
    payload["correction"]["review"]["automatic_add"]["placement_fallback"] = policy
    return payload


def resolved_from(payload: dict[str, Any]) -> ResolvedRuntimeSettings:
    return replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )


# Configuration: default, override, refusals.


def test_the_default_is_primary_only_and_left_out_of_every_dump() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert settings.correction is not None
    declared = settings.correction.review.automatic_add
    assert declared is not None and declared.placement_fallback == "primary_only"
    assert "placement_fallback" not in declared.model_dump(mode="json")
    # The declared default and an omitted key give the same settings bytes (and digest).
    payload = dev_payload()
    payload["correction"]["review"]["automatic_add"].pop("placement_fallback", None)
    omitted = RuntimeSettings.model_validate(payload)
    assert omitted.model_dump_json() == settings.model_dump_json()


def test_replan_reaches_the_settings_the_digest_and_the_coordinator() -> None:
    default = resolved_from(dev_payload())
    replanning = resolved_from(with_fallback(dev_payload()))
    correction = replanning.settings.correction
    assert correction is not None and correction.review.automatic_add is not None
    assert correction.review.automatic_add.placement_fallback == "replan"
    assert correction.candidate_policy.route_chain == (PRIMARY, FALLBACK)
    assert candidate_settings_from_runtime(replanning).placement_fallback == "replan"
    assert candidate_settings_from_runtime(default).placement_fallback == "primary_only"
    dumped = replanning.settings.correction.review.automatic_add.model_dump(mode="json")
    assert dumped["placement_fallback"] == "replan"
    # A non-default mode changes the settings bytes, so a resumed job reports the change.
    plain = resolved_from(with_fallback(dev_payload(), "primary_only"))
    assert plain.settings.model_dump_json() != replanning.settings.model_dump_json()


def test_replan_without_a_fallback_route_is_refused_at_load() -> None:
    # Pre-mortem 6.2C: a re-plan needs a route to re-plan for.
    payload = dev_payload()
    payload["correction"]["review"]["automatic_add"]["placement_fallback"] = "replan"
    with pytest.raises(ValueError, match="replan requires a fallback route"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("invalid", ["Replan", "fallback", "", None, True, 1])
def test_an_unknown_policy_is_refused(invalid: object) -> None:
    payload = with_fallback(dev_payload())
    payload["correction"]["review"]["automatic_add"]["placement_fallback"] = invalid
    with pytest.raises(ValueError, match="placement_fallback"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("invalid", ["Replan", "", None])
def test_the_coordinator_settings_refuse_an_unknown_policy(invalid: object) -> None:
    base: CandidateCoordinatorSettings = candidate_settings_from_runtime(
        resolved_from(dev_payload())
    )
    with pytest.raises(ValueError, match="placement fallback policy is invalid"):
        replace(base, placement_fallback=invalid)


# Route selection and binding (registry, acceptor).


def replan_resolved(fx: PlacementFixture, policy: str = "replan") -> ResolvedRuntimeSettings:
    payload = dev_payload()
    payload["placement_planning"] = fx.proposal.placement_settings.model_dump(mode="python")
    payload["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
    automatic = payload["correction"]["review"]["automatic_add"]
    automatic["count_reading"] = "closed_grammar"
    automatic["max_placement_context_bytes"] = None
    return resolve_runtime_settings(
        RuntimeSettings.model_validate(with_fallback(payload, policy)), ROOT
    )


def replan_job(tmp_path: Path, policy: str = "replan") -> AutomaticJob:
    """A route-0 accepted ADD job under a two-route chain, still at route 0."""

    value = automatic_job(tmp_path)
    value.resolved = replan_resolved(value.fx, policy)
    value.registry = ReviewedExecutionRegistry(
        value.store, config_sha256=CONFIG_SHA, resolved=value.resolved
    )
    value.accept(capability_id="primary-capability")
    return value


def rest_at_route(value: AutomaticJob, index: int = 1) -> None:
    """Advance the job exactly as the coordinator does to the re-plan rest at ``index``."""

    store, job = value.store, value.job
    job = store.transition(
        job.job_id, CorrectionJobState.AWAITING_PLAN_REVIEW, expected_etag=job.etag
    )
    job = store.transition(job.job_id, CorrectionJobState.CANDIDATE_QUEUED, expected_etag=job.etag)
    for ordinal in range(index):
        job = store.transition(
            job.job_id,
            CorrectionJobState.CANDIDATE_RUNNING,
            expected_etag=job.etag,
            candidate_index=ordinal,
        )
        job = store.transition(
            job.job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=job.etag,
            candidate_index=ordinal + 1,
        )
    value.job = store.transition(
        job.job_id,
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        expected_etag=job.etag,
        reason_code="placement_replan_required",
        candidate_index=index,
    )


def route_evidence(value: AutomaticJob, route: PlacementRoute) -> bytes:
    raw = json.loads(value.fx.stopped_evidence_bytes)
    raw[PLACEMENT_ROUTE_KEY] = route.payload()
    return json.dumps(raw, separators=(",", ":")).encode("utf-8")


ROUTE_1 = PlacementRoute(index=1, service_id=FALLBACK, capability_id=FALLBACK_CAPABILITY)


def accept_route(value: AutomaticJob, route: PlacementRoute = ROUTE_1, **override: Any) -> Any:
    correction = value.resolved.settings.correction
    assert correction is not None
    arguments: dict[str, Any] = {
        "store": value.store,
        "registry": value.registry,
        "request": value.fx.proposal.parent_request,
        "job": value.job,
        "route": route,
        "planning_bytes": route_evidence(value, route),
        "planning": value.resolved.settings.placement_planning,
        "guard": value.resolved.settings.placement_semantic_guard,
        "limits": correction.review.automatic_add,
        "config_sha256": CONFIG_SHA,
        "editor_seed": correction.review.placement_editor_seed,
    }
    arguments.update(override)
    return accept_replanned_placement(**arguments)


def kinds_of(value: AutomaticJob) -> list[CorrectionArtifactKind]:
    return [item.kind for item in value.store.artifacts_for_job(value.job.job_id)]


def artifact_bytes(value: AutomaticJob, kind: CorrectionArtifactKind) -> list[bytes]:
    return [
        value.store.read_artifact(item.artifact_id)
        for item in value.store.artifacts_for_job(value.job.job_id)
        if item.kind is kind
    ]


def test_the_default_route_zero_record_carries_no_policy_key(tmp_path: Path) -> None:
    # Default evidence stays byte-identical: the stored limits omit the optional key.
    value = automatic_job(tmp_path)
    value.accept()
    (record_bytes,) = artifact_bytes(value, CorrectionArtifactKind.AUTOMATIC_PLACEMENT)
    assert b"placement_fallback" not in record_bytes
    assert not any(kind.value.startswith("replan") for kind in kinds_of(value))


def test_a_replanned_route_stores_its_own_artifacts_and_binds_its_route(tmp_path: Path) -> None:
    # Pre-mortem 2.3/2.5: the route-k record names route k's service and capability, and
    # every route-k artifact is a distinct kind next to the untouched route-0 artifacts.
    value = replan_job(tmp_path)
    route_zero = artifact_bytes(value, CorrectionArtifactKind.AUTOMATIC_PLACEMENT)
    first = value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)
    rest_at_route(value)
    bundle = accept_route(value)
    assert artifact_bytes(value, CorrectionArtifactKind.AUTOMATIC_PLACEMENT) == route_zero
    for kind in (
        CorrectionArtifactKind.REPLAN_PLANNING_EVIDENCE,
        CorrectionArtifactKind.REPLAN_AUTOMATIC_PLACEMENT,
        CorrectionArtifactKind.REPLAN_PLAN_REVIEW_BUNDLE,
    ):
        assert kinds_of(value).count(kind) == 1
    planning_bytes, record_bytes = replan_artifacts(
        value.store, value.job.job_id, route_index=1, service_id=FALLBACK
    )
    record = decode_record(record_bytes)
    assert (record.service_id, record.capability_id) == (FALLBACK, FALLBACK_CAPABILITY)
    assert decode_record(route_zero[0]).service_id == PRIMARY
    assert planning_route(planning_bytes) == ROUTE_1
    assert bundle.audit_plan_sha256 == record.plan_sha256
    second = value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)
    assert first is not None and second is not None
    assert second.proposal_id != first.proposal_id
    item = replan_bundle_artifact(value.store, value.job.job_id, plan_sha256=record.plan_sha256)
    assert item.kind is CorrectionArtifactKind.REPLAN_PLAN_REVIEW_BUNDLE


def test_route_zero_boxes_never_bind_a_fallback_route(tmp_path: Path) -> None:
    # Pre-mortem 2.1/2.2: at cursor 1 without a route-1 record the registry raises; it never
    # falls back to route 0's record (decision d).
    value = replan_job(tmp_path)
    rest_at_route(value)
    with pytest.raises(ReviewedAuthorizationError, match="route binding changed"):
        value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)


def test_primary_only_keeps_route_zero_at_any_cursor(tmp_path: Path) -> None:
    value = replan_job(tmp_path, policy="primary_only")
    first = value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)
    rest_at_route(value)
    again = value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)
    assert first is not None and again is not None and again.proposal_id == first.proposal_id


@pytest.mark.parametrize(
    "route",
    [
        PlacementRoute(index=2, service_id=FALLBACK, capability_id=FALLBACK_CAPABILITY),
        PlacementRoute(index=0, service_id=FALLBACK, capability_id=FALLBACK_CAPABILITY),
    ],
)
def test_a_route_other_than_the_cursor_is_refused(tmp_path: Path, route: PlacementRoute) -> None:
    value = replan_job(tmp_path)
    rest_at_route(value)
    with pytest.raises(AutomaticRefusal) as caught:
        accept_route(value, route)
    assert (caught.value.gate_id, caught.value.reason_code) == (
        "G25",
        PLACEMENT_ROUTE_BINDING_MISMATCH,
    )
    assert CorrectionArtifactKind.REPLAN_AUTOMATIC_PLACEMENT not in kinds_of(value)


@pytest.mark.parametrize("named", ["missing", "other_service", "other_index"])
def test_evidence_naming_another_route_is_refused(tmp_path: Path, named: str) -> None:
    value = replan_job(tmp_path)
    rest_at_route(value)
    raw = json.loads(value.fx.stopped_evidence_bytes)
    if named == "other_service":
        raw[PLACEMENT_ROUTE_KEY] = replace(ROUTE_1, service_id=PRIMARY).payload()
    elif named == "other_index":
        raw[PLACEMENT_ROUTE_KEY] = replace(ROUTE_1, index=2).payload()
    with pytest.raises(AutomaticRefusal) as caught:
        accept_route(value, planning_bytes=json.dumps(raw).encode("utf-8"))
    assert caught.value.reason_code == PLACEMENT_ROUTE_BINDING_MISMATCH
    assert CorrectionArtifactKind.REPLAN_PLANNING_EVIDENCE not in kinds_of(value)


def test_a_record_for_a_different_capability_fails_the_registry(tmp_path: Path) -> None:
    # The evidence names route 1's capability; a record claiming another one never binds.
    value = replan_job(tmp_path)
    rest_at_route(value)
    accept_route(value)
    planning_bytes, record_bytes = replan_artifacts(
        value.store, value.job.job_id, route_index=1, service_id=FALLBACK
    )
    record = decode_record(record_bytes)
    forged = record.model_copy(update={"capability_id": "other-capability"})
    value.store.add_artifact(
        value.job.job_id,
        CorrectionArtifactKind.REPLAN_AUTOMATIC_PLACEMENT,
        "application/vnd.image-correction.automatic-placement+json",
        forged.model_dump_json().encode("utf-8"),
    )
    with pytest.raises(AutomaticPlacementError) as caught:
        replan_artifacts(value.store, value.job.job_id, route_index=1, service_id=FALLBACK)
    assert caught.value.reason_code == PLACEMENT_ROUTE_BINDING_MISMATCH
    assert planning_route(planning_bytes) == ROUTE_1


def test_a_resumed_replan_reuses_the_stored_route_evidence(tmp_path: Path) -> None:
    # Decision l: an interrupted re-plan resumes from its stored evidence, never a 2nd reading.
    value = replan_job(tmp_path)
    rest_at_route(value)
    assert stored_replan_evidence(value.store, value.job.job_id, ROUTE_1) is None
    accept_route(value)
    stored = stored_replan_evidence(value.store, value.job.job_id, ROUTE_1)
    assert stored == route_evidence(value, ROUTE_1)
    # Accepting the same bytes again deduplicates every route-k artifact.
    accept_route(value)
    assert kinds_of(value).count(CorrectionArtifactKind.REPLAN_AUTOMATIC_PLACEMENT) == 1
    conflicting = replace(ROUTE_1, capability_id="other-capability")
    with pytest.raises(AutomaticPlacementError):
        stored_replan_evidence(value.store, value.job.job_id, conflicting)


def test_replan_evidence_carries_the_route_once(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    payload = json.loads(replan_evidence_bytes(value.outcome, ROUTE_1))
    assert payload[PLACEMENT_ROUTE_KEY] == ROUTE_1.payload()


# The active route and the route grammar.


def _job(review_mode: str | None, index: int) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(candidate_review_mode=review_mode, candidate_index=index)


@pytest.mark.parametrize("index", [0, 1, 3])
@pytest.mark.parametrize("replan", [True, False])
@pytest.mark.parametrize("mode", ["automatic", "human_review", None])
@pytest.mark.parametrize("has_record", [True, False])
def test_only_an_automatic_replanning_add_job_past_route_zero_reads_route_k(
    index: int, replan: bool, mode: str | None, has_record: bool
) -> None:
    kinds = frozenset({CorrectionArtifactKind.AUTOMATIC_PLACEMENT} if has_record else set())
    expected = index if (replan and mode == "automatic" and index >= 1 and has_record) else 0
    assert active_placement_route(_job(mode, index), kinds, replan=replan) == expected


ROUTE_FIELDS = st.fixed_dictionaries(
    {
        "capability_id": st.one_of(st.text(max_size=8), st.integers(), st.none()),
        "index": st.one_of(st.integers(-3, 5), st.booleans(), st.text(max_size=2), st.none()),
        "service_id": st.one_of(st.text(max_size=8), st.integers(), st.none()),
    },
    optional={"extra": st.integers()},
)


@given(route=ROUTE_FIELDS)
def test_planning_route_accepts_only_a_well_formed_route(route: dict[str, Any]) -> None:
    # Fail-closed allowlist: exactly three keys, int index >= 1 (never bool), non-empty ids.
    data = json.dumps({PLACEMENT_ROUTE_KEY: route}).encode("utf-8")
    valid = (
        set(route) == {"capability_id", "index", "service_id"}
        and type(route["index"]) is int
        and route["index"] >= 1
        and isinstance(route["service_id"], str)
        and bool(route["service_id"])
        and isinstance(route["capability_id"], str)
        and bool(route["capability_id"])
    )
    if valid:
        parsed = planning_route(data)
        assert parsed.payload() == {
            key: route[key] for key in ("capability_id", "index", "service_id")
        }
    else:
        with pytest.raises(ValueError):
            planning_route(data)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"[]",
        b'{"placement_route": {"index": 1, "index": 2, "service_id": "a", "capability_id": "b"}}',
        b'{"placement_route": {"index": 1.0, "service_id": "a", "capability_id": "b"}}',
        b"{" * 200 + b"}" * 200,
        b"\xff\xfe",
    ],
)
def test_planning_route_refuses_malformed_bytes(data: bytes) -> None:
    with pytest.raises(ValueError):
        planning_route(data)


# The store's one machine-owned rest for an automatic job (R3-AUTO-MODE rule 1 exception).


def queued_automatic(project_tmp: Path, job_id: str) -> tuple[Any, Any]:
    store = job_store(project_tmp)
    return store, queue_candidate(store, job_id, "route0", candidate_review_mode="automatic")


@pytest.mark.parametrize(
    ("target", "reason", "index"),
    [
        (CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION, "route_authorization_required", 1),
        (CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION, PLACEMENT_REPLAN_REQUIRED, 0),
        (CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION, PLACEMENT_REPLAN_REQUIRED, None),
        (CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION, None, 1),
        (CorrectionJobState.NEEDS_REVIEW, PLACEMENT_REPLAN_REQUIRED, 1),
        (CorrectionJobState.AWAITING_CANDIDATE_REVIEW, PLACEMENT_REPLAN_REQUIRED, 1),
    ],
)
def test_an_automatic_job_enters_no_human_state_but_the_named_replan_rest(
    project_tmp: Path, target: CorrectionJobState, reason: str | None, index: int | None
) -> None:
    store, job = queued_automatic(project_tmp, f"rest-{target.value}-{reason}-{index}")
    with pytest.raises(CorrectionJobConflictError, match="automatic job cannot enter"):
        store.transition(
            job.job_id, target, expected_etag=job.etag, reason_code=reason, candidate_index=index
        )


def test_a_bool_is_never_a_replan_route_index(project_tmp: Path) -> None:
    # The store refuses a bool index first; the allowlist refuses it independently (M2).
    from image_correction.correction_jobs import _is_placement_replan_rest

    store, job = queued_automatic(project_tmp, "rest-bool")
    with pytest.raises(ValueError, match="candidate_index"):
        store.transition(
            job.job_id,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
            expected_etag=job.etag,
            reason_code=PLACEMENT_REPLAN_REQUIRED,
            candidate_index=True,
        )
    rest = (CorrectionJobState.CANDIDATE_QUEUED, CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION)
    assert _is_placement_replan_rest(*rest, PLACEMENT_REPLAN_REQUIRED, 1) is True
    assert _is_placement_replan_rest(*rest, PLACEMENT_REPLAN_REQUIRED, True) is False


def test_the_replan_rest_is_entered_only_from_the_queued_state(project_tmp: Path) -> None:
    store, job = queued_automatic(project_tmp, "rest-allowed")
    rested = store.transition(
        job.job_id,
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        expected_etag=job.etag,
        reason_code=PLACEMENT_REPLAN_REQUIRED,
        candidate_index=1,
    )
    assert (rested.state, rested.reason_code, rested.candidate_index) == (
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        PLACEMENT_REPLAN_REQUIRED,
        1,
    )
    running = store.transition(
        "rest-allowed", CorrectionJobState.CANDIDATE_QUEUED, expected_etag=rested.etag
    )
    running = store.transition(
        running.job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=running.etag
    )
    with pytest.raises(CorrectionJobConflictError, match="automatic job cannot enter"):
        store.transition(
            running.job_id,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
            expected_etag=running.etag,
            reason_code=PLACEMENT_REPLAN_REQUIRED,
            candidate_index=2,
        )


# The coordinator rests for the re-plan instead of cutting the chain or exiting G09.


def recording(execute: Any, contexts: list[Any] | None) -> Any:
    if contexts is None:
        return execute

    def record(context: Any) -> Any:
        contexts.append(context)
        return execute(context)

    return record


def replan_coordinator(
    store: Any,
    job_id: str,
    kinds: tuple[str, ...],
    policy: str,
    contexts: list[Any] | None = None,
) -> tuple[Any, CandidateCoordinator, list[str]]:
    """Route 0 holds the only grant; every later route needs its own re-planned mint."""

    names = tuple(f"route{index}" for index in range(len(kinds)))
    calls: list[str] = []
    job = queue_candidate(store, job_id, names[0], candidate_review_mode="automatic")
    store.add_artifact(
        job_id, CorrectionArtifactKind.AUTOMATIC_PLACEMENT, "application/json", b"{}"
    )
    routes = tuple(
        route(name, recording(behaviour(kind, calls), contexts), lambda: None)
        for name, kind in zip(names, kinds, strict=True)
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=routes,
        settings=automatic_settings(*names, placement_fallback=policy),
    )
    return job, coordinator, calls


def grant_route(store: Any, job_id: str, service_id: str) -> None:
    """Test-only stand-in for the runtime's route-k mint (the store path it uses)."""

    first = store.authorization_for_job_route(job_id, "route0")
    assert first is not None
    artifact, _ = store.add_artifact(
        job_id,
        CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
        "application/json",
        _authorization_payload(service_id),
    )
    store.register_authorization(
        replace(
            first,
            authorization_id=f"auth-{job_id}-{service_id}",
            service_id=service_id,
            capability_id=f"{service_id}-capability",
            payload_artifact_id=artifact.artifact_id,
        ),
        idempotency_key=f"auth-{job_id}-{service_id}",
    )


@pytest.mark.asyncio
async def test_a_failed_primary_route_rests_for_the_replan_of_the_next_route(
    project_tmp: Path,
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = replan_coordinator(
        store, "replan-technical", ("technical_failure", "passed"), "replan"
    )
    rested = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert (rested.state, rested.reason_code, rested.candidate_index) == (
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        PLACEMENT_REPLAN_REQUIRED,
        1,
    )
    assert calls == ["route0"]
    # The chain is not cut under ``replan``, so no skip note is written.
    assert PLACEMENT_FALLBACK_NOT_APPLICABLE not in event_reasons(
        store, job.job_id, CorrectionJobState.CANDIDATE_RUNNING
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("first", ["violated", "not_completed", "passed"])
async def test_a_delivered_primary_candidate_ends_unverified_without_a_replan(
    project_tmp: Path, first: str
) -> None:
    # PM decision (m) pending user review: a reviewable route-0 candidate is delivered
    # unverified (G17) as under ``primary_only``; only a route without a deliverable
    # candidate is re-planned.
    store = job_store(project_tmp)
    job, coordinator, calls = replan_coordinator(
        store, f"deliver-{first}", (first, "passed"), "replan"
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert (final.state, final.reason_code, final.candidate_index) == (
        CorrectionJobState.COMPLETED_UNVERIFIED,
        "placement_final_count_required",
        0,
    )
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_primary_only_never_rests_and_names_the_skipped_fallback(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = replan_coordinator(
        store, "primary-only", ("technical_failure", "passed"), "primary_only"
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert calls == ["route0"]
    assert event_reasons(store, job.job_id, CorrectionJobState.CANDIDATE_RUNNING) == [
        PLACEMENT_FALLBACK_NOT_APPLICABLE
    ]


def test_an_f4_child_never_replans(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A person's placement attestation binds route 0 only; ``replan`` never widens it.
    store = job_store(project_tmp)
    job, coordinator, calls = replan_coordinator(
        store, "f4-child", ("technical_failure", "passed"), "replan"
    )
    assert coordinator._replans_placement(job.job_id) is True
    assert len(coordinator._eligible_routes(job.job_id)) == 2
    # Labelled double: the store reports a reviewed F4 placement for this job (the routing
    # predicates only; running would need a real F4 record).
    monkeypatch.setattr(store, "placement_for_child", lambda _job_id: object())
    assert coordinator._replans_placement(job.job_id) is False
    assert [item.service_id for item in coordinator._eligible_routes(job.job_id)] == ["route0"]
    assert coordinator._placement_route_note(job.job_id) == PLACEMENT_FALLBACK_NOT_APPLICABLE
    assert calls == []


@pytest.mark.asyncio
async def test_a_job_without_a_placement_never_rests_for_a_replan(project_tmp: Path) -> None:
    # The rest is ADD-only: a plain automatic job missing a route grant still ends G09.
    store = job_store(project_tmp)
    names = ("route0", "route1")
    calls: list[str] = []
    job = queue_candidate(store, "plain-replan", "route0", candidate_review_mode="automatic")
    coordinator = CandidateCoordinator(
        store=store,
        routes=tuple(
            route(name, behaviour("technical_failure", calls), lambda: None) for name in names
        ),
        settings=automatic_settings(*names, placement_fallback="replan"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state.is_terminal
    assert final.reason_code != PLACEMENT_REPLAN_REQUIRED
    assert disposition(store, job.job_id)["gate_id"] == "G09"


@pytest.mark.asyncio
async def test_a_granted_route_k_runs_and_its_candidate_ends_unverified(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    contexts: list[Any] = []
    job, coordinator, calls = replan_coordinator(
        store, "replan-runs", ("technical_failure", "passed"), "replan", contexts
    )
    rested = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    grant_route(store, job.job_id, "route1")
    queued = store.transition(
        job.job_id,
        CorrectionJobState.CANDIDATE_QUEUED,
        expected_etag=rested.etag,
        candidate_index=1,
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert calls == ["route0", "route1"]
    # Pre-mortem 5.2: the fallback route is a fresh attempt under its own grant; the
    # context carries no earlier route's candidate, so its rounds start from the source.
    assert [(item.ordinal, item.service_id) for item in contexts] == [
        (0, "route0"),
        (1, "route1"),
    ]
    assert contexts[1].authorization_id == f"auth-{job.job_id}-route1"
    assert contexts[1].authorization_id != contexts[0].authorization_id
    # A placement job never passes: the re-planned route's result is returned unverified.
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED


# The runtime: re-plan before the mint, every refusal named, the cursor always advances.


def resting_runtime(project_tmp: Path, key: str) -> tuple[Any, Any, list[str]]:
    """A composed runtime holding one automatic job at the route-1 re-plan rest."""

    order: list[str] = []
    runtime = automatic_runtime(project_tmp, [])
    minted = runtime._automatic_authorizer

    def authorizer(job: Any) -> Any:
        order.append("mint")
        return minted(job)

    runtime._automatic_authorizer = authorizer
    job = planning_job(runtime, key)
    for state in (CorrectionJobState.AWAITING_PLAN_REVIEW, CorrectionJobState.CANDIDATE_QUEUED):
        job = runtime.store.transition(job.job_id, state, expected_etag=job.etag)
    job = runtime.store.transition(
        job.job_id,
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        expected_etag=job.etag,
        reason_code=PLACEMENT_REPLAN_REQUIRED,
        candidate_index=1,
    )
    return runtime, job, order


def raising(error: BaseException) -> Any:
    def replanner(_job: Any) -> None:
        raise error

    return replanner


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("replanner", "reason"),
    [
        (None, PLACEMENT_REPLAN_UNAVAILABLE),
        (raising(AutomaticRefusal("G02", "placement_count_mismatch")), "placement_count_mismatch"),
        (raising(AutomaticRefusal("G25", "placement_replan_budget")), "placement_replan_budget"),
        (raising(RuntimeError("labelled injected crash")), PLACEMENT_REPLAN_UNAVAILABLE),
    ],
)
async def test_a_refused_replan_settles_g25_without_minting(
    project_tmp: Path, replanner: Any, reason: str
) -> None:
    runtime, job, order = resting_runtime(project_tmp, f"replan-refused-{reason}")
    runtime._automatic_placement_replanner = replanner
    settled = runtime.authorize_automatically(job.job_id)
    # No candidate exists yet, so G25 ends terminal; a G02 refusal never ends the job by
    # its own terminal gate while earlier routes may hold a candidate.
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == reason
    assert disposition(runtime.store, job.job_id)["gate_id"] == "G25"
    assert order == []
    await runtime.close()


@pytest.mark.asyncio
async def test_a_hard_refusal_keeps_its_own_gate(project_tmp: Path) -> None:
    runtime, job, order = resting_runtime(project_tmp, "replan-hard")
    runtime._automatic_placement_replanner = raising(
        AutomaticRefusal("G34", "placement_route_refused")
    )
    runtime.authorize_automatically(job.job_id)
    assert disposition(runtime.store, job.job_id)["gate_id"] == "G34"
    assert order == []
    await runtime.close()


@pytest.mark.asyncio
async def test_the_replan_runs_before_the_mint_of_the_cursor_route(project_tmp: Path) -> None:
    # The route-k mint itself is tested with the real operator (route-k bundle, G34).
    runtime, job, order = resting_runtime(project_tmp, "replan-mint")
    seen: list[int] = []

    def replanner(current: Any) -> None:
        seen.append(current.candidate_index)
        order.append("replan")

    def mint(current: Any) -> Any:
        seen.append(current.candidate_index)
        order.append("mint")
        raise AutomaticRefusal("G09", "candidate_route_authorization_required")

    runtime._automatic_placement_replanner = replanner
    runtime._automatic_authorizer = mint
    settled = runtime.authorize_automatically(job.job_id)
    assert order == ["replan", "mint"]
    assert seen == [1, 1]
    # A non-terminal gate keeps its own id during a re-plan.
    assert disposition(runtime.store, settled.job_id)["gate_id"] == "G09"
    await runtime.close()


@pytest.mark.asyncio
async def test_a_cancelled_rest_never_replans_or_mints(project_tmp: Path) -> None:
    # Pre-mortem 5.3: a stop that arrived before the re-plan wins.
    runtime, job, order = resting_runtime(project_tmp, "replan-cancel")
    runtime._automatic_placement_replanner = lambda _job: order.append("replan")
    runtime.store.request_cancel(job.job_id, expected_etag=job.etag)
    settled = runtime.authorize_automatically(job.job_id)
    assert settled.state is CorrectionJobState.CANCELLED
    assert order == []
    await runtime.close()


@pytest.mark.asyncio
async def test_a_stop_during_the_replan_is_settled_before_the_mint(project_tmp: Path) -> None:
    runtime, job, order = resting_runtime(project_tmp, "replan-cancel-during")

    def replanner(current: Any) -> None:
        order.append("replan")
        runtime.store.request_cancel(current.job_id, expected_etag=current.etag)

    runtime._automatic_placement_replanner = replanner
    settled = runtime.authorize_automatically(job.job_id)
    assert settled.state is CorrectionJobState.CANCELLED
    assert order == ["replan"]
    await runtime.close()


@pytest.mark.asyncio
async def test_a_rest_that_does_not_advance_the_cursor_ends_g09(project_tmp: Path) -> None:
    runtime, job, _order = resting_runtime(project_tmp, "replan-stuck")
    store = runtime.store

    def authorize(job_id: str) -> Any:
        current = store.get_job(job_id)
        return store.transition(
            job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=current.etag,
            candidate_index=1,
        )

    async def run_candidates(job_id: str, *, expected_etag: str) -> Any:
        # A broken coordinator that rests again at the same route.
        return store.transition(
            job_id,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
            expected_etag=expected_etag,
            reason_code=PLACEMENT_REPLAN_REQUIRED,
            candidate_index=1,
        )

    runtime.authorize_automatically = authorize
    runtime._run_candidates = run_candidates
    settled = await runtime._run_placement_replans(job)
    assert settled.state is CorrectionJobState.FAILED
    assert disposition(store, job.job_id)["gate_id"] == "G09"
    await runtime.close()


@pytest.mark.asyncio
async def test_the_loop_follows_an_advancing_cursor_to_the_end(project_tmp: Path) -> None:
    runtime, job, _order = resting_runtime(project_tmp, "replan-advance")
    store = runtime.store
    cursors: list[int] = []

    def authorize(job_id: str) -> Any:
        current = store.get_job(job_id)
        cursors.append(current.candidate_index)
        return store.transition(
            job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=current.etag,
            candidate_index=current.candidate_index,
        )

    async def run_candidates(job_id: str, *, expected_etag: str) -> Any:
        current = store.get_job(job_id)
        if current.candidate_index < 2:
            return store.transition(
                job_id,
                CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
                expected_etag=expected_etag,
                reason_code=PLACEMENT_REPLAN_REQUIRED,
                candidate_index=current.candidate_index + 1,
            )
        return settle_automatic_exit(
            store,
            job_id,
            gate_id="G25",
            reason_code="routes_exhausted",
            expected_etag=expected_etag,
        )

    runtime.authorize_automatically = authorize
    runtime._run_candidates = run_candidates
    settled = await runtime._run_placement_replans(job)
    assert cursors == [1, 2]
    assert settled.state.is_terminal
    await runtime.close()


@pytest.mark.asyncio
async def test_a_mint_that_does_not_queue_ends_the_loop(project_tmp: Path) -> None:
    runtime, job, _order = resting_runtime(project_tmp, "replan-refused-loop")
    runtime._automatic_placement_replanner = None
    runtime._run_candidates = lambda *_a, **_k: pytest.fail("no route may run")
    settled = await runtime._run_placement_replans(job)
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == PLACEMENT_REPLAN_UNAVAILABLE
    await runtime.close()
