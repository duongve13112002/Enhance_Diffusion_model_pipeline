"""R-193 automatic ADD record: binding, replay, tamper and no-human-attestation checks.

The planning evidence is a labelled CPU double of a stopped Qwen placement plan; the job
store, registry and acceptor are the real implementations.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.audit_plan import AuditPlanValidationContext, PlacementPlanData
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.auto_reference_artifacts import StoredReply, store_replies
from image_correction.auto_reference_evidence import AutoReferenceEvidence
from image_correction.auto_reference_synthesis import canonical_sha256
from image_correction.automatic_placement import (
    AUTOMATIC_ADD_REASONS,
    AUTOMATIC_PLACEMENT_MEDIA_TYPE,
    AUTOMATIC_PROPOSAL_PREFIX,
    REASON_PROPOSAL_INVALID,
    accept_automatic_placement,
    decode_record,
    encode_record,
    planning_inputs,
    record_sha256,
)
from image_correction.automatic_review import AUTOMATIC_REVIEWER_ID, AutomaticRefusal
from image_correction.config import (
    AutomaticAddSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_gate import (
    CorrectionReviewBundle,
    PreEditorOutcome,
    PreEditorStatus,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionStoreLimits,
    DurableCorrectionJob,
)
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
)
from image_correction.reviewed_placement import decode_attestation_record
from tests.support.model_text import enable_fixture_reader, fixture_plan_reading
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, PlacementFixture, placement_fixture

ROOT = Path(__file__).resolve().parents[2]
CONFIG_SHA = "e" * 64


@dataclass
class AutomaticJob:
    store: CorrectionJobStore
    registry: ReviewedExecutionRegistry
    resolved: ResolvedRuntimeSettings
    job: DurableCorrectionJob
    fx: PlacementFixture
    outcome: PreEditorOutcome

    def accept(self, **override: Any) -> CorrectionReviewBundle:
        correction = self.resolved.settings.correction
        assert correction is not None
        arguments: dict[str, Any] = {
            "store": self.store,
            "registry": self.registry,
            "request": self.fx.proposal.parent_request,
            "job": self.job,
            "outcome": self.outcome,
            "planning": self.resolved.settings.placement_planning,
            "guard": self.resolved.settings.placement_semantic_guard,
            "limits": correction.review.automatic_add,
            "config_sha256": CONFIG_SHA,
            "service_id": correction.candidate_policy.ordered_service_ids[0],
            "capability_id": "test-capability",
            "editor_seed": correction.review.placement_editor_seed,
        }
        arguments.update(override)
        return accept_automatic_placement(**arguments)


def resolved_settings(fx: PlacementFixture, **automatic: Any) -> ResolvedRuntimeSettings:
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    payload["placement_planning"] = fx.proposal.placement_settings.model_dump(mode="python")
    payload["placement_semantic_guard"] = TEST_GUARD.model_dump(mode="python")
    payload["correction"]["review"]["automatic_add"].update(automatic)
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), ROOT)


def automatic_job(
    tmp_path: Path, case: str = "A3", *, user_mask: bytes | None = None, **automatic: Any
) -> AutomaticJob:
    """The stopped ADD job; ``user_mask`` stores a labelled mask bound into the job digest."""

    from image_correction.correction_runtime import correction_request_sha256

    fx = placement_fixture(case)  # type: ignore[arg-type]
    proposal = fx.proposal
    resolved = resolved_settings(fx, **automatic)
    request_sha256 = (
        proposal.parent_request_sha256
        if user_mask is None
        else correction_request_sha256(
            proposal.parent_request,
            source_bytes=fx.source_bytes,
            reference_bundle=None,
            user_mask=user_mask,
        )
    )
    store = CorrectionJobStore(
        ROOT,
        tmp_path / "jobs.sqlite3",
        tmp_path / "artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=1000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=0,
        ),
    )
    job, _ = store.create_job(
        proposal.parent_job_id,
        actor_id=proposal.parent_actor_id,
        idempotency_key="automatic-add-submit",
        request_sha256=request_sha256,
        candidate_review_mode="automatic",
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
        job = store.transition(job.job_id, state, expected_etag=job.etag)
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        proposal.parent_request.model_dump_json().encode("utf-8"),
    )
    if user_mask is not None:
        store.add_artifact(job.job_id, CorrectionArtifactKind.USER_MASK, "image/png", user_mask)
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.SOURCE_IMAGE,
        proposal.source_media_type,
        fx.source_bytes,
    )
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        fx.stopped_evidence_bytes,
    )
    registry = ReviewedExecutionRegistry(store, config_sha256=CONFIG_SHA, resolved=resolved)
    ledger, evidence, _ = planning_inputs(fx.stopped_evidence_bytes)
    raw = json.loads(fx.stopped_evidence_bytes)
    # The labelled fixture bytes do not survive the outcome's own digest validator, so the
    # stopped outcome is rebuilt from the decoded parts without re-running it.
    outcome = PreEditorOutcome.model_construct(
        placement_proposal=evidence,
        ledger=ledger,
        auto_references=None,
        placement_receipt=QwenAuditExecutionReceipt.model_validate(raw["placement_receipt"]),
    )
    return AutomaticJob(store, registry, resolved, job, fx, outcome)


def stored_record(value: AutomaticJob) -> tuple[Any, bytes]:
    (item,) = (
        x
        for x in value.store.artifacts_for_job(value.job.job_id)
        if x.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
    )
    return item, value.store.read_artifact(item.artifact_id)


def test_acceptance_stores_one_automatic_record_and_returns_a_bundle(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    bundle = value.accept()
    assert isinstance(bundle, CorrectionReviewBundle)
    item, payload = stored_record(value)
    assert item.media_type == AUTOMATIC_PLACEMENT_MEDIA_TYPE
    record = decode_record(payload)
    assert record.actor_id == AUTOMATIC_REVIEWER_ID == "automatic-mode"
    assert record.job_id == value.job.job_id
    assert record.request_sha256 == value.job.request_sha256
    assert record.source_width == record.source_height == 8
    assert record.boxes == ((250, 250, 750, 750),)
    assert bundle.audit_plan_sha256 == record.plan_sha256


def test_the_automatic_selection_is_never_an_f4_publication(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    kinds = {x.kind for x in value.store.artifacts_for_job(value.job.job_id)}
    assert CorrectionArtifactKind.PLACEMENT_PROPOSAL not in kinds
    assert value.store.placement_for_child(value.job.job_id) is None
    assert all(not x.value.startswith("placement") for x in kinds if "attest" in x.value)


def test_registry_resolves_an_automatic_id_that_cannot_be_an_f4_id(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    resolved = value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)
    assert resolved is not None
    assert resolved.proposal_id.startswith(AUTOMATIC_PROPOSAL_PREFIX)
    assert not resolved.proposal_id.startswith("placement-")


def test_automatic_record_is_not_decodable_as_a_human_attestation(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    _, payload = stored_record(value)
    for media_type in (AUTOMATIC_PLACEMENT_MEDIA_TYPE, "application/json"):
        for kind in ("placement_attestation", "placement_source_attestation"):
            with pytest.raises(Exception):  # noqa: B017 - any refusal proves rejection
                decode_attestation_record(kind, media_type, payload)


def test_record_replayed_on_another_job_fails_closed(tmp_path: Path) -> None:
    first = automatic_job(tmp_path / "a")
    first.accept()
    _, payload = stored_record(first)
    second = automatic_job(tmp_path / "b")
    second.store.add_artifact(
        second.job.job_id,
        CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
        AUTOMATIC_PLACEMENT_MEDIA_TYPE,
        payload,
    )
    # Same request bytes, different job id: the record's job binding must not verify.
    other = second.store.create_job(
        "other-job",
        actor_id=second.job.actor_id,
        idempotency_key="replay-other",
        request_sha256=second.job.request_sha256,
        candidate_review_mode="automatic",
        deadline_at=second.job.deadline_at,
    )[0]
    second.store.add_artifact(
        other.job_id,
        CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
        AUTOMATIC_PLACEMENT_MEDIA_TYPE,
        payload,
    )
    with pytest.raises(ReviewedAuthorizationError):
        second.registry.resolve_placement(other.job_id, actor_id=other.actor_id)


def test_tampered_record_fails_closed(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    item, payload = stored_record(value)
    record = decode_record(payload)
    forged = record.model_copy(update={"boxes": ((0, 0, 900, 900),)})
    value.store.add_artifact(
        value.job.job_id,
        CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
        AUTOMATIC_PLACEMENT_MEDIA_TYPE,
        encode_record(forged),
    )
    assert item.artifact_id
    with pytest.raises(ReviewedAuthorizationError):
        value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)


def test_injected_extra_fields_are_refused(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    _, payload = stored_record(value)
    document = json.loads(payload)
    document["human_attested"] = True
    with pytest.raises(Exception):  # noqa: B017 - any refusal proves rejection
        decode_record(json.dumps(document).encode("utf-8"))
    duplicate = payload.replace(b'"actor_id"', b'"actor_id":"automatic-mode","actor_id"', 1)
    with pytest.raises(Exception):  # noqa: B017
        decode_record(duplicate)


def test_a_human_actor_label_is_refused_in_the_record(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    _, payload = stored_record(value)
    document = json.loads(payload)
    document["actor_id"] = "reviewer-1"
    with pytest.raises(Exception):  # noqa: B017
        decode_record(json.dumps(document).encode("utf-8"))


def test_record_binds_source_size_and_hashes(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    _, payload = stored_record(value)
    record = decode_record(payload)
    request = value.fx.proposal.parent_request
    assert record.source_sha256 == request.source_sha256
    assert (record.source_width, record.source_height) == (
        request.source_size.width,
        request.source_size.height,
    )
    assert record_sha256(payload) != record.plan_sha256


def test_changed_limits_in_live_configuration_fail_closed(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    narrower = resolved_settings(value.fx, max_area_fraction=0.2)
    registry = ReviewedExecutionRegistry(value.store, config_sha256=CONFIG_SHA, resolved=narrower)
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)


def test_a_wrong_actor_cannot_resolve_the_automatic_record(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    with pytest.raises(ReviewedAuthorizationError):
        value.registry.resolve_placement(value.job.job_id, actor_id="someone-else")


def test_acceptance_refuses_when_automatic_add_is_not_enabled(tmp_path: Path) -> None:
    value = automatic_job(tmp_path, enabled=False)
    with pytest.raises(AutomaticRefusal) as caught:
        value.accept()
    assert caught.value.gate_id == "G02"


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"max_area_fraction": 0.2}, "automatic_add_area_out_of_range"),
        ({"min_aspect": 1.5}, "automatic_add_aspect_out_of_range"),
    ],
)
def test_limit_overrides_end_acceptance_with_a_fine_grained_reason(
    tmp_path: Path, override: dict[str, float], reason: str
) -> None:
    value = automatic_job(tmp_path)
    limits = value.resolved.settings.correction.review.automatic_add
    assert isinstance(limits, AutomaticAddSettings)
    with pytest.raises(AutomaticRefusal) as caught:
        value.accept(limits=limits.model_copy(update=override))
    assert caught.value.reason_code == reason
    assert reason in AUTOMATIC_ADD_REASONS
    assert caught.value.gate_id == "G02"


def test_counted_request_stores_exactly_the_requested_number(tmp_path: Path) -> None:
    value = automatic_job(tmp_path, "C05")
    value.accept()
    _, payload = stored_record(value)
    assert len(decode_record(payload).boxes) == 3


def test_an_empty_or_invalid_reply_ends_with_a_proposal_reason(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    broken = value.outcome.model_copy(update={"placement_proposal": None})
    with pytest.raises(AutomaticRefusal) as caught:
        value.accept(outcome=broken)
    assert caught.value.reason_code == "automatic_add_proposal_invalid"


def _auto_reference_job(
    tmp_path: Path,
    *,
    store_reply: bool = True,
    with_answerers: bool = True,
    evidence_override: dict[str, Any] | None = None,
    plan_override_instruction: str | None = None,
) -> tuple[AutomaticJob, AutoReferenceEvidence]:
    value = automatic_job(tmp_path / "seed")
    payload = value.resolved.settings.model_dump(mode="python")
    enable_fixture_reader(payload)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), ROOT)
    request = value.fx.proposal.parent_request
    raw = json.loads(value.fx.stopped_evidence_bytes)
    evidence = value.outcome.placement_proposal
    ledger = value.outcome.ledger
    assert evidence is not None and ledger is not None
    data = PlacementPlanData.validate_payload(
        evidence.candidate_plan_payload,
        context=AuditPlanValidationContext(
            original_prompt=request.original_prompt, policy=request.policy
        ),
    )
    edit_id = data.edits[0].id
    req_id = ledger.requirements[0].id
    ref_sha = "b" * 64
    reading = fixture_plan_reading(
        data,
        {edit_id: [req_id]},
        original=request.original_prompt,
        roster=(request.source_sha256, ref_sha),
        resolved=resolved,
        allow_cloud=False,
    )
    if plan_override_instruction is not None:
        edits = tuple(
            item.model_copy(update={"instruction": plan_override_instruction})
            for item in evidence.edits
        )
        plan_payload = dict(evidence.candidate_plan_payload)
        plan_edits = [dict(e) for e in plan_payload["edits"]]
        plan_edits[0]["change_instruction"] = plan_override_instruction
        plan_payload["edits"] = plan_edits
        evidence = evidence.model_copy(
            update={"edits": edits, "candidate_plan_payload": plan_payload}
        )
        raw["placement_proposal"] = evidence.model_dump(mode="json")
    from datetime import UTC, datetime, timedelta

    from image_correction.correction_jobs import CorrectionJobStore, CorrectionStoreLimits
    from image_correction.correction_runtime import correction_request_sha256

    fresh_store = CorrectionJobStore(
        ROOT,
        tmp_path / "jobs.sqlite3",
        tmp_path / "artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=1000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=0,
        ),
    )
    req_sha = correction_request_sha256(
        request, source_bytes=value.fx.source_bytes, reference_bundle=None
    )
    fresh_job, _ = fresh_store.create_job(
        value.fx.proposal.parent_job_id,
        actor_id=value.fx.proposal.parent_actor_id,
        idempotency_key="auto-ref-job",
        request_sha256=req_sha,
        candidate_review_mode="automatic",
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
        fresh_job = fresh_store.transition(fresh_job.job_id, state, expected_etag=fresh_job.etag)
    fresh_store.add_artifact(
        fresh_job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        request.model_dump_json().encode("utf-8"),
    )
    fresh_store.add_artifact(
        fresh_job.job_id,
        CorrectionArtifactKind.SOURCE_IMAGE,
        value.fx.proposal.source_media_type,
        value.fx.source_bytes,
    )
    reply_content = json.dumps(evidence.reply_payload)
    reply_sha = hashlib.sha256(reply_content.encode("utf-8")).hexdigest()
    if store_reply:
        store_replies(
            fresh_store,
            fresh_job.job_id,
            (StoredReply(stage="placement", sha256=reply_sha, content=reply_content),),
        )
    ev_payload: dict[str, Any] = {
        "schema_version": "auto-reference-evidence-v1",
        "trigger": "on_vlm_mismatch",
        "ledger_sha256": ledger.sha256,
        "destination": "local",
        "bundle_id": f"autobundle-{ref_sha[:24]}",
        "bundle_sha256": ref_sha,
        "threshold_set_digest": "c" * 64,
        "request_sha256": ledger.original_prompt_sha256,
        "keywords": [
            {
                "keyword_id": "K1",
                "requirement_id": req_id,
                "query": "a hat",
                "stated_attributes": (),
                "stated_facets": (),
                "facet_constraint": "facet_unconstrained",
                "resolution": "matched",
                "audit_verdict": "absent",
                "reference_consistency": "consistent",
                "decision": "reference_edit",
                "decision_reason": "covered_edit",
                "edit_ids": (edit_id,),
            }
        ],
        "excluded": (),
        "retrieval_failure": None,
        "audit_calls": 0,
        "audit_response_sha256s": (),
        "placement_response_sha256s": (reply_sha,),
        "plan_synthesis": None,
        "model_text_reading": reading.model_dump(mode="python"),
        "cap_reasons": (),
    }
    if evidence_override:
        ev_payload.update(evidence_override)
    auto_ev = AutoReferenceEvidence.model_validate(ev_payload)
    raw["auto_references"] = auto_ev.model_dump(mode="json")
    if with_answerers:
        raw["placement_answerers"] = ["qwen35-2b"]
    updated_bytes = json.dumps(raw, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    fresh_store.add_artifact(
        fresh_job.job_id,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        "application/json",
        updated_bytes,
    )
    fresh_registry = ReviewedExecutionRegistry(
        fresh_store, config_sha256=CONFIG_SHA, resolved=resolved
    )
    value = replace(
        value,
        store=fresh_store,
        job=fresh_job,
        resolved=resolved,
        registry=fresh_registry,
        outcome=PreEditorOutcome.model_construct(
            status=PreEditorStatus.NEEDS_REVIEW,
            placement_proposal=evidence,
            ledger=ledger,
            auto_references=auto_ev,
            placement_receipt=QwenAuditExecutionReceipt.model_validate(raw["placement_receipt"]),
            placement_answerers=("qwen35-2b",) if with_answerers else (),
        ),
    )
    return value, auto_ev


def test_an_auto_reference_plan_is_accepted_and_bound_by_digest(tmp_path: Path) -> None:
    plain = automatic_job(tmp_path / "plain")
    plain.accept()
    _, plain_payload = stored_record(plain)
    assert "auto_references_sha256" not in json.loads(plain_payload)

    value, auto_ev = _auto_reference_job(tmp_path / "auto")
    bundle = value.accept()
    assert bundle.auto_references == auto_ev
    _, payload = stored_record(value)
    record = decode_record(payload)
    expected_sha = canonical_sha256(auto_ev.model_dump(mode="json"))
    assert record.auto_references_sha256 == expected_sha
    assert expected_sha and len(expected_sha) == 64
    assert value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)
    assert value.store.add_artifact(
        value.job.job_id,
        CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
        "application/json",
        bundle.model_dump_json().encode("utf-8"),
    )
    binding = value.registry._stored_review_binding(
        value.job.job_id,
        AuditPlanValidationContext(
            original_prompt=value.fx.proposal.parent_request.original_prompt,
            policy=value.fx.proposal.parent_request.policy,
        ),
    )
    assert binding["auto_references"] == auto_ev


def test_attack_01_swapped_auto_references_across_artifacts_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Swapped outcome.auto_references vs PLANNING_EVIDENCE refuses at accept.
    mismatch_job, auto_ev = _auto_reference_job(tmp_path / "mismatched")
    swapped = auto_ev.model_copy(
        update={"keywords": (auto_ev.keywords[0].model_copy(update={"query": "another hat"}),)}
    )
    with pytest.raises(AutomaticRefusal) as caught:
        mismatch_job.accept(
            outcome=mismatch_job.outcome.model_copy(update={"auto_references": swapped})
        )
    assert caught.value.gate_id == "G02"
    assert caught.value.reason_code == REASON_PROPOSAL_INVALID

    # Tampered AUTOMATIC_PLACEMENT.auto_references_sha256 refuses at resolve_placement.
    tampered_record_job, _ = _auto_reference_job(tmp_path / "record-tamper")
    bundle = tampered_record_job.accept()
    rec_art = next(
        item
        for item in tampered_record_job.store.artifacts_for_job(tampered_record_job.job.job_id)
        if item.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
    )
    forged_bytes = encode_record(
        decode_record(tampered_record_job.store.read_artifact(rec_art.artifact_id)).model_copy(
            update={"auto_references_sha256": "0" * 64}
        )
    )
    real_read = tampered_record_job.store.read_artifact
    monkeypatch.setattr(
        tampered_record_job.store,
        "read_artifact",
        lambda artifact_id: (
            forged_bytes if artifact_id == rec_art.artifact_id else real_read(artifact_id)
        ),
    )
    with pytest.raises(ReviewedAuthorizationError):
        tampered_record_job.registry.resolve_placement(
            tampered_record_job.job.job_id, actor_id=tampered_record_job.job.actor_id
        )

    # Tampered PLAN_REVIEW_BUNDLE.auto_references vs PLANNING_EVIDENCE refuses in binding.
    tampered_bundle_job, _ = _auto_reference_job(tmp_path / "bundle-tamper")
    good_bundle = tampered_bundle_job.accept()
    bad_bundle = good_bundle.model_copy(update={"auto_references": None})
    tampered_bundle_job.store.add_artifact(
        tampered_bundle_job.job.job_id,
        CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
        "application/json",
        bad_bundle.model_dump_json().encode("utf-8"),
    )
    with pytest.raises(ReviewedAuthorizationError):
        tampered_bundle_job.registry._stored_review_binding(
            tampered_bundle_job.job.job_id,
            AuditPlanValidationContext(
                original_prompt=tampered_bundle_job.fx.proposal.parent_request.original_prompt,
                policy=tampered_bundle_job.fx.proposal.parent_request.policy,
            ),
        )
    assert bundle


def test_attack_02_smuggled_plan_synthesis_and_invariant_violations_fail_closed(
    tmp_path: Path,
) -> None:
    # Missing semantic guard fails closed.
    no_guard, _ = _auto_reference_job(tmp_path / "no-guard")
    with pytest.raises(AutomaticRefusal) as caught:
        no_guard.accept(guard=None)
    assert caught.value.reason_code == REASON_PROPOSAL_INVALID

    # Extra model_text_reading with no bundle/reference_edit fails closed.
    _orphan_reading_job, orphan_ev = _auto_reference_job(tmp_path / "orphan-good")
    assert orphan_ev.model_text_reading is not None
    orphan_bad, _ = _auto_reference_job(
        tmp_path / "orphan-bad",
        evidence_override={
            "bundle_id": None,
            "bundle_sha256": None,
            "threshold_set_digest": None,
            "request_sha256": None,
            "retrieval_failure": "unavailable",
            "keywords": [
                {
                    **orphan_ev.keywords[0].model_dump(mode="python"),
                    "resolution": "retrieval_unavailable",
                    "audit_verdict": "not_audited",
                    "reference_consistency": "not_audited",
                    "decision": "text_only",
                    "decision_reason": "retrieval_unavailable",
                    "edit_ids": (),
                }
            ],
            "cap_reasons": ("auto_reference_retrieval_unavailable",),
            "model_text_reading": orphan_ev.model_text_reading.model_dump(mode="python"),
        },
    )
    with pytest.raises(AutomaticRefusal) as caught_orphan:
        orphan_bad.accept()
    assert caught_orphan.value.reason_code == REASON_PROPOSAL_INVALID

    # Smuggled plan_synthesis inside automatic ADD auto_references fails closed.
    synth_job, _ = _auto_reference_job(
        tmp_path / "synth",
        evidence_override={
            "plan_synthesis": {
                "base_plan_sha256": "a" * 64,
                "final_plan_sha256": "b" * 64,
                "base_recommendation": "edit",
                "base_coverage_notes": "All observed.",
                "requirement_restores": [],
                "edit_restores": [
                    {"edit_id": "edit_synth", "change_instruction": "Original instruction."}
                ],
                "rewritten_edit_ids": ["edit_synth"],
                "synthesized_edits": [],
            }
        },
    )
    with pytest.raises(AutomaticRefusal) as caught_syn:
        synth_job.accept()
    assert caught_syn.value.reason_code == REASON_PROPOSAL_INVALID

    # Non-T3 instruction on ADD edit fails verify_auto_plan -> refused.
    non_t3_job, _ = _auto_reference_job(
        tmp_path / "non-t3",
        plan_override_instruction="Draw the hat freely on the head.",
    )
    with pytest.raises(AutomaticRefusal) as caught_t3:
        non_t3_job.accept()
    assert caught_t3.value.reason_code == REASON_PROPOSAL_INVALID


def test_attack_03_tampered_model_text_reading_and_writer_impersonation_fail_closed(
    tmp_path: Path,
) -> None:
    # Missing model_text_reading when reference_edit is present -> refused.
    missing_reading, _ = _auto_reference_job(
        tmp_path / "no-reading",
        evidence_override={"model_text_reading": None},
    )
    with pytest.raises(AutomaticRefusal) as caught:
        missing_reading.accept()
    assert caught.value.reason_code == REASON_PROPOSAL_INVALID

    # Wrong roster[0] source digest -> refused.
    _bad_roster_job, auto_ev = _auto_reference_job(tmp_path / "bad-roster")
    assert auto_ev.model_text_reading is not None
    bad_roster_reading = auto_ev.model_text_reading.model_copy(
        update={"roster": ("f" * 64, "b" * 64)}
    )
    bad_roster_job2, _ = _auto_reference_job(
        tmp_path / "bad-roster-2",
        evidence_override={"model_text_reading": bad_roster_reading.model_dump(mode="python")},
    )
    with pytest.raises(AutomaticRefusal) as caught_roster:
        bad_roster_job2.accept()
    assert caught_roster.value.reason_code == REASON_PROPOSAL_INVALID

    # Writer impersonation (writers[0].model_id != placement_receipt.model_id) -> refused.
    _good_job, good_ev = _auto_reference_job(tmp_path / "writer-good")
    assert good_ev.model_text_reading is not None
    impersonated = good_ev.model_text_reading.model_copy(
        update={
            "writers": tuple(
                w.model_copy(update={"model_id": "other-model"})
                for w in good_ev.model_text_reading.writers
            )
        }
    )
    impersonated_job, _ = _auto_reference_job(
        tmp_path / "writer-bad",
        evidence_override={"model_text_reading": impersonated.model_dump(mode="python")},
    )
    with pytest.raises(AutomaticRefusal) as caught_writer:
        impersonated_job.accept()
    assert caught_writer.value.reason_code == REASON_PROPOSAL_INVALID

    # Missing placement_answerers in PLANNING_EVIDENCE -> refused.
    no_answerers_job, _ = _auto_reference_job(tmp_path / "no-answerers", with_answerers=False)
    with pytest.raises(AutomaticRefusal) as caught_ans:
        no_answerers_job.accept()
    assert caught_ans.value.reason_code == REASON_PROPOSAL_INVALID


def test_reason_codes_are_closed_constants_without_prompt_text() -> None:
    for code in AUTOMATIC_ADD_REASONS:
        assert code.startswith("automatic_add_")
        assert len(code) <= 64
    assert replace  # imported helper kept for sibling tests


def test_changed_word_quantity_cannot_reuse_the_stored_selection(tmp_path: Path) -> None:
    value = automatic_job(tmp_path, "C05")
    request = value.fx.proposal.parent_request
    injected = request.model_copy(
        update={"original_prompt": request.original_prompt + " add nine more children"}
    )
    with pytest.raises(AutomaticRefusal) as raised:
        value.accept(request=injected)
    assert raised.value.reason_code == REASON_PROPOSAL_INVALID


@pytest.mark.parametrize(
    "suffix", [" add 9 more children", " thêm trẻ", " 空", " R2-D2", " \u0301"]
)
@pytest.mark.parametrize("field", ["original_prompt", "enhanced_prompt"])
def test_changed_source_cannot_reuse_a_stored_model_reading(
    tmp_path: Path, suffix: str, field: str
) -> None:
    value = automatic_job(tmp_path, "C05")
    request = value.fx.proposal.parent_request
    injected = request.model_copy(update={field: (getattr(request, field) or "") + suffix})
    with pytest.raises(AutomaticRefusal) as raised:
        value.accept(request=injected)
    assert raised.value.reason_code == REASON_PROPOSAL_INVALID


def test_a_stored_record_that_still_carries_a_removed_limit_is_refused(tmp_path: Path) -> None:
    # R-195: an old record embedding the removed `max_placements` limit must not be accepted
    # silently as if the field were absent; the strict decode names it as unknown.
    value = automatic_job(tmp_path)
    value.accept()
    _, payload = stored_record(value)
    raw = json.loads(payload)
    assert "max_placements" not in raw["limits"]
    raw["limits"]["max_placements"] = 3
    old = json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    with pytest.raises(ValueError):
        decode_record(old)
    del raw["limits"]["max_placements"]
    raw["limits"]["max_added_instances"] = 3
    old = json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    with pytest.raises(ValueError):
        decode_record(old)


def test_a_record_bound_to_another_route_fails_closed(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    with pytest.raises(AutomaticRefusal) as raised:
        value.accept(service_id="another-editor")
    assert raised.value.reason_code == REASON_PROPOSAL_INVALID
    with pytest.raises(ReviewedAuthorizationError):
        value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)


def test_registry_refuses_a_stored_record_on_a_non_automatic_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    stored = value.store.get_job(value.job.job_id)
    assert stored is not None
    # Only the automatic-mode acceptor writes the artifact; a job of another mode that holds
    # one (store tampering) must still be refused at resolution.
    other = replace(stored, candidate_review_mode="always_review")
    monkeypatch.setattr(value.store, "get_job", lambda _job_id: other)
    with pytest.raises(ReviewedAuthorizationError, match="job binding changed"):
        value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)


def test_registry_resolves_the_same_record_on_an_automatic_job(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    value.accept()
    assert value.registry.resolve_placement(value.job.job_id, actor_id=value.job.actor_id)
