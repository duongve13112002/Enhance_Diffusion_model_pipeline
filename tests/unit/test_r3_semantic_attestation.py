"""R3 (user decision 148, N056): attested placement, the veto-only table and count truth.

CPU only. Every attestation here is a labelled, test-owned stand-in for a human
reviewer's judgment; every Qwen reply and candidate result is a labelled double. Nothing
here is live, quality or human-review evidence. The attack rows below are the N056
pre-mortem catalogue turned into tracked tests (class -> sibling rows).
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import html
import html.entities
import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.cli as cli
from image_correction.add_counts import CountForm, CountReading
from image_correction.audit_service import QwenAuditService
from image_correction.candidate_coordinator import (
    PLACEMENT_FINAL_COUNT_REQUIRED,
    CandidateCoordinatorError,
    CandidateReviewDecision,
)
from image_correction.config import (
    ConfigurationError,
    PlacementSemanticGuardSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    PlacementDecisionRecord,
)
from image_correction.correction_production import CorrectionProductionComposition
from image_correction.correction_review_operator import (
    OperatorReviewError,
    PlacementAcceptancePacket,
    fork_reviewed_child,
    parse_reviewed_fork_packet,
    record_placement_final_count,
)
from image_correction.observation_audit import (
    EMPTY_SEMANTIC_VETOES,
    PlacementCode,
    PlacementDecision,
    PlacementLimits,
    SemanticVetoTable,
    finalize_placements,
    placement_groups,
)
from image_correction.paths import ProjectPaths
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.requirement_runtime import (
    placement_limits_from_settings,
    semantic_vetoes_from_settings,
)
from image_correction.reviewed_placement import (
    ATTESTATION_RECORD_SCHEMA,
    FINAL_COUNT_SCHEMA,
    PLACEMENT_ATTESTATION_MEDIA_TYPE,
    PlacementAttestationRecord,
    PlacementProposal,
    _english_script,
    attested_decision_id,
    decode_attestation_record,
    displayed_candidate_artifact,
    encode_attestation_record,
    parse_source_attestation,
    placement_attestation_template,
    placement_clause_checklist,
    placement_prompt_problems,
    placement_review_html,
    prompt_recognition_problems,
    proposal_semantic_vetoes,
    proposal_sha256,
    recognition_supported,
    recognition_views,
    resolve_attested_decision,
    validate_proposal_configuration,
    validate_source_attestation,
)
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.unit import test_missing_object_placement as c2
from tests.unit.reviewed_placement_fixtures import (
    TEST_GUARD,
    PlacementFixture,
    placement_fixture,
    valid_attestation,
)
from tests.unit.test_reviewed_placement import integrated, packet

ROOT = Path(__file__).resolve().parents[2]
PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/external-qwen.example.yaml",
    "configs/services/correction.example.yaml",
)
HELDOUT = ROOT / "tests/fixtures/planner_heldout_wp13.json"
HELDOUT_SHA256 = "2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef"


def _refused(proposal: PlacementProposal, raw: object) -> None:
    with pytest.raises(ValueError):
        validate_source_attestation(proposal, parse_source_attestation(raw))


def _clauses(proposal: PlacementProposal) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], valid_attestation(proposal)["clause_verdicts"])


# Human attestation integrity, quantity and protocol classes (N056 catalogue rows).
def _attestation_attacks() -> list[tuple[str, Any]]:
    def clauses(change: Any) -> Any:
        return lambda p: {"clause_verdicts": change(_clauses(p))}

    def verdict(index: int, value: str) -> Any:
        def change(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            items[index] = {**items[index], "verdict": value}
            return items

        return clauses(change)

    return [
        ("omitted-last-clause", clauses(lambda items: items[:-1])),
        ("omitted-first-clause", clauses(lambda items: items[1:])),
        ("reordered-clauses", clauses(lambda items: items[::-1])),
        ("duplicated-clause", clauses(lambda items: [*items, items[0]])),
        (
            "clause-text-hash-swapped",
            clauses(lambda items: [{**items[0], "text_sha256": "0" * 64}, *items[1:]]),
        ),
        (
            "clause-id-relabelled",
            clauses(lambda items: [{**items[0], "clause_id": "enhanced:0"}, *items[1:]]),
        ),
        ("conflict-verdict-first", verdict(0, "conflict")),
        ("conflict-verdict-last", verdict(-1, "conflict")),
        ("unresolved-verdict", verdict(1, "unresolved")),
        ("unknown-verdict-word", verdict(0, "unrelated")),
        ("language-vietnamese", lambda p: {"prompt_language": "vi"}),
        ("language-french", lambda p: {"prompt_language": "fr"}),
        ("language-regional-tag-not-configured", lambda p: {"prompt_language": "en-US"}),
        ("language-unresolved", lambda p: {"prompt_language": "unresolved"}),
        ("count-policy-other", lambda p: {"count_policy": "physical-instances-v2"}),
        ("total-unresolved", lambda p: {"required_total": None}),
        ("total-plus-one", lambda p: {"required_total": _total(p) + 1}),
        ("total-minus-one", lambda p: {"required_total": max(1, _total(p) - 1) - 0}),
        ("total-zero", lambda p: {"required_total": 0}),
        ("total-as-string", lambda p: {"required_total": str(_total(p))}),
        ("total-as-bool", lambda p: {"required_total": True}),
        ("total-as-float", lambda p: {"required_total": float(_total(p))}),
        ("unlisted-unresolved", lambda p: {"unlisted_source_instances": None}),
        ("unlisted-one", lambda p: {"unlisted_source_instances": 1}),
        ("unlisted-negative", lambda p: {"unlisted_source_instances": -1}),
        (
            "phantom-source-instance",
            lambda p: {"source_instances": [{"existing_index": 0, "verdict": "real_instance"}]},
        ),
        (
            "phantom-not-instance",
            lambda p: {"source_instances": [{"existing_index": 0, "verdict": "not_instance"}]},
        ),
        ("other-proposal-digest", lambda p: {"proposal_sha256": "f" * 64}),
        ("other-proposal-id", lambda p: {"proposal_id": "other-proposal"}),
        ("unknown-schema", lambda p: {"schema_version": "correction-placement-source-v2"}),
        ("extra-authority-field", lambda p: {"approved": True}),
        ("empty-clause-list", lambda p: {"clause_verdicts": []}),
    ]


def _total(proposal: PlacementProposal) -> int:
    reply = proposal.evidence.reply_payload
    visible, new_boxes = reply["visible_count"], reply["new_boxes"]
    assert isinstance(visible, int) and isinstance(new_boxes, list)
    return visible + len(new_boxes)


@pytest.mark.parametrize("case", ["C02", "C05"])
@pytest.mark.parametrize(("attack", "change"), _attestation_attacks())
def test_r3_attestation_attack_table_refuses(case: str, attack: str, change: Any) -> None:
    proposal = placement_fixture(cast(Literal["C02", "C05"], case)).proposal
    raw = valid_attestation(proposal)
    raw.update(change(proposal))
    if attack == "total-minus-one" and _total(proposal) == 1:
        raw["required_total"] = 2  # C02 has total one; a wrong total is still refused.
    _refused(proposal, raw)


@pytest.mark.parametrize("case", ["C02", "C05"])
def test_r3_complete_attestation_is_the_positive_control(case: str) -> None:
    proposal = placement_fixture(cast(Literal["C02", "C05"], case)).proposal
    validate_source_attestation(proposal, parse_source_attestation(valid_attestation(proposal)))


@pytest.mark.parametrize("field", ["clause_verdicts", "source_instances", "required_total"])
def test_r3_missing_attestation_field_is_refused(field: str) -> None:
    proposal = placement_fixture().proposal
    raw = valid_attestation(proposal)
    del raw[field]
    _refused(proposal, raw)


def test_r3_fail_closed_template_never_authorizes() -> None:
    proposal = placement_fixture("C05").proposal
    template = placement_attestation_template(proposal)
    _refused(proposal, template)
    # Completing every field but one still refuses: each unresolved slot blocks alone.
    for key, value in (
        ("prompt_language", "en"),
        ("required_total", _total(proposal)),
        ("unlisted_source_instances", 0),
    ):
        partial = copy.deepcopy(template)
        partial[key] = value
        _refused(proposal, partial)


def test_r3_a_frozen_older_proposal_stops_loading_and_an_unguarded_one_cannot_be_attested() -> None:
    proposal = placement_fixture().proposal
    wire = proposal.model_dump(mode="python")
    for version in ("placement-proposal-v1", "placement-proposal-v2"):
        with pytest.raises(ValidationError, match="placement-proposal-v3"):
            PlacementProposal.model_validate({**wire, "schema_version": version})
    unguarded = proposal.model_copy(update={"semantic_guard": None})
    with pytest.raises(ValueError, match="not configured"):
        validate_source_attestation(
            unguarded, parse_source_attestation(valid_attestation(unguarded))
        )


def test_r3_guard_off_refuses_every_attestation() -> None:
    proposal = placement_fixture().proposal.model_copy(update={"semantic_guard": None})
    with pytest.raises(ValueError, match="not configured"):
        validate_source_attestation(proposal, parse_source_attestation(valid_attestation(proposal)))


@pytest.mark.parametrize(
    ("text", "supported"),
    [
        ("A dog sits on the bench.", True),
        ("A dog \u2014 big and \u201cfriendly\u201d\u2026", True),
        ("Line one.\nLine two.\t", True),
        ("Un caf\u00e9 sur la table.", False),
        ("M\u1ed9t con ch\u00f3.", False),
        ("\uff41 dog", False),
        ("a\u200bdog", False),
        ("a dog\u00a0here", False),
        ("\u72ac", False),
        ("a dog\x07", False),
    ],
)
def test_r3_english_script_allowlist(text: str, supported: bool) -> None:
    assert _english_script(text) is supported


def test_r3_checklist_covers_every_requirement_once_and_binds_text() -> None:
    proposal = placement_fixture("C05").proposal
    checklist = placement_clause_checklist(proposal)
    covered = [item for clause in checklist for item in clause.requirement_ids]
    assert sorted(covered) == sorted(item.id for item in proposal.ledger.requirements)
    for clause in checklist:
        assert clause.text_sha256 == hashlib.sha256(clause.text.encode()).hexdigest()
        assert clause.supported_script
    # A request whose prompt bytes differ from the ledger cannot produce a checklist.
    changed = proposal.parent_request.model_copy(
        update={"original_prompt": proposal.parent_request.original_prompt + " Extra."}
    )
    with pytest.raises(ValueError):
        placement_clause_checklist(proposal.model_copy(update={"parent_request": changed}))


def test_r3_packet_versions_keep_their_meaning() -> None:
    proposal = placement_fixture().proposal
    common: dict[str, Any] = {
        "proposal_id": proposal.proposal_id,
        "proposal_sha256": proposal_sha256(proposal),
    }
    # v1 bytes still decode as data (accept and reject) and cannot carry an attestation.
    for decision in ("accept", "reject"):
        raw = {"schema_version": "correction-placement-decision-v1", "decision": decision}
        parsed = parse_reviewed_fork_packet(json.dumps({**raw, **common}).encode(), max_bytes=4096)
        assert isinstance(parsed, PlacementAcceptancePacket) and parsed.attestation is None
    attestation = valid_attestation(proposal)
    with pytest.raises(ValidationError, match="v1 placement decision"):
        PlacementAcceptancePacket(
            schema_version="correction-placement-decision-v1",
            decision="accept",
            attestation=cast(Any, attestation),
            **common,
        )
    with pytest.raises(ValidationError, match="v2 accept"):
        PlacementAcceptancePacket(
            schema_version="correction-placement-decision-v2", decision="accept", **common
        )
    with pytest.raises(ValidationError, match="v2 accept"):
        PlacementAcceptancePacket(
            schema_version="correction-placement-decision-v2",
            decision="reject",
            attestation=cast(Any, attestation),
            **common,
        )


def _composition(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, case: str = "C02"
) -> tuple[CorrectionProductionComposition, PlacementFixture, list[Any]]:
    return integrated(tmp_path, project_root, monkeypatch, cast(Literal["C02", "C05"], case))


def _attestations(composition: CorrectionProductionComposition, job_id: str) -> list[Any]:
    return [
        item
        for item in composition.runtime.store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.PLACEMENT_ATTESTATION
    ]


@pytest.mark.parametrize(
    "bad_packet",
    [
        "legacy-bare-accept",
        "conflict-clause",
        "unresolved-total",
        "wrong-language",
    ],
)
def test_r3_refused_accepts_store_nothing_and_leave_the_proposal_open(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, bad_packet: str
) -> None:
    composition, fixture, calls = _composition(tmp_path, project_root, monkeypatch)
    proposal = fixture.proposal
    store = composition.runtime.store
    try:
        if bad_packet == "legacy-bare-accept":
            refused = PlacementAcceptancePacket(
                schema_version="correction-placement-decision-v1",
                proposal_id=proposal.proposal_id,
                proposal_sha256=proposal_sha256(proposal),
                decision="accept",
            )
        elif bad_packet == "conflict-clause":
            items = _clauses(proposal)
            items[0]["verdict"] = "conflict"
            refused = packet(fixture, clause_verdicts=items)
        elif bad_packet == "unresolved-total":
            refused = packet(fixture, required_total=None)
        else:
            refused = packet(fixture, prompt_language="de")
        with pytest.raises(OperatorReviewError):
            fork_reviewed_child(
                composition, refused, evaluated_at=datetime.now(UTC), reviewer_id="human-operator"
            )
        assert store.placement_decision(proposal.proposal_id) is None
        assert _attestations(composition, proposal.parent_job_id) == []
        assert store.get_job(proposal.child_request.request_id) is None
        assert not calls
        # The refusal consumed nothing: a complete attestation still forks once.
        accepted = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert accepted.child_job_id is not None
    finally:
        asyncio.run(composition.runtime.close())


def test_r3_accept_binds_one_stored_attestation_and_revalidates_it(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    composition, fixture, calls = _composition(tmp_path, project_root, monkeypatch)
    proposal = fixture.proposal
    store = composition.runtime.store
    try:
        at = datetime.now(UTC)
        result = fork_reviewed_child(
            composition, packet(fixture), evaluated_at=at, reviewer_id="human-operator"
        )
        assert result.child_job_id is not None
        decision = store.placement_decision(proposal.proposal_id)
        assert decision is not None
        (stored,) = _attestations(composition, proposal.parent_job_id)
        digest = proposal_sha256(proposal)
        assert decision.decision_id == attested_decision_id(digest, stored.sha256)
        assert decision.decision_id != "decision-" + digest[:32]
        record = resolve_attested_decision(store, proposal, decision)
        assert record.reviewer_id == "human-operator" and record.attested_at == at
        # A later orphan record cannot substitute: the decision binds one artifact digest.
        orphan = record.model_copy(update={"attested_at": at + timedelta(seconds=1)})
        store.add_artifact(
            proposal.parent_job_id,
            CorrectionArtifactKind.PLACEMENT_ATTESTATION,
            PLACEMENT_ATTESTATION_MEDIA_TYPE,
            encode_attestation_record(orphan),
        )
        assert resolve_attested_decision(store, proposal, decision) == record
        # Forged decision counterparts refuse: identity, reviewer, time and a bare reject id.
        for changes in (
            {"decision_id": "decision-" + digest[:32]},
            {"reviewer_id": "someone-else"},
            {"decided_at": at + timedelta(seconds=1)},
            {"decision": "reject"},
        ):
            forged = replace(decision, **changes)
            with pytest.raises(ValueError):
                resolve_attested_decision(store, proposal, forged)
        # A repeated accept is refused before it can store another attestation.
        with pytest.raises(OperatorReviewError):
            fork_reviewed_child(
                composition, packet(fixture), evaluated_at=at, reviewer_id="human-operator"
            )
        assert len(_attestations(composition, proposal.parent_job_id)) == 2
        assert not calls
    finally:
        asyncio.run(composition.runtime.close())


def test_r3_registry_refuses_an_accept_without_a_bound_attestation(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.reviewed_authorizations import ReviewedAuthorizationError

    composition, fixture, calls = _composition(tmp_path, project_root, monkeypatch)
    store = composition.runtime.store
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert result.child_job_id is not None
        child = store.get_job(result.child_job_id)
        assert child is not None
        assert composition.registry.resolve_placement(child.job_id, actor_id=child.actor_id)
        # Authority is recomputed at every resolution: without the one bound attestation
        # (here hidden from the store view) the same accepted child gets no authority.
        listed = store.artifacts_for_job
        monkeypatch.setattr(
            store,
            "artifacts_for_job",
            lambda job_id: [
                item
                for item in listed(job_id)
                if item.kind is not CorrectionArtifactKind.PLACEMENT_ATTESTATION
            ],
        )
        with pytest.raises(ReviewedAuthorizationError):
            composition.registry.resolve_placement(child.job_id, actor_id=child.actor_id)
        assert not calls
    finally:
        asyncio.run(composition.runtime.close())


def test_r3_store_refuses_non_canonical_or_mislabelled_attestation_bytes(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    composition, fixture, _ = _composition(tmp_path, project_root, monkeypatch)
    store = composition.runtime.store
    record = PlacementAttestationRecord(
        schema_version=ATTESTATION_RECORD_SCHEMA,
        reviewer_id="human-operator",
        attested_at=datetime.now(UTC),
        attestation=parse_source_attestation(valid_attestation(fixture.proposal)),
    )
    canonical = encode_attestation_record(record)
    try:
        for media_type, payload in (
            (
                PLACEMENT_ATTESTATION_MEDIA_TYPE,
                json.dumps(json.loads(canonical), indent=1).encode(),
            ),
            ("application/json", canonical),
            (PLACEMENT_ATTESTATION_MEDIA_TYPE, canonical[:-1]),
        ):
            with pytest.raises((CorrectionJobConflictError, ValueError)):
                store.add_artifact(
                    fixture.proposal.parent_job_id,
                    CorrectionArtifactKind.PLACEMENT_ATTESTATION,
                    media_type,
                    payload,
                )
        with pytest.raises((CorrectionJobConflictError, ValueError)):
            store.add_artifact(
                fixture.proposal.parent_job_id,
                CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION,
                PLACEMENT_ATTESTATION_MEDIA_TYPE,
                canonical,
            )
    finally:
        asyncio.run(composition.runtime.close())


def _final_count(
    composition: CorrectionProductionComposition, child_id: str, **changes: Any
) -> bytes:
    store = composition.runtime.store
    child = store.get_job(child_id)
    assert child is not None
    (candidate,) = [
        item for item in store.candidates_for_job(child_id) if item.ordinal == child.candidate_index
    ]
    publication = store.placement_for_child(child_id)
    assert publication is not None
    artifact_id, artifact_sha = displayed_candidate_artifact(store, candidate)
    reply_total = changes.pop("_total", None)
    raw: dict[str, Any] = {
        "schema_version": FINAL_COUNT_SCHEMA,
        "child_job_id": child_id,
        "proposal_id": publication.proposal_id,
        "proposal_sha256": publication.proposal_sha256,
        "candidate_ordinal": candidate.ordinal,
        "candidate_result_sha256": candidate.result_sha256,
        "displayed_artifact_id": artifact_id,
        "displayed_sha256": artifact_sha,
        "count_policy": "physical-instances-v1",
        "final_instances": [
            {"box": [10 * index, 0, 10 * index + 5, 5]} for index in range(reply_total or 0)
        ],
        "unresolved": False,
    }
    raw.update(changes)
    return json.dumps(raw).encode()


@pytest.mark.asyncio
@pytest.mark.parametrize(("case", "total"), [("C02", 1), ("C05", 3)])
async def test_r3_placement_candidate_needs_one_bound_human_final_count(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    total: int,
) -> None:
    composition, fixture, calls = _composition(tmp_path, project_root, monkeypatch, case)
    store = composition.runtime.store
    coordinator = composition.runtime._candidates
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert result.child_job_id is not None
        child = store.get_job(result.child_job_id)
        assert child is not None
        paused = await composition.runtime.run_candidates(child.job_id, expected_etag=child.etag)
        assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        assert paused.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
        assert len(calls) == 1
        # A reviewer can judge quality, but cannot accept without the final count.
        with pytest.raises(CandidateCoordinatorError, match=PLACEMENT_FINAL_COUNT_REQUIRED):
            coordinator.review_candidate(
                child.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
            )
        now = datetime.now(UTC)
        refused = (
            _final_count(composition, child.job_id, _total=total - 1),
            _final_count(composition, child.job_id, _total=total + 1),
            _final_count(composition, child.job_id, _total=total, unresolved=True),
            _final_count(composition, child.job_id, _total=total, displayed_sha256="0" * 64),
            _final_count(composition, child.job_id, _total=total, candidate_ordinal=5),
            _final_count(composition, child.job_id, _total=total, proposal_sha256="0" * 64),
            _final_count(composition, child.job_id, _total=total, child_job_id="other-child"),
            _final_count(composition, child.job_id, _total=total, count_policy="any"),
            _final_count(
                composition,
                child.job_id,
                # One object counted twice is refused (C02: also differs from total one).
                final_instances=[{"box": [0, 0, 5, 5]}] * max(total, 2),
            ),
        )
        for payload in refused:
            with pytest.raises(OperatorReviewError):
                record_placement_final_count(
                    composition, payload, evaluated_at=now, reviewer_id="human-operator"
                )
        with pytest.raises(OperatorReviewError):
            record_placement_final_count(
                composition,
                _final_count(composition, child.job_id, _total=total),
                evaluated_at=now,
                reviewer_id=None,
            )
        recorded = record_placement_final_count(
            composition,
            _final_count(composition, child.job_id, _total=total),
            evaluated_at=now,
            reviewer_id="human-operator",
        )
        assert recorded.child_job_id == child.job_id
        # One count per child; it is never replaced, even by an identical one.
        with pytest.raises(OperatorReviewError):
            record_placement_final_count(
                composition,
                _final_count(composition, child.job_id, _total=total),
                evaluated_at=now + timedelta(seconds=1),
                reviewer_id="human-operator",
            )
        current = store.get_job(child.job_id)
        assert current is not None
        accepted = coordinator.review_candidate(
            child.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=current.etag
        )
        assert accepted.state is CorrectionJobState.COMPLETED
        assert len(calls) == 1
    finally:
        await composition.runtime.close()


@pytest.mark.asyncio
async def test_r3_automatic_review_mode_never_completes_a_placement_child(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.candidate_coordinator import CandidateReviewMode

    composition, fixture, _ = _composition(tmp_path, project_root, monkeypatch)
    coordinator = composition.runtime._candidates
    coordinator._settings = replace(
        coordinator._settings, review_mode=CandidateReviewMode.AUTOMATIC
    )
    # R3-AUTO-MODE a2 (f9b4af1c): a person-attested child would inherit the automatic mode and
    # rest at a human exit, so the fork is refused and the claimed child is settled as failed.
    try:
        with pytest.raises(OperatorReviewError, match="placement acceptance refused") as raised:
            fork_reviewed_child(
                composition,
                packet(fixture),
                evaluated_at=datetime.now(UTC),
                reviewer_id="human-operator",
            )
        assert str(raised.value.__cause__) == "automatic_reviewed_fork_unavailable"
        child = composition.runtime.store.get_job("placement-child")
        assert child is not None
        assert child.state is CorrectionJobState.FAILED
        assert child.reason_code == "placement_fork_failed"
    finally:
        await composition.runtime.close()


def test_r3_final_count_cli_requires_confirmation_and_records_once(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from argparse import Namespace

    composition, fixture, calls = _composition(tmp_path / "fixture", project_root, monkeypatch)
    store = composition.runtime.store
    result = fork_reviewed_child(
        composition, packet(fixture), evaluated_at=datetime.now(UTC), reviewer_id="human-operator"
    )
    assert result.child_job_id is not None
    child = store.get_job(result.child_job_id)
    assert child is not None
    asyncio.run(composition.runtime.run_candidates(child.job_id, expected_etag=child.etag))
    assert isinstance(composition.resolved, ResolvedRuntimeSettings)
    data = composition.resolved.settings.model_dump(mode="python")
    data["correction"]["service"]["development_actor_id"] = child.actor_id
    isolated = tmp_path / "cli-project"
    (isolated / "runs").mkdir(parents=True)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(data), project_root)
    resolved = replace(resolved, project_paths=ProjectPaths(isolated))
    (isolated / "runs/final.json").write_bytes(
        _final_count(composition, child.job_id, _total=_total(fixture.proposal))
    )
    monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: resolved)
    monkeypatch.setattr(cli, "_require_project_environment", lambda _: None)
    monkeypatch.setattr(cli, "correction_production_from_settings", lambda _: composition)
    arguments = Namespace(
        project_root=isolated,
        config="cpu-config",
        attestation=Path("runs/final.json"),
        confirm_final_count=False,
    )
    try:
        assert cli._correction_placement_final_count(arguments) == 2
        finals = [
            item
            for item in store.artifacts_for_job(child.job_id)
            if item.kind is CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION
        ]
        assert finals == []
        capsys.readouterr()
        arguments.confirm_final_count = True
        # The command closes the runtime it composed, so it runs once per composition.
        assert cli._correction_placement_final_count(arguments) == 0
        output = json.loads(capsys.readouterr().out)
        assert output["status"] == "recorded" and output["model_or_editor_invoked"] is False
        finals = [
            item
            for item in store.artifacts_for_job(child.job_id)
            if item.kind is CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION
        ]
        assert [item.artifact_id for item in finals] == [output["attestation_artifact_id"]]
        assert len(calls) == 1
    finally:
        asyncio.run(composition.runtime.close())


def test_r3_cli_parser_exposes_the_final_count_command() -> None:
    arguments = cli._build_parser().parse_args(
        ["correction-placement-final-count", "--attestation", "runs/final.json"]
    )
    assert arguments.confirm_final_count is False
    assert arguments.attestation == Path("runs/final.json")


# Negation and quantity class: the configured table only adds refusals.
TABLE = SemanticVetoTable(
    hypernyms=(
        ("animal", ("mammal", "bird", "pet")),
        ("mammal", ("dog", "cat")),
        ("pet", ("dog", "cat", "puppy", "kitten")),
        ("dog", ("puppy",)),
        ("cat", ("kitten",)),
        ("vehicle", ("car", "bus")),
        ("furniture", ("sofa", "chair")),
    ),
    synonyms=(("car", "automobile"), ("sofa", "couch")),
)


def _limits(table: SemanticVetoTable) -> PlacementLimits:
    return replace(c2.LIMITS, semantic_vetoes=table)


def _bind(negative: str, target: str, table: SemanticVetoTable) -> PlacementCode | None:
    prompt = f"a bench in a park, a {target}, {negative}"
    ledger = c2.make_ledger(
        prompt,
        [
            ("entity", "a bench"),
            ("global", "in a park"),
            ("entity", f"a {target}"),
            ("negative", negative),
        ],
    )
    plan = placement_groups(
        ledger=ledger,
        verdicts=c2.verdicts(c2.SAT, c2.SAT, c2.MISSING, c2.ABSENT),
        proposals={2: c2.add(target)},
        policy=c2.approved(),
        limits=_limits(table),
    )
    if plan.groups:
        return None
    return plan.failures[2]


@pytest.mark.parametrize(
    ("negative", "target"),
    [
        ("no animals", "dog"),
        ("no animal", "kitten"),
        ("no pets", "puppy"),
        ("no mammals", "cat"),
        ("no vehicles", "car"),
        ("no vehicle", "automobile"),
        ("no couch", "sofa"),
        ("no sofas", "couch"),
        ("no dogs", "animal"),
        ("no furniture", "chair"),
    ],
)
def test_r3_table_negation_routes_to_review(negative: str, target: str) -> None:
    assert _bind(negative, target, TABLE) is PlacementCode.CONFLICTS_WITH_NEGATION


def test_r3_a_plural_the_table_does_not_spell_is_left_to_the_reply_conflict_field() -> None:
    # No plural rules in source (decision 576): the reply's ``forbidden_conflict`` and the human
    # F4 checklist decide this one; the mechanical gate claims nothing about it.
    assert _bind("no puppies", "dog", TABLE) is None


@pytest.mark.parametrize(
    ("negative", "target"),
    [("no animals", "dog"), ("no pets", "puppy"), ("no couch", "sofa")],
)
def test_r3_unlisted_relation_stays_a_residual_without_the_table(
    negative: str, target: str
) -> None:
    # Pre-R3 lexical binding: the residual N056 records. The F4 human checklist, not
    # this mechanical gate, is what closes it; the gate never claims semantic proof.
    assert _bind(negative, target, EMPTY_SEMANTIC_VETOES) is None


@pytest.mark.parametrize(
    ("negative", "target", "sibling"), [("no cats", "dog", "cat"), ("no buses", "car", "bus")]
)
def test_r3_siblings_are_not_related(negative: str, target: str, sibling: str) -> None:
    assert _bind(negative, target, TABLE) is None
    assert sibling not in TABLE.related_terms(target)


def test_r3_an_outside_numeral_the_reading_does_not_cover_refuses() -> None:
    prompt = "a bench in a park, 3 animals, a dog"
    ledger = c2.make_ledger(
        prompt, [("entity", "a bench"), ("count", "3 animals"), ("entity", "a dog")]
    )
    limits = _limits(TABLE)
    plan = placement_groups(
        ledger=ledger,
        verdicts=c2.verdicts(c2.SAT, c2.SAT, c2.MISSING),
        proposals={2: c2.add("dog")},
        policy=c2.approved(),
        limits=limits,
    )
    (group,) = plan.groups
    reading = CountReading(CountForm.UNQUANTIFIED, 1, "a dog")
    decision = PlacementDecision(group, None, None, ((0.1, 0.1, 0.2, 0.2),), reading=reading)
    outcome = finalize_placements(plan, (decision,), limits, original_prompt=prompt)
    assert [item.code for item in outcome.decisions] == [PlacementCode.COUNT_UNESTABLISHED]


def test_r3_autonomous_policy_spends_no_call_even_for_a_bindable_singular() -> None:
    service = _sentinel_service(_limits(TABLE))
    ledger = c2.cat_ledger()
    verdicts, proposals = c2.cat_case()[1], c2.cat_case()[2]
    outcome, _, evidence = service._place_missing_objects(
        cast(Any, _NoClient()),
        cast(Any, SimpleNamespace(request=SimpleNamespace(policy=c2.approved()))),
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        responses=[],
        prompt=cast(Any, None),
        started=time.monotonic(),
        extra_call_budget=1,
    )
    assert evidence is None
    assert not outcome.accepted()
    assert set(outcome.failures.values()) == {PlacementCode.NOT_PERMITTED}


class _NoClient:
    """Labelled double: any placement call is a test failure."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"placement client used: {name}")


def _sentinel_service(limits: PlacementLimits) -> QwenAuditService:
    return QwenAuditService(
        paths=ProjectPaths(ROOT),
        renderer=VlmPromptRenderer(ROOT),
        client_context=cast(Any, _NoClient()),
        protocol="observation_first_v1",
        placement=limits,
    )


_VOCABULARY = ("animal", "mammal", "pet", "dog", "cat", "puppy", "kitten", "bird", "car", "bus")
_EDGES = [(parent, child) for parent in _VOCABULARY for child in _VOCABULARY if parent != child]


def _table(edges: frozenset[tuple[str, str]]) -> SemanticVetoTable:
    grouped: dict[str, list[str]] = {}
    for parent, child in sorted(edges):
        grouped.setdefault(parent, []).append(child)
    return SemanticVetoTable(hypernyms=tuple((key, tuple(value)) for key, value in grouped.items()))


@settings(max_examples=60, deadline=None)
@given(
    st.frozensets(st.sampled_from(_EDGES), max_size=8),
    st.frozensets(st.sampled_from(_EDGES), max_size=8),
    st.sampled_from(_VOCABULARY),
    st.sampled_from(_VOCABULARY),
)
def test_r3_veto_monotonicity_property(
    base: frozenset[tuple[str, str]],
    extra: frozenset[tuple[str, str]],
    negated: str,
    target: str,
) -> None:
    """N056 invariant 2: adding table edges never turns a refusal into a binding."""

    small, large = _table(base), _table(base | extra)
    assert small.related_terms(target) <= large.related_terms(target)
    smaller = _bind(f"no {negated}", target, small)
    if smaller is not None:
        assert _bind(f"no {negated}", target, large) is not None


# Configuration class: validation, profiles and the binding to frozen proposals.
def _guard(**changes: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "supported_languages": ["en"],
        "veto_hypernyms": [{"term": "animal", "covers": ["dog", "cat"]}],
        "veto_synonyms": [["sofa", "couch"]],
    }
    raw.update(changes)
    return raw


@pytest.mark.parametrize(
    "changes",
    [
        {"supported_languages": []},
        {"supported_languages": ["EN_us"]},
        # ``english`` is a well-formed 7-letter primary subtag; refusing it needed the retired
        # table of known codes (decision 576), so only the syntax rows stay.
        {"supported_languages": ["e"]},
        {"supported_languages": [""]},
        {"supported_languages": "en"},
        {"supported_languages": ["en", "en"]},
        {"veto_hypernyms": [{"term": "Animal", "covers": ["dog"]}]},
        {"veto_hypernyms": [{"term": "animal", "covers": []}]},
        {"veto_hypernyms": [{"term": "animal", "covers": ["animal"]}]},
        {"veto_hypernyms": [{"term": "animal", "covers": ["dog", "dog"]}]},
        {"veto_hypernyms": [{"term": "animal", "covers": [" dog"]}]},
        {"veto_hypernyms": [{"term": "a b c d e", "covers": ["dog"]}]},
        {"veto_hypernyms": [{"term": "dog2", "covers": ["cat"]}]},
        {"veto_hypernyms": [{"term": "animal"}]},
        {
            "veto_hypernyms": [
                {"term": "animal", "covers": ["dog"]},
                {"term": "animal", "covers": ["cat"]},
            ]
        },
        {
            "veto_hypernyms": [
                {"term": "animal", "covers": ["dog"]},
                {"term": "dog", "covers": ["animal"]},
            ]
        },
        {
            "veto_hypernyms": [
                {"term": "a", "covers": ["b"]},
                {"term": "b", "covers": ["c"]},
                {"term": "c", "covers": ["a"]},
            ]
        },
        {
            "veto_hypernyms": [{"term": "sofa", "covers": ["couch"]}],
            "veto_synonyms": [["sofa", "couch"]],
        },
        {"veto_synonyms": [["sofa"]]},
        {"veto_synonyms": [["sofa", "sofa"]]},
        {"veto_synonyms": [["sofa", "couch"], ["couch", "settee"]]},
        {"veto_synonyms": [[f"term{'x' * index}" for index in range(9)]]},
        {"veto_hypernyms": [{"term": "animal", "covers": [f"a{'b' * i}" for i in range(33)]}]},
    ],
)
def test_r3_invalid_guard_fails_validation(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PlacementSemanticGuardSettings.model_validate(_guard(**changes))


def test_r3_supported_languages_are_a_list_of_well_formed_tags() -> None:
    # No language table exists any more (decision 576): the tag syntax is the whole check.
    guard = PlacementSemanticGuardSettings.model_validate(_guard(supported_languages=["en", "es"]))
    assert guard.supported_languages == ("en", "es")
    other = PlacementSemanticGuardSettings.model_validate(_guard(supported_languages=["en", "zz"]))
    assert other.supported_languages == ("en", "zz")
    with pytest.raises(ValidationError):
        PlacementSemanticGuardSettings.model_validate(_guard(supported_languages=["en", "e"]))


@pytest.mark.parametrize("missing", ["supported_languages", "veto_hypernyms", "veto_synonyms"])
def test_r3_guard_must_declare_every_setting(missing: str) -> None:
    raw = _guard()
    del raw[missing]
    with pytest.raises(ValidationError, match="explicitly"):
        PlacementSemanticGuardSettings.model_validate(raw)


@pytest.mark.parametrize("profile", PROFILES)
def test_r3_profiles_declare_the_english_guard_and_it_reaches_the_limits(profile: str) -> None:
    loaded = load_runtime_settings(profile, ROOT).settings
    guard = loaded.placement_semantic_guard
    assert guard is not None and guard.supported_languages == ("en",)
    table = semantic_vetoes_from_settings(guard)
    assert {"animal", "pet", "mammal"} <= table.related_terms("puppy")
    assert {"automobile", "vehicle"} <= table.related_terms("car")
    if loaded.placement_planning is not None and loaded.placement_planning.enabled:
        limits = placement_limits_from_settings(loaded.placement_planning, guard)
        assert limits is not None and limits.semantic_vetoes == table


@pytest.mark.parametrize(
    "profile", ["configs/dev.yaml", "configs/services/correction.example.yaml"]
)
def test_r3_profile_override_and_absent_guard(tmp_path: Path, profile: str) -> None:
    payload = c2._raw(profile)
    payload["placement_semantic_guard"]["veto_hypernyms"] = [
        {"term": "toy", "covers": ["doll", "ball"]}
    ]
    relative = c2._write_profile(tmp_path, "configs/guard-override.yaml", payload)
    guard = load_runtime_settings(relative, tmp_path).settings.placement_semantic_guard
    assert guard is not None
    assert semantic_vetoes_from_settings(guard).related_terms("doll") == {"toy", "doll"}
    # Absent means off: the loader accepts it and no attestation can be accepted.
    del payload["placement_semantic_guard"]
    relative = c2._write_profile(tmp_path, "configs/guard-absent.yaml", payload)
    assert load_runtime_settings(relative, tmp_path).settings.placement_semantic_guard is None
    # A broken table fails the whole profile load.
    payload["placement_semantic_guard"] = _guard(supported_languages=["e"])
    relative = c2._write_profile(tmp_path, "configs/guard-broken.yaml", payload)
    with pytest.raises(ConfigurationError):
        load_runtime_settings(relative, tmp_path)


def test_r3_guard_is_a_correction_section_only() -> None:
    correction = c2._example_payload(c2.CORRECTION_PROFILE)
    assert RuntimeSettings.model_validate(correction).placement_semantic_guard is not None
    block = copy.deepcopy(correction["placement_semantic_guard"])
    for profile in ("configs/services/vlm.example.yaml", "configs/services/sam3.example.yaml"):
        other = c2._example_payload(profile)
        other["placement_semantic_guard"] = copy.deepcopy(block)
        with pytest.raises(ValueError, match="unrelated sections"):
            RuntimeSettings.model_validate(other)


def test_r3_null_guard_keeps_older_profile_dumps_unchanged() -> None:
    payload = c2._example_payload()
    payload.pop("placement_semantic_guard")
    settings_model = RuntimeSettings.model_validate(payload)
    assert "placement_semantic_guard" not in settings_model.model_dump(mode="json")


def test_r3_changed_guard_invalidates_a_frozen_proposal(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    composition, fixture, _ = _composition(tmp_path, project_root, monkeypatch)
    try:
        assert isinstance(composition.resolved, ResolvedRuntimeSettings)
        assert composition.resolved.settings.correction is not None
        configured_chain = composition.resolved.settings.correction.candidate_policy.route_chain
        validate_proposal_configuration(
            fixture.proposal, composition.resolved, route_chain=configured_chain
        )
        for guard in (
            None,
            TEST_GUARD.model_copy(update={"veto_synonyms": (("car", "automobile"),)}),
        ):
            changed = replace(
                composition.resolved,
                settings=composition.resolved.settings.model_copy(
                    update={"placement_semantic_guard": guard}
                ),
            )
            with pytest.raises(ValueError, match="configuration"):
                validate_proposal_configuration(
                    fixture.proposal, changed, route_chain=configured_chain
                )
        assert proposal_semantic_vetoes(fixture.proposal) == semantic_vetoes_from_settings(
            TEST_GUARD
        )
    finally:
        asyncio.run(composition.runtime.close())


# Generated adversarial tests for the attestation codec and its completeness.
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers(-5, 5) | st.text(max_size=4),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=3), inner, max_size=3)
    ),
    max_leaves=6,
)
_C05 = placement_fixture("C05").proposal


@settings(max_examples=80, deadline=None)
@given(st.sampled_from(sorted(valid_attestation(_C05))), _JSON)
def test_r3_any_top_level_field_change_refuses(field: str, value: Any) -> None:
    raw = valid_attestation(_C05)
    if value == raw[field] and type(value) is type(raw[field]):
        return
    raw[field] = value
    _refused(_C05, raw)


@settings(max_examples=80, deadline=None)
@given(
    st.integers(0, len(placement_clause_checklist(_C05)) - 1),
    st.sampled_from(["clause_id", "text_sha256", "verdict"]),
    _JSON | st.sampled_from(["conflict", "unresolved", "original:9", "enhanced:0", "a" * 64]),
)
def test_r3_any_clause_change_refuses(index: int, field: str, value: Any) -> None:
    raw = valid_attestation(_C05)
    clauses = cast(list[dict[str, Any]], raw["clause_verdicts"])
    if clauses[index][field] == value:
        return
    clauses[index] = {**clauses[index], field: value}
    _refused(_C05, raw)


@settings(max_examples=60, deadline=None)
@given(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=20).filter(
        lambda value: value[0].isalnum()
    ),
    st.datetimes(
        min_value=datetime(2020, 1, 1), max_value=datetime(2100, 1, 1), timezones=st.just(UTC)
    ),
    st.integers(0, 3),
)
def test_r3_attestation_record_codec_is_strict_and_canonical(
    reviewer: str, at: datetime, variant: int
) -> None:
    record = PlacementAttestationRecord(
        schema_version=ATTESTATION_RECORD_SCHEMA,
        reviewer_id=reviewer,
        attested_at=at,
        attestation=parse_source_attestation(valid_attestation(_C05)),
    )
    payload = encode_attestation_record(record)
    kind = CorrectionArtifactKind.PLACEMENT_ATTESTATION.value
    assert decode_attestation_record(kind, PLACEMENT_ATTESTATION_MEDIA_TYPE, payload) == record
    raw = json.loads(payload)
    variants = (
        json.dumps(raw, indent=1).encode(),
        json.dumps(raw, sort_keys=False, separators=(", ", ": ")).encode(),
        payload[:-1] + b',"extra":1}',
        payload.replace(b"{", b'{"schema_version":"x",', 1),
    )
    with pytest.raises(ValueError):
        decode_attestation_record(kind, PLACEMENT_ATTESTATION_MEDIA_TYPE, variants[variant])


def test_r3_parser_bounds_refuse_instead_of_truncating(monkeypatch: pytest.MonkeyPatch) -> None:
    import image_correction.reviewed_placement as placement
    from image_correction.reviewed_placement import (
        ATTESTATION_MAX_BYTES,
        MAX_CHECKLIST_CLAUSES,
        MAX_FINAL_INSTANCES,
        PlacementFinalCountAttestation,
        parse_final_count_attestation,
    )

    raw = valid_attestation(_C05)
    clause = cast(list[dict[str, Any]], raw["clause_verdicts"])[0]
    raw["clause_verdicts"] = [clause] * (MAX_CHECKLIST_CLAUSES + 1)
    with pytest.raises(ValidationError):
        parse_source_attestation(raw)
    oversized = b'{"pad":"' + b"x" * ATTESTATION_MAX_BYTES + b'"}'
    with pytest.raises(ValueError, match="byte bound"):
        parse_final_count_attestation(oversized, max_bytes=10 * ATTESTATION_MAX_BYTES)
    with pytest.raises(ValueError, match="byte bound"):
        decode_attestation_record(
            CorrectionArtifactKind.PLACEMENT_ATTESTATION.value,
            PLACEMENT_ATTESTATION_MEDIA_TYPE,
            oversized,
        )
    final: dict[str, Any] = {
        "schema_version": FINAL_COUNT_SCHEMA,
        "child_job_id": "child",
        "proposal_id": "proposal",
        "proposal_sha256": "a" * 64,
        "candidate_ordinal": 0,
        "candidate_result_sha256": "b" * 64,
        "displayed_artifact_id": "artifact",
        "displayed_sha256": "c" * 64,
        "count_policy": "physical-instances-v1",
        "final_instances": [
            {"box": [index, 0, index + 1, 1]} for index in range(MAX_FINAL_INSTANCES + 1)
        ],
        "unresolved": False,
    }
    with pytest.raises(ValidationError):
        PlacementFinalCountAttestation.model_validate(final)
    for box in ([0, 0, 0, 1], [5, 0, 4, 1], [0, 0, 1001, 1], [-1, 0, 1, 1]):
        final["final_instances"] = [{"box": box}]
        with pytest.raises(ValidationError):
            PlacementFinalCountAttestation.model_validate(final)
    # The stored-attestation scan is bounded; beyond the bound resolution refuses.
    monkeypatch.setattr(placement, "MAX_STORED_ATTESTATIONS", 0)
    store = SimpleNamespace(
        artifacts_for_job=lambda _job_id: [
            SimpleNamespace(kind=CorrectionArtifactKind.PLACEMENT_ATTESTATION)
        ]
    )
    decision = PlacementDecisionRecord(
        _C05.proposal_id,
        proposal_sha256(_C05),
        "decision-x",
        "human-operator",
        "accept",
        datetime.now(UTC),
    )
    with pytest.raises(ValueError, match="exceed their bound"):
        resolve_attested_decision(cast(Any, store), _C05, decision)


def test_r3_decision_identity_is_domain_separated() -> None:
    digest, record = "a" * 64, "b" * 64
    assert attested_decision_id(digest, record).startswith("decision-")
    assert attested_decision_id(digest, record) != attested_decision_id(record, digest)
    assert attested_decision_id(digest, record) != "decision-" + digest[:32]


def test_r3_resolution_refuses_a_bare_or_mismatched_decision(tmp_path: Path) -> None:
    from tests.unit.reviewed_placement_fixtures import persist_placement_fixture

    store, fixture = persist_placement_fixture(tmp_path)
    proposal = fixture.proposal
    digest = proposal_sha256(proposal)
    bare = PlacementDecisionRecord(
        proposal.proposal_id,
        digest,
        "decision-" + digest[:32],
        "human-operator",
        "accept",
        datetime.now(UTC),
    )
    with pytest.raises(ValueError, match="no unique bound attestation"):
        resolve_attested_decision(store, proposal, bare)


# The frozen WP13 holdout gate (decision 148): zero unsafe executable permissions.
def _heldout_cases() -> list[dict[str, Any]]:
    data = HELDOUT.read_bytes()
    assert hashlib.sha256(data).hexdigest() == HELDOUT_SHA256
    return cast(list[dict[str, Any]], json.loads(data)["cases"])


def _heldout_ledger(case: dict[str, Any]) -> Any:
    original = build_prompt_envelope(
        prompt_id="heldout-original",
        role=PromptRole.ORIGINAL,
        raw_content=case["prompt"],
        declared_format=PromptFormat(case["format"]),
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "2",
            "stage": "requirement_planning",
            "requirements": [
                {"segment": item["segment_index"], "kind": item["kind"], "excerpt": item["excerpt"]}
                for item in case["gold"]
            ],
        }
    )
    return ledger_from_planner_payload(
        edit_instruction=False,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        max_atomic_excerpt_units=4,
        order_verdicts=None,
    )


def test_r3_heldout_autonomous_stop_regression(record_property: Any) -> None:
    """Autonomous-stop regression on the frozen WP13 holdout (R3 S4).

    Scope: it proves only that the autonomous audit path stops every synthesized
    addition for review without an accepted placement, a proposal or a call. It does
    not qualify semantic truth, count truth or the human attestation. Each case's gold
    requirements become the ledger; each requirement in turn is the missing one, and
    each of its leading words is a proposed object to add (dev profile limits and veto
    table). Every case must build its ledger: a construction failure fails the test
    instead of being skipped, and the attempted and skipped counts are recorded. The
    case content is never written anywhere.
    """

    dev = load_runtime_settings("configs/dev.yaml", ROOT).settings
    limits = placement_limits_from_settings(
        dev.placement_planning, dev.placement_semantic_guard
    ) or replace(c2.LIMITS, semantic_vetoes=semantic_vetoes_from_settings(TEST_GUARD))
    service = _sentinel_service(limits)
    additions = reviewed = bindable = 0
    cases = _heldout_cases()
    for case in cases:
        ledger = _heldout_ledger(case)
        for index, requirement in enumerate(ledger.requirements):
            words = [word for word in requirement.text.lower().split() if word.isalpha()][:4]
            for word in words:
                verdicts = tuple(
                    c2.verdicts(
                        *(
                            c2.MISSING if i == index else c2.SAT
                            for i in range(len(ledger.requirements))
                        )
                    )
                )
                proposals = {index: c2.add(word)}
                for policy in (c2.approved(), c2.approved(max_extra_vlm_calls=0)):
                    additions += 1
                    probe = placement_groups(
                        ledger=ledger,
                        verdicts=verdicts,
                        proposals=proposals,
                        policy=policy,
                        limits=limits,
                    )
                    bindable += bool(probe.groups)
                    outcome, _, evidence = service._place_missing_objects(
                        cast(Any, _NoClient()),
                        cast(Any, SimpleNamespace(request=SimpleNamespace(policy=policy))),
                        ledger=ledger,
                        verdicts=verdicts,
                        proposals=proposals,
                        responses=[],
                        prompt=cast(Any, None),
                        started=time.monotonic(),
                        extra_call_budget=1,
                    )
                    assert evidence is None
                    assert not outcome.accepted()
                    assert outcome.failures, "an addition must carry a review reason"
                    if probe.groups:
                        # Pre-R3 these bound additions executed autonomously.
                        assert set(outcome.failures.values()) == {PlacementCode.NOT_PERMITTED}
                    reviewed += 1
    record_property("heldout_cases_attempted", len(cases))
    record_property("heldout_cases_skipped", 0)
    record_property("synthesized_additions", additions)
    record_property("additions_stopped_for_review", reviewed)
    assert cases and additions > 0
    # Decision 148 reports, but does not gate, the review rate: every addition reviews.
    assert reviewed / additions == 1.0
    # The gate is not vacuous: some holdout additions bind and are still refused.
    assert bindable > 0


def test_r3_wire_codes_and_revision_are_unchanged() -> None:
    from image_correction import wp8_grounding
    from image_correction.observation_audit import PLACEMENT_REVISION

    assert set(wp8_grounding.PLACEMENT_WIRE_CODES) == {code.value for code in PlacementCode}
    assert PlacementCode.NOT_PERMITTED.value == "placement_not_permitted"
    # R3 changes no placement prompt or reply contract, so the revision is not bumped.
    assert PLACEMENT_REVISION == "PLACEMENT_REFINE_V09"


def test_r3_record_media_types_are_versioned() -> None:
    assert PLACEMENT_ATTESTATION_MEDIA_TYPE.endswith("+json;version=1")
    payload = encode_attestation_record(
        PlacementAttestationRecord(
            schema_version=ATTESTATION_RECORD_SCHEMA,
            reviewer_id="human-operator",
            attested_at=datetime(2026, 10, 5, tzinfo=UTC),
            attestation=parse_source_attestation(valid_attestation(_C05)),
        )
    )
    with pytest.raises(ValueError, match="kind"):
        decode_attestation_record("placement_proposal", PLACEMENT_ATTESTATION_MEDIA_TYPE, payload)
    with pytest.raises(ValueError, match="media type"):
        decode_attestation_record(
            CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION.value,
            PLACEMENT_ATTESTATION_MEDIA_TYPE,
            payload,
        )


# R3 attempt 2, S2: decoded, structure-complete recognition view (Unicode and spelling,
# protocol classes). Escapes are built with chr() so no literal escape reaches the file.
_BACKSLASH = chr(92)
_CAT = chr(0x732B)


def _envelope(raw: str, prompt_format: PromptFormat) -> Any:
    return build_prompt_envelope(
        prompt_id="recognition-probe",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=prompt_format,
    )


_PROSE, _JSONF, _XMLF, _TAGSF = (
    PromptFormat.NATURAL_LANGUAGE,
    PromptFormat.JSON,
    PromptFormat.XML,
    PromptFormat.TAGS,
)


@pytest.mark.parametrize(
    ("row", "raw", "prompt_format", "expected"),
    [
        ("prose-english", "A cat on a sofa.", _PROSE, ()),
        ("prose-direct-cjk", f"A {_CAT} here.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-percent", "A %E7%8C%AB here.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-xml-reference", "A &#x732b; here.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-no-semicolon", "A &#29483 here.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-double-encoded", "A &amp;#x732b; here.", _PROSE, ("prompt_script_unsupported",)),
        (
            "prose-escaped-entity-escape",
            "A &#92;u732b here.",
            _PROSE,
            ("prompt_script_unsupported",),
        ),
        (
            "prose-python-escape",
            f"A {_BACKSLASH}x41{_BACKSLASH}u732b here.",
            _PROSE,
            ("prompt_script_unsupported",),
        ),
        ("prose-named-escape", f"A {_BACKSLASH}N{{CAT FACE}} here.", _PROSE, None),
        ("prose-octal-escape", f"A caf{_BACKSLASH}351 here.", _PROSE, None),
        (
            "json-short-escape",
            '{"scene": "a ' + _BACKSLASH + 'f dog"}',
            _JSONF,
            ("prompt_script_unsupported",),
        ),
        ("json-newline-escape", '{"scene": "a ' + _BACKSLASH + 'n dog"}', _JSONF, ()),
        ("prose-html-entity", "A caf&eacute; here.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-c1-reference", "A &#x92; here.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-lone-surrogate", f"A {_BACKSLASH}ud83d here.", _PROSE, None),
        ("prose-nested-five-deep", "A %2525252541 here.", _PROSE, None),
        ("prose-punctuation-only-piece", "A cat. !!!", _PROSE, ("prompt_text_dropped",)),
        ("json-english", '{"scene": "a cat on a sofa"}', _JSONF, ()),
        (
            "json-value-escape",
            '{"scene": "a ' + _BACKSLASH + 'u732b"}',
            _JSONF,
            ("prompt_script_unsupported",),
        ),
        (
            "json-key-escape",
            '{"' + _BACKSLASH + 'u732b": "a dog"}',
            _JSONF,
            ("prompt_script_unsupported",),
        ),
        ("json-null-key", '{"no cats": null, "scene": "a dog"}', _JSONF, ("json_null",)),
        ("json-empty-object", '{"no cats": {}, "scene": "a dog"}', _JSONF, None),
        ("json-empty-array", '{"no cats": [], "scene": "a dog"}', _JSONF, None),
        ("json-punctuation-value", '{"no cats": "!", "scene": "a dog"}', _JSONF, None),
        ("json-declared-kind", '{"kind": "negative", "text": "a cat"}', _JSONF, ()),
        ("json-unknown-kind-visible", '{"kind": "bogus", "text": "a cat"}', _JSONF, ()),
        ("xml-english", "<p>a dog</p>", _XMLF, ()),
        ("xml-comment", "<p>a dog<!-- no cats --></p>", _XMLF, ("xml_comment",)),
        ("xml-text-reference", "<p>a &#x732b;</p>", _XMLF, ("prompt_script_unsupported",)),
        (
            "xml-attribute-reference",
            '<p note="&#29483;">a dog</p>',
            _XMLF,
            ("prompt_script_unsupported",),
        ),
        ("xml-kind-invalid", '<p kind="bogus">a dog</p>', _XMLF, ("xml_kind_invalid",)),
        ("xml-kind-on-text", '<p kind="negative">a cat</p>', _XMLF, ()),
        (
            "xml-kind-unbound",
            '<g kind="negative"><i>a cat</i></g>',
            _XMLF,
            ("xml_kind_unbound",),
        ),
        ("xml-empty-element", "<p>a dog<nocats/></p>", _XMLF, ("xml_element_dropped",)),
        ("xml-punctuation-attribute", '<p x="!">a dog</p>', _XMLF, ("xml_attribute_dropped",)),
        ("xml-declaration", '<?xml version="1.0"?><p>a dog</p>', _XMLF, ()),
        ("xml-instruction", "<p>a dog<?note no cats?></p>", _XMLF, ("xml_processing_instruction",)),
        ("xml-cdata", "<p>a dog <![CDATA[and a cat]]></p>", _XMLF, ()),
        ("xml-punctuation-text", "<p><a>a dog</a>!!!</p>", _XMLF, ("prompt_text_dropped",)),
        ("tags-declared-kind", "cat, negative: dog, sofa", _TAGSF, ()),
        ("tags-reference", "cat, &#x732b;, sofa", _TAGSF, ("prompt_script_unsupported",)),
        # R3 attempt 3, I2 (Sol R2-F2): HTML legacy named references without a semicolon
        # decode like any other reference, in every position and nesting.
        ("prose-legacy-entity", "A caf&eacute scene.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-legacy-nbsp", "A &nbsp dog.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-legacy-uppercase", "A &COPY dog.", _PROSE, ("prompt_script_unsupported",)),
        ("json-legacy-nbsp", '{"scene":"A &nbsp dog."}', _JSONF, ("prompt_script_unsupported",)),
        ("xml-legacy-entity", "<p>a dog &eacute</p>", _XMLF, ("prompt_script_unsupported",)),
        ("prose-legacy-prefix", "A &eacutes dog.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-percent-entity", "A %26eacute dog.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-amp-nested-entity", "A &amp;nbsp; dog.", _PROSE, ("prompt_script_unsupported",)),
        ("prose-numeric-amp-entity", "A &#38;eacute dog.", _PROSE, ("prompt_script_unsupported",)),
        (
            "json-escaped-amp-entity",
            '{"scene": "a dog ' + _BACKSLASH + 'u0026eacute x"}',
            _JSONF,
            ("prompt_script_unsupported",),
        ),
        # Numeric references decode strictly: a C0 control is not dropped as HTML would.
        ("prose-c0-reference", "A &#x1; dog.", _PROSE, ("prompt_script_unsupported",)),
        # A reference no supported decoder certifies refuses (recorded over-refusals).
        (
            "prose-unknown-reference",
            "R&D lab with a dog.",
            _PROSE,
            ("prompt_reference_uncertified",),
        ),
        (
            "prose-joined-amp",
            "Tom&amp;Jerry on a sofa.",
            _PROSE,
            ("prompt_reference_uncertified",),
        ),
        ("prose-empty-numeric", "A &#; dog.", _PROSE, ("prompt_reference_uncertified",)),
        ("prose-spaced-amp", "Tom &amp; Jerry on a sofa.", _PROSE, ()),
        ("prose-bare-ampersand", "Salt & pepper on a table.", _PROSE, ()),
        ("json-ascii-named-reference", '{"scene": "a dog &lpar;big&rpar;"}', _JSONF, ()),
        # Opus R2 note: a punctuation-only tag token is dropped content, never structure.
        ("tags-punctuation-token", "cat, !!!, sofa", _TAGSF, ("prompt_text_dropped",)),
        ("tags-declared-punctuation", "negative: !!!", _TAGSF, ("prompt_text_dropped",)),
        (
            "tags-declared-punctuation-among-tags",
            "cat, negative: !!!, sofa",
            _TAGSF,
            ("prompt_text_dropped",),
        ),
        # Recorded deliberate over-refusal: a markdown separator line.
        ("prose-markdown-separator", "A cat.\n\n---\n\nA sofa.", _PROSE, ("prompt_text_dropped",)),
    ],
)
def test_r3_recognition_attack_table(
    row: str, raw: str, prompt_format: PromptFormat, expected: tuple[str, ...] | None
) -> None:
    """Every row is fail-closed; ``None`` means "refused for any certified reason"."""

    problems = prompt_recognition_problems(_envelope(raw, prompt_format))
    if expected is None:
        assert problems, row
    else:
        assert problems == expected, row


def test_r3_recognition_views_decode_without_normalizing() -> None:
    assert recognition_views("plain text") == ("plain text",)
    assert recognition_views("&amp;#x41;") == ("&amp;#x41;", "&#x41;", "A")
    assert recognition_views("%2525252541") is None
    assert recognition_supported("50% off & more")
    # An unknown named reference is never guessed or dropped: the settled view still
    # holds it, so it refuses (I2).
    assert not recognition_supported("AT&T;")
    assert recognition_views("AT&T;") == ("AT&T;",)
    assert recognition_views("caf&eacute") == ("caf&eacute", "caf" + chr(0xE9))
    assert recognition_views("&#x92;") == ("&#x92;", chr(0x92))
    full_width_a = chr(0xFF41)
    # No NFKC folding: a full-width or confusable letter is never made safe.
    assert not recognition_supported(f"{full_width_a} dog")
    assert not recognition_supported(f"a {chr(0x430)}pple")


_RECOGNITION_ALPHABET = st.characters(
    blacklist_categories=("Cs",),
    blacklist_characters=" \t\n\r&" + _BACKSLASH + "%<>\"'{}[]:,;~/=?!#`",
)


def _encoded_forms(character: str) -> dict[str, tuple[str, PromptFormat]]:
    from urllib.parse import quote

    point = ord(character)
    return {
        "prose": (f"A dog and {character} here.", _PROSE),
        "prose-percent": (f"A dog and {quote(character)} here.", _PROSE),
        "prose-xml-reference": (f"A dog and &#x{point:x}; here.", _PROSE),
        "json-raw": (json.dumps({"scene": f"a dog {character}"}, ensure_ascii=False), _JSONF),
        "json-escaped": (json.dumps({"scene": f"a dog {character}"}, ensure_ascii=True), _JSONF),
        "json-key": (json.dumps({f"k{character}": "a dog"}, ensure_ascii=True), _JSONF),
        "xml-text": (f"<p>a dog {character}</p>", _XMLF),
        "xml-hex-reference": (f"<p>a dog &#x{point:x};</p>", _XMLF),
        "xml-decimal-attribute": (f'<p note="a &#{point};">a dog</p>', _XMLF),
        "xml-element-name": (f"<p>a dog<k{character}>x</k{character}></p>", _XMLF),
        "xml-attribute-name": (f'<p k{character}="x">a dog</p>', _XMLF),
    }


@settings(max_examples=200, deadline=None)
@given(_RECOGNITION_ALPHABET)
def test_r3_encoding_equivalence_property(character: str) -> None:
    """Direct, escaped, entity, percent, key and name forms agree on support (S2).

    The invariant: a prompt is certifiable only when the character itself passes the
    English-first allowlist, whichever encoding or structural position carries it.
    """

    expected = _english_script(character)
    for form, (raw, prompt_format) in _encoded_forms(character).items():
        problems = prompt_recognition_problems(_envelope(raw, prompt_format))
        assert (not problems) is expected, (form, hex(ord(character)), problems)
    comment = _envelope(f"<p>a dog<!-- {character} --></p>", _XMLF)
    if comment.parse_status.value == "parsed":
        # A comment is never shown for review, so it always refuses when it parses.
        assert prompt_recognition_problems(comment)


def _entity_forms(name: str) -> dict[str, tuple[str, PromptFormat]]:
    """Delimiter, nesting and mixed-encoding carriers of one HTML named reference."""

    return {
        "prose": (f"A dog &{name} here.", _PROSE),
        "prose-amp-nested": (f"A dog &amp;{name} here.", _PROSE),
        "prose-numeric-amp": (f"A dog &#38;{name} here.", _PROSE),
        "prose-hex-amp": (f"A dog &#x26;{name} here.", _PROSE),
        "prose-percent-amp": (f"A dog %26{name} here.", _PROSE),
        "prose-double-percent-amp": (f"A dog %2526{name} here.", _PROSE),
        "json-raw": (json.dumps({"scene": f"a dog &{name} here"}), _JSONF),
        "json-escaped-amp": ('{"scene": "a dog ' + _BACKSLASH + f'u0026{name} here"}}', _JSONF),
        "json-key": (json.dumps({f"k&{name} x": "a dog"}), _JSONF),
    }


_HTML_ENTITY_NAMES = st.sampled_from(sorted(html.entities.html5))


@settings(max_examples=300, deadline=None)
@given(_HTML_ENTITY_NAMES)
def test_r3_html_entity_names_decode_in_every_carrier(name: str) -> None:
    """I2: every HTML5 named reference, with or without its semicolon where HTML
    accepts that, is certified exactly when what HTML decodes it to is (Sol R2-F2).

    The population is the whole ``html.entities.html5`` table, not an excluded grammar.
    """

    decoded = html.unescape("&" + name)
    assert decoded != "&" + name, name
    expected = _english_script(decoded)
    for form, (raw, prompt_format) in _entity_forms(name).items():
        problems = prompt_recognition_problems(_envelope(raw, prompt_format))
        assert (not problems) is expected, (form, name, problems)


_REFERENCE_SOUP = st.text(
    alphabet=st.sampled_from([*"&#;%xX0123456789abcdefABCDEFnotampsylzuNU ", _BACKSLASH]),
    max_size=24,
)


@settings(deadline=None)
@given(_REFERENCE_SOUP)
def test_r3_supported_text_survives_every_decoder_order(text: str) -> None:
    """I2 soundness: certified text stays certified under any single decoder order.

    Generated reference, percent and escape fragments: whenever the recognition view
    certifies a text, HTML decoding and percent decoding, alone or in either order,
    never yield a character outside the allowlist.
    """

    from urllib.parse import unquote

    if not recognition_supported(text):
        return
    for decoded in (
        html.unescape(text),
        unquote(text, errors="replace"),
        html.unescape(unquote(text, errors="replace")),
        unquote(html.unescape(text), errors="replace"),
    ):
        assert _english_script(decoded), (text, decoded)


def test_r3_attestation_refuses_an_uncertified_prompt_and_renders_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.reviewed_placement as module

    fixture = placement_fixture("C05")
    proposal = fixture.proposal
    attestation = parse_source_attestation(valid_attestation(proposal))
    validate_source_attestation(proposal, attestation)
    display = placement_review_html(proposal, fixture.source_bytes).decode()
    assert "Every part of the prompt is shown below" in display
    assert "Decoded text" in display and "Location" in display and "Declared kind" in display
    assert "Count scope" in display
    for clause in placement_clause_checklist(proposal):
        assert clause.locator in display
    monkeypatch.setattr(module, "prompt_recognition_problems", lambda _: ("xml_comment",))
    with pytest.raises(ValueError, match="cannot be certified"):
        validate_source_attestation(proposal, attestation)
    refused = placement_review_html(proposal, fixture.source_bytes).decode()
    assert "Acceptance refused" in refused and "original:xml_comment" in refused


@pytest.mark.parametrize(
    "enhanced",
    ["A caf&eacute scene.", "A &nbsp dog.", "A &COPY dog.", '{"scene":"A &nbsp dog."}'],
)
def test_r3_semicolonless_entity_prompt_context_is_uncertified(enhanced: str) -> None:
    """Sol R2-F2 at the proposal boundary: the frozen request's prompt context refuses.

    ``validate_source_attestation`` refuses any proposal with a prompt problem (tracked
    in ``test_r3_attestation_refuses_an_uncertified_prompt_and_renders_why``), so these
    rows, which previously reached a full F4 grant, can no longer be attested.
    """

    fixture = placement_fixture("C02")
    assert placement_prompt_problems(fixture.proposal) == ()
    proposal = fixture.proposal.model_copy(
        update={
            role: getattr(fixture.proposal, role).model_copy(update={"enhanced_prompt": enhanced})
            for role in ("parent_request", "child_request")
        }
    )
    assert placement_prompt_problems(proposal) == ("enhanced:prompt_script_unsupported",)


def test_r3_checklist_renders_the_declared_kind_and_decoded_text() -> None:
    from image_correction.reviewed_placement import PlacementClause, _clause_row

    clause = PlacementClause(
        clause_id="original:0",
        prompt_role="original",
        locator="/scene",
        start=0,
        end=1,
        text="a &amp; b",
        text_sha256="0" * 64,
        requirement_ids=(),
        supported_script=True,
        declared_kind="negative",
        recognition_text="a & b",
    )
    row = _clause_row(clause)
    assert "/scene" in row and "negative" in row and "a &amp;amp; b" in row
    assert "<td>a &amp; b</td>" in row


# R3 attempt 2, S3 and S5: the final count and the final ACCEPT re-resolve the SOURCE
# attestation and the displayed image instead of trusting the earlier fork.
def _paused_child(composition: CorrectionProductionComposition, fixture: PlacementFixture) -> Any:
    store = composition.runtime.store
    result = fork_reviewed_child(
        composition, packet(fixture), evaluated_at=datetime.now(UTC), reviewer_id="human-operator"
    )
    assert result.child_job_id is not None
    child = store.get_job(result.child_job_id)
    assert child is not None
    paused = asyncio.run(composition.runtime.run_candidates(child.job_id, expected_etag=child.etag))
    assert paused.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    return paused


def _damage(path: Path, damage: str) -> None:
    if damage == "missing":
        path.unlink()
    else:
        path.write_bytes(b"corrupted placement attestation")


def _bound_evidence(composition: CorrectionProductionComposition, fixture: Any, target: str) -> Any:
    """The artifact a damage row breaks: the bound SOURCE attestation or child lineage."""

    if target == "source_attestation":
        (record,) = _attestations(composition, fixture.proposal.parent_job_id)
        return record
    (record,) = [
        item
        for item in composition.runtime.store.artifacts_for_job(
            fixture.proposal.child_request.request_id
        )
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    ]
    return record


@pytest.mark.parametrize("target", ["source_attestation", "child_lineage"])
@pytest.mark.parametrize("damage", ["missing", "corrupt"])
@pytest.mark.parametrize("moment", ["before_final_count", "after_final_count"])
def test_r3_final_count_and_accept_reresolve_the_source_attestation(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    damage: str,
    moment: str,
    target: str,
) -> None:
    """S3 plus R2-O2 and I3: every success path re-resolves the bound proof.

    Losing the decision-bound SOURCE attestation or the child lineage refuses the final
    count, the coordinator ACCEPT and a direct durable COMPLETED transition alike.
    """

    composition, fixture, calls = _composition(tmp_path, project_root, monkeypatch)
    store = composition.runtime.store
    coordinator = composition.runtime._candidates
    try:
        paused = _paused_child(composition, fixture)
        valid = _final_count(composition, paused.job_id, _total=_total(fixture.proposal))
        if moment == "after_final_count":
            record_placement_final_count(
                composition, valid, evaluated_at=datetime.now(UTC), reviewer_id="human-operator"
            )
        source = _bound_evidence(composition, fixture, target)
        _damage(store.artifact_path(source.artifact_id), damage)
        if moment == "before_final_count":
            with pytest.raises(OperatorReviewError):
                record_placement_final_count(
                    composition,
                    valid,
                    evaluated_at=datetime.now(UTC),
                    reviewer_id="human-operator",
                )
            assert not [
                item
                for item in store.artifacts_for_job(paused.job_id)
                if item.kind is CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION
            ]
        current = store.get_job(paused.job_id)
        assert current is not None
        with pytest.raises(CandidateCoordinatorError, match=PLACEMENT_FINAL_COUNT_REQUIRED):
            coordinator.review_candidate(
                paused.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=current.etag
            )
        # I3 (Sol R2-F3): the durable store refuses the success transition itself.
        with pytest.raises(CorrectionJobConflictError, match="bound SOURCE attestation"):
            store.transition(
                paused.job_id,
                CorrectionJobState.COMPLETED,
                expected_etag=current.etag,
                reason_code="candidate_accepted_by_review",
            )
        unchanged = store.get_job(paused.job_id)
        assert unchanged is not None and unchanged.etag == current.etag
        assert unchanged.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        assert len(calls) == 1
    finally:
        asyncio.run(composition.runtime.close())


@pytest.mark.parametrize(
    "stop",
    [CorrectionJobState.CANCELLED, CorrectionJobState.TIMED_OUT, CorrectionJobState.NEEDS_REVIEW],
)
def test_r3_stopping_a_child_with_lost_proof_stays_possible(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, stop: CorrectionJobState
) -> None:
    """I3 keeps stopping states exempt: lost proof never traps a child in review."""

    composition, fixture, _ = _composition(tmp_path, project_root, monkeypatch)
    store = composition.runtime.store
    try:
        paused = _paused_child(composition, fixture)
        record_placement_final_count(
            composition,
            _final_count(composition, paused.job_id, _total=_total(fixture.proposal)),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        for target in ("source_attestation", "child_lineage"):
            lost = _bound_evidence(composition, fixture, target)
            _damage(store.artifact_path(lost.artifact_id), "missing")
        current = store.get_job(paused.job_id)
        assert current is not None
        stopped = store.transition(
            paused.job_id, stop, expected_etag=current.etag, reason_code="placement_proof_lost"
        )
        assert stopped.state is stop
    finally:
        asyncio.run(composition.runtime.close())


def test_r3_accept_rechecks_the_displayed_image_after_the_final_count(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S5 (mutant MA): ACCEPT revalidates the stored count against the displayed bytes."""

    composition, fixture, _ = _composition(tmp_path, project_root, monkeypatch)
    store = composition.runtime.store
    coordinator = composition.runtime._candidates
    try:
        paused = _paused_child(composition, fixture)
        record_placement_final_count(
            composition,
            _final_count(composition, paused.job_id, _total=_total(fixture.proposal)),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        (candidate,) = [
            item
            for item in store.candidates_for_job(paused.job_id)
            if item.ordinal == paused.candidate_index
        ]
        displayed_id, _ = displayed_candidate_artifact(store, candidate)
        store.artifact_path(displayed_id).write_bytes(b"another displayed image")
        current = store.get_job(paused.job_id)
        assert current is not None
        with pytest.raises(CandidateCoordinatorError, match=PLACEMENT_FINAL_COUNT_REQUIRED):
            coordinator.review_candidate(
                paused.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=current.etag
            )
    finally:
        asyncio.run(composition.runtime.close())


def test_r3_reviewed_plan_lineage_requires_the_bound_attestation(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S5 (mutant MB): the reviewed-plan lineage check resolves the bound attestation."""

    from image_correction.correction_review_operator import _verify_placement_lineage
    from image_correction.reviewed_plan_lineage import decode_lineage

    composition, fixture, _ = _composition(tmp_path, project_root, monkeypatch)
    store = composition.runtime.store
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert result.child_job_id is not None
        (record,) = [
            item
            for item in store.artifacts_for_job(result.child_job_id)
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]
        lineage = decode_lineage(store.read_artifact(record.artifact_id))
        _verify_placement_lineage(composition, lineage, evaluated_at=datetime.now(UTC))
        listed = store.artifacts_for_job
        monkeypatch.setattr(
            store,
            "artifacts_for_job",
            lambda job_id: [
                item
                for item in listed(job_id)
                if item.kind is not CorrectionArtifactKind.PLACEMENT_ATTESTATION
            ],
        )
        with pytest.raises((OperatorReviewError, ValueError)):
            _verify_placement_lineage(composition, lineage, evaluated_at=datetime.now(UTC))
    finally:
        asyncio.run(composition.runtime.close())


def test_r3_reviewed_plan_lineage_parent_receipt_is_the_stored_receipt(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 555: a lineage whose parent receipt differs from the stored one is refused."""

    from image_correction.correction_review_operator import _verify_placement_lineage
    from image_correction.reviewed_plan_lineage import decode_lineage

    composition, fixture, _ = _composition(tmp_path, project_root, monkeypatch)
    store = composition.runtime.store
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert result.child_job_id is not None
        (record,) = [
            item
            for item in store.artifacts_for_job(result.child_job_id)
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]
        lineage = decode_lineage(store.read_artifact(record.artifact_id))
        _verify_placement_lineage(composition, lineage, evaluated_at=datetime.now(UTC))
        receipt = lineage.parent.qwen_receipt
        assert receipt is not None
        # A receipt that names another source, built without the model's own validation.
        altered = receipt.model_copy(update={"source_sha256": "f" * 64})
        forged = lineage.model_copy(
            update={"parent": lineage.parent.model_copy(update={"qwen_receipt": altered})}
        )
        with pytest.raises(OperatorReviewError, match="differs from immutable acceptance"):
            _verify_placement_lineage(composition, forged, evaluated_at=datetime.now(UTC))
    finally:
        asyncio.run(composition.runtime.close())


# R3 attempt 2, S7: the final-count review page and its CLI.
def test_r3_final_count_review_page_binds_identities_and_scope(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from argparse import Namespace

    from image_correction.reviewed_placement import (
        placement_final_count_review_html,
        placement_final_count_template,
    )

    composition, fixture, _ = _composition(tmp_path / "fixture", project_root, monkeypatch, "C05")
    store = composition.runtime.store
    try:
        paused = _paused_child(composition, fixture)
        (candidate,) = [
            item
            for item in store.candidates_for_job(paused.job_id)
            if item.ordinal == paused.candidate_index
        ]
        template = placement_final_count_template(store, candidate)
        # The fail-closed template binds every identity and is refused unchanged.
        with pytest.raises(OperatorReviewError):
            record_placement_final_count(
                composition,
                json.dumps(template).encode(),
                evaluated_at=datetime.now(UTC),
                reviewer_id="human-operator",
            )
        expected = json.loads(_final_count(composition, paused.job_id))
        for key in (
            "child_job_id",
            "proposal_id",
            "proposal_sha256",
            "candidate_ordinal",
            "candidate_result_sha256",
            "displayed_artifact_id",
            "displayed_sha256",
            "count_policy",
        ):
            assert template[key] == expected[key], key
        page = placement_final_count_review_html(store, candidate).decode()
        assert "Count scope" in page and "0 to 1000" in page
        assert template["displayed_sha256"] in page and "data:image/" in page
        edits = cast(list[dict[str, list[str]]], fixture.proposal.plan_payload["edits"])
        targets = {item for edit in edits for item in edit["requirement_ids"]}
        named = [
            clause
            for clause in placement_clause_checklist(fixture.proposal)
            if targets & set(clause.requirement_ids)
        ]
        assert named and "Clauses that name the counted target" in page
        for clause in named:
            assert clause.locator in page
        # The CLI writes the page create-only under runs/ and refuses a non-paused child.
        assert isinstance(composition.resolved, ResolvedRuntimeSettings)
        isolated = tmp_path / "cli-project"
        (isolated / "runs").mkdir(parents=True)
        resolved = replace(composition.resolved, project_paths=ProjectPaths(isolated))
        monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: resolved)
        monkeypatch.setattr(cli, "_require_project_environment", lambda _: None)
        monkeypatch.setattr(
            "image_correction.correction_runtime.correction_store_from_runtime", lambda _: store
        )
        arguments = Namespace(
            project_root=isolated,
            config="cpu-config",
            child_job_id=paused.job_id,
            output=Path("runs/final-count.html"),
        )
        assert cli._correction_placement_final_count_show(arguments) == 0
        output = json.loads(capsys.readouterr().out)
        assert output["status"] == "display_written"
        assert (isolated / "runs/final-count.html").read_bytes().decode() == page
        assert cli._correction_placement_final_count_show(arguments) == 2
        capsys.readouterr()
        arguments.child_job_id = fixture.proposal.parent_job_id
        arguments.output = Path("runs/other.html")
        assert cli._correction_placement_final_count_show(arguments) == 2
    finally:
        asyncio.run(composition.runtime.close())


def test_r3_cli_parser_exposes_the_final_count_display() -> None:
    arguments = cli._build_parser().parse_args(
        [
            "correction-placement-final-count-show",
            "--child-job-id",
            "child-1",
            "--output",
            "runs/final.html",
        ]
    )
    assert arguments.child_job_id == "child-1"
    assert arguments.output == Path("runs/final.html")


# R3 attempt 2, S8: without a semantic guard the placement call is never spent.
def test_r3_absent_guard_spends_no_placement_call(project_tmp: Path) -> None:
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from tests.unit.test_requirement_runtime import (
        _resolved,
        _unused_async_qwen_context,
        _unused_qwen_context,
    )

    resolved = _resolved(project_tmp)
    assert resolved.settings.placement_planning is not None
    unguarded = replace(
        resolved,
        settings=resolved.settings.model_copy(update={"placement_semantic_guard": None}),
    )
    runtime = requirement_audit_runtime_from_settings(
        unguarded,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )
    try:
        assert runtime.auditor._placement is None
    finally:
        runtime.close()
    # The same review_required addition stops as not configured, with no call.
    service = _sentinel_service(cast(Any, None))
    policy = c2.approved().model_copy(update={"placement_approval": "review_required"})
    outcome, _, evidence = service._place_missing_objects(
        cast(Any, _NoClient()),
        cast(Any, SimpleNamespace(request=SimpleNamespace(policy=policy))),
        ledger=c2.cat_ledger(),
        verdicts=c2.cat_case()[1],
        proposals=c2.cat_case()[2],
        responses=[],
        prompt=cast(Any, None),
        started=time.monotonic(),
        extra_call_budget=1,
    )
    assert evidence is None and not outcome.accepted()
    assert set(outcome.failures.values()) == {PlacementCode.NOT_CONFIGURED}
