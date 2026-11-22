"""R-193 automatic ADD record: binding, replay, tamper and no-human-attestation checks.

The planning evidence is a labelled CPU double of a stopped Qwen placement plan; the job
store, registry and acceptor are the real implementations.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.audit_service import QwenAuditExecutionReceipt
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
from image_correction.correction_gate import CorrectionReviewBundle, PreEditorOutcome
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


def test_an_auto_reference_plan_is_not_accepted_automatically(tmp_path: Path) -> None:
    value = automatic_job(tmp_path)
    with_references = value.outcome.model_copy(update={"auto_references": object()})
    with pytest.raises(AutomaticRefusal) as caught:
        value.accept(outcome=with_references)
    assert caught.value.reason_code == "automatic_add_auto_reference_unsupported"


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
