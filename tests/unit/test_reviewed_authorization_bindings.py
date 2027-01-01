"""Cross-artifact authority probes with internally consistent test-owned stores."""

from __future__ import annotations

import json
import sys
from dataclasses import fields, make_dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_reference_pipeline import _bundle
from test_reviewed_authorizations import _replace_probe_payload, _stored_review_probe
from test_support_assembly import (
    SamExecutor,
    _approved,
    _capabilities,
    _mask,
    _png,
    _reference_binding,
    _request,
)

from image_correction.audit_plan import AuditPlanValidationContext
from image_correction.audit_receipt import audit_artifact_name
from image_correction.config import load_runtime_settings
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_pipeline import SupportStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import ReferenceSupport
from image_correction.evaluation_replay import PlannerEvidenceSource, ReviewedPlanProvenance
from image_correction.model_text_contract import StoreTransferSetupError
from image_correction.reference_bundles import FrozenReferenceBundle, _digest
from image_correction.references import BindingDecision, ReferenceBinding
from image_correction.reviewed_authorizations import (
    RegistryResolvedReview,
    ReviewedAuthorizationError,
    ReviewedExecutionAuthorization,
)
from image_correction.support_assembly import (
    CandidateApproval,
    ReferenceImageEvidence,
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
)
from image_correction.visual_composition import ReviewedVisualContext
from tests.registry_authority_fixtures import review_bundle
from tests.support.store_transfer import judge_reader_resolved_test_only
from tests.unit.audit_provider_rig import show_source

ROOT = Path(__file__).resolve().parents[2]


def _bind(store, authorization, raw):
    """Refresh every changed blob digest/size and the complete authorization index."""
    original = store.payloads["review"]
    payload = original if json.loads(original) == raw else json.dumps(raw).encode()
    return store.bind(authorization, payload)


def _rewrite_request(store, authorization, change, *, refresh_submission=True):
    raw = json.loads(store.payloads["request"])
    change(raw)
    store.put("request", CorrectionArtifactKind.REQUEST, json.dumps(raw).encode())
    if refresh_submission:
        store.refresh_request_digest()
        authorization = replace(authorization, request_sha256=store.job.request_sha256)
    return authorization


def _slots(authority):
    return tuple(getattr(authority, name) for name in RegistryResolvedReview.__slots__)


def test_qa7_swapped_valid_png_with_refreshed_digest_and_etag_is_refused():
    store, registry, authorization, raw = _stored_review_probe()
    changed = replace(authorization.support_request, source_bytes=_png((90, 80, 70)))
    authorization = _bind(store, replace(authorization, support_request=changed), raw)
    with pytest.raises(ReviewedAuthorizationError, match="support binding changed"):
        registry.resolve_authority(authorization)


def test_qa7_stored_bundle_source_image_id_with_refreshed_digests_is_refused():
    store, registry, authorization, raw = _stored_review_probe()
    raw["source_image_id"] = "other-source"
    authorization = _bind(store, authorization, raw)
    with pytest.raises(ReviewedAuthorizationError, match=r"support binding|request/review binding"):
        registry.resolve_authority(authorization)


def test_source_id_comparison_binds_even_consistent_support_evidence():
    store, registry, authorization, raw = _stored_review_probe()
    support = authorization.support_request
    support = replace(
        support,
        source_image_id="other-source",
        evidence=replace(support.evidence, source_image_id="other-source"),
    )
    authorization = _bind(store, replace(authorization, support_request=support), raw)
    with pytest.raises(ReviewedAuthorizationError, match="support binding changed"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("field", ["model_id", "evidence_source"])
def test_optional_stored_qwen_receipt_binds_replay_identity(field):
    store, registry, authorization, raw = _stored_review_probe()
    raw["qwen_live_receipt"] = {
        "schema_version": "qwen-audit-execution-v1",
        "request_id": "job-1",
        "source_sha256": raw["source_sha256"],
        "original_prompt_sha256": raw["original_prompt_sha256"],
        "plan_sha256": raw["audit_plan_sha256"],
        "model_id": authorization.support_request.reviewed_plan.provenance.planner_model_id,
        "response_stage": "audit_plan",
        "response_sha256": "e" * 64,
        "response_artifact_relative_path": "test-only/audit.json",
    }
    authorization = _bind(store, authorization, raw)
    assert registry.resolve_authority(authorization)
    if field == "model_id":
        raw["qwen_live_receipt"][field] = "other-model"
        authorization = _bind(store, authorization, raw)
    else:
        # The test changes only data; no provider or response path is opened.
        payload = json.loads(store.payloads["authorization"])
        payload["support_request"]["reviewed_plan"]["provenance"].update(
            evidence_source="luna_agent_simulation",
            planner_provider_id="codex",
            planner_model_id="gpt-5.6-luna",
        )
        payload["visual_context"].update(
            planner_provider_id="codex", planner_model_id="gpt-5.6-luna"
        )
        _replace_probe_payload(store, payload)
    with pytest.raises(ReviewedAuthorizationError, match="audit receipt binding changed"):
        registry.resolve_authority(authorization)


def _cloud_audit_probe(
    provider, *, provenance_provider=None, provenance_model=None, tampered=lambda receipt: None
):
    """A stored review whose audit is a v2 receipt of ``provider`` (test-only artifact paths).

    The replay identity in the authorization payload is set to ``provenance_*`` (default: the
    receipt's own provider and model), so one field at a time can disagree with the receipt.
    """

    model = "cloud-audit-model"
    store, registry, authorization, raw = _stored_review_probe()
    raw["audit_receipt"] = {
        "schema_version": "audit-execution-v2",
        "provider_id": provider,
        "evidence_source": f"{provider}_live",
        "request_id": "job-1",
        "source_sha256": raw["source_sha256"],
        "original_prompt_sha256": raw["original_prompt_sha256"],
        "plan_sha256": raw["audit_plan_sha256"],
        "model_id": model,
        "protocol": "observation_first_v1",
        "calls": [
            {
                "stage": "observations",
                "prompt_revision": "test-only",
                "call_id_sha256": "a" * 64,
                "request_sha256": "b" * 64,
                "response_sha256": "e" * 64,
                "response_artifact_relative_path": "test-only/audit.txt",
                "answering_model_id": model,
                "identity_verified": True,
            }
        ],
    }
    show_source(raw["audit_receipt"])
    tampered(raw["audit_receipt"])
    # The test changes only data; no provider or response path is opened.
    identity = {
        "planner_provider_id": provenance_provider or provider,
        "planner_model_id": provenance_model or model,
    }
    support = authorization.support_request
    plan = support.reviewed_plan
    provenance = plan.provenance.model_copy(
        update={"evidence_source": PlannerEvidenceSource(f"{provider}_live"), **identity}
    )
    authorization = replace(
        authorization,
        support_request=replace(
            support, reviewed_plan=plan.model_copy(update={"provenance": provenance})
        ),
        visual_context=authorization.visual_context.model_copy(update=identity),
    )
    return store, registry, _bind(store, authorization, raw)


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_stored_cloud_audit_receipt_authorizes_only_its_own_replay_identity(provider):
    _store, registry, authorization = _cloud_audit_probe(provider)
    assert registry.resolve_authority(authorization)


def _older_form(receipt):
    (call,) = receipt["calls"]
    del call["image_transfers"], call["picture_proof"]
    call["response_artifact_relative_path"] = "test-only/" + audit_artifact_name(
        call["stage"], 1, call["response_sha256"]
    )


@pytest.mark.parametrize("provider", ["claude", "gemini"])
@pytest.mark.parametrize(
    "tampered",
    [
        lambda receipt: receipt["calls"][0]["image_transfers"][0].update(transfer_sha256="0" * 64),
        lambda receipt: receipt["calls"][0].pop("image_transfers"),
        _older_form,
    ],
    ids=["replaced", "stripped", "older-form"],
)
def test_a_stored_receipt_without_proven_pictures_authorizes_nothing(provider, tampered):
    _store, registry, authorization = _cloud_audit_probe(provider, tampered=tampered)
    with pytest.raises(ReviewedAuthorizationError, match="planning review evidence is invalid"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("provider", ["claude", "gemini"])
@pytest.mark.parametrize("field", ["provider", "model"])
def test_a_stored_cloud_audit_receipt_refuses_another_provider_or_model(provider, field):
    changes = (
        {"provenance_provider": "gemini" if provider == "claude" else "claude"}
        if field == "provider"
        else {"provenance_model": "another-model"}
    )
    _store, registry, authorization = _cloud_audit_probe(provider, **changes)
    with pytest.raises(ReviewedAuthorizationError, match="audit receipt binding changed"):
        registry.resolve_authority(authorization)


_NESTED_BINDINGS = {
    "support_request.job_id": "other-job",
    "support_request.capabilities.capability_id": "other-capability",
    "support_request.policy.allow_global_edit": True,
    "support_request.max_image_pixels": 63,
    "support_request.reviewed_plan.provenance.plan_sha256": "0" * 64,
    "support_request.reviewed_plan.provenance.source_sha256": "0" * 64,
    "support_request.reviewed_plan.provenance.prompt_sha256": "0" * 64,
    "support_request.reviewed_plan.provenance.config_sha256": "0" * 64,
    "audit_context.original_prompt": "Other prompt",
    "audit_context.policy.allow_global_edit": True,
    "visual_context.plan_id": "other-plan",
    "visual_context.plan_sha256": "0" * 64,
    "visual_context.original_prompt": "Other prompt",
    "visual_context.original_prompt_sha256": "0" * 64,
    "visual_context.source_sha256": "0" * 64,
    "visual_context.config_sha256": "0" * 64,
    "visual_context.prompt_revision": "V05",
    "visual_context.planner_provider_id": "other-provider",
    "visual_context.planner_model_id": "other-model",
    "visual_context.requirement_kinds": [["q1", "negative"]],
    "visual_context.reviewed_requirement_kinds": [["q1", "negative"]],
    "visual_context.inapplicable_requirement_ids": ["q1"],
    "visual_context.applicable_knowledge": {"unreviewed-knowledge": {"applicability": "applied"}},
    "visual_context.reviewed": False,
    "visual_context.frozen": False,
}


@pytest.mark.parametrize("field", _NESTED_BINDINGS)
def test_each_nested_cross_artifact_field_is_refused_by_real_resolver(field):
    store, registry, authorization, _ = _stored_review_probe()
    raw = json.loads(store.payloads["authorization"])
    _set_path(raw, field, _NESTED_BINDINGS[field])
    _replace_probe_payload(store, raw)
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_authority(authorization)


_REQUEST_FIELDS = {
    "request_id": "other-job",
    "source_image_id": "other-source",
    "source_sha256": "0" * 64,
    "source_size.width": 9,
    "source_size.height": 9,
    "original_prompt": "Different original prompt",
    "policy.allow_global_edit": True,
    "explicit_reference_ids": ["unreviewed-reference"],
}


def _set_path(raw, path, value):
    *parents, key = path.split(".")
    for parent in parents:
        raw = raw[parent]
    raw[key] = value


@pytest.mark.parametrize("field", _REQUEST_FIELDS)
def test_each_stored_request_cross_artifact_field_is_bound(field):
    store, registry, authorization, raw = _stored_review_probe()
    authorization = _rewrite_request(
        store, authorization, lambda request: _set_path(request, field, _REQUEST_FIELDS[field])
    )
    authorization = _bind(store, authorization, raw)
    with pytest.raises(ReviewedAuthorizationError, match="stored request/review binding changed"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("artifact", ["request", "source", "references"])
def test_submission_hash_is_recomputed_from_all_exact_artifact_bytes(artifact):
    store, registry, authorization, raw = _stored_review_probe()
    if artifact == "request":
        data = store.payloads[artifact] + b" "
        kind = CorrectionArtifactKind.REQUEST
    elif artifact == "source":
        data = _png((99, 88, 77))
        kind = CorrectionArtifactKind.SOURCE_IMAGE
    else:
        data = b"{}"
        kind = CorrectionArtifactKind.REFERENCE_BUNDLE
    store.put(artifact, kind, data)
    authorization = _bind(store, authorization, raw)
    with pytest.raises(ReviewedAuthorizationError, match="stored request digest binding changed"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize(
    "change", ["bytes", "media_type", "missing_request", "missing_source", "duplicate_source"]
)
def test_durable_source_artifact_must_match_review_even_with_new_submission_hash(change):
    store, registry, authorization, raw = _stored_review_probe()
    if change == "bytes":
        store.put("source", CorrectionArtifactKind.SOURCE_IMAGE, _png((99, 88, 77)))
        store.records["source"] = replace(store.records["source"], media_type="image/png")
    elif change == "media_type":
        store.records["source"] = replace(store.records["source"], media_type="image/jpeg")
    elif change.startswith("missing_"):
        del store.records[change.removeprefix("missing_")]
    else:
        store.put("duplicate-source", CorrectionArtifactKind.SOURCE_IMAGE, store.payloads["source"])
    store.refresh_request_digest()
    authorization = _bind(
        store, replace(authorization, request_sha256=store.job.request_sha256), raw
    )
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_authority(authorization)


_EVIDENCE_FIELDS = {
    "plan_sha256": "0" * 64,
    "source_image_id": "other-source",
    "source_sha256": "0" * 64,
    "config_sha256": "0" * 64,
    "policy_sha256": "0" * 64,
    "reviewed_by": "other-reviewer",
    "approved_placement_region_ids": frozenset({"unreviewed-placement"}),
    "approved_global_region_ids": frozenset({"unreviewed-global"}),
    "accepted_candidates": {"unreviewed-region": CandidateApproval("candidate-1", "0" * 64)},
}


@pytest.mark.parametrize("field", _EVIDENCE_FIELDS)
def test_each_support_evidence_cross_artifact_field_is_bound(field):
    store, registry, authorization, raw = _stored_review_probe()
    support = authorization.support_request
    support = replace(
        support, evidence=replace(support.evidence, **{field: _EVIDENCE_FIELDS[field]})
    )
    authorization = _bind(store, replace(authorization, support_request=support), raw)
    with pytest.raises(
        ReviewedAuthorizationError, match=r"support (evidence|region) binding changed"
    ):
        registry.resolve_authority(authorization)


_REGION_SET = {"footprint": "placement", "global": "global"}


@pytest.mark.parametrize("kind", ["footprint", "global"])
def test_approved_region_sets_must_equal_reviewed_plan(kind):
    # ``footprint`` is a non-ADD edit on a placement region; an ADD needs F4 (R3).
    store, registry, authorization, raw = _stored_review_probe(_request(kind))
    assert registry.resolve_authority(authorization)
    support = authorization.support_request
    support = replace(
        support,
        evidence=replace(
            support.evidence,
            **{f"approved_{_REGION_SET[kind]}_region_ids": frozenset()},
        ),
    )
    authorization = _bind(store, replace(authorization, support_request=support), raw)
    with pytest.raises(ReviewedAuthorizationError, match="support region binding changed"):
        registry.resolve_authority(authorization)


def _reference_probe(*, real_profile=False):
    support = _request(
        reference=True, capabilities=_capabilities(references=ReferenceSupport.MULTIPLE)
    )
    binding = _reference_binding(BindingDecision.ACCEPTED)
    support = replace(
        support,
        evidence=replace(
            support.evidence,
            reference_bindings=(binding,),
            reference_images={
                "ref1": ReferenceImageEvidence("ref1", "reference-image-1", _png((80, 90, 100)))
            },
        ),
    )
    template = _bundle()
    context = AuditPlanValidationContext(
        original_prompt="Fix item",
        policy=support.policy,
        reference_ids=frozenset({"ref1"}),
        reference_requirement_allowlist={"ref1": {"q1"}},
    )
    ledger = review_bundle(support.reviewed_plan, context).ledger
    entry = template.editor_projection[0].model_copy(
        update={
            name: getattr(binding, name)
            for name in (
                "binding_id",
                "requirement_id",
                "reference_asset_id",
                "reference_version_id",
                "reference_sha256",
                "reference_role",
                "binding_strength",
                "allowed_transfers",
            )
        }
    )
    draft = template.model_copy(
        update={
            "ledger_id": ledger.ledger_id,
            "ledger_sha256": _digest(ledger.model_dump(mode="python")),
            "frozen_at": datetime.now(UTC) - timedelta(minutes=1),
            "expires_at": datetime.now(UTC) + timedelta(hours=1),
            "evaluated_bindings": (binding,),
            "selected_entries": (entry,),
            "editor_projection": (entry,),
            "verifier_projection": (entry,),
        }
    )
    frozen = FrozenReferenceBundle.model_validate(
        {
            **draft.model_dump(),
            "bundle_id": draft.canonical_bundle_id,
            "bundle_sha256": draft.canonical_sha256,
        }
    )
    # The frozen binding carries a labelled-reader stamp; the runtime must expect that reader.
    # ``real_profile`` keeps the committed dev.yaml (reader off), which must refuse the stamp.
    resolved = (
        load_runtime_settings("configs/dev.yaml", ROOT)
        if real_profile
        else judge_reader_resolved_test_only()
    )
    return _stored_review_probe(support, frozen_references=frozen, resolved=resolved)


def test_the_committed_profile_refuses_the_labelled_reader_stamp():
    # Decision 638 X01 reader fix: the unchanged profile keeps the store-reader gate closed.
    # With a resolved profile the registry already binds the review bundle, so it refuses there.
    # Fix round 1 (lmf-rev-2): the setup error surfaces under its named STORE_TRANSFER_STALE text.
    with pytest.raises(
        ReviewedAuthorizationError,
        match=r"^store transfer reader policy is stale: explicit re-stamp required$",
    ) as error:
        _reference_probe(real_profile=True)
    cause = error.value.__cause__
    assert isinstance(cause, StoreTransferSetupError)
    assert str(cause) == "store_transfer_reader_policy_stale: explicit re-stamp required"


@pytest.mark.parametrize(
    "site",
    ["_validate_support_evidence", "_bind_stored_request", "_stored_review_binding_uncached"],
)
def test_a_store_transfer_setup_error_at_each_binding_site_is_the_named_stale_refusal(
    site, monkeypatch
):
    # lmf-rev-2 P3: the three call sites of ``bind_schema_06_request`` map the setup error to the
    # named ``STORE_TRANSFER_STALE``, never to a generic binding message. The labelled double raises
    # only for the caller named in ``site`` (the frame name), so each case proves its own site.
    from image_correction import reviewed_authorizations as module

    original = module.bind_schema_06_request
    hits: list[str] = []

    def raising(*args, **kwargs):
        caller = sys._getframe(1).f_code.co_name
        if caller == site:
            hits.append(caller)
            raise StoreTransferSetupError("store_transfer_reader_policy_stale: test-only")
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "bind_schema_06_request", raising)

    with pytest.raises(ReviewedAuthorizationError) as error:
        _store, registry, authorization, _raw = _reference_probe()
        registry.resolve_authority(authorization)

    assert hits == [site]
    assert str(error.value) == module.STORE_TRANSFER_STALE
    assert isinstance(error.value.__cause__, StoreTransferSetupError)


_REFERENCE_FIELDS = {
    "binding_id": "other-binding",
    "requirement_id": "other-requirement",
    "reference_asset_id": "other-reference",
    "reference_version_id": "other-version",
    "reference_sha256": "0" * 64,
    "reference_role": "component_evidence",
    "binding_strength": "MUST_MATCH",
    "decision": "needs_review",
    "reason_codes": ("other",),
    "matched_facts": ("other",),
    "conflicting_facts": ("other",),
    "unknown_facts": ("other",),
    "allowed_transfers": frozenset({"background"}),
    "prohibited_transfers": frozenset(),
    "retrieval_scores": {"score": 0.5},
    "store_transfer_proof": None,
}


@pytest.mark.parametrize("field", _REFERENCE_FIELDS)
def test_each_reference_destination_field_is_bound(field):
    store, registry, authorization, raw = _reference_probe()
    assert registry.resolve_authority(authorization)
    support = authorization.support_request
    original = support.evidence.reference_bindings[0]
    changed = ReferenceBinding.model_validate(
        {**original.model_dump(), field: _REFERENCE_FIELDS[field]}
    )
    support = replace(support, evidence=replace(support.evidence, reference_bindings=(changed,)))
    authorization = _bind(store, replace(authorization, support_request=support), raw)
    with pytest.raises(ReviewedAuthorizationError, match="authorization reference"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize(
    "field",
    [
        "data",
        "reference_asset_id",
        "extra_image",
        "duplicate_binding",
        "expires_at",
        "reference_ids",
        "reference_requirement_allowlist",
    ],
)
def test_reference_bytes_ids_expiry_and_scope_are_bound(field):
    store, registry, authorization, raw = _reference_probe()
    assert registry.resolve_authority(authorization)
    support = authorization.support_request
    evidence = support.evidence
    if field == "data":
        evidence = replace(
            evidence,
            reference_images={"ref1": replace(evidence.reference_images["ref1"], data=_png())},
        )
    elif field == "reference_asset_id":
        evidence = replace(
            evidence,
            reference_images={
                "other": replace(evidence.reference_images["ref1"], reference_asset_id="other")
            },
        )
    elif field == "extra_image":
        evidence = replace(
            evidence,
            reference_images={
                **evidence.reference_images,
                "extra": ReferenceImageEvidence("extra", "extra", _png()),
            },
        )
    elif field == "duplicate_binding":
        evidence = replace(evidence, reference_bindings=evidence.reference_bindings * 2)
    elif field == "expires_at":
        authorization = replace(
            authorization, expires_at=authorization.expires_at + timedelta(hours=1)
        )
    else:
        context = authorization.audit_context.model_dump()
        context[field] = (
            frozenset({"ref1", "extra"}) if field == "reference_ids" else {"ref1": {"q1", "extra"}}
        )
        if field == "reference_ids":
            context["reference_requirement_allowlist"] = {"ref1": {"q1"}, "extra": {"q1"}}
        authorization = replace(
            authorization, audit_context=AuditPlanValidationContext.model_validate(context)
        )
    authorization = _bind(
        store, replace(authorization, support_request=replace(support, evidence=evidence)), raw
    )
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize(
    "field",
    [
        "ledger_id",
        "ledger_sha256",
        "request_bundle_id",
        "request_snapshot_id",
        "request_bundle_sha256",
        "original_prompt_id",
    ],
)
def test_reference_bundle_and_prompt_id_bind_independent_durable_sources(field):
    store, registry, authorization, raw = _reference_probe()
    if field.startswith("ledger_"):
        original = FrozenReferenceBundle.model_validate_json(store.payloads["references"])
        draft = original.model_copy(
            update={field: "other-ledger" if field == "ledger_id" else "0" * 64}
        )
        frozen = FrozenReferenceBundle.model_validate(
            {
                **draft.model_dump(),
                "bundle_id": draft.canonical_bundle_id,
                "bundle_sha256": draft.canonical_sha256,
            }
        )
        store.put(
            "references", CorrectionArtifactKind.REFERENCE_BUNDLE, frozen.model_dump_json().encode()
        )

        def change(request):
            request["reference_bundle"].update(
                bundle_id=frozen.bundle_id, sha256=frozen.bundle_sha256
            )
    else:

        def change(request):
            if field == "original_prompt_id":
                request["prompt_evidence"]["original"]["prompt_id"] = "other-prompt"
            else:
                key = field.removeprefix("request_").replace("bundle_sha256", "sha256")
                request["reference_bundle"][key] = "0" * 64 if key == "sha256" else "other-id"

    authorization = _rewrite_request(store, authorization, change)
    authorization = _bind(store, authorization, raw)
    with pytest.raises(ReviewedAuthorizationError, match="stored request/review binding changed"):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize("change", ["source_bytes", "source_image_id", "reference_scope"])
def test_pre_registration_bundle_resolver_checks_cross_artifact_bindings(change):
    store, registry, authorization, raw = _reference_probe()
    if change == "source_bytes":
        store.put("source", CorrectionArtifactKind.SOURCE_IMAGE, _png((90, 80, 70)))
        store.records["source"] = replace(store.records["source"], media_type="image/png")
    elif change == "source_image_id":
        raw["source_image_id"] = "other-source"
        store.put("review", CorrectionArtifactKind.PLAN_REVIEW_BUNDLE, json.dumps(raw).encode())
    else:
        # A valid reference-free request cannot authorize the stored reference-using plan.
        request = json.loads(store.payloads["request"])
        request["reference_bundle"] = None
        request["explicit_reference_ids"] = []
        store.put("request", CorrectionArtifactKind.REQUEST, json.dumps(request).encode())
        del store.records["references"]
        del store.payloads["references"]
    store.refresh_request_digest()
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_review_bundle(
            authorization.job_id,
            actor_id=authorization.actor_id,
            expected_bundle_sha256=store.records["review"].sha256,
            audit_context=authorization.audit_context,
        )


@pytest.mark.parametrize(
    "field",
    [
        "candidate_id",
        "sam_response_sha256",
        "sam_device",
        "sam_dtype",
        "missing_candidate",
        "missing_provenance",
        "protected_evidence_complete",
        "protected_masks",
    ],
)
def test_future_sam_and_protection_evidence_cannot_widen_support(field):
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = _approved(_request(), executor)
    store, registry, authorization, raw = _stored_review_probe(support)
    before = _slots(registry.resolve_authority(authorization))
    if field in {"sam_device", "sam_dtype"}:
        support = replace(
            support,
            expected_sam_provenance=support.expected_sam_provenance.model_copy(
                update={field.removeprefix("sam_"): "cuda" if field == "sam_device" else "float16"}
            ),
        )
    elif field == "missing_provenance":
        support = replace(support, expected_sam_provenance=None)
    elif field == "missing_candidate":
        support = replace(support, evidence=replace(support.evidence, accepted_candidates={}))
    elif field == "protected_evidence_complete":
        support = replace(
            support, evidence=replace(support.evidence, protected_evidence_complete=False)
        )
    elif field == "protected_masks":
        support = replace(
            support, evidence=replace(support.evidence, protected_masks=(b"invalid",))
        )
    else:
        approval = support.evidence.accepted_candidates["r-host"]
        changed = replace(
            approval, **{field: "other-candidate" if field == "candidate_id" else "0" * 64}
        )
        support = replace(
            support, evidence=replace(support.evidence, accepted_candidates={"r-host": changed})
        )
    authorization = _bind(store, replace(authorization, support_request=support), raw)
    assert _slots(registry.resolve_authority(authorization)) == before
    result = assemble_correction_pipeline_input(
        support,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert result.support_status is SupportStatus.NEEDS_REVIEW
    assert result.edit_request is None


@pytest.mark.parametrize(
    "field",
    [
        "editor_seed",
        "sam_timeout_seconds",
        "max_image_pixels",
        "deadline_monotonic",
        "evidence_id",
        "reference_image_id",
        "service_id",
    ],
)
def test_nonpermission_fields_leave_resolved_authority_unchanged(field):
    store, registry, authorization, raw = (
        _reference_probe() if field == "reference_image_id" else _stored_review_probe()
    )
    before = _slots(registry.resolve_authority(authorization))
    support = authorization.support_request
    if field == "service_id":
        authorization = replace(authorization, service_id="other-route")
    elif field == "evidence_id":
        support = replace(support, evidence=replace(support.evidence, evidence_id="other-evidence"))
    elif field == "reference_image_id":
        support = replace(
            support,
            evidence=replace(
                support.evidence,
                reference_images={
                    "ref1": replace(
                        support.evidence.reference_images["ref1"], image_id="other-transport-label"
                    )
                },
            ),
        )
    else:
        support = replace(
            support,
            **{
                field: {
                    "editor_seed": 987654321,
                    "sam_timeout_seconds": 60.0,
                    "max_image_pixels": 128,
                    "deadline_monotonic": 1.0,
                }[field]
            },
        )
    changed = replace(authorization, support_request=support)
    with pytest.raises(ReviewedAuthorizationError, match="differs from registry"):
        registry.resolve_authority(changed)
    authorization = _bind(store, changed, raw)
    assert _slots(registry.resolve_authority(authorization)) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("enhanced_prompt", "Supplementary nonauthoritative text"),
        ("user_selections", {"unused": "Other value"}),
        ("provider_profile_id", "other-profile"),
        ("output_dir", "runs/other-output"),
        ("upstream_metadata", {"generator": "other-generator"}),
    ],
)
def test_request_metadata_without_review_counterpart_cannot_widen_authority(field, value):
    store, registry, authorization, raw = _stored_review_probe()
    before = _slots(registry.resolve_authority(authorization))
    authorization = _rewrite_request(
        store, authorization, lambda request: request.update({field: value})
    )
    authorization = _bind(store, authorization, raw)
    assert _slots(registry.resolve_authority(authorization)) == before


@pytest.mark.parametrize("field", ["actor_id", "request_sha256", "capability_id", "config_sha256"])
def test_root_identity_mismatch_with_matching_index_is_refused(field):
    store, registry, authorization, raw = _stored_review_probe()
    value = "0" * 64 if field.endswith("sha256") else "other-id"
    authorization = _bind(store, replace(authorization, **{field: value}), raw)
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_authority(authorization)


@pytest.mark.parametrize(
    "field",
    [
        "replay_id",
        "user_selection_sources",
        "approved_standard_sources",
        "system_default_sources",
        "knowledge_candidate_ids",
    ],
)
def test_context_metadata_without_independent_counterpart_cannot_change_reviewed_plan(field):
    store, registry, authorization, raw = _stored_review_probe()
    if field in {"approved_standard_sources", "knowledge_candidate_ids"}:
        payload = json.loads(store.payloads["authorization"])
        payload["audit_context"]["knowledge_candidate_ids"] = ["other-source"]
        if field == "approved_standard_sources":
            payload["audit_context"][field] = {"other-source": "Other text"}
        _replace_probe_payload(store, payload)
        with pytest.raises(ReviewedAuthorizationError, match="authorization payload is invalid"):
            registry.resolve_authority(authorization)
        return
    before = _slots(registry.resolve_authority(authorization))
    support = authorization.support_request
    if field == "replay_id":
        replay = support.reviewed_plan.model_copy(
            update={
                "provenance": support.reviewed_plan.provenance.model_copy(
                    update={field: "other-replay"}
                )
            }
        )
        changed = replace(authorization, support_request=replace(support, reviewed_plan=replay))
    else:
        value = (
            frozenset({"other-knowledge"})
            if field == "knowledge_candidate_ids"
            else {"other-source": "Other text"}
        )
        context = authorization.audit_context.model_copy(update={field: value})
        changed = replace(authorization, audit_context=context)
    # A changed transient value never passes against the original durable approval.
    with pytest.raises(ReviewedAuthorizationError, match="differs from registry"):
        registry.resolve_authority(changed)
    changed = _bind(store, changed, raw)
    assert _slots(registry.resolve_authority(changed)) == before
    assert (
        changed.support_request.reviewed_plan.plan
        == authorization.support_request.reviewed_plan.plan
    )


def test_unknown_support_field_still_fails_the_exact_inventory(monkeypatch):
    extended = make_dataclass(
        "UnclassifiedSupportRequest",
        [("unknown_authority", object, None)],
        bases=(SupportAssemblyRequest,),
        frozen=True,
    )
    monkeypatch.setitem(globals(), "SupportAssemblyRequest", extended)
    with pytest.raises(AssertionError):
        test_cross_artifact_inventory_covers_every_support_evidence_and_reference_field()


def test_cross_artifact_inventory_covers_every_support_evidence_and_reference_field():
    # Exact inventories make new runtime fields require an explicit binding decision.
    assert {field.name for field in fields(SupportAssemblyRequest)} == {
        "job_id",
        "source_image_id",
        "source_bytes",
        "reviewed_plan",
        "capabilities",
        "policy",
        "evidence",
        "expected_sam_provenance",
        "max_image_pixels",
        "sam_timeout_seconds",
        # Caller-supplied SAM budget, like the timeout; never a durable approval claim.
        "sam_max_candidates",
        "editor_seed",
        "deadline_monotonic",
        "frozen_support_preview",
        "support_preview_settings",
        # R3-OBJECT-FIT: serialized only when enabled; off keeps today's authorization bytes
        # (tests/unit/test_object_fit.py).
        "object_fit_settings",
        # T19: omitted when None so legacy v2/v3 authorization bytes stay unchanged;
        # serialized, digest-bound, and strictly validated when set.
        "count_removal_tie_break_policy",
        # A3 route overlays are ephemeral: nonempty values cannot be persisted,
        # and empty values are omitted from the v2/v3 authorization bytes.
        "auto_references",
        # Registry-minted use authority is nonserializable and dispatch-bound;
        # it is never durable authorization evidence.
        "auto_reference_use",
        # Decision 384: the verified user mask is attached per route attempt from the
        # digest-checked stored artifact and is never serialized into authorization bytes
        # (tests/unit/test_user_mask_api.py).
        "user_mask",
        # B4a: the drop scope is derived per route attempt from the mask and never stored
        # (tests/unit/test_out_of_region_drop.py).
        "dropped_edit_ids",
        # R3-MERGED-VLM M3b: route-only like the A3 overlays. The admitted rewrite is bound by
        # the review bundle digest the authorization stores, re-read from the durable bundle
        # per attempt, and never serialized into authorization bytes (the encode refusal and
        # the real store round trip: tests/unit/test_edit_rewrite_route.py).
        "rewritten_intent",
        # E1c: route-only like the mask. The user-supplied references are re-read per attempt
        # from the job's own digest-checked artifacts and never serialized into authorization
        # bytes (tests/unit/test_user_supplied_references.py).
        "user_references",
        # AUD-036: restored per attempt from the request-bound review bundle.
        "edit_reference_plan",
        # EDITTEXT (decision 1064): omitted when None so earlier authorization bytes stay
        # unchanged; when set it is stored and the registry rebuilds it from the profile and the
        # stored request (tests/unit/test_editor_text_direct.py).
        "editor_text",
    }
    assert {field.name for field in fields(SupportAssemblyEvidence)} == set(_EVIDENCE_FIELDS) | {
        "evidence_id",
        "reviewed",
        "frozen",
        "protected_masks",
        "protected_evidence_complete",
        "reference_bindings",
        "reference_images",
        "plural_candidates",
        "preview_artifact_id",
        "preview_sha256",
        # N055: bound by the v3 authorization codec and recomputed from the stored
        # preview, ledger and plan on every resolution (tests/unit/test_relation_envelope.py).
        "relation_envelopes",
        # Decision 304: method B SAM source counts, bound by the v2/v3 codec (omitted when
        # empty) and read by F4 only for the automatic reviewer of the same job and source
        # (tests/unit/test_relative_count_method.py).
        "count_sources",
        # T-LANG-MODEL-FIRST G2d: the ledger's checked count readings and planner language tags,
        # bound by one digest; the codec omits all three while empty so legacy bytes stay
        # (tests/unit/test_count_reading_carrier.py, test_count_reading_edit_path.py).
        "count_readings",
        "count_languages",
        "count_readings_sha256",
    }
    assert set(ReferenceBinding.model_fields) == set(_REFERENCE_FIELDS)
    assert set(ReviewedVisualContext.model_fields) == {
        key.removeprefix("visual_context.")
        for key in _NESTED_BINDINGS
        if key.startswith("visual_context.")
    }
    assert set(AuditPlanValidationContext.model_fields) == {
        "original_prompt",
        "policy",
        "reference_ids",
        "reference_requirement_allowlist",
        "user_selection_sources",
        # Decision 289a: a validation permission derived from the deployment's configured
        # placement mode at each validation; never read from stored authorization bytes.
        "editor_placed_permitted",
        # R-259: the change-kind gate is built from the request grants, the deployment ceiling
        # and the trusted ledger by each audit invocation; never read from stored bytes (a
        # stored plan is re-bound by its hash, not re-gated).
        "change_kind_gate",
        # Decision 943: the attested requirement ids of a prompt_only job. Stored with the
        # context (omitted while empty) but never trusted: the registry recomputes them from the
        # stored request's digest-bound attestation text and refuses any difference
        # (tests/unit/test_attested_global_removal_revalidation.py).
        "attested_requirement_ids",
        # T19: COUNT requirement ids with CountReading.basis == "removed" permitted in merged
        # schema 0.7 COUNT removal edits (audit_service.AuditInvocation.validation_context);
        # omitted while empty (exclude_if) so legacy bytes stay unchanged, and validated on
        # AuditPlanValidationContext round-trip when set.
        "removed_count_requirement_ids",
        "approved_standard_sources",
        "system_default_sources",
        "knowledge_candidate_ids",
    }
    assert set(ReviewedPlanProvenance.model_fields) == {
        "replay_id",
        "plan_id",
        "evidence_source",
        "planner_provider_id",
        "planner_model_id",
        "prompt_revision",
        "prompt_sha256",
        "source_sha256",
        "config_sha256",
        "plan_sha256",
        "reviewed",
        "frozen",
        "reviewed_by",
    }
    assert {field.name for field in fields(ReferenceImageEvidence)} == {
        "data",
        "image_id",
        "reference_asset_id",
    }
    assert {field.name for field in fields(CandidateApproval)} == {
        "candidate_id",
        "sam_response_sha256",
    }
    assert {field.name for field in fields(ReviewedExecutionAuthorization)} == {
        "authorization_id",
        "actor_id",
        "job_id",
        "request_sha256",
        "review_bundle_sha256",
        "config_sha256",
        "service_id",
        "capability_id",
        "expires_at",
        "support_request",
        "visual_context",
        "audit_context",
        "created_at",
        "upgraded_from_version",
    }
