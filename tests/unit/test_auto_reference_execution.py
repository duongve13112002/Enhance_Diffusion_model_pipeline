"""R3-A3 route-attempt seam: stored material, allocation into support, and support assembly.

The job store is a real project-local ``CorrectionJobStore`` under the pytest basetemp,
filled with test-owned artifacts by the existing registry fixture pattern. ADD uses a
published F4 proposal and complete test-owned source attestation, resolved by the real
registry. The bundle is a real R3-A2 bundle over labelled records. Route settings use
a structural double; placement validation uses the validated profile. No network,
model or GPU is used.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext, EditOperationKind
from image_correction.auto_reference_artifacts import (
    StoredReply,
    store_replies,
    verify_stored_replies,
)
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_VERSION,
    AutoKeywordOutcome,
    AutoReferenceEvidence,
    cap_reasons_for,
)
from image_correction.auto_reference_execution import (
    finalize_auto_reference_result,
    prepare_auto_reference_support,
)
from image_correction.auto_reference_synthesis import instruction_for
from image_correction.auto_references import (
    AutoReferenceIntegrityError,
    editor_reference_image_id,
)
from image_correction.contracts import CorrectionRequest
from image_correction.correction_jobs import (
    AutoReferenceRevokedError,
    CorrectionArtifactKind,
    CorrectionJobStore,
    CorrectionStoreLimits,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import ReferenceSupport
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.reviewed_authorizations import (
    _REGISTRY_RESOLUTION_KEY,
    RegistryResolvedReview,
    ReviewedAuthorizationError,
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
    _authorization_index,
    _encode_authorization,
    runtime_config_sha256,
)
from image_correction.support_assembly import (
    ReferenceImageEvidence,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from image_correction.visual_composition import ReviewedVisualContext
from tests.registry_authority_fixtures import (
    request_artifacts as untyped_request_artifacts,
)
from tests.registry_authority_fixtures import (
    request_digest as untyped_request_digest,
)
from tests.registry_authority_fixtures import (
    review_bundle,
)
from tests.registry_authority_fixtures import (
    review_context as untyped_review_context,
)
from tests.support.model_text import fixture_plan_reading
from tests.unit.auto_reference_doubles import (
    NOW,
    BuiltBundle,
    Ref,
    ScriptedJudge,
    build_bundle,
    png,
)
from tests.unit.auto_reference_placement_fixture import addition_fixture, attested_addition_store
from tests.unit.test_auto_reference_stage import _references
from tests.unit.test_auto_references import _passed

# Module level on purpose: this module defines @given tests, and importing it inside a
# running @given body (property tests reach _support) fails Hypothesis' nested_given check.
from tests.unit.test_reviewed_placement_authority import fixture_authority
from tests.unit.test_support_assembly import _capabilities, _request

# The shared registry fixture predates strict test typing. These explicit signatures
# describe its existing test-only input/output contracts without changing the fixture.
review_context = cast(Callable[[], AuditPlanValidationContext], untyped_review_context)
request_artifacts = cast(
    Callable[
        [ReviewedPlanReplay, AuditPlanValidationContext, bytes], tuple[CorrectionRequest, bytes]
    ],
    untyped_request_artifacts,
)
request_digest = cast(Callable[[bytes, bytes], str], untyped_request_digest)


def _support(operation: EditOperationKind = EditOperationKind.ADD) -> SupportAssemblyRequest:
    if operation is EditOperationKind.ADD:
        value, _ = addition_fixture()
        proposal = value.proposal
        request = proposal.child_request
        context = AuditPlanValidationContext(
            original_prompt=request.original_prompt, policy=request.policy
        )
        authority = fixture_authority(
            proposal.plan_payload,
            context=context,
            edit_ids=frozenset(e["id"] for e in proposal.plan_payload["edits"]),
            region_ids=frozenset(r["id"] for r in proposal.plan_payload["regions"]),
        )
        plan = AuditPlan.validate_payload(
            proposal.plan_payload, context=context, placement_authority=authority
        )
        base = _request(
            kind="placement", capabilities=_capabilities(references=ReferenceSupport.MULTIPLE)
        )
        replay = ReviewedPlanReplay(
            plan=plan,
            provenance=base.reviewed_plan.provenance.model_copy(
                update={
                    "plan_sha256": proposal.plan_sha256,
                    "config_sha256": proposal.config_sha256,
                    "prompt_sha256": proposal.ledger.original_prompt_sha256,
                    "source_sha256": request.source_sha256,
                }
            ),
        )
        from image_correction.reviewed_placement import placement_support_masks
        from image_correction.support_assembly import policy_sha256

        assert base.evidence is not None
        support = replace(
            base,
            reviewed_plan=replay,
            policy=request.policy,
            source_bytes=value.source_bytes,
            source_image_id=request.source_image_id,
            max_image_pixels=proposal.max_image_pixels,
            expected_sam_provenance=proposal.expected_sam_provenance,
            evidence=replace(
                base.evidence,
                plan_sha256=proposal.plan_sha256,
                config_sha256=proposal.config_sha256,
                source_sha256=request.source_sha256,
                policy_sha256=policy_sha256(request.policy),
                source_image_id=request.source_image_id,
                approved_placement_region_ids=frozenset(r.id for r in plan.regions),
                protected_masks=placement_support_masks(proposal),
            ),
        )
        return support
    # An ADD edit on the ENTITY "hat" (q1) at an approved placement footprint.
    support = _request(
        kind="placement" if operation is EditOperationKind.ADD else "visible",
        reference_subject="hat",
        capabilities=_capabilities(references=ReferenceSupport.MULTIPLE),
    )
    payload = support.reviewed_plan.plan.model_dump(mode="json")
    payload["edits"][0]["operation"] = operation.value
    payload["edits"][0]["change_instruction"] = (
        "Remove the hat."
        if operation is EditOperationKind.REMOVE
        else instruction_for(operation, "hat")
    )
    payload["edits"][0]["preserve_content"] = [
        "all image content that the change instruction does not name"
    ]
    payload["regions"][0]["purpose"] = (
        "Future footprint for the added hat, in the center of the image."
        if operation is EditOperationKind.ADD
        else "Visible hat selected for the edit."
    )
    context = review_context().model_copy(update={"policy": support.policy})
    plan = AuditPlan.validate_payload(payload, context=context)
    digest = canonical_plan_sha256(plan)
    reviewed = ReviewedPlanReplay(
        plan=plan,
        provenance=support.reviewed_plan.provenance.model_copy(
            update={
                "plan_sha256": digest,
                "config_sha256": runtime_config_sha256(addition_fixture()[1]),
            }
        ),
    )
    assert support.evidence is not None
    return replace(
        support,
        reviewed_plan=reviewed,
        evidence=replace(
            support.evidence,
            plan_sha256=digest,
            config_sha256=reviewed.provenance.config_sha256,
        ),
    )


class Stored:
    """One job with a stored review bundle, automatic evidence, bundle and blobs."""

    def __init__(
        self,
        root: Path,
        support: SupportAssemblyRequest,
        *,
        refs: tuple[Ref, ...] = (Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)),
        per_keyword: int = 2,
        verdict: str = "absent",
        store_artifacts: bool = True,
        forge: Callable[[AutoReferenceEvidence], AutoReferenceEvidence] | None = None,
        authorization_expires_at: datetime | None = None,
        # The generation whose picture this job corrects: it froze the bundle under its own id.
        correction_of: str | None = None,
    ) -> None:
        job_id = "job-1" if correction_of is None else f"{correction_of}-correction"
        plan = support.reviewed_plan
        addition = plan.plan.edits[0].operation is EditOperationKind.ADD
        context = review_context().model_copy(
            update={
                "policy": support.policy,
                "original_prompt": addition_fixture()[0].proposal.child_request.original_prompt
                if addition
                else review_context().original_prompt,
            }
        )
        request, source = request_artifacts(plan, context, support.source_bytes, request_id=job_id)
        if addition:
            request = addition_fixture()[0].proposal.child_request
        review = review_bundle(plan, context).model_copy(update={"request_id": job_id})
        if addition:
            review = review.model_copy(update={"source_image_id": support.source_image_id})
        self.built: BuiltBundle = build_bundle(
            [("q1", "hat", list(refs))],
            job_id=job_id if correction_of is None else correction_of,
            ledger_sha256=review.ledger.sha256,
            per_keyword=per_keyword,
        )
        if correction_of is not None:
            request = request.model_copy(
                update={
                    "upstream_metadata": {
                        "generation_job_id": correction_of,
                        "bundle_id": self.built.bundle.bundle_id,
                        "bundle_sha256": self.built.bundle.bundle_sha256,
                    }
                }
            )
        outcomes = (
            AutoKeywordOutcome(
                keyword_id="K1",
                requirement_id="q1",
                query="hat",
                resolution="matched",
                audit_verdict=verdict,  # type: ignore[arg-type]
                reference_consistency="consistent",
                decision="reference_edit",
                decision_reason="covered_edit",
                edit_ids=(plan.plan.edits[0].id,),
            ),
        )
        content = (
            '{"verdicts":[{"keyword_id":"K1","reference_consistency":"consistent",'
            '"verdict":"absent"}]}'
        )
        self.reply = StoredReply(
            stage="reference_audit",
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
        )
        bundle = self.built.bundle
        self.evidence = AutoReferenceEvidence(
            schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
            trigger="on_vlm_mismatch",
            ledger_sha256=review.ledger.sha256,
            destination="local",
            bundle_id=bundle.bundle_id,
            bundle_sha256=bundle.bundle_sha256,
            threshold_set_digest=bundle.threshold_set_digest,
            request_sha256=bundle.request_sha256,
            keywords=outcomes,
            excluded=(),
            audit_calls=1,
            audit_template_sha256="a" * 64,
            audit_response_sha256s=(self.reply.sha256,),
            cap_reasons=cap_reasons_for(outcomes, retrieval_failure=None),
            model_text_reading=fixture_plan_reading(
                plan.plan,
                (
                    {plan.plan.edits[0].id: ["q1"]}
                    if plan.plan.edits[0].operation is not EditOperationKind.REMOVE
                    else {}
                ),
                original=context.original_prompt,
                roster=(
                    request.source_sha256,
                    *(hashlib.sha256(value).hexdigest() for value in self.built.blobs.values()),
                ),
                resolved=addition_fixture()[1],
                allow_cloud=context.policy.allow_cloud,
            ),
        )
        if forge is not None:
            self.evidence = forge(self.evidence)
        review = review.model_copy(update={"auto_references": self.evidence})
        root.mkdir(parents=True, exist_ok=True)
        directory = root / "store"
        placement_store, placement_resolved = (
            attested_addition_store(root) if addition else (None, addition_fixture()[1])
        )
        self.store = placement_store or CorrectionJobStore(
            root,
            directory / "store.sqlite3",
            directory / "artifacts",
            CorrectionStoreLimits(
                busy_timeout_ms=500,
                handoff_max_attempts=3,
                handoff_retry_backoff_seconds=0.05,
                max_transaction_records=3,
                max_recovery_jobs=10,
                retention_seconds=60,
            ),
        )
        request_bytes = request.model_dump_json().encode()
        if placement_store is None:
            self.store.create_job(
                job_id,
                actor_id="reviewer",
                idempotency_key="submit",
                request_sha256=request_digest(request_bytes, source),
                deadline_at=datetime.now(UTC) + timedelta(minutes=5),
            )
        add = self.store.add_artifact
        add(job_id, CorrectionArtifactKind.REQUEST, "application/json", request_bytes)
        add(job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", source)
        if store_artifacts:
            store_replies(self.store, job_id, (self.reply,))
            add(
                job_id,
                CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE,
                "application/json",
                self.built.bundle_bytes,
            )
            for blob_id in sorted(self.built.blobs):
                add(
                    job_id,
                    CorrectionArtifactKind.AUTO_REFERENCE_IMAGE,
                    "image/png",
                    self.built.blobs[blob_id],
                )
        record, _ = add(
            job_id,
            CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            "application/json",
            review.model_dump_json().encode(),
        )
        self.registry = ReviewedExecutionRegistry(
            self.store,
            config_sha256=plan.provenance.config_sha256,
            now=lambda: NOW,
            reference_settings=_references() if placement_resolved is None else None,
            resolved=placement_resolved,
        )
        self.placement_authority = self.registry.resolve_placement(job_id, actor_id="reviewer")
        # Test-owned durable setup uses the store registration API so negative fixtures
        # can contain deliberately invalid evidence. Every use still resolves and
        # validates that evidence through the real registry, without a resolver double.
        authority = RegistryResolvedReview(
            job_id=job_id,
            actor_id="reviewer",
            config_sha256=plan.provenance.config_sha256,
            review_bundle_sha256=record.sha256,
            audit_plan_sha256=plan.provenance.plan_sha256,
            _key=_REGISTRY_RESOLUTION_KEY,
        )
        assert support.capabilities is not None
        self.authorization = ReviewedExecutionAuthorization(
            authorization_id="authorization-1",
            actor_id="reviewer",
            job_id=job_id,
            request_sha256=request_digest(request_bytes, source),
            review_bundle_sha256=record.sha256,
            config_sha256=plan.provenance.config_sha256,
            service_id="route-local",
            capability_id=support.capabilities.capability_id,
            expires_at=authorization_expires_at,
            support_request=support,
            visual_context=ReviewedVisualContext.from_reviewed_plan(
                plan,
                authority=authority,
                original_prompt=context.original_prompt,
            ),
            audit_context=context,
            created_at=NOW,
        )
        payload = _encode_authorization(
            self.authorization, placement_authority=self.placement_authority
        )
        artifact, _ = add(
            job_id, CorrectionArtifactKind.REVIEWED_AUTHORIZATION, "application/json", payload
        )
        self.store.register_authorization(
            _authorization_index(self.authorization, payload, artifact.artifact_id),
            idempotency_key="authorization-1",
        )


def _resolved(mode: str = "auto", *, cloud: bool = False, **updates: Any) -> Any:
    from tests.support.store_transfer import labelled_store_reader

    reader = labelled_store_reader()
    references = (
        None
        if mode == "absent"
        else _references(**updates)
        if mode == "auto"
        else _references(mode="off", knowledge=None, **updates)
    )
    return SimpleNamespace(
        settings=SimpleNamespace(
            requirement_planner=SimpleNamespace(
                language_fields=SimpleNamespace(model_text_reader=reader.settings),
                max_response_bytes=reader.max_envelope_bytes,
            ),
            vlm=SimpleNamespace(
                descriptor=lambda _role: SimpleNamespace(model_id=reader.reader.model_id)
            ),
            policy=SimpleNamespace(allow_cloud=False),
            # Test-only: no ``edit_batching`` block keeps the legacy multipass path.
            correction=SimpleNamespace(references=references, edit_batching=None),
            editor=SimpleNamespace(route_uses_cloud_boundary=lambda _service: cloud),
        )
    )


def _prepare(  # type: ignore[no-untyped-def]
    stored: Any, support: SupportAssemblyRequest, resolved: Any, **kwargs: Any
):
    values: dict[str, Any] = {
        "registry": stored.registry,
        "authorization": stored.authorization,
        "support": support,
        "resolved": resolved,
        "service_id": "route-local",
        "capabilities": support.capabilities,
        "deadline_monotonic": 1_000.0 + 60.0,
        "monotonic": lambda: 1_000.0,
    }
    values.update(kwargs)
    return prepare_auto_reference_support(**values)


class NoRegistry:
    def auto_reference_material(self, _authorization: object) -> None:
        raise AssertionError("references off must not read the registry")


@pytest.mark.parametrize("mode", ["absent", "off"])
def test_off_reads_nothing_and_changes_nothing(mode: str) -> None:
    support = _support()
    result, prepared = _prepare(
        SimpleNamespace(registry=NoRegistry(), authorization=object()), support, _resolved(mode)
    )
    assert result is support and prepared is None
    judge = ScriptedJudge(default="match")
    sentinel = object()
    assert (
        finalize_auto_reference_result(
            sentinel,  # type: ignore[arg-type]
            None,
            registry=cast(Any, NoRegistry()),
            authorization=cast(Any, object()),
            resolved=_resolved(mode),
            support=support,
            judge=judge,
            owner_run_id="job-1.identity",
            deadline_monotonic=1.0,
        )
        is sentinel
    )
    assert judge.calls == []


def test_stored_material_is_reloaded_and_rechecked_i5(tmp_path: Path) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    material = stored.registry.auto_reference_material(stored.authorization)
    assert material is not None
    assert material.evidence == stored.evidence
    assert material.bundle == stored.built.bundle
    assert set(material.blobs) == set(stored.built.blobs)
    assert all(value.sha256 == key for key, value in material.blobs.items())
    assert all(not hasattr(value, "data") for value in material.blobs.values())
    verify_stored_replies(stored.store, "job-1", {"reference_audit": (stored.reply.sha256,)})


def test_forged_remove_binding_is_refused_on_durable_reload_t7(tmp_path: Path) -> None:
    stored = Stored(tmp_path, _support(EditOperationKind.REMOVE))
    with pytest.raises(AutoReferenceRevokedError, match="stale or unregistered"):
        stored.registry.auto_reference_material(stored.authorization)


def test_missing_audit_reply_fails_durable_reload_t9(tmp_path: Path) -> None:
    stored = Stored(tmp_path, _support())
    record = next(
        item
        for item in stored.store.artifacts_for_job("job-1")
        if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_REPLY
    )
    # Delete only this test-owned reply; all bundle and image evidence remains intact.
    path = stored.store.artifact_path(record.artifact_id)
    path.unlink()
    # C11 round 4 (F2): the review binding now replays every stored record of an
    # automatic-reference job, so the missing reply is refused when the binding reloads.
    with pytest.raises(AutoReferenceRevokedError, match="stale or unregistered"):
        stored.registry.auto_reference_material(stored.authorization)


def test_missing_or_extra_stored_blobs_fail_closed_d16(tmp_path: Path) -> None:
    support = _support()
    missing = Stored(tmp_path / "missing", support, store_artifacts=False)
    with pytest.raises(ReviewedAuthorizationError):
        missing.registry.auto_reference_material(missing.authorization)
    extra = Stored(tmp_path / "extra", support)
    extra.store.add_artifact(
        "job-1", CorrectionArtifactKind.AUTO_REFERENCE_IMAGE, "image/png", b"\x89PNG-not-a-member"
    )
    with pytest.raises(ReviewedAuthorizationError, match="automatic reference material"):
        extra.registry.auto_reference_material(extra.authorization)
    stale = SimpleNamespace(
        job_id="job-1",
        audit_context=extra.authorization.audit_context,
        review_bundle_sha256="0" * 64,
    )
    with pytest.raises(AutoReferenceRevokedError, match="not registered"):
        extra.registry.auto_reference_material(cast(ReviewedExecutionAuthorization, stale))


def _rebind(evidence: AutoReferenceEvidence, **updates: Any) -> AutoReferenceEvidence:
    keyword = evidence.keywords[0].model_copy(update=updates)
    return evidence.model_copy(update={"keywords": (keyword,)})


@pytest.mark.parametrize(
    "forge",
    [
        lambda evidence: _rebind(evidence, edit_ids=("ed-unknown",)),
        lambda evidence: _rebind(evidence, requirement_id="q-other"),
        lambda evidence: evidence.model_copy(update={"ledger_sha256": "f" * 64}),
    ],
    ids=["unknown-edit", "not-an-entity", "other-ledger"],
)
def test_durable_evidence_is_rebound_to_the_ledger_and_plan(
    tmp_path: Path, forge: Callable[[AutoReferenceEvidence], AutoReferenceEvidence]
) -> None:
    support = _support()
    stored = Stored(tmp_path, support, forge=forge)
    with pytest.raises(AutoReferenceRevokedError, match="stale or unregistered"):
        stored.registry.auto_reference_material(stored.authorization)


def test_assignments_must_extend_reviewed_edits(tmp_path: Path) -> None:
    from image_correction.auto_reference_evidence import AutoEditAssignment
    from image_correction.correction_pipeline import (
        CorrectionPipeline,
        CorrectionPipelineInput,
    )

    support = _support()
    stored = Stored(tmp_path, support)
    routed, prepared = _prepare(stored, support, _resolved())
    assert prepared is not None and routed.auto_references is not None
    unknown = AutoEditAssignment(edit_id="ed-unknown", reference_asset_ids=("asset-hat-1",))
    forged = routed.auto_references.model_copy(update={"assignments": (unknown,)})
    with pytest.raises(ValueError, match="extend reviewed edits"):
        replace(routed, auto_references=forged)
    with pytest.raises(ValueError, match="automatic references are invalid"):
        replace(routed, auto_references=cast(Any, {"assignments": ()}))
    work = assemble_correction_pipeline_input(
        routed,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
    )
    fields = {name: getattr(work, name) for name in CorrectionPipelineInput.model_fields}
    with pytest.raises(ValueError, match="extend reviewed edits"):
        CorrectionPipelineInput.model_validate({**fields, "auto_reference_assignments": (unknown,)})
    # Dropping the assignments while the request still carries the references is a
    # binding mismatch: the editor is never called.
    unassigned = CorrectionPipelineInput.model_validate(
        {**fields, "auto_reference_assignments": ()}
    )

    def editor(*_args: object) -> object:
        raise AssertionError("a mismatched request must not reach the editor")

    result = CorrectionPipeline(
        editor=editor,  # type: ignore[arg-type]
        technical_verifier=editor,  # type: ignore[arg-type]
        visual_verifier=editor,  # type: ignore[arg-type]
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(unassigned)
    assert "edit_request_binding_mismatch" in result.reason_codes


def test_route_attempt_allocates_into_reviewed_support_and_assembly(tmp_path: Path) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    routed, prepared = _prepare(stored, support, _resolved())
    assert prepared is not None and routed.auto_references == prepared.overlay
    assert [item.outcome for item in prepared.overlay.allocations] == ["sent", "sent"]
    assert routed.evidence is not None and support.evidence is not None
    assert routed.evidence.reference_bindings[-2:] == prepared.bindings
    assert set(routed.evidence.reference_images) == {"asset-hat-1", "asset-hat-2"}
    refused = assemble_correction_pipeline_input(
        routed, preservation_strategy=NATIVE_ONLY_PRESERVATION, host_contact_base_fraction=1.0
    )
    assert refused.support_status.value == "unsupported"
    assert refused.support_reason_code == "placement_not_permitted"
    assert refused.edit_request is None
    work = assemble_correction_pipeline_input(
        routed,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status.value == "ready", work.support_reason_code
    assert work.edit_request is not None
    assert work.edit_request.edits[0].reference_ids == ("asset-hat-1", "asset-hat-2")
    sent = [item.image.descriptor.image_id for item in work.edit_request.references]
    assert sent == [
        editor_reference_image_id("asset-hat-1"),
        editor_reference_image_id("asset-hat-2"),
    ]
    assert work.auto_reference_assignments == prepared.overlay.assignments
    # The unrouted support (references off) keeps the reviewed text-only request.
    plain = assemble_correction_pipeline_input(
        support,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
    )
    assert plain.edit_request is not None and plain.edit_request.references == ()
    # Empty assignments are omitted from dumps, so off-mode pipeline input bytes are unchanged.
    assert "auto_reference_assignments" not in plain.model_dump(mode="python")
    assert "auto_reference_assignments" in work.model_dump(mode="python")


@pytest.mark.parametrize(
    ("kwargs", "outcome"),
    [
        ({"resolved": _resolved(cloud=True)}, "dropped_cloud_destination"),
        # The bundle expires one hour after NOW; a two-hour deadline crosses it (D4).
        ({"deadline_monotonic": 1_000.0 + 7_200.0}, "dropped_bundle_ttl_insufficient"),
        ({"resolved": _resolved(total_reference_limit=0)}, "dropped_by_route_cap"),
    ],
)
def test_route_conditions_drop_every_reference(
    tmp_path: Path, kwargs: dict[str, Any], outcome: str
) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    values = {"resolved": _resolved(), **kwargs}
    routed, prepared = _prepare(stored, support, **values)
    assert prepared is not None
    assert {item.outcome for item in prepared.overlay.allocations} == {outcome}
    assert routed.evidence == support.evidence and routed.auto_references == prepared.overlay
    work = assemble_correction_pipeline_input(
        routed,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
    )
    assert work.edit_request is not None and work.edit_request.references == ()


def _replace_with_automatic(
    root: Path,
    *,
    reference_limit: int | None,
    total_reference_limit: int,
    refs: tuple[Ref, ...] = (Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)),
    route_max: int = 4,
) -> tuple[Stored, Any, Any]:
    # A visible REPLACE keeps the request policy free of placement authority (which binds
    # the exact policy digest), and its mismatch verdict lets the real registry mint the
    # use lease, so the real route-attempt seam allocates and the pipeline may dispatch.
    from image_correction.support_assembly import policy_sha256
    from tests.unit.test_support_assembly import SamExecutor, _approved, _mask

    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    base = _support(EditOperationKind.REPLACE)
    assert base.evidence is not None and base.capabilities is not None
    policy = base.policy.model_copy(update={"max_reference_images": reference_limit})
    support = _approved(
        replace(
            base,
            policy=policy,
            capabilities=base.capabilities.model_copy(update={"max_reference_images": route_max}),
            evidence=replace(base.evidence, policy_sha256=policy_sha256(policy)),
        ),
        executor,
    )
    stored = Stored(root, support, refs=refs, per_keyword=len(refs), verdict="mismatch")
    resolved = _resolved(
        total_reference_limit=total_reference_limit, per_keyword_max_references=len(refs)
    )
    routed, prepared = _prepare(stored, support, resolved)
    assert prepared is not None
    work = assemble_correction_pipeline_input(
        routed,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    return stored, prepared, work


def test_automatic_references_above_max_reference_images_are_trimmed_recorded_and_edited_375(
    tmp_path: Path,
) -> None:
    # Decision 375 (supersedes 369(3)): five automatic assets against the committed
    # max_reference_images send four, record the fifth as dropped_by_cap, and the editor
    # still runs. The route (8) and the total limit (8) leave the policy binding.
    from image_correction.auto_references import finalize_result
    from image_correction.config import load_runtime_settings
    from image_correction.correction_pipeline import CorrectionPipeline, PipelineStatus

    repository = Path(__file__).resolve().parents[2]
    committed = load_runtime_settings("configs/dev.yaml", repository).settings
    limit = committed.generation_pipeline.correction.max_reference_images
    assert limit == 4
    refs = tuple(Ref(f"hat-{index}", raw=0.9 - index / 20) for index in range(1, 6))
    stored, prepared, work = _replace_with_automatic(
        tmp_path, reference_limit=limit, total_reference_limit=8, refs=refs, route_max=8
    )
    outcomes = {item.record_id: item.outcome for item in prepared.overlay.allocations}
    assert outcomes == {f"hat-{index}": "sent" for index in range(1, 5)} | {
        "hat-5": "dropped_by_cap"
    }
    assert prepared.overlay.cap == limit
    assert work.support_status.value == "ready", work.support_reason_code
    assert work.edit_request is not None
    sent = [item.image.descriptor.image_id for item in work.edit_request.references]
    assert sent == [editor_reference_image_id(f"asset-hat-{index}") for index in range(1, 5)]
    calls: list[int] = []

    def editor(request: Any, *_args: object) -> object:
        calls.append(len(request.references))
        raise RuntimeError("labelled double: the call is the observation")

    def unused(*_args: object) -> object:
        raise AssertionError("no verifier runs after a failed edit")

    result = CorrectionPipeline(
        editor=editor,  # type: ignore[arg-type]
        technical_verifier=unused,  # type: ignore[arg-type]
        visual_verifier=unused,  # type: ignore[arg-type]
        preservation=NATIVE_ONLY_PRESERVATION,
        auto_reference_store=stored.store,
    ).run(work)
    assert calls == [limit], (result.status, result.terminal_stage, result.reason_codes)
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes[0] == "editor_execution_failed"
    # The trim is a record on the result (and so in its stored bytes), never a status.
    final = finalize_result(
        result,
        prepared,
        judge=None,
        max_identity_reference_images=limit,
        max_extra_calls=0,
        owner_run_id="run-1",
        remaining_seconds=lambda: 60.0,
        record_replies=lambda _replies: None,
    )
    assert (final.status, final.reason_codes) == (result.status, result.reason_codes)
    assert final.auto_references is not None and final.auto_references.cap_reasons == ()
    dumped = final.model_dump(mode="json")["auto_references"]["overlay"]
    assert dumped["cap"] == limit
    assert [item["outcome"] for item in dumped["allocations"]].count("dropped_by_cap") == 1


def test_the_total_reference_limit_still_trims_the_lowest_keywords_r225(tmp_path: Path) -> None:
    # R-225: with no request limit, the total limit alone trims; the rest assembles.
    _, prepared, work = _replace_with_automatic(
        tmp_path, reference_limit=None, total_reference_limit=1
    )
    assert [item.outcome for item in prepared.overlay.allocations] == ["sent", "dropped_by_cap"]
    assert work.support_status.value == "ready", work.support_reason_code
    assert work.edit_request is not None and len(work.edit_request.references) == 1


def test_automatic_references_never_repeat_or_replace_reviewed_ones(tmp_path: Path) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    assert support.evidence is not None
    duplicate = replace(
        support,
        evidence=replace(
            support.evidence,
            reference_images={
                "asset-hat-1": ReferenceImageEvidence(
                    reference_asset_id="asset-hat-1", image_id="reviewed-1", data=b"x"
                )
            },
        ),
    )
    with pytest.raises(
        AutoReferenceIntegrityError, match="cannot join reviewed explicit references"
    ):
        _prepare(stored, duplicate, _resolved())
    with pytest.raises(AutoReferenceIntegrityError, match="need reviewed support"):
        _prepare(stored, replace(support, evidence=None), _resolved())


@pytest.mark.parametrize("field", ["auto_references", "auto_reference_use"])
def test_a_stored_authorization_never_carries_an_overlay(tmp_path: Path, field: str) -> None:
    from image_correction.reviewed_authorizations import _encode_authorization

    support = _support()
    stored = Stored(tmp_path, support)
    routed, prepared = _prepare(stored, support, _resolved())
    assert prepared is not None
    other = "auto_reference_use" if field == "auto_references" else "auto_references"
    routed = replace(routed, **{other: None})
    authorization = cast(Any, SimpleNamespace(support_request=routed))
    with pytest.raises(ReviewedAuthorizationError, match="route overlay"):
        _encode_authorization(authorization)


def test_finalize_applies_the_configured_identity_bound(tmp_path: Path) -> None:
    from image_correction.correction_jobs import AutoReferenceRevokedError

    support = _support()
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    observed_digests: list[str] = []

    class ScopedJudge(ScriptedJudge):
        def __call__(self, **kwargs: Any) -> tuple[str, str]:
            # The labelled judge stands in for the Qwen transport: it reads the carrier
            # through the release gate, exactly as the real client's invocation does.
            from image_correction.auto_reference_access import (
                ReferenceWireValue,
                release_to_transport,
            )

            released = release_to_transport(
                ReferenceWireValue(kwargs["images"][1].content, "bytes"), lambda value: value
            )
            observed_digests.append(hashlib.sha256(released).hexdigest())
            return super().__call__(**kwargs)

    judge = ScopedJudge(default="match")
    result = finalize_auto_reference_result(
        _passed(),
        prepared,
        registry=stored.registry,
        authorization=stored.authorization,
        resolved=_resolved(max_identity_reference_images=1),
        support=support,
        judge=judge,
        owner_run_id="job-1.auto-reference-identity",
        deadline_monotonic=float("inf"),
    )
    assert result.status.value == "passed_automated_checks"
    assert [len(call["images"]) for call in judge.calls] == [2]
    assert len(observed_digests) == 1 and observed_digests[0] in stored.built.blobs
    with pytest.raises(AutoReferenceRevokedError):
        _ = judge.calls[0]["images"][1].data
    with pytest.raises(AutoReferenceIntegrityError, match="mode auto"):
        finalize_auto_reference_result(
            _passed(),
            prepared,
            registry=stored.registry,
            authorization=stored.authorization,
            resolved=_resolved("off"),
            support=support,
            judge=judge,
            owner_run_id="job-1.auto-reference-identity",
            deadline_monotonic=float("inf"),
        )


def _raise_timeout() -> None:
    raise TimeoutError("labelled injected judge timeout")


@pytest.mark.parametrize("uploads", ["unrelated", "shared", "shared_and_unrelated"])
def test_finalize_gives_a_retrieved_user_upload_the_exact_identity_question(
    tmp_path: Path, uploads: str
) -> None:
    support = _support()
    stored = Stored(tmp_path, support)
    resolved = _resolved()
    _, prepared = _prepare(stored, support, resolved)
    (item,) = prepared.identity_items
    shared = stored.built.blobs[item.entry.blob.blob_id]
    unrelated = png(99, 4, 3)
    images = {
        "unrelated": (unrelated,),
        "shared": (shared,),
        "shared_and_unrelated": (shared, unrelated),
    }[uploads]
    for data in images:
        stored.store.add_artifact(
            support.job_id, CorrectionArtifactKind.USER_REFERENCE_IMAGE, "image/png", data
        )

    # A route can omit optional uploads. Identity still consults the job's uploaded originals.
    assert not support.user_references
    judge = ScriptedJudge(default="match")
    finalize_auto_reference_result(
        _passed(),
        prepared,
        registry=stored.registry,
        authorization=stored.authorization,
        resolved=resolved,
        support=support,
        judge=judge,
        owner_run_id="job-1.auto-reference-identity",
        deadline_monotonic=float("inf"),
    )
    (call,) = judge.calls
    (_, reference) = call["images"]
    assert reference.sha256 == item.entry.blob.blob_id
    (row,) = call["payload"]["keywords"]
    if uploads == "unrelated":
        assert row["store_reference"] is True
    else:
        assert "store_reference" not in row
        assert "identity, design and distinguishing details" in call["system_text"]


@pytest.mark.parametrize(
    ("judge", "readings", "expected"),
    [
        (ScriptedJudge(default="match"), (10.0, 12.5), [("identity_verify", 2.5, "completed")]),
        (ScriptedJudge(fail=True), (1.0, 1.25), [("identity_verify", 0.25, "failed")]),
        (
            ScriptedJudge(default="match", hook=_raise_timeout),
            (3.0, 7.0),
            [("identity_verify", 4.0, "timed_out")],
        ),
        # A clock reading without a finite duration records nothing.
        (ScriptedJudge(default="match"), (10.0, float("nan")), []),
    ],
    ids=["completed", "failed", "timed_out", "no_duration"],
)
def test_finalize_times_the_identity_judge_calls_as_one_stage(
    tmp_path: Path,
    judge: ScriptedJudge,
    readings: tuple[float, float],
    expected: list[tuple[str, float, str]],
) -> None:
    # Review finding 3 (decision 305.1): the identity calls after a pipeline run are timed
    # with the timing clock (never the deadline clock) and kept beside the run's own stages.
    from image_correction.correction_pipeline import StageTiming

    support = _support()
    stored = Stored(tmp_path, support)
    _, prepared = _prepare(stored, support, _resolved())
    editor = StageTiming(stage="editor", seconds=1.0, outcome="completed")
    passed = _passed().model_copy(update={"stage_timings": (editor,)})
    clock = iter(readings)
    result = finalize_auto_reference_result(
        passed,
        prepared,
        registry=stored.registry,
        authorization=stored.authorization,
        resolved=_resolved(max_identity_reference_images=1),
        support=support,
        judge=judge,
        owner_run_id="job-1.auto-reference-identity",
        deadline_monotonic=float("inf"),
        timing_clock=lambda: next(clock),
    )
    assert len(judge.calls) == 1
    assert result.stage_timings[0] == editor
    assert [(item.stage, item.seconds, item.outcome) for item in result.stage_timings[1:]] == (
        expected
    )
    # Without a judgement call there is no identity stage.
    untouched = finalize_auto_reference_result(
        passed,
        None,
        registry=stored.registry,
        authorization=stored.authorization,
        resolved=_resolved(),
        support=support,
        judge=judge,
        owner_run_id="job-1.auto-reference-identity",
        deadline_monotonic=float("inf"),
        timing_clock=lambda: next(clock),
    )
    assert untouched.stage_timings == (editor,)
