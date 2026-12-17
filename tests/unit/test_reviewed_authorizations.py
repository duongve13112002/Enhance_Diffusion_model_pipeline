"""Durable reviewed-execution authorization boundary tests."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_support_assembly import PROMPT, _policy, _reference_binding, _request

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.contracts import CorrectionRequest, ImageSize
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionArtifactRecord,
    CorrectionAuthorizationRecord,
    CorrectionJobConflictError,
    CorrectionJobStore,
    CorrectionStoreLimits,
)
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.reference_pipeline import bind_schema_05_request
from image_correction.references import BindingDecision
from image_correction.requirement_ledger import ExtractionMethod, RequirementLedger
from image_correction.requirement_reconciliation import reconcile_audit_plan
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
from tests.registry_authority_fixtures import (
    request_artifacts,
    request_digest,
    review_bundle,
    review_context,
)


class StoredReviewProbe(CorrectionJobStore):
    """In-memory test-owned bytes with matching artifact digests and index fields."""

    def __init__(self, bundle):
        self.payloads = {}
        self.records = {}
        self.authorization = None
        self.job = SimpleNamespace(
            job_id="job-1",
            actor_id="actor-1",
            request_sha256="d" * 64,
            candidate_review_mode=None,
        )
        self.put("review", CorrectionArtifactKind.PLAN_REVIEW_BUNDLE, bundle)
        request, source = request_artifacts(_request().reviewed_plan, review_context())
        self.put("request", CorrectionArtifactKind.REQUEST, request.model_dump_json().encode())
        self.put("source", CorrectionArtifactKind.SOURCE_IMAGE, source)
        self.records["source"] = replace(self.records["source"], media_type="image/png")
        self.refresh_request_digest()

    def refresh_request_digest(self):
        self.job.request_sha256 = request_digest(
            self.payloads["request"], self.payloads["source"], self.payloads.get("references", b"")
        )

    def put(self, key, kind, payload):
        self.payloads[key] = payload
        record = CorrectionArtifactRecord(
            artifact_id=key,
            job_id=self.job.job_id,
            kind=kind,
            media_type="application/json",
            sha256=hashlib.sha256(payload).hexdigest(),
            size_bytes=len(payload),
            relative_path=f"test-only/{key}",
            created_at=datetime.now(UTC),
        )
        self.records[key] = record
        return record

    def get_job(self, job_id):
        assert job_id == self.job.job_id
        return self.job

    def placement_for_child(self, child_job_id: str) -> None:
        """This labeled legacy test store contains no F4 publications."""
        return None

    def artifacts_for_job(self, job_id):
        # Like the real store, an unknown job owns no artifacts (the automatic ADD probe asks).
        if job_id != self.job.job_id:
            return ()
        return tuple(self.records.values())

    def read_artifact(self, artifact_id):
        payload = self.payloads[artifact_id]
        assert hashlib.sha256(payload).hexdigest() == self.records[artifact_id].sha256
        return payload

    def get_authorization(self, authorization_id):
        assert authorization_id == self.authorization.authorization_id
        return self.authorization

    def authorization_for_job_route(self, job_id, service_id):
        assert (job_id, service_id) == (self.authorization.job_id, self.authorization.service_id)
        return self.authorization

    def bind(self, authorization, raw_bundle):
        review = self.put("review", CorrectionArtifactKind.PLAN_REVIEW_BUNDLE, raw_bundle)
        authorization = replace(authorization, review_bundle_sha256=review.sha256)
        artifact = self.put(
            "authorization",
            CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
            encode_reviewed_execution_authorization(authorization),
        )
        self.authorization = CorrectionAuthorizationRecord(
            authorization_id=authorization.authorization_id,
            actor_id=authorization.actor_id,
            job_id=authorization.job_id,
            request_sha256=authorization.request_sha256,
            review_bundle_sha256=review.sha256,
            config_sha256=authorization.config_sha256,
            service_id=authorization.service_id,
            capability_id=authorization.capability_id,
            expires_at=authorization.expires_at,
            created_at=authorization.created_at,
            payload_artifact_id=artifact.artifact_id,
            etag=hashlib.sha256(
                b"reviewed-authorization-v2\0"
                + hashlib.sha256(self.payloads["authorization"]).digest()
            ).hexdigest(),
        )
        assert (
            decode_reviewed_execution_authorization(self.payloads["authorization"]) == authorization
        )
        return authorization


def _stored_review_probe(support=None, *, frozen_references=None, resolved=None):
    support = support or _request()
    scope = {}
    for edit in support.reviewed_plan.plan.edits:
        for reference_id in edit.reference_ids:
            scope.setdefault(reference_id, set()).update(edit.requirement_ids)
    context = AuditPlanValidationContext(
        original_prompt=PROMPT,
        policy=support.policy,
        reference_ids=frozenset(scope),
        reference_requirement_allowlist=scope,
    )
    raw_bundle = review_bundle(support.reviewed_plan, context).model_dump_json().encode()
    store = StoredReviewProbe(raw_bundle)
    request, source = request_artifacts(support.reviewed_plan, context, support.source_bytes)
    if frozen_references is not None:
        from test_reference_pipeline import _request as reference_request

        from image_correction.contracts import CorrectionRequestV06

        extras = reference_request(schema="0.6", bundle=frozen_references)
        extras["prompt_evidence"]["original"].update(
            prompt_id="original_prompt", sha256=support.reviewed_plan.provenance.prompt_sha256
        )
        request = CorrectionRequestV06.model_validate(
            {
                **request.model_dump(),
                "schema_version": "0.6",
                "prompt_evidence": extras["prompt_evidence"],
                "reference_bundle": extras["reference_bundle"],
                "explicit_reference_ids": tuple(scope),
            }
        )
        store.put(
            "references",
            CorrectionArtifactKind.REFERENCE_BUNDLE,
            frozen_references.model_dump_json().encode(),
        )
    store.put("request", CorrectionArtifactKind.REQUEST, request.model_dump_json().encode())
    store.put("source", CorrectionArtifactKind.SOURCE_IMAGE, source)
    store.records["source"] = replace(store.records["source"], media_type="image/png")
    store.refresh_request_digest()
    registry = ReviewedExecutionRegistry(
        store, config_sha256=support.reviewed_plan.provenance.config_sha256, resolved=resolved
    )
    authority = registry.resolve_review_bundle(
        "job-1",
        actor_id="actor-1",
        expected_bundle_sha256=store.records["review"].sha256,
        audit_context=context,
    )
    authorization = ReviewedExecutionAuthorization(
        authorization_id="test-authorization",
        actor_id="actor-1",
        job_id="job-1",
        request_sha256=store.job.request_sha256,
        review_bundle_sha256=authority.review_bundle_sha256,
        config_sha256=support.reviewed_plan.provenance.config_sha256,
        service_id="sdxl",
        capability_id=support.capabilities.capability_id,
        expires_at=None if frozen_references is None else frozen_references.expires_at,
        support_request=support,
        visual_context=ReviewedVisualContext.from_reviewed_plan(
            support.reviewed_plan,
            authority=authority,
            original_prompt=PROMPT,
        ),
        audit_context=context,
        created_at=datetime.now(UTC),
    )
    return store, registry, store.bind(authorization, raw_bundle), json.loads(raw_bundle)


def _historical_review_bundle_sha256(authorization: ReviewedExecutionAuthorization) -> str:
    """Rebuild the synthetic review evidence recorded at 3289f2ef."""
    bundle = review_bundle(authorization.support_request.reviewed_plan, authorization.audit_context)
    requirements = tuple(
        item.model_copy(
            update={
                "model_atomic": None,
                "source": item.source.model_copy(
                    update={"extraction_method": ExtractionMethod.STRUCTURED, "provider_id": None}
                ),
            }
        )
        for item in bundle.ledger.requirements
    )
    ledger = bundle.ledger.model_copy(
        update={"model_coverage_complete": None, "requirements": requirements}
    )
    historical = bundle.model_copy(
        update={
            "ledger": ledger,
            "ledger_sha256": ledger.sha256,
            "reconciliation": reconcile_audit_plan(ledger, bundle.audit_plan),
        }
    )
    return hashlib.sha256(historical.model_dump_json().encode()).hexdigest()


@pytest.mark.parametrize("explicit_none", [False, True], ids=["default", "explicit-none"])
def test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields(
    explicit_none: bool,
) -> None:
    """Bind both A3 forms to the current fields and the exact pre-change fixture."""
    # The pin predates decision 282c's unset request defaults, so its policy states the
    # values it was recorded with; the wire shape under test is unchanged.
    pinned_policy = _policy().model_copy(update={"max_edit_rounds": 1, "max_reference_images": 8})
    base = _request(legacy_preservation=True)
    evidence = replace(base.evidence, policy_sha256=policy_sha256(pinned_policy))
    store, _, authorization, _ = _stored_review_probe(
        replace(base, policy=pinned_policy, evidence=evidence)
    )
    authorization = replace(authorization, created_at=datetime(2028, 1, 1, tzinfo=UTC))
    if explicit_none:
        support = replace(
            authorization.support_request, auto_references=None, auto_reference_use=None
        )
        authorization = replace(authorization, support_request=support)

    encoded = encode_reviewed_execution_authorization(authorization)
    assert decode_reviewed_execution_authorization(encoded) == authorization
    current = json.loads(encoded)
    assert current["schema_version"] == "reviewed-execution-authorization-v2"
    assert current["review_bundle_sha256"] == hashlib.sha256(store.payloads["review"]).hexdigest()
    assert "auto_references" not in current["support_request"]
    assert "auto_reference_use" not in current["support_request"]
    assert current["support_request"]["capabilities"]["reference_manifest_required"] is False
    assert current["support_request"].get("sam_max_candidates") == 32

    # cd343b60 introduced these two required support fields. Restore the older
    # input shape only for the frozen-byte check, after checking the current codec.
    del current["support_request"]["capabilities"]["reference_manifest_required"]
    del current["support_request"]["sam_max_candidates"]
    # n7gen1 merged the per-family prompt keys; the frozen bytes still spell the retired ones.
    capabilities = current["support_request"]["capabilities"]
    assert capabilities.pop("prompt_contract") is None
    capabilities["flux_prompt_contract"] = capabilities["qwen_prompt_contract"] = None
    capabilities["flux_prompt_projections"] = capabilities.pop("prompt_projections")
    current["review_bundle_sha256"] = _historical_review_bundle_sha256(authorization)
    historical = json.dumps(
        current, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    expected = (
        (Path(__file__).parents[1] / "fixtures/reviewed-authorization-v2-a3-pin.json")
        .read_bytes()
        .removesuffix(b"\n")
    )
    assert historical == expected


def test_stored_review_current_bundle_resolves_authority() -> None:
    store, registry, authorization, _ = _stored_review_probe()
    authority = registry.resolve_authority(authorization)
    assert authority.audit_plan_sha256 == canonical_plan_sha256(
        authorization.support_request.reviewed_plan.plan
    )
    assert authority.review_bundle_sha256 == store.records["review"].sha256
    assert registry.resolve_manifest(store.payloads["authorization"]) == authorization


def test_stored_edit_reference_plan_needs_its_request_binding() -> None:
    from image_correction.reference_dispatch import EditReferencePlan

    store, registry, authorization, raw = _stored_review_probe()
    plan = EditReferencePlan(
        source_sha256=raw["source_sha256"],
        ledger_sha256=raw["ledger_sha256"],
        bundle_sha256=None,
        canvas_sha256=None,
        route_id="primary",
        references=(),
    )
    raw["edit_reference_plan"] = plan.model_dump(mode="json")
    authorization = store.bind(authorization, json.dumps(raw).encode())
    with pytest.raises(ReviewedAuthorizationError, match="planning review evidence is invalid"):
        registry.resolve_authority(authorization)


def test_recorded_qwen_local_authorization_is_refused_without_remapping() -> None:
    from image_correction.verification_contracts import verification_relation

    payload = (
        (Path(__file__).parents[1] / "fixtures/reviewed-authorization-v2-qwen-local.json")
        .read_bytes()
        .removesuffix(b"\n")
    )
    raw = json.loads(payload)
    assert (
        raw["support_request"]["reviewed_plan"]["provenance"]["planner_provider_id"] == "qwen-local"
    )
    assert raw["visual_context"]["planner_provider_id"] == "qwen-local"
    # The retained historical record also predates required SAM TF32 provenance.
    # It must refuse rather than gain current fields or provider aliases implicitly.
    with pytest.raises(ReviewedAuthorizationError):
        decode_reviewed_execution_authorization(payload)
    _, registry, _, _ = _stored_review_probe()
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_manifest(payload)
    # Isolate the renamed-identity boundary using a current-schema recorded payload;
    # the only differences are the two legacy provider fields, never a runtime repair.
    current = json.loads(registry.store.payloads["authorization"])
    current["support_request"]["reviewed_plan"]["provenance"]["planner_provider_id"] = "qwen-local"
    current["visual_context"]["planner_provider_id"] = "qwen-local"
    recorded = decode_reviewed_execution_authorization(
        json.dumps(current, sort_keys=True, separators=(",", ":")).encode()
    )
    assert recorded.visual_context.planner_provider_id == "qwen-local"
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_manifest(encode_reviewed_execution_authorization(recorded))
    with pytest.raises(ValueError, match="provider identity is not allowlisted"):
        verification_relation(
            recorded.visual_context.planner_provider_id,
            recorded.visual_context.planner_model_id,
            "qwen",
            recorded.visual_context.planner_model_id,
        )


def test_stored_review_qa5_negative_plan_recomputes_hash() -> None:
    store, registry, authorization, raw = _stored_review_probe()
    raw["audit_plan"]["requirements"][0]["kind"] = "negative"
    alternate = AuditPlan.validate_payload(raw["audit_plan"], context=authorization.audit_context)
    assert canonical_plan_sha256(alternate) != raw["audit_plan_sha256"]
    authorization = store.bind(authorization, json.dumps(raw).encode())
    with pytest.raises(
        ReviewedAuthorizationError, match=r"^stored review audit plan canonical hash mismatch$"
    ):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("ledger_version", ["v1", "upgraded"])
def test_stored_review_legacy_version_never_resolves(ledger_version) -> None:
    store, registry, authorization, raw = _stored_review_probe()
    if ledger_version == "v1":
        raw["ledger"]["contract_version"] = "1"
        for key in (
            "coverage_verdict",
            "model_coverage_complete",
            "upgraded_from_version",
            "planner_payload_version",
            "reviewed_proposal_sha256",
            "clarification",
            "unbound_text_items",
            "folded_fragments",
            "edit_job",
            "language_fields",
        ):
            raw["ledger"].pop(key, None)
        for item in raw["ledger"]["requirements"]:
            for key in ("binding_evidence", "change_kind", "model_atomic"):
                item.pop(key, None)
        from image_correction.requirement_ledger import RequirementLedger

        assert RequirementLedger.model_validate(raw["ledger"]).upgraded_from_version == "1"
    else:
        raw["ledger"]["upgraded_from_version"] = "1"
        raw["ledger"]["coverage_verdict"] = "needs_review"
    authorization = store.bind(authorization, json.dumps(raw).encode())
    with pytest.raises(
        ReviewedAuthorizationError, match=r"^stored review ledger version requires needs_review$"
    ):
        registry.resolve_authority(authorization)


def test_stored_review_coverage_never_resolves() -> None:
    store, registry, authorization, raw = _stored_review_probe()
    raw["ledger"]["coverage_verdict"] = "needs_review"
    authorization = store.bind(authorization, json.dumps(raw).encode())
    with pytest.raises(
        ReviewedAuthorizationError, match=r"^stored review coverage verdict requires needs_review$"
    ):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("field", ["ledger", "audit_plan", "reconciliation", "bundle"])
def test_stored_review_nested_models_and_bundle_are_strict(field) -> None:
    store, registry, authorization, raw = _stored_review_probe()
    target = raw if field == "bundle" else raw[field]
    target["untrusted_extra"] = True
    authorization = store.bind(authorization, json.dumps(raw).encode())
    with pytest.raises(ReviewedAuthorizationError, match="planning review evidence is invalid"):
        registry.resolve_authority(authorization)


def test_stored_review_changed_plan_with_matching_declarations_is_refused() -> None:
    store, registry, authorization, raw = _stored_review_probe()
    raw["audit_plan"]["coverage_notes"] = "A different valid plan with the same requirement kinds."
    plan = AuditPlan.validate_payload(raw["audit_plan"], context=authorization.audit_context)
    replay = authorization.support_request.reviewed_plan.model_copy(
        update={
            "plan": plan,
            "provenance": authorization.support_request.reviewed_plan.provenance.model_copy(
                update={"plan_sha256": canonical_plan_sha256(plan)}
            ),
        }
    )
    valid_bundle = review_bundle(replay)
    authorization = store.bind(authorization, valid_bundle.model_dump_json().encode())
    with pytest.raises(ReviewedAuthorizationError, match="authorization support binding changed"):
        registry.resolve_authority(authorization)


def test_matching_stored_plan_and_ledger_with_untyped_negative_are_refused() -> None:
    store, registry, authorization, raw = _stored_review_probe()
    raw["audit_plan"]["requirements"][0]["kind"] = "negative"
    raw["ledger"]["requirements"][0]["kind"] = "negative"
    plan = AuditPlan.validate_payload(raw["audit_plan"], context=authorization.audit_context)
    raw["audit_plan_sha256"] = canonical_plan_sha256(plan)
    raw["ledger_sha256"] = RequirementLedger.model_validate(raw["ledger"]).sha256
    authorization = store.bind(authorization, json.dumps(raw).encode())
    with pytest.raises(ReviewedAuthorizationError, match="stored review coverage verdict requires"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("change", ["ledger_hash", "ledger_kind", "reconciliation"])
def test_stored_review_gate_integrity_is_revalidated(change) -> None:
    store, registry, authorization, raw = _stored_review_probe()
    if change == "ledger_hash":
        raw["ledger_sha256"] = "0" * 64
    elif change == "ledger_kind":
        raw["ledger"]["requirements"][0]["kind"] = "negative"
        raw["ledger_sha256"] = RequirementLedger.model_validate(raw["ledger"]).sha256
    else:
        raw["reconciliation"]["reason_codes"] = ["forged_but_well_typed"]
    authorization = store.bind(authorization, json.dumps(raw).encode())
    refusal = (
        "stored review coverage verdict requires needs_review"
        if change == "ledger_kind"
        else "planning review evidence is invalid"
    )
    with pytest.raises(ReviewedAuthorizationError, match=refusal):
        registry.resolve_authority(authorization)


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
        Path(__file__).resolve().parents[2],
        project_tmp / "authorization.sqlite3",
        project_tmp / "authorization-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=60,
        ),
    )
    support = _request()
    provenance = support.reviewed_plan.provenance
    stored_request, source_bytes = request_artifacts(support.reviewed_plan, review_context())
    request_bytes = stored_request.model_dump_json().encode()
    request_sha256 = request_digest(request_bytes, source_bytes)
    job, _ = store.create_job(
        "job-1",
        actor_id="actor-1",
        idempotency_key="submit-job-1",
        request_sha256=request_sha256,
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    review_payload = review_bundle(support.reviewed_plan).model_dump_json().encode()
    store.add_artifact("job-1", CorrectionArtifactKind.REQUEST, "application/json", request_bytes)
    store.add_artifact("job-1", CorrectionArtifactKind.SOURCE_IMAGE, "image/png", source_bytes)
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
    clock = [datetime(2028, 1, 1, tzinfo=UTC)]
    registry = ReviewedExecutionRegistry(
        store,
        config_sha256=provenance.config_sha256,
        now=lambda: clock[0],
    )

    authority = registry.resolve_review_bundle(
        job.job_id,
        actor_id="actor-1",
        expected_bundle_sha256=review.sha256,
        audit_context=review_context(),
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
            authority=authority,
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

    encoded = encode_reviewed_execution_authorization(authorization)
    assert decode_reviewed_execution_authorization(encoded) == authorization
    assert json.loads(encoded)["schema_version"] == "reviewed-execution-authorization-v2"
    legacy = json.loads(encoded)
    legacy["schema_version"] = "reviewed-execution-authorization-v1"
    legacy.pop("upgraded_from_version")
    legacy["visual_context"].pop("requirement_kinds")
    legacy["visual_context"].pop("reviewed_requirement_kinds")
    upgraded = decode_reviewed_execution_authorization(json.dumps(legacy).encode())
    assert upgraded.upgraded_from_version == "1"
    assert (
        upgraded.visual_context.requirement_kinds == authorization.visual_context.requirement_kinds
    )
    with pytest.raises(ReviewedAuthorizationError, match="invalid"):
        decode_reviewed_execution_authorization(
            json.dumps({**legacy, "schema_version": "reviewed-execution-authorization-v3"}).encode()
        )
    tampered_context = authorization.visual_context.model_dump(mode="json")
    tampered_context["requirement_kinds"][0][1] = "negative"
    with pytest.raises(ValueError, match="differ from reviewed plan"):
        ReviewedVisualContext.model_validate(
            tampered_context, context=(support.reviewed_plan, authority)
        )
    tampered_manifest = json.loads(encoded)
    tampered_manifest["visual_context"]["requirement_kinds"][0][1] = "negative"
    tampered_manifest["visual_context"]["reviewed_requirement_kinds"][0][1] = "negative"
    with pytest.raises(ReviewedAuthorizationError, match="invalid"):
        decode_reviewed_execution_authorization(json.dumps(tampered_manifest).encode())
    relabelled = json.loads(encoded)
    relabelled["schema_version"] = "reviewed-execution-authorization-v1"
    relabelled.pop("upgraded_from_version")
    with pytest.raises(ReviewedAuthorizationError, match="invalid"):
        decode_reviewed_execution_authorization(json.dumps(relabelled).encode())
    relabelled["visual_context"].pop("reviewed_requirement_kinds")
    relabelled["visual_context"]["requirement_kinds"][0][1] = "negative"
    with pytest.raises(ReviewedAuthorizationError, match="invalid"):
        decode_reviewed_execution_authorization(json.dumps(relabelled).encode())
    with pytest.raises(ReviewedAuthorizationError, match="requirement kinds"):
        registry.register(
            replace(
                authorization,
                visual_context=authorization.visual_context.model_copy(
                    update={
                        "requirement_kinds": (
                            ("q1", "negative"),
                            *authorization.visual_context.requirement_kinds[1:],
                        )
                    }
                ),
            ),
            idempotency_key="register-kind-tamper",
            destination_references=replace(
                bind_schema_05_request(request),
                expires_at=authorization.expires_at,
            ),
        )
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
    assert registry.resolve_manifest(encoded) == authorization
    resolved_authority = registry.resolve_authority(authorization)
    assert resolved_authority.review_bundle_sha256 == review.sha256
    assert resolved_authority.audit_plan_sha256 == provenance.plan_sha256
    assert (
        ReviewedVisualContext.model_validate(
            authorization.visual_context.model_dump(mode="python"),
            context=(support.reviewed_plan, resolved_authority),
        )
        == authorization.visual_context
    )
    with pytest.raises(ValueError, match="registry-resolved"):
        ReviewedVisualContext.model_validate(
            authorization.visual_context.model_dump(mode="python"),
            context=(support.reviewed_plan, decode_reviewed_execution_authorization(encoded)),
        )

    # QA4: the alternate manifest is internally valid but was never reviewed here.
    from image_correction.audit_plan import AuditPlan
    from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256

    changed_plan = support.reviewed_plan.plan.model_dump(mode="json")
    changed_plan["requirements"][0]["kind"] = "negative"
    alternate_plan = AuditPlan.validate_payload(changed_plan, context=authorization.audit_context)
    alternate = ReviewedPlanReplay(
        plan=alternate_plan,
        provenance=provenance.model_copy(
            update={"plan_sha256": canonical_plan_sha256(alternate_plan)}
        ),
    )
    alternate_kinds = tuple((item.id, item.kind) for item in alternate_plan.requirements)
    forged = replace(
        authorization,
        support_request=replace(support, reviewed_plan=alternate),
        visual_context=authorization.visual_context.model_copy(
            update={
                "plan_sha256": alternate.provenance.plan_sha256,
                "requirement_kinds": alternate_kinds,
                "reviewed_requirement_kinds": alternate_kinds,
            }
        ),
    )
    forged_bytes = encode_reviewed_execution_authorization(forged)
    assert decode_reviewed_execution_authorization(forged_bytes) == forged
    with pytest.raises(ReviewedAuthorizationError, match="differs from registry"):
        registry.resolve_manifest(forged_bytes)

    # A test-owned indexed, hash-valid payload must still revalidate its review.
    forged = replace(forged, authorization_id="forged-authorization", service_id="forged-route")
    forged_bytes = encode_reviewed_execution_authorization(forged)
    forged_artifact, _ = store.add_artifact(
        job.job_id, CorrectionArtifactKind.REVIEWED_AUTHORIZATION, "application/json", forged_bytes
    )
    store.register_authorization(
        replace(
            record,
            authorization_id=forged.authorization_id,
            service_id=forged.service_id,
            payload_artifact_id=forged_artifact.artifact_id,
            etag=hashlib.sha256(
                b"reviewed-authorization-v2\0" + hashlib.sha256(forged_bytes).digest()
            ).hexdigest(),
        ),
        idempotency_key="test-owned-forged-index",
    )
    with pytest.raises(ReviewedAuthorizationError, match="support binding changed"):
        registry.resolve_manifest(forged_bytes)
    with pytest.raises(ReviewedAuthorizationError, match="support binding changed"):
        registry.resolve(forged.authorization_id, actor_id="actor-1")
    with pytest.raises(ReviewedAuthorizationError, match="another actor"):
        registry.resolve(record.authorization_id, actor_id="actor-2")
    stale = ReviewedExecutionRegistry(store, config_sha256="e" * 64)
    with pytest.raises(ReviewedAuthorizationError, match="configuration"):
        stale.resolve(record.authorization_id, actor_id="actor-1")
    clock[0] = datetime(2030, 1, 1, tzinfo=UTC)
    with pytest.raises(ReviewedAuthorizationError, match="expired"):
        registry.resolve(record.authorization_id, actor_id="actor-1")


# Exhaustive root-field cases; the inventory assertion fails if a contract grows.
_INDEX_MUTATIONS = {
    "authorization_id": "changed-authorization",
    "job_id": "changed-job",
    "actor_id": "changed-actor",
    "service_id": "changed-service",
    "capability_id": "changed-capability",
    "request_sha256": "0" * 64,
    "review_bundle_sha256": "0" * 64,
    "config_sha256": "0" * 64,
    "payload_artifact_id": "review",
    "etag": "0" * 64,
    "expires_at": datetime(2099, 1, 1, tzinfo=UTC),
    "created_at": datetime(2020, 1, 1, tzinfo=UTC),
}
_PAYLOAD_MUTATIONS = {
    "schema_version": "bogus",
    "authorization_id": "x" * 129,
    "job_id": 7,
    "actor_id": False,
    "service_id": "invalid/route",
    "capability_id": "",
    "request_sha256": "A" * 64,
    "review_bundle_sha256": "0" * 63,
    "config_sha256": 0,
    "expires_at": "2099-01-01T00:00:00",
    "created_at": "2026-01-01T00:00:00",
    "support_request": [],
    "visual_context": [],
    "audit_context": [],
    "upgraded_from_version": "bogus",
}


def _replace_probe_payload(store, raw):
    payload = json.dumps(raw).encode()
    store.put("authorization", CorrectionArtifactKind.REVIEWED_AUTHORIZATION, payload)
    store.authorization = replace(
        store.authorization,
        etag=hashlib.sha256(
            b"reviewed-authorization-v2\0" + hashlib.sha256(payload).digest()
        ).hexdigest(),
    )
    return payload


def test_authorization_field_inventory_is_exhaustive():
    from dataclasses import fields

    from image_correction import reviewed_authorizations as module
    from image_correction.support_assembly import ReferenceImageEvidence, SupportAssemblyEvidence

    assert set(_INDEX_MUTATIONS) == {field.name for field in fields(CorrectionAuthorizationRecord)}
    assert set(_PAYLOAD_MUTATIONS) == {
        field.name for field in fields(ReviewedExecutionAuthorization)
    } | {"schema_version"}
    assert set(module._AuthorizationWire.model_fields) == set(_PAYLOAD_MUTATIONS)
    for wire, record in (
        (module._SupportWire, type(_request())),
        (module._EvidenceWire, SupportAssemblyEvidence),
        (module._ReferenceImageWire, ReferenceImageEvidence),
    ):
        assert set(wire.model_fields) == {field.name for field in fields(record)}


@pytest.mark.parametrize("field", _INDEX_MUTATIONS)
def test_each_authorization_index_field_mutation_is_refused(field):
    store, registry, authorization, _ = _stored_review_probe()
    assert registry.resolve_authority(authorization)
    original = store.authorization
    store.authorization = replace(original, **{field: _INDEX_MUTATIONS[field]})
    # Query the mutated key/owner so lookup filtering cannot hide a corrupt record.
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve(
            store.authorization.authorization_id, actor_id=store.authorization.actor_id
        )


@pytest.mark.parametrize("field", _PAYLOAD_MUTATIONS)
def test_each_authorization_payload_field_mutation_is_refused(field):
    store, registry, authorization, _ = _stored_review_probe()
    raw = json.loads(store.payloads["authorization"])
    raw[field] = _PAYLOAD_MUTATIONS[field]
    _replace_probe_payload(store, raw)
    # Artifact digest and ETag follow the mutant, so neither hides a decoder defect.
    with pytest.raises(ReviewedAuthorizationError, match=r"^authorization payload is invalid$"):
        registry.resolve_authority(authorization)


def test_qa6_index_etag_only_probe_is_refused():
    store, registry, authorization, _ = _stored_review_probe()
    store.authorization = replace(store.authorization, etag="0" * 64)
    with pytest.raises(ReviewedAuthorizationError, match="index and payload do not match"):
        registry.resolve_authority(authorization)


def test_qa6_index_created_at_only_probe_is_refused():
    store, registry, authorization, _ = _stored_review_probe()
    store.authorization = replace(
        store.authorization, created_at=store.authorization.created_at + timedelta(days=1)
    )
    with pytest.raises(ReviewedAuthorizationError, match="index and payload do not match"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("kind", ["visible", "host"])
def test_r3_stored_addition_without_attested_placement_authority_is_refused(kind):
    """R3 S1: an ADD authorization on EXISTING or HOST_SUBREGION support never loads.

    The registry rechecks it on every load, so bytes stored before R3 (or forged with
    matching digests) refuse instead of being silently upgraded; the same plan with a
    non-ADD operation still resolves.
    """

    from test_support_assembly import SamExecutor, _approved, _mask, with_operation

    from image_correction.reviewed_placement import authorization_requires_final_count

    executor = SamExecutor((_mask((0, 0, 8, 8)),))
    control_support = _approved(_request(kind), executor)
    store, registry, authorization, _ = _stored_review_probe(control_support)
    assert registry.resolve_authority(authorization)
    assert authorization_requires_final_count(store.payloads["authorization"]) is False
    addition = with_operation(control_support, "add")
    store, registry, authorization, _ = _stored_review_probe(addition)
    assert authorization_requires_final_count(store.payloads["authorization"]) is True
    with pytest.raises(
        ReviewedAuthorizationError, match="addition requires attested placement authority"
    ):
        registry.resolve_authority(authorization)
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_manifest(store.payloads["authorization"])


def test_qa6_bogus_upgrade_marker_probe_is_refused():
    store, registry, authorization, _ = _stored_review_probe()
    raw = json.loads(store.payloads["authorization"])
    raw["upgraded_from_version"] = "bogus"
    payload = _replace_probe_payload(store, raw)
    # Include QA6's bare decoder and real resolver probes independently.
    with pytest.raises(ReviewedAuthorizationError, match="payload is invalid"):
        decode_reviewed_execution_authorization(payload)
    with pytest.raises(ReviewedAuthorizationError, match="payload is invalid"):
        registry.resolve_authority(replace(authorization, upgraded_from_version="bogus"))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("unknown",), True),
        (("created_at",), 0),
        (("created_at",), "not-a-date"),
        (("created_at",), "10000-01-01T00:00:00Z"),
        (("expires_at",), False),
        (("expires_at",), "1900-01-01T00:00:00Z"),
        (("upgraded_from_version",), 1),
        (("support_request", "unknown"), True),
        (("support_request", "source_bytes"), "not-a-byte-marker"),
        (("support_request", "source_bytes", "$correction_bytes_v1"), "%%%"),
        (("support_request", "max_image_pixels"), "64"),
        (("support_request", "sam_timeout_seconds"), "2"),
        (("support_request", "job_id"), "x" * 129),
        (("support_request", "reviewed_plan", "unknown"), True),
        (("support_request", "reviewed_plan", "provenance", "evidence_source"), "bogus"),
        (("support_request", "reviewed_plan", "provenance", "reviewed"), 1),
        (("support_request", "reviewed_plan", "provenance", "source_sha256"), "A" * 64),
        (("support_request", "reviewed_plan", "plan", "requirements", 0, "kind"), "bogus"),
        (("support_request", "capabilities", "unknown"), True),
        (("support_request", "evidence", "unknown"), True),
        (("support_request", "evidence", "reviewed"), "true"),
        (("support_request", "evidence", "protected_masks"), {}),
        (("audit_context", "unknown"), True),
        (("audit_context", "original_prompt"), "Fix item plus an unreviewed addition"),
        (("audit_context", "reference_ids"), {}),
        (("audit_context", "policy", "unknown"), True),
        (("visual_context", "unknown"), True),
        (("visual_context", "reviewed"), 1),
        (("visual_context", "requirement_kinds"), {}),
    ],
)
def test_authorization_nested_wire_validation_is_strict(path, value):
    store, registry, authorization, _ = _stored_review_probe()
    raw = json.loads(store.payloads["authorization"])
    target = raw
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    _replace_probe_payload(store, raw)
    with pytest.raises(ReviewedAuthorizationError, match="payload is invalid"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("field", ["upgraded_from_version", "created_at", "request_sha256"])
def test_encoder_uses_the_same_strict_wire_validation(field):
    _, _, authorization, _ = _stored_review_probe()
    value = {
        "upgraded_from_version": "bogus",
        "created_at": datetime(2026, 1, 1),
        "request_sha256": "A" * 64,
    }[field]
    with pytest.raises(ReviewedAuthorizationError, match="payload is invalid"):
        encode_reviewed_execution_authorization(replace(authorization, **{field: value}))


@pytest.mark.parametrize("marker", [None, "1", "absent"])
def test_valid_upgrade_marker_and_timezone_offset_resolve(marker):
    store, registry, authorization, _ = _stored_review_probe()
    original_authority = registry.resolve_authority(authorization)
    raw = json.loads(store.payloads["authorization"])
    from datetime import timezone

    raw["created_at"] = authorization.created_at.astimezone(
        timezone(timedelta(hours=7))
    ).isoformat()
    if marker == "absent":
        raw.pop("upgraded_from_version")
    else:
        raw["upgraded_from_version"] = marker
    payload = _replace_probe_payload(store, raw)
    parsed = decode_reviewed_execution_authorization(payload)
    authority = registry.resolve_authority(parsed)
    for field in type(authority).__slots__:
        assert getattr(authority, field) == getattr(original_authority, field)
    assert (
        authority.audit_plan_sha256
        == authorization.support_request.reviewed_plan.provenance.plan_sha256
    )
    assert parsed.created_at == authorization.created_at
    assert parsed.upgraded_from_version == ("1" if marker == "1" else None)


@pytest.mark.parametrize("field", _INDEX_MUTATIONS)
def test_each_index_field_rejects_invalid_type(field):
    store, registry, _, _ = _stored_review_probe()
    store.authorization = replace(store.authorization, **{field: False})
    with pytest.raises(ReviewedAuthorizationError, match="index is invalid"):
        registry.resolve(
            store.authorization.authorization_id, actor_id=store.authorization.actor_id
        )


@pytest.mark.parametrize("field", ["job_id", "kind", "size_bytes"])
def test_authorization_artifact_metadata_is_verified(field):
    store, registry, authorization, _ = _stored_review_probe()
    store.records["authorization"] = replace(
        store.records["authorization"],
        **{
            field: {
                "job_id": "other-job",
                "kind": CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
                "size_bytes": 0,
            }[field]
        },
    )
    with pytest.raises(ReviewedAuthorizationError, match="artifact binding changed"):
        registry.resolve_authority(authorization)


def test_v1_exact_byte_etag_and_version_specific_fields():
    store, registry, authorization, _ = _stored_review_probe()
    raw = json.loads(store.payloads["authorization"])
    raw["schema_version"] = "reviewed-execution-authorization-v1"
    raw.pop("upgraded_from_version")
    raw["visual_context"].pop("reviewed_requirement_kinds")
    payload = _replace_probe_payload(store, raw)
    upgraded = decode_reviewed_execution_authorization(payload)
    store.authorization = replace(
        store.authorization,
        etag=hashlib.sha256(
            b"reviewed-authorization-v1\0" + hashlib.sha256(payload).digest()
        ).hexdigest(),
    )
    assert registry.resolve_authority(upgraded).audit_plan_sha256 == (
        authorization.support_request.reviewed_plan.provenance.plan_sha256
    )
    raw["upgraded_from_version"] = None
    with pytest.raises(ReviewedAuthorizationError, match="payload is invalid"):
        decode_reviewed_execution_authorization(json.dumps(raw).encode())


@pytest.mark.parametrize(
    "failure", ["revoked", "expired", "wrong_registry", "wrong_authorization", "forged", "reused"]
)
def test_prepared_dispatch_admission_is_live_and_exact(monkeypatch, failure):
    from image_correction.reviewed_authorizations import DestinationDispatchAdmission

    store, registry, authorization, _ = _stored_review_probe()
    raw = store.payloads["request"]
    request = CorrectionRequest.model_validate_json(raw)
    references = bind_schema_05_request(request)
    token = registry.prepare_destination_dispatch(authorization, destination_references=references)
    # Final admission must never revisit any durable reader.
    monkeypatch.setattr(
        registry, "validate_destination_now", lambda *a, **k: pytest.fail("late durable read")
    )
    monkeypatch.setattr(store, "get_job", lambda *a: pytest.fail("late store read"))
    target = registry
    selected = authorization
    if failure == "revoked":
        registry.revoke_destination_dispatch(authorization.authorization_id)
    elif failure == "expired":
        # Expiry participates in the token binding even without a reference bundle.
        selected = replace(authorization, expires_at=datetime.now(UTC) - timedelta(seconds=1))
        registry._dispatch_admissions[token] = selected
    elif failure == "wrong_registry":
        target = ReviewedExecutionRegistry(store, config_sha256=authorization.config_sha256)
    elif failure == "wrong_authorization":
        selected = replace(authorization, authorization_id="other")
    elif failure == "forged":
        token = DestinationDispatchAdmission()
    else:
        registry.admit_destination_dispatch(token, selected)
    with pytest.raises(ReviewedAuthorizationError):
        target.admit_destination_dispatch(token, selected)


@pytest.mark.parametrize("seconds_after_expiry", [-1, 0, 1])
def test_prepared_dispatch_expiry_boundary_at_final_admission(monkeypatch, seconds_after_expiry):
    """Preparation succeeds before expiry; equality at final admission refuses."""
    store, registry, authorization, _ = _stored_review_probe()
    expiry = authorization.created_at + timedelta(minutes=1)
    authorization = store.bind(replace(authorization, expires_at=expiry), store.payloads["review"])
    request = CorrectionRequest.model_validate_json(store.payloads["request"])
    references = replace(bind_schema_05_request(request), expires_at=expiry)
    monkeypatch.setattr(registry, "_now", lambda: expiry - timedelta(seconds=1))
    token = registry.prepare_destination_dispatch(authorization, destination_references=references)
    monkeypatch.setattr(registry, "_now", lambda: expiry + timedelta(seconds=seconds_after_expiry))
    monkeypatch.setattr(
        registry, "validate_destination_now", lambda *a, **k: pytest.fail("late durable read")
    )
    monkeypatch.setattr(store, "get_job", lambda *a: pytest.fail("late store read"))
    if seconds_after_expiry < 0:
        registry.admit_destination_dispatch(token, authorization)
    else:
        with pytest.raises(ReviewedAuthorizationError, match="admission refused"):
            registry.admit_destination_dispatch(token, authorization)
    assert token not in registry._dispatch_admissions


def test_revocation_during_preparation_refuses_new_token(monkeypatch):
    _, registry, authorization, _ = _stored_review_probe()
    original = registry.validate_destination_now

    def validate(*args, **kwargs):
        original(*args, **kwargs)
        registry.revoke_destination_dispatch(authorization.authorization_id)

    monkeypatch.setattr(registry, "validate_destination_now", validate)
    request, _ = request_artifacts(
        authorization.support_request.reviewed_plan, authorization.audit_context
    )
    with pytest.raises(ReviewedAuthorizationError, match="revoked"):
        registry.prepare_destination_dispatch(
            authorization, destination_references=bind_schema_05_request(request)
        )


def test_cancelled_preparation_token_is_not_retained():
    import gc
    import pickle
    import weakref

    _, registry, authorization, _ = _stored_review_probe()
    request, _ = request_artifacts(
        authorization.support_request.reviewed_plan, authorization.audit_context
    )
    token = registry.prepare_destination_dispatch(
        authorization, destination_references=bind_schema_05_request(request)
    )
    with pytest.raises(TypeError, match="serialized"):
        pickle.dumps(token)
    reference = weakref.ref(token)
    del token
    gc.collect()
    assert reference() is None
    assert not registry._dispatch_admissions


@pytest.mark.parametrize("policy", ["refuse_ambiguous", "select_eligible"])
def test_t19_count_removal_tie_break_policy_codec_round_trip_and_refusal(policy):
    _, _, authorization, _ = _stored_review_probe()
    baseline = encode_reviewed_execution_authorization(authorization)
    assert b"count_removal_tie_break_policy" not in baseline
    updated = replace(
        authorization,
        support_request=replace(
            authorization.support_request, count_removal_tie_break_policy=policy
        ),
    )
    encoded = encode_reviewed_execution_authorization(updated)
    assert encoded != baseline and b"count_removal_tie_break_policy" in encoded
    restored = decode_reviewed_execution_authorization(encoded)
    assert restored.support_request.count_removal_tie_break_policy == policy
    raw = json.loads(encoded)
    raw["support_request"]["count_removal_tie_break_policy"] = "bogus"
    with pytest.raises(ReviewedAuthorizationError, match="payload is invalid"):
        decode_reviewed_execution_authorization(json.dumps(raw).encode())
