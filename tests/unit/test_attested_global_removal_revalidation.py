"""Decision 943 (R-261, R-260), promrv F1: a stored ``prompt_only`` plan survives re-validation.

Fail-closed invariant under test: a whole-image removal plan is accepted at a site that re-validates
a stored plan (the operator's gate-less context, the stored review bundle, the registry binding, the
region approval, the capacity-one executor) only when the REQUEST'S OWN digest-bound attestation
names every requirement the removal edit binds. The policy flag alone, an edit-flow request (no
attestation text), an attestation bound to another row, a tampered text, a caller context that
claims other ids and a removal that names a row the ledger does not allow all stay refused.

Labelled doubles only: the audit transport is scripted and the review store is a read-only stand-in
that serves one stored bundle; the plan, the context builder, the bundle validator, the registry
binding check and the region approval are the real code.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.contracts import CorrectionRequest
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_review_operator import (
    OperatorReviewError,
    _bound_attested_ids,
    _durable_review_bundle,
    _reference_context,
)
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.global_edits import approved_global_regions
from image_correction.observation_audit import (
    ATTESTED_VIOLATIONS_JSON,
    ATTESTED_VIOLATIONS_SHA256,
    AttestedViolation,
    ObservationAuditError,
    attested_violations_json,
    attested_violations_sha256,
    bound_attested_violations,
)
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
)
from image_correction.support_assembly import policy_sha256
from tests.integration.test_qwen_audit_service import request_and_source
from tests.unit.test_attested_global_removal import _plan, removal_policy
from tests.unit.test_attested_violations import fact, hat_ledger
from tests.unit.test_observation_audit import policy

NO_REFERENCES = SimpleNamespace(destination_bindings=())


def _metadata(facts: tuple[AttestedViolation, ...], *, text: bool = True) -> dict[str, Any]:
    """What the generation adapter writes for route ``prompt_only`` (digest alone otherwise)."""

    values: dict[str, Any] = {"generator": "fixture"}
    if facts:
        values[ATTESTED_VIOLATIONS_SHA256] = attested_violations_sha256(facts)
        if text:
            values[ATTESTED_VIOLATIONS_JSON] = attested_violations_json(facts)
    return values


def _request(
    root: Path,
    *,
    flag: bool = True,
    facts: tuple[AttestedViolation, ...] = (),
    metadata: dict[str, Any] | None = None,
) -> CorrectionRequest:
    request, _ = request_and_source(root, "attested-global")
    prompt, *_ = hat_ledger()
    return request.model_copy(
        update={
            "original_prompt": prompt,
            "policy": removal_policy() if flag else policy(max_extra_vlm_calls=0),
            "upstream_metadata": _metadata(facts) if metadata is None else metadata,
        }
    )


class _Store:
    """Read-only stand-in that serves exactly one stored review bundle."""

    def __init__(self, raw: bytes) -> None:
        self.raw = raw
        self.record = SimpleNamespace(
            kind=CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
            sha256=hashlib.sha256(raw).hexdigest(),
            artifact_id="bundle-1",
        )

    def get_job(self, _job_id: str) -> Any:
        return SimpleNamespace(actor_id="actor-1")

    def artifacts_for_job(self, _job_id: str) -> list[Any]:
        return [self.record]

    def read_artifact(self, _artifact_id: str) -> bytes:
        return self.raw


def _stored(project_tmp: Path, request: CorrectionRequest) -> tuple[Any, Any, str, AuditPlan, Any]:
    """The real prompt_only plan as a stored bundle of ``request`` and its reading composition."""

    execution, negative, _, _ = _plan(project_tmp)
    _, ledger, _, _ = hat_ledger()
    plan = execution.plan
    bundle = CorrectionReviewBundle(
        request_id=request.request_id,
        original_prompt_id=ledger.original_prompt_id,
        original_prompt_sha256=ledger.original_prompt_sha256,
        enhanced_prompt_id=ledger.enhanced_prompt_id,
        enhanced_prompt_sha256=ledger.enhanced_prompt_sha256,
        source_image_id=request.source_image_id,
        source_sha256=request.source_sha256,
        policy_sha256=policy_sha256(request.policy),
        ledger_sha256=ledger.sha256,
        ledger=ledger,
        audit_plan_sha256=canonical_plan_sha256(plan),
        audit_plan=plan,
        reconciliation=reconcile_audit_plan(ledger, plan),
        qwen_live_receipt=None,
    )
    store = _Store(bundle.model_dump_json().encode("utf-8"))
    composition = SimpleNamespace(
        runtime=SimpleNamespace(store=store),
        resolved=None,
        registry=SimpleNamespace(resolve_placement=lambda *_a, **_k: None),
    )
    return composition, store, negative, plan, ledger


# --- the attestation text: bound by the request digest, canonical, fail closed --------------------


def test_the_bound_text_round_trips_and_an_absent_one_binds_nothing() -> None:
    _, _, negative, carrier = hat_ledger()
    facts = (fact(negative, "escalated"),)
    assert bound_attested_violations(_metadata(facts)) == facts
    assert bound_attested_violations(_metadata(())) == ()
    assert bound_attested_violations(None) == ()
    # The digest alone (route sam_mask) never yields facts.
    assert bound_attested_violations(_metadata(facts, text=False)) == ()
    assert carrier != negative


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m: m.update({ATTESTED_VIOLATIONS_SHA256: "0" * 64}),
        lambda m: m.pop(ATTESTED_VIOLATIONS_SHA256),
        lambda m: m.update({ATTESTED_VIOLATIONS_JSON: 7}),
        lambda m: m.update({ATTESTED_VIOLATIONS_JSON: "["}),
    ],
    ids=["digest-differs", "digest-missing", "not-text", "not-json"],
)
def test_a_text_the_request_digest_does_not_bind_is_refused(mutate: Any) -> None:
    _, _, negative, _ = hat_ledger()
    values = _metadata((fact(negative),))
    mutate(values)
    with pytest.raises(ObservationAuditError):
        bound_attested_violations(values)


@pytest.mark.parametrize(
    "document",
    [
        [
            {
                "requirement_id": "n",
                "verdict": "satisfied",
                "provider_id": "claude",
                "route": "direct",
            }
        ],
        [{"requirement_id": "n", "verdict": "violated", "provider_id": "claude", "route": "x"}],
        [{"requirement_id": "n", "verdict": "violated", "provider_id": "claude"}],
        [
            {
                "requirement_id": "n",
                "verdict": "violated",
                "provider_id": "claude",
                "route": "direct",
                "x": 1,
            }
        ],
        {"requirement_id": "n"},
    ],
    ids=["verdict", "route", "missing-key", "extra-key", "not-a-list"],
)
def test_a_correctly_hashed_but_malformed_document_is_refused(document: Any) -> None:
    text = json.dumps(document, sort_keys=True, separators=(",", ":"))
    values = {
        ATTESTED_VIOLATIONS_JSON: text,
        ATTESTED_VIOLATIONS_SHA256: hashlib.sha256(text.encode()).hexdigest(),
    }
    with pytest.raises(ObservationAuditError):
        bound_attested_violations(values)


def test_a_non_canonical_text_is_refused_even_when_it_hashes() -> None:
    text = json.dumps(
        [
            {
                "requirement_id": "n",
                "verdict": "violated",
                "provider_id": "claude",
                "route": "direct",
            }
        ],
        indent=1,
    )
    values = {
        ATTESTED_VIOLATIONS_JSON: text,
        ATTESTED_VIOLATIONS_SHA256: hashlib.sha256(text.encode()).hexdigest(),
    }
    with pytest.raises(ObservationAuditError, match="canonical"):
        bound_attested_violations(values)


def test_the_context_ids_round_trip_the_stored_authorization_and_stay_off_the_old_bytes(
    project_tmp: Path,
) -> None:
    _, _, negative, _ = hat_ledger()
    bound = _reference_context(_request(project_tmp, facts=(fact(negative),)), NO_REFERENCES)
    stored = bound.model_dump(mode="json")
    assert stored["attested_requirement_ids"] == [negative]
    assert AuditPlanValidationContext.model_validate_json(json.dumps(stored)) == bound
    # An edit-flow context dumps exactly the bytes it dumped before this field existed.
    plain = _reference_context(_request(project_tmp, flag=False), NO_REFERENCES)
    assert "attested_requirement_ids" not in plain.model_dump(mode="json")


# --- F1: the operator's gate-less context re-validates the stored plan ---------------------------


def test_f1_the_stored_plan_revalidates_under_the_operator_context(project_tmp: Path) -> None:
    execution, negative, _, _ = _plan(project_tmp)
    plan = execution.plan
    payload = plan.model_dump(mode="json")
    request = _request(project_tmp, facts=(fact(negative),))
    context = _reference_context(request, NO_REFERENCES)
    assert context.change_kind_gate is None  # the operator never builds a gate
    assert context.attested_requirement_ids == {negative}
    again = AuditPlan.validate_payload(payload, context=context)
    assert canonical_plan_sha256(again) == canonical_plan_sha256(plan)
    # The promrv probe: the same context without the bound attestation still refuses (fail closed).
    gateless = AuditPlanValidationContext(
        original_prompt=request.original_prompt, policy=request.policy
    )
    with pytest.raises(ValueError, match="global_edit_not_permitted"):
        AuditPlan.validate_payload(payload, context=gateless)


def _refusal_requests(root: Path, negative: str, carrier: str) -> dict[str, CorrectionRequest]:
    return {
        # An edit-flow request: no flag, no attestation text.
        "edit-flow": _request(root, flag=False),
        # Flag without any attestation: the flag alone admits nothing.
        "flag-only": _request(root, flag=True),
        # Edit flow that happens to carry the text: the flag is off, so nothing is read.
        "text-without-flag": _request(root, flag=False, facts=(fact(negative),)),
        # An attestation bound to another row of the ledger.
        "other-row": _request(root, flag=True, facts=(fact(carrier),)),
    }


def test_f1_an_edit_flow_plan_of_the_same_shape_stays_refused_at_the_operator_context(
    project_tmp: Path,
) -> None:
    execution, negative, carrier, _ = _plan(project_tmp)
    payload = execution.plan.model_dump(mode="json")
    for label, request in _refusal_requests(project_tmp, negative, carrier).items():
        context = _reference_context(request, NO_REFERENCES)
        with pytest.raises(ValueError, match="global_edit_not_permitted"):
            AuditPlan.validate_payload(payload, context=context)
        assert label  # parametrised by label for the failure message


def test_a_tampered_attestation_text_refuses_the_operator_context(project_tmp: Path) -> None:
    _, negative, _, _ = _plan(project_tmp)
    values = _metadata((fact(negative),))
    values[ATTESTED_VIOLATIONS_SHA256] = "1" * 64
    request = _request(project_tmp, metadata=values)
    with pytest.raises(OperatorReviewError, match="not bound"):
        _reference_context(request, NO_REFERENCES)
    with pytest.raises(OperatorReviewError):
        _bound_attested_ids(request)
    # A flagless request never reads the text, so a tampered one cannot refuse an edit-flow job.
    assert _bound_attested_ids(_request(project_tmp, flag=False, metadata=values)) == frozenset()


# --- F1: the operator's stored-bundle read (the register_automatic_plan / mint re-validation) -----


def test_f1_the_stored_review_bundle_revalidates_for_the_prompt_only_request(
    project_tmp: Path,
) -> None:
    _, _, negative, _ = hat_ledger()
    request = _request(project_tmp, facts=(fact(negative),))
    composition, store, _, plan, _ = _stored(project_tmp, request)
    context = _reference_context(request, NO_REFERENCES)
    record, bundle = _durable_review_bundle(
        composition, "attested-global", store.record.sha256, context
    )
    assert record is store.record
    assert canonical_plan_sha256(bundle.audit_plan) == canonical_plan_sha256(plan)


def test_f1_the_stored_review_bundle_of_an_edit_flow_request_is_refused(project_tmp: Path) -> None:
    _, _, negative, carrier = hat_ledger()
    for label, request in _refusal_requests(project_tmp, negative, carrier).items():
        composition, store, *_ = _stored(project_tmp, request)
        context = _reference_context(request, NO_REFERENCES)
        with pytest.raises(OperatorReviewError, match="cannot be revalidated"):
            _durable_review_bundle(composition, "attested-global", store.record.sha256, context)
        assert label


# --- the registry binding: a caller's context is cross-checked against the stored request --------

_check = ReviewedExecutionRegistry._verify_attested_removal_binding


def test_the_registry_accepts_exactly_the_bound_attestation(project_tmp: Path) -> None:
    _, _, negative, _ = hat_ledger()
    request = _request(project_tmp, facts=(fact(negative),))
    _, _, _, plan, ledger = _stored(project_tmp, request)
    _check(plan, ledger, request, _reference_context(request, NO_REFERENCES))


def test_the_registry_refuses_a_context_that_claims_other_ids_or_none(project_tmp: Path) -> None:
    _, _, negative, carrier = hat_ledger()
    request = _request(project_tmp, facts=(fact(negative),))
    _, _, _, plan, ledger = _stored(project_tmp, request)
    good = _reference_context(request, NO_REFERENCES)
    for ids in (frozenset(), frozenset({negative, carrier}), frozenset({carrier})):
        with pytest.raises(ReviewedAuthorizationError, match="binding changed"):
            _check(plan, ledger, request, good.model_copy(update={"attested_requirement_ids": ids}))


def test_the_registry_refuses_the_removal_shape_for_every_edit_flow_request(
    project_tmp: Path,
) -> None:
    _, _, negative, carrier = hat_ledger()
    for label, request in _refusal_requests(project_tmp, negative, carrier).items():
        _, _, _, plan, ledger = _stored(project_tmp, request)
        context = _reference_context(request, NO_REFERENCES)
        with pytest.raises(ReviewedAuthorizationError, match=r"not attested|binding changed"):
            _check(plan, ledger, request, context)
        assert label


def test_the_registry_refuses_a_tampered_stored_request_text(project_tmp: Path) -> None:
    _, _, negative, _ = hat_ledger()
    values = _metadata((fact(negative),))
    request = _request(project_tmp, facts=(fact(negative),))
    _, _, _, plan, ledger = _stored(project_tmp, request)
    good = _reference_context(request, NO_REFERENCES)
    values[ATTESTED_VIOLATIONS_SHA256] = "2" * 64
    stored = request.model_copy(update={"upstream_metadata": values})
    with pytest.raises(ReviewedAuthorizationError, match="binding changed"):
        _check(plan, ledger, stored, good)


# --- the region approval and the executor read the same bound ids --------------------------------


def test_the_region_approval_and_the_executor_need_the_bound_ids(project_tmp: Path) -> None:
    from image_correction.openai_images_correction_route import _global_removal_only_plan

    execution, negative, carrier, _ = _plan(project_tmp)
    plan = execution.plan
    (region,) = plan.regions
    common: dict[str, Any] = {
        "request_permission": True,
        "deployment_permission": True,
        "attested_global_removal": True,
    }
    assert approved_global_regions(
        plan, attested_requirement_ids=frozenset({negative}), **common
    ) == {region.id}
    # The legacy structural re-check (None) stays for a plan a validating site already bound.
    assert approved_global_regions(plan, **common) == {region.id}
    for ids in (frozenset(), frozenset({carrier})):
        with pytest.raises(ValueError, match="global_edit_not_permitted"):
            approved_global_regions(plan, attested_requirement_ids=ids, **common)
        assert not _global_removal_only_plan(plan, ids)
    assert _global_removal_only_plan(plan, frozenset({negative}))


@pytest.mark.parametrize("flag", [True, False])
@pytest.mark.parametrize("bound", [True, False])
@pytest.mark.parametrize("other_row", [True, False])
def test_the_removal_is_admitted_only_with_the_flag_and_every_bound_id(
    project_tmp: Path, flag: bool, bound: bool, other_row: bool
) -> None:
    """The whole domain (2 x 2 x 2): one admitted cell, seven refused."""

    execution, negative, carrier, _ = _plan(project_tmp)
    ids = frozenset({carrier if other_row else negative}) if bound else frozenset()
    expected = flag and bound and not other_row
    try:
        approved_global_regions(
            execution.plan,
            request_permission=True,
            deployment_permission=True,
            attested_global_removal=flag,
            attested_requirement_ids=ids,
        )
        admitted = True
    except ValueError:
        admitted = False
    assert admitted is expected
