"""R3-A3 per-route allocation (D14), material integrity (I5) and result gating (D10).

Bundles are real R3-A2 bundles over labelled in-memory records; plans and editor
capabilities are structural doubles; the identity judge is a ``ScriptedJudge`` double.
Keyword outcomes are built directly: allocation reads only the recorded outcomes, and
the decisions that produce them are tested on real plans in
``test_auto_reference_synthesis.py``. No network, model, GPU or store is used.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlan, EditOperationKind
from image_correction.auto_reference_audit import JudgementRun, JudgeReply
from image_correction.auto_reference_evidence import (
    CAP_REASON_IDENTITY,
    AutoKeywordOutcome,
    AutoReferenceEvidence,
    AutoReferenceRecord,
    DecisionReason,
    KeywordDecision,
    ReferenceConsistency,
    cap_reasons_for,
)
from image_correction.auto_reference_keywords import KeywordCandidate
from image_correction.auto_references import (
    AutoReferenceIntegrityError,
    AutoReferenceMaterial,
    PreparedAutoReferences,
    aggregate_reference_audit,
    allocate_references,
    audit_items,
    editor_entries,
    editor_reference_image_id,
    finalize_result,
)
from image_correction.concept_selection_schema import POOL_EMPTY, POOL_UNAVAILABLE
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobStore
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineResult,
    PipelineStatus,
)
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    ImageRole,
    RawCandidateProvenance,
)
from image_correction.generation_correction import automatic_cap_reasons
from image_correction.references import RightsDecision
from image_correction.technical_verifier import TechnicalOutcome
from tests.unit.auto_reference_doubles import (
    NOW,
    BuiltBundle,
    Ref,
    ScriptedJudge,
    blob_references,
    build_bundle,
    capabilities_double,
    plan_double,
    png,
)
from tests.unit.test_correction_pipeline import (
    editor_result,
    image_payload,
    pipeline_input,
    technical_report,
    visual_report,
)

ATTRIBUTE = EditOperationKind.ATTRIBUTE
REPLACE = EditOperationKind.REPLACE
ENTITIES = {"req-hat": "hat", "req-cat": "cat", "req-dog": "dog", "req-neg": "scarf"}


def test_every_distinct_verifier_and_editor_image_is_audited_t2() -> None:
    built = build_bundle(
        [
            (
                "req-hat",
                "red hat",
                [
                    Ref("hat-verifier", raw=0.95, editor=RightsDecision.DENIED),
                    Ref("hat-editor", raw=0.9),
                ],
            )
        ]
    )
    keyword = KeywordCandidate("K1", "req-hat", "red hat", "request", ("red",))
    items, missing, owners = audit_items(built.bundle, built.blobs, [(keyword, "req-hat")])
    assert not missing
    assert dict(owners) == {"K1": "K1", "K1_reference_2": "K1"}
    assert {item.reference.sha256 for item in items} == set(built.blobs)
    assert all(item.stated_attributes == ("red",) for item in items)
    assert len({item.reference.image_id for item in items}) == 2


@pytest.mark.parametrize(
    ("verdicts", "agreements", "expected"),
    [
        (("matches", "matches"), ("consistent", "consistent"), ("matches", "consistent")),
        (("matches", "mismatch"), ("consistent", "consistent"), ("mismatch", "consistent")),
        (("absent", "absent"), ("consistent", "consistent"), ("absent", "consistent")),
        (("absent", "matches"), ("consistent", "consistent"), ("unsupported", "unknown")),
        (("mismatch", "absent"), ("consistent", "consistent"), ("unsupported", "unknown")),
        (("matches", "unsupported"), ("consistent", "consistent"), ("unsupported", "unknown")),
        (("matches", "matches"), ("consistent", "unknown"), ("unsupported", "unknown")),
        (("matches", "matches"), ("consistent", "contradicts"), ("matches", "contradicts")),
        (("matches", "unsupported"), ("contradicts", "unknown"), ("unsupported", "unknown")),
    ],
)
def test_per_image_audit_aggregation_fails_closed_t2(
    verdicts: tuple[str, str], agreements: tuple[str, str], expected: tuple[str, str]
) -> None:
    ids = ("K1", "K1_reference_2")
    run = JudgementRun(
        verdicts=dict(zip(ids, verdicts, strict=True)),
        consistency=dict(zip(ids, agreements, strict=True)),
        template_sha256="a" * 64,
        replies=(),
    )
    assert aggregate_reference_audit(run, dict.fromkeys(ids, "K1"))["K1"] == expected


@given(st.integers(min_value=2, max_value=16))
def test_missing_extra_judgement_never_qualifies_keyword_property(count: int) -> None:
    owners = {f"K1_reference_{index}": "K1" for index in range(count)}
    judged = list(owners)[:-1]
    run = JudgementRun(
        verdicts=dict.fromkeys(judged, "matches"),
        consistency=dict.fromkeys(judged, "consistent"),
        template_sha256="a" * 64,
        replies=(),
    )
    assert aggregate_reference_audit(run, owners)["K1"] == ("unsupported", "unknown")


def _bundle() -> BuiltBundle:
    return build_bundle(
        [
            ("req-hat", "red hat", [Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)]),
            ("req-cat", "cat", [Ref("cat-1", raw=0.85)]),
            ("req-dog", "dog", [Ref("dog-1", raw=0.2)]),
            ("req-neg", "scarf", [Ref("neg-1", raw=0.9, editor=RightsDecision.DENIED)]),
        ]
    )


BUILT = _bundle()
QUERIES = {"req-hat": "red hat", "req-cat": "cat", "req-dog": "dog", "req-neg": "scarf"}


def _outcome(
    keyword_id: str,
    requirement_id: str,
    *,
    edit_ids: tuple[str, ...] = (),
    decision: str = "reference_edit",
    reason: str = "covered_edit",
    resolution: str = "matched",
    verdict: str = "mismatch",
    built: BuiltBundle | None = BUILT,
) -> AutoKeywordOutcome:
    """One recorded keyword outcome (validated by the evidence model itself)."""

    queries = (
        QUERIES
        if built is None
        else {item.requirement_id: item.query_text for item in built.bundle.keywords}
    )
    consistency = (
        "not_audited"
        if verdict == "not_audited"
        else "consistent"
        if decision == "reference_edit" or reason == "audit_matches"
        else "unknown"
    )
    return AutoKeywordOutcome(
        keyword_id=keyword_id,
        requirement_id=requirement_id,
        query=queries.get(requirement_id, requirement_id),
        resolution=resolution,  # type: ignore[arg-type]
        audit_verdict=verdict,  # type: ignore[arg-type]
        reference_consistency=consistency,  # type: ignore[arg-type]
        decision=decision,  # type: ignore[arg-type]
        decision_reason=reason,  # type: ignore[arg-type]
        edit_ids=edit_ids,
    )


def _evidence(
    outcomes: Sequence[AutoKeywordOutcome],
    *,
    built: BuiltBundle | None = BUILT,
    trigger: str = "on_vlm_mismatch",
    failure: str | None = None,
) -> AutoReferenceEvidence:
    bundle = None if built is None else built.bundle
    return AutoReferenceEvidence(
        schema_version="auto-reference-evidence-v1",
        trigger=trigger,  # type: ignore[arg-type]
        ledger_sha256=BUILT.bundle.ledger_sha256 if bundle is None else bundle.ledger_sha256,
        destination="local",
        bundle_id=None if bundle is None else bundle.bundle_id,
        bundle_sha256=None if bundle is None else bundle.bundle_sha256,
        threshold_set_digest=None if bundle is None else bundle.threshold_set_digest,
        request_sha256=None if bundle is None else bundle.request_sha256,
        keywords=tuple(outcomes),
        excluded=(),
        retrieval_failure=failure,
        audit_calls=0,
        cap_reasons=cap_reasons_for(tuple(outcomes), retrieval_failure=failure),
    )


def _material(
    evidence: AutoReferenceEvidence, built: BuiltBundle | None = BUILT
) -> AutoReferenceMaterial:
    if built is None:
        return AutoReferenceMaterial(evidence=evidence, bundle=None)
    return AutoReferenceMaterial(
        evidence=evidence, bundle=built.bundle, blobs=blob_references(built)
    )


def _allocate(
    material: AutoReferenceMaterial, plan: AuditPlan, **kwargs: Any
) -> PreparedAutoReferences:
    from tests.support.store_transfer import fixture_store_policy

    values: dict[str, Any] = {
        "service_id": "route-local",
        "capabilities": capabilities_double(4),
        "policy": CorrectionPolicy(max_reference_images=8),
        "total_reference_limit": 8,
        "per_keyword_max_references": 2,
        "cloud_route": False,
        "horizon": NOW,
        "transfer_reader_policy": fixture_store_policy(),
    }
    values.update(kwargs)
    return allocate_references(material, plan, **values)


def test_only_a_positive_editor_input_entry_reaches_an_editor() -> None:
    # A denied editor right or an unmatched keyword leaves no editor entry, so the
    # keyword can never become a reference edit (decision D9).
    assert editor_entries(BUILT.bundle, "req-hat")
    assert editor_entries(BUILT.bundle, "req-cat")
    assert editor_entries(BUILT.bundle, "req-neg") == ()
    assert editor_entries(BUILT.bundle, "req-dog") == ()
    assert editor_entries(BUILT.bundle, "req-unknown") == ()


def test_stored_edit_catalogue_failure_cannot_reopen_without_its_cap(tmp_path: Path) -> None:
    plan, _ = _edited()
    built = build_bundle([("req-hat", "red hat", [])])
    outcome = _outcome(
        "K1",
        "req-hat",
        decision="no_reference",
        reason="no_match_above_threshold",
        resolution="no_match_above_threshold",
        verdict="not_audited",
        built=built,
    )
    base = _evidence((outcome,), built=built)
    prepared = _allocate(_material(base, built), plan)

    def stored_payload(code: str, caps: tuple[str, ...]) -> dict[str, Any]:
        evidence = AutoReferenceEvidence.model_validate(
            base.model_dump()
            | {
                "catalogue_selection": {"req-hat": code},
                "catalogue_references": (),
                "cap_reasons": caps,
            }
        )
        return AutoReferenceRecord(
            schema_version="auto-reference-record-v1",
            evidence=evidence,
            overlay=prepared.overlay.model_copy(update={"evidence_sha256": evidence.sha256}),
            identity_calls=0,
            identity=(),
            cap_reasons=caps,
        ).model_dump(mode="json")

    path = tmp_path / "auto-reference-record.json"
    historical = stored_payload(POOL_EMPTY, ())
    path.write_text(json.dumps(historical), encoding="utf-8")
    assert AutoReferenceRecord.model_validate_json(path.read_bytes()).cap_reasons == ()

    historical["evidence"]["catalogue_selection"]["req-hat"] = POOL_UNAVAILABLE
    path.write_text(json.dumps(historical), encoding="utf-8")
    with pytest.raises(ValidationError, match="cap reasons must be exactly"):
        AutoReferenceRecord.model_validate_json(path.read_bytes())

    cap = ("auto_reference_retrieval_unavailable",)
    path.write_text(json.dumps(stored_payload(POOL_UNAVAILABLE, cap)), encoding="utf-8")
    assert AutoReferenceRecord.model_validate_json(path.read_bytes()).cap_reasons == cap


@pytest.mark.parametrize("missing", [False, True], ids=["empty-cap", "missing-cap"])
def test_stored_catalogue_cap_reader_refuses_failed_evidence(tmp_path: Path, missing: bool) -> None:
    built = build_bundle([("req-hat", "red hat", [])])
    outcome = _outcome(
        "K1",
        "req-hat",
        decision="no_reference",
        reason="no_match_above_threshold",
        resolution="no_match_above_threshold",
        verdict="not_audited",
        built=built,
    )
    evidence = _evidence((outcome,), built=built).model_dump(mode="json")
    evidence.update(catalogue_selection={"req-hat": POOL_UNAVAILABLE}, catalogue_references=[])
    path = tmp_path / "planning-evidence.json"
    artifacts = [
        SimpleNamespace(kind=CorrectionArtifactKind.PLANNING_EVIDENCE, artifact_id="planning")
    ]
    store = cast(CorrectionJobStore, SimpleNamespace(read_artifact=lambda _: path.read_bytes()))
    cap = "auto_reference_retrieval_unavailable"
    path.write_text(
        json.dumps({"auto_references": evidence | {"cap_reasons": [cap]}}), encoding="utf-8"
    )
    assert automatic_cap_reasons(store, artifacts) == (cap,)

    if missing:
        evidence.pop("cap_reasons")
    path.write_text(json.dumps({"auto_references": evidence}), encoding="utf-8")
    assert automatic_cap_reasons(store, artifacts) == ("cap_record_unreadable",)


def test_evidence_rejects_incomplete_or_inconsistent_records() -> None:
    outcomes = (
        _outcome("K1", "req-hat", edit_ids=("edit-1",)),
        _outcome(
            "K2", "req-cat", decision="text_only", reason="audit_unsupported", verdict="unsupported"
        ),
    )
    evidence = _evidence(outcomes)
    assert evidence.cap_reasons == ("auto_reference_audit_unsupported",)
    payload = evidence.model_dump(mode="python")
    for update, message in (
        ({"cap_reasons": ()}, "cap reasons must be exactly"),
        ({"keywords": tuple(reversed(evidence.keywords))}, "K1..Kn"),
        ({"bundle_id": None}, "supplied together"),
        ({"retrieval_failure": "x"}, "cannot also record"),
        ({"audit_calls": 1}, "one response digest"),
        (
            {
                "bundle_id": None,
                "bundle_sha256": None,
                "threshold_set_digest": None,
                "request_sha256": None,
            },
            "needs a retrieved bundle",
        ),
    ):
        with pytest.raises(ValidationError, match=message):
            AutoReferenceEvidence.model_validate({**payload, **update})
    with pytest.raises(ValidationError, match="covering edit"):
        AutoKeywordOutcome(
            keyword_id="K1",
            requirement_id="req-hat",
            query="hat",
            resolution="no_match_above_threshold",
            audit_verdict="not_audited",
            decision="reference_edit",
            decision_reason="covered_edit",
            edit_ids=("edit-1",),
        )
    with pytest.raises(ValidationError, match="always text-only"):
        AutoKeywordOutcome(
            keyword_id="K1",
            requirement_id="req-hat",
            query="hat",
            resolution="retrieval_unavailable",
            audit_verdict="not_audited",
            decision="no_reference",
            decision_reason="audit_matches",
        )
    # T2: a reference edit or a matching audit needs a consistent reference, and a
    # contradicting reference is always dropped with its own reason.
    cases: tuple[tuple[ReferenceConsistency, KeywordDecision, DecisionReason, str], ...] = (
        ("unknown", "reference_edit", "covered_edit", "covering edit"),
        ("contradicts", "no_reference", "audit_matches", "consistent matches"),
        ("contradicts", "text_only", "audit_unsupported", "always dropped"),
        ("not_audited", "text_only", "audit_unsupported", "records its reference consistency"),
    )
    for consistency, decision, reason, message in cases:
        with pytest.raises(ValidationError, match=message):
            AutoKeywordOutcome(
                keyword_id="K1",
                requirement_id="req-hat",
                query="hat",
                resolution="matched",
                audit_verdict="matches" if reason == "audit_matches" else "mismatch",
                reference_consistency=consistency,
                decision=decision,
                decision_reason=reason,
                edit_ids=("edit-1",) if decision == "reference_edit" else (),
            )


# Allocation (decision D14) and the stored-material integrity check (I5).


_PlanEdits = Sequence[tuple[str, EditOperationKind, Sequence[str]]]


def _covered(
    plan_edits: _PlanEdits, requirement_ids: Sequence[str], built: BuiltBundle = BUILT
) -> tuple[AutoKeywordOutcome, ...]:
    """Mismatch keywords: a reference edit where an edit covers them, else edit_unplanned."""

    outcomes = []
    for index, requirement_id in enumerate(requirement_ids, start=1):
        edit_ids = tuple(edit for edit, _, ids in plan_edits if requirement_id in ids)
        outcomes.append(
            _outcome(f"K{index}", requirement_id, edit_ids=edit_ids, built=built)
            if edit_ids
            else _outcome(
                f"K{index}",
                requirement_id,
                decision="text_only",
                reason="edit_unplanned",
                built=built,
            )
        )
    return tuple(outcomes)


def _edited(plan_edits: _PlanEdits | None = None):  # type: ignore[no-untyped-def]
    edits = plan_edits or [("edit-hat", ATTRIBUTE, ["req-hat"]), ("edit-cat", REPLACE, ["req-cat"])]
    plan = plan_double(ENTITIES, edits)
    return plan, _evidence(_covered(edits, ["req-hat", "req-cat"]))


def _outcomes(prepared: PreparedAutoReferences) -> dict[str, str]:
    return {item.record_id: item.outcome for item in prepared.overlay.allocations}


def _catalogued(*dispositions: tuple[str, str, str]) -> AutoReferenceEvidence:
    """The edited evidence with a catalogue audit: (requirement, record, disposition) rows."""

    _, evidence = _edited()
    return AutoReferenceEvidence.model_validate(
        evidence.model_dump()
        | {
            "audit_calls": 1,
            "audit_response_sha256s": ("a" * 64,),
            "audit_template_sha256": "b" * 64,
            "catalogue_selection": dict.fromkeys(("req-hat", "req-cat"), POOL_EMPTY),
            "catalogue_references": tuple(
                {"requirement_id": req, "record_id": record, "disposition": disposition}
                for req, record, disposition in dispositions
            ),
        }
    )


def test_only_catalogue_verified_entries_reach_the_editor_request_refon() -> None:
    """refon: an unverified catalogue candidate is never an editor input of the correction."""

    # ``allocate_references`` reads exactly this pair: the evidence's verified set filters the
    # editor entries (auto_references.py allocate_references: ``kept=catalogue_kept``).
    evidence = _catalogued(
        ("req-hat", "hat-1", "verified_primary"),
        ("req-hat", "hat-2", "audit_conflict"),
        ("req-cat", "cat-1", "verified_primary"),
    )
    kept = evidence.catalogue_kept("req-hat")
    assert kept == frozenset({"hat-1"})
    sent = editor_entries(BUILT.bundle, "req-hat", kept=kept)
    assert [entry.record_id for entry, _ in sent] == ["hat-1"]
    # No verified candidate: no editor input at all (never the unverified frozen members).
    assert editor_entries(BUILT.bundle, "req-hat", kept=frozenset()) == ()
    # Without a catalogue audit (None) every non-reserve entry is a candidate: the frozen-bundle
    # path, whose members the generation verification kept (frozen_bundle_withheld otherwise).
    assert (
        evidence.model_copy(update={"catalogue_references": None}).catalogue_kept("req-hat") is None
    )
    assert [e.record_id for e, _ in editor_entries(BUILT.bundle, "req-hat")] == ["hat-1", "hat-2"]


def test_a_catalogue_audit_that_verified_nothing_is_not_a_reference_edit_refon() -> None:
    """The evidence model itself refuses a consistent keyword with no verified candidate."""

    with pytest.raises(ValidationError, match="catalogue decisions must bind"):
        _catalogued(("req-hat", "hat-1", "audit_conflict"), ("req-cat", "cat-1", "audit_conflict"))


def test_allocation_sends_tops_then_same_identity_extras_within_the_cap() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan)
    assert prepared.overlay.cap == 4 and prepared.overlay.route_max_reference_images == 4
    assert _outcomes(prepared) == {"hat-1": "sent", "cat-1": "sent", "hat-2": "sent"}
    assignments = {item.edit_id: item.reference_asset_ids for item in prepared.overlay.assignments}
    assert assignments == {
        "edit-hat": ("asset-hat-1", "asset-hat-2"),
        "edit-cat": ("asset-cat-1",),
    }
    assert set(prepared.images) == {"asset-hat-1", "asset-hat-2", "asset-cat-1"}
    for asset_id, image in prepared.images.items():
        assert image.image_id == editor_reference_image_id(asset_id)
        assert image.image.blob.sha256 in BUILT.blobs
    assert [binding.requirement_id for binding in prepared.bindings] == [
        "req-hat",
        "req-cat",
        "req-hat",
    ]
    targets = {item.keyword_id: item.requirement_id for item in prepared.overlay.identity_targets}
    assert targets == {"K1": "req-hat", "K2": "req-cat"}


def test_the_committed_profile_refuses_the_labelled_reader_stamp() -> None:
    # Decision 658 integration: reader-off drops stamped entries during allocation.
    from image_correction.config import load_runtime_settings
    from image_correction.requirement_runtime import configured_store_transfer_policy

    resolved = load_runtime_settings("configs/dev.yaml", Path(__file__).resolve().parents[2])
    expected = configured_store_transfer_policy(resolved, index=False)
    assert expected is None
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan, transfer_reader_policy=expected)
    assert _outcomes(prepared) == {
        "hat-1": "dropped_unsafe_transfer_text",
        "cat-1": "dropped_unsafe_transfer_text",
        "hat-2": "dropped_unsafe_transfer_text",
    }
    assert prepared.bindings == ()
    assert prepared.images == {}


def test_cap_keeps_the_best_keywords_and_records_every_drop() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan, total_reference_limit=1)
    # hat-1 (raw 0.9) outranks cat-1 (raw 0.85); hat-2 needs a free slot.
    assert _outcomes(prepared) == {
        "hat-1": "sent",
        "cat-1": "dropped_by_cap",
        "hat-2": "dropped_by_cap",
    }
    assert prepared.overlay.cap == 1
    prepared = _allocate(_material(evidence), plan, policy=CorrectionPolicy(max_reference_images=2))
    assert _outcomes(prepared) == {"hat-1": "sent", "cat-1": "sent", "hat-2": "dropped_by_cap"}
    prepared = _allocate(_material(evidence), plan, capabilities=capabilities_double(1))
    assert prepared.overlay.cap == 1 and _outcomes(prepared)["cat-1"] == "dropped_by_cap"


def test_user_reference_slots_come_off_the_route_cap_before_any_automatic_one() -> None:
    # E1c example C2: the user's references take their places first; the bundle gets the rest.
    plan, evidence = _edited()
    material = _material(evidence)
    prepared = _allocate(material, plan, reserved_slots=1)
    assert prepared.overlay.cap == 3
    assert _outcomes(prepared) == {"hat-1": "sent", "cat-1": "sent", "hat-2": "sent"}
    prepared = _allocate(material, plan, reserved_slots=3)
    assert prepared.overlay.cap == 1
    assert _outcomes(prepared) == {
        "hat-1": "sent",
        "cat-1": "dropped_by_cap",
        "hat-2": "dropped_by_cap",
    }
    # Slots past the cap leave none (never a negative cap) and drop the whole set by name.
    prepared = _allocate(material, plan, reserved_slots=9)
    assert prepared.overlay.cap == 0
    assert set(_outcomes(prepared).values()) == {"dropped_by_route_cap"}
    assert _allocate(material, plan).overlay.cap == 4


def test_per_keyword_limit_drops_extras() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan, per_keyword_max_references=1)
    assert _outcomes(prepared)["hat-2"] == "dropped_by_keyword_limit"


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"capabilities": capabilities_double(0)}, "dropped_by_route_cap"),
        ({"total_reference_limit": 0}, "dropped_by_route_cap"),
        ({"cloud_route": True}, "dropped_cloud_destination"),
        # The bundle ends at its age limit (frozen_at + max_age_seconds), not at an asset's rights.
        ({"horizon": BUILT.bundle.expires_at}, "dropped_bundle_ttl_insufficient"),
    ],
)
def test_whole_set_drops_run_text_only_and_record_every_reference(
    kwargs: dict[str, Any], reason: str
) -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan, **kwargs)
    assert set(_outcomes(prepared).values()) == {reason}
    assert len(prepared.overlay.allocations) == 3
    assert prepared.overlay.assignments == () and prepared.bindings == ()
    assert dict(prepared.images) == {}
    # The identity targets stay: a PASSED candidate is still judged (or capped).
    assert len(prepared.overlay.identity_targets) == 2


def test_rights_expiring_just_after_the_horizon_are_still_sent_con_02() -> None:
    plan, evidence = _edited()
    horizon = BUILT.bundle.expires_at - timedelta(seconds=1)
    assert set(_outcomes(_allocate(_material(evidence), plan, horizon=horizon)).values()) == {
        "sent"
    }


def test_ties_break_by_score_then_record_id_fail_07() -> None:
    built = build_bundle(
        [
            ("req-hat", "hat", [Ref("b-1", raw=0.8, seed=1)]),
            ("req-cat", "cat", [Ref("a-1", raw=0.8, seed=2)]),
        ]
    )
    edits: _PlanEdits = [("edit-hat", ATTRIBUTE, ["req-hat"]), ("edit-cat", ATTRIBUTE, ["req-cat"])]
    plan = plan_double(ENTITIES, edits)
    evidence = _evidence(_covered(edits, ["req-hat", "req-cat"], built), built=built)
    prepared = _allocate(_material(evidence, built), plan, total_reference_limit=1)
    assert _outcomes(prepared) == {"a-1": "sent", "b-1": "dropped_by_cap"}


@pytest.mark.parametrize(("second_subject", "shared"), [("hat", True), ("cap", False)])
def test_a_shared_reference_is_sent_once_and_only_for_one_subject(
    second_subject: str, shared: bool
) -> None:
    built = build_bundle(
        [
            ("req-hat", "hat", [Ref("shared", raw=0.9, seed=7)]),
            ("req-cat", "cat", [Ref("shared", raw=0.9, seed=7)]),
        ]
    )
    edits: _PlanEdits = [("edit-hat", ATTRIBUTE, ["req-hat"]), ("edit-cat", ATTRIBUTE, ["req-cat"])]
    plan = plan_double({"req-hat": "hat", "req-cat": second_subject}, edits)
    evidence = _evidence(_covered(edits, ["req-hat", "req-cat"], built), built=built)
    prepared = _allocate(_material(evidence, built), plan, total_reference_limit=1)
    allocations = {item.keyword_id: item.outcome for item in prepared.overlay.allocations}
    # Equal score and record id: the final tie-breaker is the requirement id (req-cat first).
    if shared:
        assert allocations == {"K1": "sent", "K2": "sent"}
        assert [item.requirement_id for item in prepared.bindings] == ["req-cat", "req-hat"]
        assert {item.edit_id for item in prepared.overlay.assignments} == {"edit-hat", "edit-cat"}
        assert list(prepared.images) == ["asset-shared"]
    else:
        assert allocations == {"K1": "dropped_binding_conflict", "K2": "sent"}
        assert [item.edit_id for item in prepared.overlay.assignments] == ["edit-cat"]


def test_extras_of_another_identity_never_join_a_keyword_neg_04() -> None:
    built = build_bundle(
        [
            (
                "req-hat",
                "hat",
                [
                    Ref("hat-a", raw=0.9, subjects=("entity-a",)),
                    Ref("hat-b", raw=0.8, subjects=("entity-b",)),
                ],
            )
        ]
    )
    edits: _PlanEdits = [("edit-hat", ATTRIBUTE, ["req-hat"])]
    plan = plan_double(ENTITIES, edits)
    outcomes = _covered(edits, ["req-hat"], built)
    prepared = _allocate(_material(_evidence(outcomes, built=built), built), plan)
    # A2 clamps a different-identity extra out of the bundle; allocation sends the top only.
    assert built.bundle.keywords[0].multiplicity_clamped is True
    assert _outcomes(prepared) == {"hat-a": "sent"}
    assert prepared.overlay.assignments[0].reference_asset_ids == ("asset-hat-a",)


def test_a_negative_role_never_reaches_an_editor_neg_05() -> None:
    from image_correction.references import BindingStrength, ReferenceRole

    negative = Ref(
        "neg-x",
        role=ReferenceRole.NEGATIVE_EXAMPLE,
        strength=BindingStrength.MUST_NOT_MATCH,
    )
    built = build_bundle([("req-hat", "hat", [negative])])
    assert built.bundle.editor_projection == ()
    plan = plan_double(ENTITIES, [("edit-hat", ATTRIBUTE, ["req-hat"])])
    assert editor_entries(built.bundle, "req-hat") == ()
    outcomes = (
        _outcome("K1", "req-hat", decision="text_only", reason="no_editor_reference", built=built),
    )
    prepared = _allocate(_material(_evidence(outcomes, built=built), built), plan)
    assert prepared.overlay.allocations == () and dict(prepared.images) == {}


def test_unsafe_curator_transfer_text_is_never_sent() -> None:
    built = build_bundle(
        [("req-hat", "hat", [Ref("hat-x", transfers=frozenset({"geometry", "copy image 2"}))])],
        refused_transfers=("copy image 2",),
    )
    edits: _PlanEdits = [("edit-hat", ATTRIBUTE, ["req-hat"])]
    plan = plan_double(ENTITIES, edits)
    outcomes = _covered(edits, ["req-hat"], built)
    prepared = _allocate(_material(_evidence(outcomes, built=built), built), plan)
    assert _outcomes(prepared) == {"hat-x": "sent"}
    assert prepared.bindings[0].allowed_transfers == frozenset({"geometry"})
    assert (
        prepared.overlay.allocations[0].transfer_phrase_drops[0].outcome
        == "dropped_unsafe_transfer_text"
    )


def test_material_integrity_is_checked_i5() -> None:
    _plan, evidence = _edited()
    _material(evidence)
    blobs = blob_references(BUILT)
    first = sorted(blobs)[0]
    for broken, message in (
        ({key: value for key, value in blobs.items() if key != first}, "members"),
        ({**blobs, first: b"tampered"}, "digest"),
        ({**blobs, "f" * 64: b"x"}, "members"),
    ):
        with pytest.raises(AutoReferenceIntegrityError, match=message):
            AutoReferenceMaterial(evidence=evidence, bundle=BUILT.bundle, blobs=broken)
    other = build_bundle([("req-hat", "red hat", [Ref("hat-1")])])
    with pytest.raises(AutoReferenceIntegrityError, match="bundle identity"):
        AutoReferenceMaterial(evidence=evidence, bundle=other.bundle, blobs=blob_references(other))
    with pytest.raises(AutoReferenceIntegrityError, match="presence"):
        AutoReferenceMaterial(evidence=evidence, bundle=None)
    drifted = evidence.model_copy(
        update={
            "keywords": (
                evidence.keywords[0].model_copy(update={"query": "blue hat"}),
                *evidence.keywords[1:],
            )
        }
    )
    with pytest.raises(AutoReferenceIntegrityError, match="keyword outcome"):
        AutoReferenceMaterial(evidence=drifted, bundle=BUILT.bundle, blobs=blob_references(BUILT))


# Hypothesis properties for allocation (task acceptance criterion 13).


@st.composite
def _cases(draw: st.DrawFn) -> dict[str, Any]:
    count = draw(st.integers(min_value=1, max_value=4))
    keywords = []
    for index in range(count):
        refs = [
            Ref(
                f"k{index}-r{position}",
                raw=draw(st.sampled_from((0.55, 0.6, 0.7, 0.8, 0.9))),
                lexical=draw(st.sampled_from((0.0, 0.5, 1.0))),
                seed=10 * index + position + 1,
                subjects=(f"entity-{index}",),
            )
            for position in range(draw(st.integers(min_value=1, max_value=3)))
        ]
        keywords.append((f"req-{index}", f"object {chr(97 + index)}", refs))
    return {
        "keywords": keywords,
        "verdicts": [
            draw(st.sampled_from(("mismatch", "matches", "absent"))) for _ in range(count)
        ],
        "route": draw(st.integers(min_value=0, max_value=4)),
        "total": draw(st.integers(min_value=0, max_value=5)),
        "per_keyword": draw(st.integers(min_value=1, max_value=3)),
        "cloud": draw(st.booleans()),
    }


def _property_setup(case: dict[str, Any]):  # type: ignore[no-untyped-def]
    built = build_bundle(case["keywords"], per_keyword=3)
    entities = {requirement_id: query for requirement_id, query, _ in case["keywords"]}
    plan = plan_double(
        entities,
        [(f"edit-{requirement_id}", ATTRIBUTE, [requirement_id]) for requirement_id in entities],
    )
    outcomes = []
    for index, ((requirement_id, _query, _), verdict) in enumerate(
        zip(case["keywords"], case["verdicts"], strict=True), start=1
    ):
        keyword_id = f"K{index}"
        if not editor_entries(built.bundle, requirement_id):
            outcome = _outcome(
                keyword_id,
                requirement_id,
                decision="text_only",
                reason="no_editor_reference",
                verdict=verdict,
                built=built,
            )
        elif verdict == "mismatch":
            # The ATTRIBUTE edit of each requirement covers a mismatch (D13).
            outcome = _outcome(
                keyword_id, requirement_id, edit_ids=(f"edit-{requirement_id}",), built=built
            )
        elif verdict == "matches":
            outcome = _outcome(
                keyword_id,
                requirement_id,
                decision="no_reference",
                reason="audit_matches",
                verdict=verdict,
                built=built,
            )
        else:
            outcome = _outcome(
                keyword_id,
                requirement_id,
                decision="text_only",
                reason="edit_unplanned",
                verdict=verdict,
                built=built,
            )
        outcomes.append(outcome)
    evidence = _evidence(outcomes, built=built)
    return built, plan, evidence


@settings(max_examples=60)
@given(case=_cases())
def test_allocation_invariants_property(case: dict[str, Any]) -> None:
    built, plan, evidence = _property_setup(case)
    kwargs = {
        "capabilities": capabilities_double(case["route"]),
        "total_reference_limit": case["total"],
        "per_keyword_max_references": case["per_keyword"],
        "cloud_route": case["cloud"],
    }
    prepared = _allocate(_material(evidence, built), plan, **kwargs)
    again = _allocate(_material(evidence, built), plan, **kwargs)
    # Determinism: the same frozen inputs always give the same allocation.
    assert again.overlay == prepared.overlay and list(again.images) == list(prepared.images)

    overlay = prepared.overlay
    edited = [item for item in evidence.keywords if item.decision == "reference_edit"]
    entries = sum(
        len(
            next(
                k for k in built.bundle.keywords if k.requirement_id == item.requirement_id
            ).entries
        )
        for item in edited
    )
    # Every editor entry of every reference-edit keyword has exactly one outcome.
    assert len(overlay.allocations) == entries
    sent = {item.reference_asset_id for item in overlay.allocations if item.outcome == "sent"}
    # Cap: never more references than min(policy, route, total).
    assert overlay.cap == min(8, case["route"], case["total"])
    assert len(sent) <= overlay.cap
    # No index for an unsent reference: only sent assets get bytes, bindings or edits.
    assert set(prepared.images) == sent
    assert {item.reference_asset_id for item in prepared.bindings} == sent
    assert {asset for item in overlay.assignments for asset in item.reference_asset_ids} == sent
    # At least one per kept keyword: the first ``cap`` keywords by top score get their top.
    if not case["cloud"] and overlay.cap > 0:
        tops = sorted(
            (-entry.scores.fusion, -entry.scores.raw_cosine, entry.record_id, item.keyword_id)
            for item in edited
            for entry in [
                next(
                    k for k in built.bundle.keywords if k.requirement_id == item.requirement_id
                ).entries[0]
            ]
        )
        kept = {keyword_id for *_, keyword_id in tops[: overlay.cap]}
        sent_tops = {
            item.keyword_id
            for item in overlay.allocations
            if item.outcome == "sent" and item.rank == 1
        }
        assert kept <= sent_tops
        per_keyword: dict[str, int] = {}
        for item in overlay.allocations:
            if item.outcome == "sent":
                per_keyword[item.keyword_id] = per_keyword.get(item.keyword_id, 0) + 1
        assert all(value <= case["per_keyword"] for value in per_keyword.values())
    else:
        assert sent == set()


# Result gating (decision D10; ATK-FAIL-01/04, ATK-ID-09).


def _passed(*, decodable: bool = True) -> CorrectionPipelineResult:
    """A PASSED result from the real one-round pipeline with injected verifier reports."""

    if decodable:
        data = png(99, 4, 3)
        sha = hashlib.sha256(data).hexdigest()
        editor = EditorResult(
            request_id="request-1",
            capability_id="capability-1",
            status=EditorResultStatus.COMPLETED,
            candidate=image_payload("candidate-1", ImageRole.CANDIDATE, data),
            provenance=RawCandidateProvenance(
                provenance_id="provenance-1",
                request_id="request-1",
                capability_id="capability-1",
                raw_candidate_image_id="candidate-1",
                raw_candidate_sha256=sha,
                raw_candidate_byte_count=len(data),
                raw_candidate_retained=True,
            ),
        )
        technical = technical_report().model_copy(update={"candidate_sha256": sha})
        visual = visual_report()
        visual = visual.model_copy(
            update={"provenance": visual.provenance.model_copy(update={"candidate_sha256": sha})}
        )
    else:
        # The shared fixture candidate is not an image, so it cannot be judged.
        editor, technical, visual = editor_result(), technical_report(), visual_report()
    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor,
        technical_verifier=lambda request, result, **_kwargs: technical,
        visual_verifier=lambda request, result, technical, **_kwargs: visual,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    return result


STORED: list[JudgeReply] = []


def _finalize(
    result: CorrectionPipelineResult, prepared: PreparedAutoReferences, judge: Any, **kwargs: Any
) -> CorrectionPipelineResult:
    values: dict[str, Any] = {
        "judge": judge,
        "max_identity_reference_images": 2,
        "max_extra_calls": 1,
        "owner_run_id": "job-1.auto-reference-identity",
        "remaining_seconds": lambda: 10.0,
        "record_replies": STORED.extend,
    }
    values.update(kwargs)
    return finalize_result(result, prepared, **values)


def test_a_confirmed_identity_keeps_the_pass_and_binds_the_record() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan)
    judge = ScriptedJudge(default="match")
    final = _finalize(_passed(), prepared, judge)
    assert final.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    record = final.auto_references
    assert record is not None and record.cap_reasons == () and record.identity_calls == 1
    assert {item.keyword_id: item.verdict for item in record.identity} == {
        "K1": "match",
        "K2": "match",
    }
    call = judge.calls[0]
    assert "same kind of item as the reference image" in call["system_text"]
    assert all(row["store_reference"] is True for row in call["payload"]["keywords"])
    assert [image.label for image in call["images"]] == [
        "CANDIDATE",
        "REFERENCE K1",
        "REFERENCE K2",
    ]
    assert record.model_dump(mode="json")["overlay"]["cap"] == 4
    assert AutoReferenceRecord.model_validate_json(record.model_dump_json()) == record


@pytest.mark.parametrize(
    ("dispatched", "scenario", "duties"),
    [
        ((), "edit", ()),
        (("asset-hat-1",), "edit", ("asset-hat-1",)),
        (("asset-hat-1", "asset-cat-1"), "edit", ("asset-hat-1", "asset-cat-1")),
        (("asset-hat-1", "asset-cat-1"), "post-verification", ()),
        (("asset-hat-1",), "missing-candidate", ()),
        (("asset-hat-1",), "matched-receipt", ("asset-hat-1",)),
        (("asset-hat-1",), "wrong-receipt", ()),
    ],
)
def test_licence_follows_candidate_editor_dispatch(
    dispatched: tuple[str, ...], scenario: str, duties: tuple[str, ...]
) -> None:
    from dataclasses import replace
    from uuid import uuid4

    from image_correction.auto_references import edit_reference_payload
    from image_correction.licence_provenance import LicenceEntry, licence_from_summary
    from image_correction.reference_dispatch import EditDispatch, EditDispatchBinding

    plan, evidence = _edited()
    allocated = _allocate(_material(evidence), plan)
    entries = (
        LicenceEntry(
            reference_asset_id="asset-hat-1",
            use="editor",
            uses=("editor",),
            license_id="CC-BY-4.0",
            rights_holder="Hat holder",
            attribution_duties=("attribution",),
            rights_policy_id="hat-rights",
            rights_version_id="hat-rights-v1",
            rights_payload_sha256="a" * 64,
        ),
        LicenceEntry(
            reference_asset_id="asset-cat-1",
            use="editor",
            uses=("editor",),
            license_id="CC-BY-SA-4.0",
            rights_holder="Cat holder",
            attribution_duties=("attribution", "share_alike"),
            rights_policy_id="cat-rights",
            rights_version_id="cat-rights-v1",
            rights_payload_sha256="b" * 64,
        ),
    )
    prepared = replace(allocated, licence=entries)
    ids = tuple(map(editor_reference_image_id, dispatched))
    raw = _passed().model_copy(update={"dispatched_reference_ids": ids})
    if scenario == "missing-candidate":
        raw = raw.model_copy(
            update={
                "status": PipelineStatus.UNSUPPORTED,
                "editor_result": None,
                "technical_report": None,
                "visual_report": None,
                "final_decision": None,
            }
        )
    if scenario.endswith("-receipt"):
        item = next(item for item in prepared.overlay.allocations if item.record_id == "hat-1")
        requirement = next(
            row for row in prepared.evidence.keywords if row.requirement_id == item.requirement_id
        )
        binding = EditDispatchBinding(
            reference_id=ids[0],
            image_id=ids[0],
            requirement_ids=(requirement.ledger_id,),
            edit_ids=(),
            region_ids=(),
            store_record_id=item.record_id,
            blob_sha256=item.blob_id if scenario == "matched-receipt" else "0" * 64,
        )
        receipt = EditDispatch(job_id=raw.job_id, event_id=uuid4(), automatic=(binding,), user=())
        raw = raw.model_copy(update={"editor_dispatches": 1, "editor_receipts": (receipt,)})
    final = _finalize(
        raw,
        prepared,
        ScriptedJudge(default="match"),
        verification_only=scenario == "post-verification",
    )
    record = final.auto_references
    assert record is not None
    assert edit_reference_payload(record, ids)["sent"] == len(ids)
    expected = [entry.record() for entry in entries if entry.reference_asset_id in duties]
    assert licence_from_summary({"auto_references": record.model_dump(mode="json")}) == expected
    if scenario == "post-verification":
        produced = _finalize(raw, prepared, ScriptedJudge(default="match"))
        assert produced.auto_references is not None
        earlier = {"auto_references": produced.auto_references.model_dump(mode="json")}
        terminal = {"auto_references": record.model_dump(mode="json"), "multipass": [earlier]}
        expected_lineage = [
            entry.record() for entry in entries if entry.reference_asset_id in dispatched
        ]
        assert licence_from_summary(terminal) == expected_lineage


@pytest.mark.parametrize(
    ("judge", "kwargs"),
    [
        (ScriptedJudge(verdicts={"K1": "match", "K2": "mismatch"}), {}),
        (ScriptedJudge(verdicts={"K1": "match"}), {}),
        (ScriptedJudge(default="unknown"), {}),
        (ScriptedJudge(fail=True), {}),
        (None, {}),
        (ScriptedJudge(default="match"), {"remaining_seconds": lambda: 0.0}),
        (
            ScriptedJudge(default="match"),
            {"max_identity_reference_images": 1, "max_extra_calls": 0},
        ),
        # T2: a match against a reference that contradicts the keyword or a stated
        # attribute, or whose consistency is unknown, is not a confirmed identity.
        (ScriptedJudge(default="match", consistency={"K2": "contradicts"}), {}),
        (ScriptedJudge(default="match", default_consistency="unknown"), {}),
        # T9: a reply received before a failure is kept, and the call is unjudged.
        (ScriptedJudge(default="match", reply_error=True), {}),
    ],
)
def test_an_unconfirmed_identity_never_passes_fail_04_id_09(
    judge: Any, kwargs: dict[str, Any]
) -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan)
    final = _finalize(_passed(), prepared, judge, **kwargs)
    assert final.status is PipelineStatus.NEEDS_REVIEW
    assert final.reason_codes[0] == CAP_REASON_IDENTITY
    assert final.final_decision is not None
    assert final.final_decision.status.value == "needs_review"
    assert final.final_decision.reason_codes == final.reason_codes
    assert final.auto_references is not None
    assert final.auto_references.cap_reasons == (CAP_REASON_IDENTITY,)


def test_an_undecodable_candidate_or_an_unsent_reference_caps_the_pass() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan)
    final = _finalize(_passed(decodable=False), prepared, ScriptedJudge(default="match"))
    assert final.status is PipelineStatus.NEEDS_REVIEW
    route_cap_zero = _allocate(_material(evidence), plan, capabilities=capabilities_double(0))
    final = _finalize(_passed(), route_cap_zero, ScriptedJudge(default="match"))
    assert final.status is PipelineStatus.NEEDS_REVIEW
    assert final.reason_codes[0] == CAP_REASON_IDENTITY


def test_evidence_caps_turn_a_pass_into_review_fail_01() -> None:
    plan = plan_double(ENTITIES, [("edit-1", ATTRIBUTE, ["req-hat"])])
    outcomes = (
        _outcome(
            "K1",
            "req-hat",
            decision="text_only",
            reason="retrieval_unavailable",
            resolution="retrieval_unavailable",
            verdict="not_audited",
            built=None,
        ),
    )
    evidence = _evidence(outcomes, built=None, failure="knowledge_unavailable")
    prepared = _allocate(_material(evidence, None), plan)
    assert prepared.overlay.allocations == () and prepared.overlay.bundle_sha256 is None
    final = _finalize(_passed(), prepared, None)
    assert final.status is PipelineStatus.NEEDS_REVIEW
    assert final.reason_codes[0] == "auto_reference_retrieval_unavailable"
    with pytest.raises(ValidationError, match="gap cannot pass"):
        CorrectionPipelineResult(
            **{
                **{name: getattr(final, name) for name in CorrectionPipelineResult.model_fields},
                "status": PipelineStatus.PASSED_AUTOMATED_CHECKS,
            }
        )


def test_a_non_passing_result_keeps_its_status_and_gains_the_record() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan)
    failed = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda request, result, **_kwargs: technical_report(
            TechnicalOutcome.FAILED
        ),
        visual_verifier=lambda *_args, **_kwargs: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    judge = ScriptedJudge(default="match")
    final = _finalize(failed, prepared, judge)
    assert final.status is failed.status and final.reason_codes == failed.reason_codes
    assert final.auto_references is not None and judge.calls == []


def test_the_record_rejects_foreign_overlays_and_unjudged_targets() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan)
    final = _finalize(_passed(), prepared, ScriptedJudge(default="match"))
    record = final.auto_references
    assert record is not None
    payload = record.model_dump(mode="python")
    _other_plan, other_evidence = _edited([("edit-hat", ATTRIBUTE, ["req-hat"])])
    with pytest.raises(ValidationError, match="another evidence"):
        AutoReferenceRecord.model_validate({**payload, "evidence": other_evidence})
    with pytest.raises(ValidationError, match="cover the evidence"):
        AutoReferenceRecord.model_validate({**payload, "identity": payload["identity"][:1]})


def test_every_received_identity_reply_is_stored_before_the_record_names_it_t9() -> None:
    plan, evidence = _edited()
    prepared = _allocate(_material(evidence), plan)
    stored: list[JudgeReply] = []
    final = _finalize(
        _passed(), prepared, ScriptedJudge(default="match"), record_replies=stored.extend
    )
    record = final.auto_references
    assert record is not None
    assert tuple(item.sha256 for item in stored) == record.identity_response_sha256s
    assert all(hashlib.sha256(item.content.encode()).hexdigest() == item.sha256 for item in stored)
    # A failed call that still received a reply is stored too, and caps the pass.
    stored.clear()
    final = _finalize(
        _passed(),
        prepared,
        ScriptedJudge(default="match", reply_error=True),
        record_replies=stored.extend,
    )
    assert final.status is PipelineStatus.NEEDS_REVIEW
    assert final.auto_references is not None
    assert len(stored) == 1
    assert final.auto_references.identity_response_sha256s == (stored[0].sha256,)

    # A storage failure propagates: no record may name a reply that was not stored.
    def refuse(_replies: tuple[JudgeReply, ...]) -> None:
        raise OSError("test-owned storage failure")

    with pytest.raises(OSError, match="storage failure"):
        _finalize(_passed(), prepared, ScriptedJudge(default="match"), record_replies=refuse)
    # No call, nothing to store.
    calls: list[object] = []
    _finalize(_passed(), prepared, None, record_replies=calls.append)
    assert calls == []


@pytest.fixture(autouse=True)
def labelled_identity_materializer(monkeypatch):
    """Pure finalization tests use a labelled byte double, not store authority evidence.

    Real accessor/registry behavior is covered in execution/one-door tests.
    """
    from image_correction import auto_references
    from image_correction.auto_reference_access import AutomaticReferenceImage

    inline_reference = auto_references.inline_reference

    def materialize(entry, data, *, keyword_id):
        if isinstance(data, AutomaticReferenceImage):
            data = BUILT.blobs[data.blob.sha256]
        return inline_reference(entry, data, keyword_id=keyword_id)

    monkeypatch.setattr(auto_references, "inline_reference", materialize)
