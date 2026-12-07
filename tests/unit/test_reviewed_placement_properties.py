"""F4 generated adversarial invariants with real codecs and durable stores.

Images, observations and model receipts are labeled CPU fixture data, never inference.
The default derandomized Hypothesis ci profile applies to every property here.
"""

from __future__ import annotations

import asyncio
import copy
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    rule,
    run_state_machine_as_test,
)

from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionStoreLimits,
    PlacementDecisionRecord,
)
from image_correction.correction_review_operator import (
    OperatorReviewError,
    PlacementAcceptancePacket,
    PlacementDecisionResult,
    fork_reviewed_child,
    parse_reviewed_fork_packet,
)
from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
from image_correction.reviewed_placement import (
    PROPOSAL_MAX_BYTES,
    PlacementProposal,
    canonical_data,
    decode_proposal,
    encode_proposal,
    proposal_sha256,
    strict_placement_json,
    validate_stored_proposal,
)
from tests.unit.reviewed_placement_fixtures import (
    persist_placement_fixture,
    placement_fixture,
    valid_attestation,
)
from tests.unit.test_reviewed_placement import integrated

DataPath = tuple[str | int, ...]


def _paths(value: Any, prefix: DataPath = ()) -> list[DataPath]:
    """Inventory every populated field, including containers and empty/null fields."""
    result = [prefix] if prefix else []
    if isinstance(value, dict):
        for key, child in value.items():
            result.extend(_paths(child, (*prefix, key)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            result.extend(_paths(child, (*prefix, index)))
    return result


def _get(value: Any, path: DataPath) -> Any:
    for part in path:
        value = value[part]
    return value


def _set(value: Any, path: DataPath, changed: Any) -> None:
    parent = _get(value, path[:-1])
    parent[path[-1]] = changed


def _change(value: Any, variant: int) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + variant + 1
    if isinstance(value, float):
        return value + (variant + 1) / 100
    if isinstance(value, str):
        return value + ("x", "\u0301", "\u200d")[variant]
    if value is None:
        return "null"
    if isinstance(value, list):
        return [*value, "foreign-field"]
    assert isinstance(value, dict)
    return {**value, "foreign_field": True}


@settings(max_examples=3)
@given(variant=st.integers(min_value=0, max_value=2))
def test_t02_every_schema_field_or_nested_value_is_rejected_or_changes_exact_hash(
    variant: int,
) -> None:
    proposal = placement_fixture().proposal
    raw = proposal.model_dump(mode="json")
    # The baseline form omits both named null fields. Their non-null forms have
    # separate tests. Any future schema field still fails here.
    assert proposal.auto_references is None
    assert proposal.max_placement_proposal_bytes is None
    wire_fields = set(PlacementProposal.model_fields) - {
        "auto_references",
        "max_placement_proposal_bytes",
    }
    assert set(raw) == wire_fields
    original_hash = proposal_sha256(proposal)
    paths = _paths(raw)
    assert {path[0] for path in paths} == wire_fields
    with pytest.raises(ValueError):
        decode_proposal(
            canonical_data({**raw, "auto_references": "foreign-field"}),
            max_bytes=PROPOSAL_MAX_BYTES,
        )
    for path in paths:
        changed = copy.deepcopy(raw)
        replacement = _change(_get(raw, path), variant)
        _set(changed, path, replacement)
        assert changed != raw, path
        try:
            decoded = decode_proposal(canonical_data(changed), max_bytes=PROPOSAL_MAX_BYTES)
        except (ValueError, TypeError):
            continue
        # A changed but valid deployment/evidence field remains data with a DIFFERENT
        # approval identity. It cannot use the frozen publication's accepted digest.
        assert proposal_sha256(decoded) != original_hash, path


@pytest.mark.parametrize("case,count", [("C02", 1), ("C05", 3)])
def test_real_requirement_fixtures_roundtrip_and_revalidate_in_durable_store(
    tmp_path: Path, case: Literal["C02", "C05"], count: int
) -> None:
    store, value = persist_placement_fixture(tmp_path, placement_fixture(case))
    proposal = value.proposal
    decoded = decode_proposal(encode_proposal(proposal), max_bytes=PROPOSAL_MAX_BYTES)
    assert decoded == proposal
    assert len(decoded.evidence.reply_payload["new_boxes"]) == count  # type: ignore[arg-type]
    assert (
        validate_stored_proposal(
            store,
            proposal.proposal_id,
            config_sha256=proposal.config_sha256,
            evaluated_at=datetime.now(UTC),
        )
        == proposal
    )
    assert store.placement_decision(proposal.proposal_id) is None
    assert store.placement_claim(proposal.proposal_id) is None


def test_c05_three_children_fixture_needs_no_addition_cap() -> None:
    # R-195: the removed `max_added_instances` limit no longer shapes the fixture.
    assert len(placement_fixture("C05").proposal.evidence.reply_payload["new_boxes"]) == 3


@settings(max_examples=12)
@given(key=st.sampled_from(tuple(PlacementProposal.model_fields)))
def test_t04_duplicate_keys_refuse_even_when_both_values_are_identical(key: str) -> None:
    raw = placement_fixture().proposal.model_dump(mode="json")
    encoded = canonical_data(raw)
    duplicate = b"{" + canonical_data(key) + b":" + canonical_data(raw[key]) + b"," + encoded[1:]
    with pytest.raises(ValueError, match="duplicate"):
        decode_proposal(duplicate, max_bytes=PROPOSAL_MAX_BYTES)


@settings(max_examples=12)
@given(depth=st.integers(min_value=1, max_value=8))
def test_t04_duplicate_key_refusal_applies_at_every_nested_depth(depth: int) -> None:
    payload = b'{"index":0,"index":0}'
    for _ in range(depth):
        payload = b'{"nested":' + payload + b"}"
    with pytest.raises(ValueError, match="duplicate"):
        strict_placement_json(payload, max_bytes=PROPOSAL_MAX_BYTES)


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("location", ["top", "nested"])
def test_t04_nonfinite_values_refuse_at_all_json_depths(constant: str, location: str) -> None:
    raw = (
        '{"value":' + constant + "}"
        if location == "top"
        else '{"nested":{"box":[0,0,' + constant + ",1]}}"
    ).encode()
    with pytest.raises(ValueError, match="non-finite"):
        strict_placement_json(raw, max_bytes=PROPOSAL_MAX_BYTES)


@pytest.mark.parametrize(
    "path,value",
    [
        (("editor_seed",), True),
        (("editor_seed",), "1"),
        (("max_metadata_bytes",), True),
        (("placement_settings", "max_schema_repairs"), "2"),
        (("placement_settings", "max_schema_repairs"), True),
        (("placement_settings", "max_added_instances"), 2),
        (("evidence", "edits", 0, "index"), True),
        (("evidence", "reply_payload", "visible_count"), True),
        (("evidence", "reply_payload", "new_boxes", 0, 0), "100"),
        (("created_at",), "2026-10-03T12:00:00"),
        (("deadline_at",), "2026-10-03T12:00:00"),
    ],
)
def test_t04_wire_type_and_naive_clock_siblings_refuse(path: DataPath, value: Any) -> None:
    raw = placement_fixture().proposal.model_dump(mode="json")
    _set(raw, path, value)
    with pytest.raises(ValueError):
        decode_proposal(canonical_data(raw), max_bytes=PROPOSAL_MAX_BYTES)


@pytest.mark.parametrize("path", [(), ("evidence",), ("placement_settings",)])
def test_t04_authority_unknown_fields_refuse(path: DataPath) -> None:
    raw = placement_fixture().proposal.model_dump(mode="json")
    _get(raw, path)["approved_placement_region_ids"] = ["region_added_0"]
    with pytest.raises(ValueError):
        decode_proposal(canonical_data(raw), max_bytes=PROPOSAL_MAX_BYTES)


@settings(max_examples=12)
@given(text=st.sampled_from(["owner", "OWNER", "\uff4fwner", "ow\u200dner", "own\u0301er"]))
def test_t04_raw_unicode_spelling_never_reuses_an_exact_identity(text: str) -> None:
    proposal = placement_fixture().proposal
    raw = proposal.model_dump(mode="json")
    raw["parent_actor_id"] = text
    try:
        decoded = decode_proposal(canonical_data(raw), max_bytes=PROPOSAL_MAX_BYTES)
    except ValueError:
        return
    assert decoded.parent_actor_id == text
    assert proposal_sha256(decoded) != proposal_sha256(proposal)


def test_t04_json_size_bound_and_invalid_utf8_refuse() -> None:
    payload = encode_proposal(placement_fixture().proposal)
    with pytest.raises(ValueError, match="byte bound"):
        decode_proposal(payload, max_bytes=len(payload) - 1)
    with pytest.raises(ValueError):
        decode_proposal(b'{"x":"\xff"}', max_bytes=PROPOSAL_MAX_BYTES)


def test_t03_generated_state_machine_cannot_restore_rejected_or_consumed_acceptance(
    tmp_path: Path,
) -> None:
    serial = 0

    class PlacementMachine(RuleBasedStateMachine):
        def __init__(self) -> None:
            super().__init__()
            nonlocal serial
            serial += 1
            self.store, self.value = persist_placement_fixture(tmp_path / f"machine-{serial}")
            self.proposal = self.value.proposal
            publication = self.store.get_placement_publication(self.proposal.proposal_id)
            assert publication is not None
            self.publication = publication
            self.choice: Literal["accept", "reject"] | None = None
            self.claimed = False
            self.cancelled = False
            self.operation = 0

        @rule(choice=st.sampled_from(["accept", "reject"]))
        def decide(self, choice: Literal["accept", "reject"]) -> None:
            self.operation += 1
            now = datetime.now(UTC)
            record = PlacementDecisionRecord(
                self.proposal.proposal_id,
                self.publication.proposal_sha256,
                f"decision-{self.operation}",
                "reviewer",
                choice,
                now,
            )
            if self.choice is not None or self.cancelled:
                with pytest.raises(CorrectionJobConflictError):
                    self.store.record_placement_decision(
                        record, expected_parent_etag=self.publication.parent_etag, evaluated_at=now
                    )
            else:
                self.store.record_placement_decision(
                    record, expected_parent_etag=self.publication.parent_etag, evaluated_at=now
                )
                self.choice = choice

        @rule()
        def claim(self) -> None:
            self.operation += 1
            arguments: dict[str, Any] = {
                "proposal_sha256": self.publication.proposal_sha256,
                "config_sha256": self.proposal.config_sha256,
                "child_idempotency_key": f"child-key-{self.operation}",
                "evaluated_at": datetime.now(UTC),
            }
            if self.choice != "accept" or self.claimed or self.cancelled:
                with pytest.raises(CorrectionJobConflictError):
                    self.store.claim_reviewed_placement_fork(self.proposal.proposal_id, **arguments)
            else:
                child, created = self.store.claim_reviewed_placement_fork(
                    self.proposal.proposal_id, **arguments
                )
                assert created and child.job_id == self.proposal.child_request.request_id
                self.claimed = True

        @rule()
        def cancel(self) -> None:
            parent = self.store.get_job(self.proposal.parent_job_id)
            assert parent is not None
            self.store.request_cancel(parent.job_id, expected_etag=parent.etag)
            self.cancelled = True

        @rule()
        def restart(self) -> None:
            self.store = CorrectionJobStore(
                Path(__file__).resolve().parents[2],
                self.store.database_path,
                self.store.artifact_root,
                CorrectionStoreLimits(
                    busy_timeout_ms=1000,
                    handoff_max_attempts=3,
                    handoff_retry_backoff_seconds=0.05,
                    max_transaction_records=3,
                    max_recovery_jobs=10,
                    retention_seconds=0,
                ),
            )

        @invariant()
        def immutable_state_agrees_with_model(self) -> None:
            decision = self.store.placement_decision(self.proposal.proposal_id)
            assert (None if decision is None else decision.decision) == self.choice
            claim = self.store.placement_claim(self.proposal.proposal_id)
            assert (claim is not None) is self.claimed
            if claim is not None:
                assert self.choice == "accept"
                assert claim.child_job_id == self.proposal.child_request.request_id
            parent = self.store.get_job(self.proposal.parent_job_id)
            assert parent is not None and parent.state is CorrectionJobState.NEEDS_REVIEW
            assert parent.cancel_requested is self.cancelled
            assert self.store.placement_dispatch(self.proposal.proposal_id) is None

    run_state_machine_as_test(  # type: ignore[no-untyped-call]
        PlacementMachine, settings=settings(max_examples=12, stateful_step_count=15)
    )


def test_t03_generated_full_w2_lifecycle_is_single_use_after_replay_cancel_and_restart(
    tmp_path: Path,
    project_root: Path,
) -> None:
    """Real fork/registry/support/dispatch; only the editor result is a labeled double."""
    serial = 0

    class FullPlacementMachine(RuleBasedStateMachine):
        def __init__(self) -> None:
            super().__init__()
            nonlocal serial
            serial += 1
            self.directory = tmp_path / f"full-machine-{serial}"
            self.patch = pytest.MonkeyPatch()
            self.composition: Any = None
            self.choice: Literal["accept", "reject"] | None = None
            self.original_decision: PlacementDecisionRecord | None = None
            self.parent_cancelled = False
            self.child_cancelled = False
            self.operation = 0

        @initialize(
            case=st.sampled_from(["C02", "C05"]),
            start=st.sampled_from(["pending", "accepted", "rejected", "dispatched"]),
        )
        def begin(self, case: Literal["C02", "C05"], start: str) -> None:
            built = integrated(self.directory, project_root, self.patch, case)
            self.composition, self.fixture, self.calls = built
            self.proposal = self.fixture.proposal
            if start in {"accepted", "dispatched"}:
                self.decide("accept", "original")
            elif start == "rejected":
                self.decide("reject", "original")
            if start == "dispatched":
                self.dispatch()
                assert len(self.calls) == 1

        def acceptance_packet(
            self, choice: Literal["accept", "reject"]
        ) -> PlacementAcceptancePacket:
            # R3: an accept carries the complete test-owned human attestation (v2).
            return PlacementAcceptancePacket(
                schema_version="correction-placement-decision-v2",
                proposal_id=self.proposal.proposal_id,
                proposal_sha256=proposal_sha256(self.proposal),
                decision=choice,
                attestation=valid_attestation(self.proposal) if choice == "accept" else None,
            )

        @rule(
            choice=st.sampled_from(["accept", "reject"]),
            reviewer=st.sampled_from(["original", "different-reviewer"]),
        )
        def decide(self, choice: Literal["accept", "reject"], reviewer: str) -> None:
            self.operation += 1
            store = self.composition.runtime.store
            packet = self.acceptance_packet(choice)
            if self.choice is not None or self.parent_cancelled:
                before = len(self.calls)
                with pytest.raises(OperatorReviewError):
                    fork_reviewed_child(
                        self.composition,
                        packet,
                        evaluated_at=datetime.now(UTC),
                        reviewer_id=reviewer,
                    )
                assert len(self.calls) == before
                return
            result = fork_reviewed_child(
                self.composition,
                packet,
                evaluated_at=datetime.now(UTC),
                reviewer_id=reviewer,
            )
            assert isinstance(result, PlacementDecisionResult)
            self.choice = choice
            self.original_decision = store.placement_decision(self.proposal.proposal_id)
            assert self.original_decision is not None
            if choice == "accept":
                assert result.child_job_id == self.proposal.child_request.request_id
                child = store.get_job(result.child_job_id)
                assert child is not None and child.state is CorrectionJobState.CANDIDATE_QUEUED
            else:
                assert result.child_job_id is None

        @rule()
        def dispatch(self) -> None:
            store = self.composition.runtime.store
            child = store.get_job(self.proposal.child_request.request_id)
            before = len(self.calls)
            if child is None or child.state is not CorrectionJobState.CANDIDATE_QUEUED:
                # The dispatcher only schedules queued children; replaying the action
                # at a review/terminal state does not reopen or requeue the child.
                assert len(self.calls) == before
                return
            asyncio.run(
                self.composition.runtime.run_candidates(child.job_id, expected_etag=child.etag)
            )
            if self.parent_cancelled or self.child_cancelled:
                assert len(self.calls) == before
            else:
                assert len(self.calls) == before + 1

        @rule(which=st.sampled_from(["parent", "child"]))
        def cancel(self, which: str) -> None:
            store = self.composition.runtime.store
            job_id = (
                self.proposal.parent_job_id
                if which == "parent"
                else self.proposal.child_request.request_id
            )
            job = store.get_job(job_id)
            if job is None:
                return
            changed = store.request_cancel(job_id, expected_etag=job.etag)
            if which == "parent":
                self.parent_cancelled = changed.cancel_requested
            else:
                self.child_cancelled = changed.cancel_requested

        @rule()
        def restart(self) -> None:
            old = self.composition.runtime.store
            peer = CorrectionJobStore(
                project_root,
                old.database_path,
                old.artifact_root,
                CorrectionStoreLimits(
                    busy_timeout_ms=1000,
                    handoff_max_attempts=3,
                    handoff_retry_backoff_seconds=0.05,
                    max_transaction_records=3,
                    max_recovery_jobs=10,
                    retention_seconds=0,
                ),
            )
            assert peer is not old
            registry = ReviewedExecutionRegistry(
                peer,
                config_sha256=self.proposal.config_sha256,
                resolved=self.composition.resolved,
            )
            self.composition.runtime._store = peer
            self.composition.runtime._candidates._store = peer
            # The route callback's original registry reads the same durable database;
            # it retains no acceptance authority that a fresh registry could recreate.
            self.composition = replace(self.composition, registry=registry)

        @rule(nonce=st.integers(min_value=0, max_value=1000))
        def replay_with_new_nonce_or_hash(self, nonce: int) -> None:
            raw = self.acceptance_packet("accept").model_dump(mode="json")
            raw["nonce"] = nonce
            with pytest.raises(OperatorReviewError):
                parse_reviewed_fork_packet(canonical_data(raw), max_bytes=PROPOSAL_MAX_BYTES)
            changed_hash = ("0" if raw["proposal_sha256"][0] != "0" else "1") + raw[
                "proposal_sha256"
            ][1:]
            packet = self.acceptance_packet("accept").model_copy(
                update={"proposal_sha256": changed_hash}
            )
            with pytest.raises(OperatorReviewError):
                fork_reviewed_child(
                    self.composition,
                    packet,
                    evaluated_at=datetime.now(UTC),
                    reviewer_id=f"new-reviewer-{nonce}",
                )

        @invariant()
        def one_immutable_decision_child_dispatch_and_unchanged_policy(self) -> None:
            store = self.composition.runtime.store
            decision = store.placement_decision(self.proposal.proposal_id)
            assert decision == self.original_decision
            claim = store.placement_claim(self.proposal.proposal_id)
            assert (claim is not None) is (self.choice == "accept")
            child = store.get_job(self.proposal.child_request.request_id)
            assert (child is not None) is (self.choice == "accept")
            if claim is not None:
                assert child is not None and claim.child_job_id == child.job_id
                requests = [
                    record
                    for record in store.artifacts_for_job(child.job_id)
                    if record.kind is CorrectionArtifactKind.REQUEST
                ]
                assert len(requests) == 1
                raw = json.loads(store.read_artifact(requests[0].artifact_id))
                assert raw["policy"]["placement_approval"] == "review_required"
            dispatch = store.placement_dispatch(self.proposal.proposal_id)
            assert len(self.calls) <= 1
            if dispatch is not None:
                assert child is not None and dispatch.child_job_id == child.job_id
                assert dispatch.candidate_index == 0
            if self.calls:
                assert dispatch is not None
            parent = store.get_job(self.proposal.parent_job_id)
            assert parent is not None and parent.state is CorrectionJobState.NEEDS_REVIEW
            assert self.proposal.parent_request.policy.placement_approval == "review_required"

        def teardown(self) -> None:
            try:
                if self.composition is not None:
                    asyncio.run(self.composition.runtime.close())
            finally:
                self.patch.undo()

    run_state_machine_as_test(  # type: ignore[no-untyped-call]
        FullPlacementMachine, settings=settings(max_examples=12, stateful_step_count=10)
    )
