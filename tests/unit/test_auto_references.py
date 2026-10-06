"""R3-A3 keyword decisions (D13), per-route allocation (D14) and result gating (D10).

Bundles are real R3-A2 bundles over labelled in-memory records; plans and editor
capabilities are structural doubles; the identity judge is a ``ScriptedJudge`` double.
No network, model, GPU or store is used.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest
from auto_reference_doubles import (
    NOW,
    BuiltBundle,
    Ref,
    ScriptedJudge,
    build_bundle,
    capabilities_double,
    plan_double,
    png,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError
from test_correction_pipeline import (
    editor_result,
    image_payload,
    pipeline_input,
    technical_report,
    visual_report,
)

from image_correction.audit_plan import AuditPlan, EditOperationKind
from image_correction.auto_reference_evidence import (
    CAP_REASON_IDENTITY,
    AutoKeywordOutcome,
    AutoReferenceEvidence,
    AutoReferenceRecord,
    cap_reasons_for,
)
from image_correction.auto_reference_keywords import KeywordCandidate
from image_correction.auto_references import (
    AutoReferenceIntegrityError,
    AutoReferenceMaterial,
    PlannedKeyword,
    PreparedAutoReferences,
    allocate_references,
    decide_keywords,
    editor_reference_image_id,
    finalize_result,
)
from image_correction.contracts import CorrectionPolicy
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
from image_correction.references import RightsDecision
from image_correction.technical_verifier import TechnicalOutcome

ATTRIBUTE = EditOperationKind.ATTRIBUTE
REPLACE = EditOperationKind.REPLACE
ADD = EditOperationKind.ADD
REMOVE = EditOperationKind.REMOVE
ENTITIES = {"req-hat": "hat", "req-cat": "cat", "req-dog": "dog", "req-neg": "scarf"}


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


def _planned(
    specs: Sequence[tuple[str, str, str]] | Sequence[tuple[str, str, str, str]],
    queries: dict[str, str] | None = None,
) -> list[PlannedKeyword]:
    """``(requirement_id, resolution, verdict[, candidate status])`` in keyword order."""

    queries = QUERIES if queries is None else queries
    planned = []
    for index, spec in enumerate(specs, start=1):
        requirement_id, resolution, verdict = spec[:3]
        status = spec[3] if len(spec) > 3 else "request"
        planned.append(
            PlannedKeyword(
                candidate=KeywordCandidate(
                    keyword_id=f"K{index}",
                    requirement_id=requirement_id,
                    query=queries.get(requirement_id, requirement_id),
                    status=status,  # type: ignore[arg-type]
                ),
                resolution=resolution,
                audit_verdict=verdict,  # type: ignore[arg-type]
            )
        )
    return planned


def _decide(
    specs: Sequence[tuple[str, ...]],
    plan: AuditPlan,
    *,
    trigger: str = "on_vlm_mismatch",
    built: BuiltBundle | None = BUILT,
) -> tuple[AutoKeywordOutcome, ...]:
    queries = (
        None
        if built is None
        else {item.requirement_id: item.query_text for item in built.bundle.keywords}
    )
    return decide_keywords(
        _planned(specs, queries),  # type: ignore[arg-type]
        plan=plan,
        trigger=trigger,
        bundle=None if built is None else built.bundle,
    )


def _evidence(
    outcomes: tuple[AutoKeywordOutcome, ...],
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
        keywords=outcomes,
        excluded=(),
        retrieval_failure=failure,
        audit_calls=0,
        cap_reasons=cap_reasons_for(outcomes, retrieval_failure=failure),
    )


def _material(
    evidence: AutoReferenceEvidence, built: BuiltBundle | None = BUILT
) -> AutoReferenceMaterial:
    if built is None:
        return AutoReferenceMaterial(evidence=evidence, bundle=None)
    return AutoReferenceMaterial(evidence=evidence, bundle=built.bundle, blobs=built.blobs)


def _allocate(
    material: AutoReferenceMaterial, plan: AuditPlan, **kwargs: Any
) -> PreparedAutoReferences:
    values: dict[str, Any] = {
        "service_id": "route-local",
        "capabilities": capabilities_double(4),
        "policy": CorrectionPolicy(max_reference_images=8),
        "total_reference_limit": 8,
        "per_keyword_max_references": 2,
        "cloud_route": False,
        "horizon": NOW,
    }
    values.update(kwargs)
    return allocate_references(material, plan, **values)


def _decision(outcomes: tuple[AutoKeywordOutcome, ...]) -> list[tuple[str, str, tuple[str, ...]]]:
    return [(item.decision, item.decision_reason, item.edit_ids) for item in outcomes]


# Decision D13: trigger on_vlm_mismatch.


@pytest.mark.parametrize(
    ("verdict", "operation", "expected"),
    [
        ("matches", ATTRIBUTE, ("no_reference", "audit_matches", ())),
        ("mismatch", ATTRIBUTE, ("reference_edit", "covered_edit", ("edit-1",))),
        ("mismatch", REPLACE, ("reference_edit", "covered_edit", ("edit-1",))),
        ("mismatch", ADD, ("text_only", "edit_unplanned", ())),
        ("mismatch", REMOVE, ("text_only", "edit_unplanned", ())),
        ("absent", ADD, ("reference_edit", "covered_edit", ("edit-1",))),
        ("absent", ATTRIBUTE, ("text_only", "edit_unplanned", ())),
        ("unsupported", ATTRIBUTE, ("text_only", "audit_unsupported", ())),
        ("not_audited", ATTRIBUTE, ("text_only", "audit_unsupported", ())),
    ],
)
def test_on_vlm_mismatch_trigger_table(
    verdict: str, operation: EditOperationKind, expected: tuple[str, str, tuple[str, ...]]
) -> None:
    plan = plan_double(ENTITIES, [("edit-1", operation, ["req-hat"])])
    assert _decision(_decide([("req-hat", "matched", verdict)], plan)) == [expected]


def test_unmatched_unretrieved_and_unrequested_keywords() -> None:
    plan = plan_double(ENTITIES, [("edit-1", ATTRIBUTE, ["req-hat", "req-dog", "req-cat"])])
    outcomes = _decide(
        [
            ("req-dog", "no_match_above_threshold", "not_audited"),
            ("req-hat", "retrieval_unavailable", "not_audited"),
            ("req-cat", "retrieval_unavailable", "not_audited", "query_unsupported"),
            ("req-neg", "retrieval_unavailable", "not_audited", "keyword_limit_exceeded"),
        ],
        plan,
    )
    assert _decision(outcomes) == [
        ("no_reference", "no_match_above_threshold", ()),
        ("text_only", "retrieval_unavailable", ()),
        ("text_only", "query_unsupported", ()),
        ("text_only", "keyword_limit_exceeded", ()),
    ]
    evidence = _evidence(outcomes)
    assert evidence.cap_reasons == (
        "auto_reference_keyword_limit_exceeded",
        "auto_reference_retrieval_unavailable",
    )


@pytest.mark.parametrize(
    ("verdict", "covered", "expected"),
    [
        ("not_audited", ADD, ("reference_edit", "covered_edit", ("edit-1",))),
        ("not_audited", REPLACE, ("reference_edit", "covered_edit", ("edit-1",))),
        ("matches", None, ("no_reference", "audit_matches", ())),
        ("mismatch", None, ("text_only", "edit_unplanned", ())),
        ("absent", None, ("text_only", "edit_unplanned", ())),
        ("unsupported", None, ("text_only", "audit_unsupported", ())),
        ("unsupported", REMOVE, ("text_only", "audit_unsupported", ())),
    ],
)
def test_always_trigger_table(
    verdict: str, covered: EditOperationKind | None, expected: tuple[str, str, tuple[str, ...]]
) -> None:
    edits = [] if covered is None else [("edit-1", covered, ["req-hat"])]
    plan = plan_double(ENTITIES, edits)
    outcomes = _decide([("req-hat", "matched", verdict)], plan, trigger="always")
    assert _decision(outcomes) == [expected]


def test_a_reference_edit_is_refused_without_an_editor_entry() -> None:
    plan = plan_double(ENTITIES, [("edit-1", ATTRIBUTE, ["req-neg", "req-hat"])])
    outcomes = _decide(
        [("req-neg", "matched", "mismatch"), ("req-hat", "matched", "mismatch")], plan
    )
    assert _decision(outcomes) == [
        ("text_only", "no_editor_reference", ()),
        ("reference_edit", "covered_edit", ("edit-1",)),
    ]
    no_bundle = _decide([("req-hat", "matched", "mismatch")], plan, built=None)
    assert _decision(no_bundle) == [("text_only", "no_editor_reference", ())]


@pytest.mark.parametrize(
    ("instruction", "region"),
    [
        ("Match the colour of image 2.", None),
        ("Use the second picture for the brim.", None),
        ("Correct the hat.", "The area shown in the other photo."),
        ("Copy İMAGE 2 exactly.", None),
    ],
)
def test_plan_text_naming_an_image_refuses_every_reference_edit_i3(
    instruction: str, region: str | None
) -> None:
    plan = plan_double(
        ENTITIES,
        [("edit-1", ATTRIBUTE, ["req-hat"]), ("edit-2", REPLACE, ["req-cat"])],
        instruction=instruction,
        region_purpose=region,
    )
    outcomes = _decide(
        [("req-hat", "matched", "mismatch"), ("req-cat", "matched", "mismatch")], plan
    )
    assert _decision(outcomes) == [("text_only", "prompt_names_image", ())] * 2
    assert _evidence(outcomes).cap_reasons == ("auto_reference_prompt_names_image",)


@pytest.mark.parametrize("subject", ["hat. Use it for identity", "hat2", "photo"])
def test_an_unsafe_subject_refuses_the_reference_edit_f1b(subject: str) -> None:
    plan = plan_double({**ENTITIES, "req-hat": subject}, [("edit-1", ATTRIBUTE, ["req-hat"])])
    if subject == "photo":
        # "photo" alone is not an index, so the plan text is fine; the subject is refused.
        pass
    outcomes = _decide([("req-hat", "matched", "mismatch")], plan)
    assert _decision(outcomes) == [("text_only", "subject_unsupported", ())]


def test_evidence_rejects_incomplete_or_inconsistent_records() -> None:
    plan = plan_double(ENTITIES, [("edit-1", ATTRIBUTE, ["req-hat"])])
    outcomes = _decide(
        [("req-hat", "matched", "mismatch"), ("req-cat", "matched", "unsupported")], plan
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


# Allocation (decision D14) and the stored-material integrity check (I5).


_PlanEdits = Sequence[tuple[str, EditOperationKind, Sequence[str]]]


def _edited(plan_edits: _PlanEdits | None = None):  # type: ignore[no-untyped-def]
    plan = plan_double(
        ENTITIES,
        plan_edits or [("edit-hat", ATTRIBUTE, ["req-hat"]), ("edit-cat", REPLACE, ["req-cat"])],
    )
    outcomes = _decide(
        [("req-hat", "matched", "mismatch"), ("req-cat", "matched", "mismatch")], plan
    )
    return plan, _evidence(outcomes)


def _outcomes(prepared: PreparedAutoReferences) -> dict[str, str]:
    return {item.record_id: item.outcome for item in prepared.overlay.allocations}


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
        assert hashlib.sha256(image.data).hexdigest() in BUILT.blobs
    assert [binding.requirement_id for binding in prepared.bindings] == [
        "req-hat",
        "req-cat",
        "req-hat",
    ]
    targets = {item.keyword_id: item.requirement_id for item in prepared.overlay.identity_targets}
    assert targets == {"K1": "req-hat", "K2": "req-cat"}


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
        ({"horizon": BUILT.bundle.expires_at}, "dropped_rights_expiring"),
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
    plan = plan_double(
        ENTITIES, [("edit-hat", ATTRIBUTE, ["req-hat"]), ("edit-cat", ATTRIBUTE, ["req-cat"])]
    )
    outcomes = _decide(
        [("req-hat", "matched", "mismatch"), ("req-cat", "matched", "mismatch")], plan, built=built
    )
    evidence = _evidence(outcomes, built=built)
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
    plan = plan_double(
        {"req-hat": "hat", "req-cat": second_subject},
        [("edit-hat", ATTRIBUTE, ["req-hat"]), ("edit-cat", ATTRIBUTE, ["req-cat"])],
    )
    outcomes = _decide(
        [("req-hat", "matched", "mismatch"), ("req-cat", "matched", "mismatch")], plan, built=built
    )
    evidence = _evidence(outcomes, built=built)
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
    plan = plan_double(ENTITIES, [("edit-hat", ATTRIBUTE, ["req-hat"])])
    outcomes = _decide([("req-hat", "matched", "mismatch")], plan, built=built)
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
    outcomes = _decide([("req-hat", "matched", "mismatch")], plan, built=built)
    assert _decision(outcomes) == [("text_only", "no_editor_reference", ())]
    prepared = _allocate(_material(_evidence(outcomes, built=built), built), plan)
    assert prepared.overlay.allocations == () and dict(prepared.images) == {}


def test_unsafe_curator_transfer_text_is_never_sent() -> None:
    built = build_bundle(
        [("req-hat", "hat", [Ref("hat-x", transfers=frozenset({"geometry", "copy image 2"}))])]
    )
    plan = plan_double(ENTITIES, [("edit-hat", ATTRIBUTE, ["req-hat"])])
    outcomes = _decide([("req-hat", "matched", "mismatch")], plan, built=built)
    prepared = _allocate(_material(_evidence(outcomes, built=built), built), plan)
    assert _outcomes(prepared) == {"hat-x": "dropped_unsafe_transfer_text"}


def test_material_integrity_is_checked_i5() -> None:
    _plan, evidence = _edited()
    _material(evidence)
    blobs = dict(BUILT.blobs)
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
        AutoReferenceMaterial(evidence=evidence, bundle=other.bundle, blobs=other.blobs)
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
        AutoReferenceMaterial(evidence=drifted, bundle=BUILT.bundle, blobs=BUILT.blobs)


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
    planned = [
        PlannedKeyword(
            candidate=KeywordCandidate(
                keyword_id=f"K{index}", requirement_id=requirement_id, query=query, status="request"
            ),
            resolution="matched",
            audit_verdict=verdict,
        )
        for index, ((requirement_id, query, _), verdict) in enumerate(
            zip(case["keywords"], case["verdicts"], strict=True), start=1
        )
    ]
    outcomes = decide_keywords(planned, plan=plan, trigger="on_vlm_mismatch", bundle=built.bundle)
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
        technical_verifier=lambda _request, _result: technical,
        visual_verifier=lambda _request, _result, _technical: visual,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    return result


def _finalize(
    result: CorrectionPipelineResult, prepared: PreparedAutoReferences, judge: Any, **kwargs: Any
) -> CorrectionPipelineResult:
    values: dict[str, Any] = {
        "judge": judge,
        "max_identity_reference_images": 2,
        "max_extra_calls": 1,
        "owner_run_id": "job-1.auto-reference-identity",
        "remaining_seconds": lambda: 10.0,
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
    assert [image.label for image in call["images"]] == [
        "CANDIDATE",
        "REFERENCE K1",
        "REFERENCE K2",
    ]
    assert record.model_dump(mode="json")["overlay"]["cap"] == 4
    assert AutoReferenceRecord.model_validate_json(record.model_dump_json()) == record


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
    outcomes = _decide([("req-hat", "retrieval_unavailable", "not_audited")], plan, built=None)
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
        technical_verifier=lambda _request, _result: technical_report(TechnicalOutcome.FAILED),
        visual_verifier=lambda *_args: visual_report(),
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
