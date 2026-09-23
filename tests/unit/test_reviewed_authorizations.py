"""Durable reviewed-execution authorization boundary tests."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from test_support_assembly import PROMPT, _policy, _reference_binding, _request

from image_correction.audit_plan import AuditPlanValidationContext
from image_correction.contracts import CorrectionRequest, ImageSize
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobStore,
    CorrectionStoreLimits,
)
from image_correction.reference_pipeline import bind_schema_05_request
from image_correction.references import BindingDecision
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
    _validate_reference_requirement_scope,
    decode_reviewed_execution_authorization,
    encode_reviewed_execution_authorization,
)
from image_correction.support_assembly import policy_sha256
from image_correction.visual_composition import ReviewedVisualContext


def test_reference_scope_requires_every_edit_requirement_right() -> None:
    support = _request(reference=True)
    plan = support.reviewed_plan.plan
    expanded_edit = plan.edits[0].model_copy(
        update={"requirement_ids": ("q1", "q2")},
    )
    expanded_plan = plan.model_copy(update={"edits": (expanded_edit,)})
    request = CorrectionRequest(
        request_id="job-1",
        original_prompt=PROMPT,
        source_image_id="source-1",
        source_sha256=support.reviewed_plan.provenance.source_sha256,
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=(),
        policy=support.policy,
        provider_profile_id="test-profile",
        output_dir="runs/job-1",
        upstream_metadata={"fixture": "authorization"},
    )
    destination = replace(
        bind_schema_05_request(request),
        destination_bindings=(_reference_binding(BindingDecision.ACCEPTED),),
    )
    audit = AuditPlanValidationContext(
        original_prompt=PROMPT,
        reference_ids=frozenset({"ref1"}),
        reference_requirement_allowlist={"ref1": frozenset({"q1", "q2"})},
        policy=support.policy,
    )

    with pytest.raises(ReviewedAuthorizationError, match="requirement scope"):
        _validate_reference_requirement_scope(expanded_plan, destination, audit)


def test_registry_round_trip_binds_actor_route_config_and_review(project_tmp) -> None:
    store = CorrectionJobStore(
        project_tmp.parents[2],
        project_tmp / "authorization.sqlite3",
        project_tmp / "authorization-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            max_transaction_records=2,
            max_recovery_jobs=10,
            retention_seconds=60,
        ),
    )
    support = _request()
    provenance = support.reviewed_plan.provenance
    request_sha256 = "d" * 64
    job, _ = store.create_job(
        "job-1",
        actor_id="actor-1",
        idempotency_key="submit-job-1",
        request_sha256=request_sha256,
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    review_payload = json.dumps(
        {
            "request_id": job.job_id,
            "original_prompt_sha256": provenance.prompt_sha256,
            "source_sha256": provenance.source_sha256,
            "policy_sha256": policy_sha256(support.policy),
            "audit_plan_sha256": provenance.plan_sha256,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    review, _ = store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
        "application/json",
        review_payload,
    )
    request = CorrectionRequest(
        request_id="job-1",
        original_prompt=PROMPT,
        source_image_id="source-1",
        source_sha256=provenance.source_sha256,
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=(),
        policy=support.policy,
        provider_profile_id="test-profile",
        output_dir="runs/job-1",
        upstream_metadata={"fixture": "authorization"},
    )
    authorization = ReviewedExecutionAuthorization(
        authorization_id="authorization-1",
        actor_id="actor-1",
        job_id="job-1",
        request_sha256=request_sha256,
        review_bundle_sha256=review.sha256,
        config_sha256=provenance.config_sha256,
        service_id="sdxl",
        capability_id=support.capabilities.capability_id,  # type: ignore[union-attr]
        expires_at=datetime(2029, 1, 1, tzinfo=UTC),
        support_request=support,
        visual_context=ReviewedVisualContext.from_reviewed_plan(
            support.reviewed_plan,
            original_prompt=PROMPT,
        ),
        audit_context=AuditPlanValidationContext(
            original_prompt=PROMPT,
            reference_ids=frozenset(),
            reference_requirement_allowlist={},
            policy=_policy("visible"),
        ),
        created_at=datetime.now(UTC),
    )
    clock = [datetime(2028, 1, 1, tzinfo=UTC)]
    registry = ReviewedExecutionRegistry(
        store,
        config_sha256=provenance.config_sha256,
        now=lambda: clock[0],
    )

    encoded = encode_reviewed_execution_authorization(authorization)
    assert decode_reviewed_execution_authorization(encoded) == authorization
    with pytest.raises(ReviewedAuthorizationError, match="invalid"):
        decode_reviewed_execution_authorization(encoded[:-1] + b',"actor_id":"actor-2"}')
    with pytest.raises(ReviewedAuthorizationError, match="invalid"):
        decode_reviewed_execution_authorization(encoded[:-1] + b',"unexpected":NaN}')
    with pytest.raises(ReviewedAuthorizationError, match="job/request/actor"):
        registry.register(
            replace(authorization, actor_id="actor-2"),
            idempotency_key="register-cross-actor",
            destination_references=replace(
                bind_schema_05_request(request),
                expires_at=authorization.expires_at,
            ),
        )
    with pytest.raises(ReviewedAuthorizationError, match="support binding"):
        registry.register(
            replace(authorization, capability_id="stale-capability"),
            idempotency_key="register-stale-route",
            destination_references=replace(
                bind_schema_05_request(request),
                expires_at=authorization.expires_at,
            ),
        )
    with pytest.raises(ReviewedAuthorizationError, match="visual binding"):
        registry.register(
            replace(
                authorization,
                visual_context=authorization.visual_context.model_copy(
                    update={"inapplicable_requirement_ids": ("q1",)}
                ),
            ),
            idempotency_key="register-visual-tamper",
            destination_references=replace(
                bind_schema_05_request(request),
                expires_at=authorization.expires_at,
            ),
        )
    with pytest.raises(ReviewedAuthorizationError, match="audit context"):
        registry.register(
            replace(
                authorization,
                audit_context=authorization.audit_context.model_copy(
                    update={"original_prompt": "A different prompt."},
                ),
            ),
            idempotency_key="register-audit-context-tamper",
            destination_references=replace(
                bind_schema_05_request(request),
                expires_at=authorization.expires_at,
            ),
        )

    record, created = registry.register(
        authorization,
        idempotency_key="register-authorization-1",
        destination_references=replace(
            bind_schema_05_request(request),
            expires_at=authorization.expires_at,
        ),
    )

    assert created is True
    artifacts_before_conflict = tuple(
        item
        for item in store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.REVIEWED_AUTHORIZATION
    )
    replayed, replay_created = registry.register(
        authorization,
        idempotency_key="register-authorization-1",
        destination_references=replace(
            bind_schema_05_request(request),
            expires_at=authorization.expires_at,
        ),
    )
    assert (replayed, replay_created) == (record, False)
    for index in range(3):
        with pytest.raises(CorrectionJobConflictError, match="immutable authorization"):
            registry.register(
                replace(
                    authorization,
                    authorization_id=f"authorization-renewal-{index}",
                    created_at=authorization.created_at + timedelta(seconds=index + 1),
                ),
                idempotency_key=f"register-authorization-renewal-{index}",
                destination_references=replace(
                    bind_schema_05_request(request),
                    expires_at=authorization.expires_at,
                ),
            )
    assert (
        tuple(
            item
            for item in store.artifacts_for_job(job.job_id)
            if item.kind is CorrectionArtifactKind.REVIEWED_AUTHORIZATION
        )
        == artifacts_before_conflict
    )
    assert registry.resolve(record.authorization_id, actor_id="actor-1") == authorization
    with pytest.raises(ReviewedAuthorizationError, match="another actor"):
        registry.resolve(record.authorization_id, actor_id="actor-2")
    stale = ReviewedExecutionRegistry(store, config_sha256="e" * 64)
    with pytest.raises(ReviewedAuthorizationError, match="configuration"):
        stale.resolve(record.authorization_id, actor_id="actor-1")
    clock[0] = datetime(2030, 1, 1, tzinfo=UTC)
    with pytest.raises(ReviewedAuthorizationError, match="expired"):
        registry.resolve(record.authorization_id, actor_id="actor-1")
