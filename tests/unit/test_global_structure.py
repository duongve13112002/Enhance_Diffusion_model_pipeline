"""G-03 CPU contract/property tests; accepting image judges are labelled doubles."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.result_gate import FinalResultDecision, FinalResultStatus, apply_result_gate
from image_correction.structural_verification import StructuralVerdict, evaluate_global_structure
from image_correction.verification_contracts import (
    PreservationStatus,
    StructuralComparison,
    StructuralObjectCount,
)


def comparison(**updates: Any) -> StructuralComparison:
    values: dict[str, Any] = {
        "schema_version": "global-structure-v1",
        "source_inventory_complete": True,
        "candidate_inventory_complete": True,
        "objects": [
            {
                "object_id": "person-1",
                "description": "Protected person",
                "source_count": 1,
                "candidate_count": 1,
            }
        ],
        "protected_identity": "passed",
        "layout": "passed",
        "inventory_evidence": "One person in each image; both inventories are exhaustive.",
        "identity_evidence": "The same person's identity is preserved.",
        "layout_evidence": "The person's position and scene relationships are unchanged.",
    }
    values.update(updates)
    return StructuralComparison.model_validate(values)


def structural_gate(evidence: StructuralComparison | None, **kwargs: Any) -> FinalResultDecision:
    from test_result_gate import gate, visual_report

    report = visual_report(**kwargs)
    report = report.model_copy(
        update={"payload": report.payload.model_copy(update={"structural_comparison": evidence})}
    )
    return apply_result_gate(gate(report, require_global_structure=True))


@pytest.mark.parametrize(
    "source,candidate,status,reason",
    [
        (1, 1, FinalResultStatus.PASSED_AUTOMATED_CHECKS, "all_automated_checks_passed"),
        (2, 1, FinalResultStatus.NOT_COMPLETED, "global_structure_object_lost"),
        (1, 2, FinalResultStatus.NOT_COMPLETED, "global_structure_object_added"),
    ],
)
def test_structure_counts_gate_and_bound_record(
    source: int, candidate: int, status: FinalResultStatus, reason: str
) -> None:
    evidence = comparison(
        objects=[
            {
                "object_id": "person-1",
                "description": "Protected person",
                "source_count": source,
                "candidate_count": candidate,
            }
        ]
    )
    result = structural_gate(evidence)
    assert result.status is status
    assert result.reason_codes == tuple(dict.fromkeys(("all_automated_checks_passed", reason)))
    record = result.structural_verification
    assert record is not None and record.comparison == evidence
    assert record.candidate_sha256 == result.candidate_retained_sha256
    from test_result_gate import technical_report

    assert record.source_sha256 == technical_report().source_sha256
    assert result.model_dump(mode="json")["structural_verification"]["comparison"]


@pytest.mark.parametrize(
    "source,candidate,status,reason",
    [
        (1, 1, FinalResultStatus.PASSED_AUTOMATED_CHECKS, None),
        (2, 1, FinalResultStatus.NOT_COMPLETED, "global_structure_object_lost"),
        (1, 2, FinalResultStatus.NOT_COMPLETED, "global_structure_object_added"),
    ],
)
def test_reported_change_is_never_ignored_when_structure_is_not_required(
    source: int, candidate: int, status: FinalResultStatus, reason: str | None
) -> None:
    from test_result_gate import gate, visual_report

    evidence = comparison(
        objects=[
            {
                "object_id": "person-1",
                "description": "Protected person",
                "source_count": source,
                "candidate_count": candidate,
            }
        ]
    )
    report = visual_report()
    report = report.model_copy(
        update={"payload": report.payload.model_copy(update={"structural_comparison": evidence})}
    )
    result = apply_result_gate(gate(report, require_global_structure=False))
    assert result.status is status
    assert (reason in result.reason_codes) if reason else result.structural_verification is None


def test_unrequired_unverified_structure_does_not_block_a_pass() -> None:
    from test_result_gate import gate, visual_report

    report = visual_report()
    report = report.model_copy(
        update={
            "payload": report.payload.model_copy(
                update={"structural_comparison": comparison(source_inventory_complete=False)}
            )
        }
    )
    result = apply_result_gate(gate(report, require_global_structure=False))
    assert result.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert result.structural_verification is None


def test_missing_evidence_needs_review_at_mode_free_gate() -> None:
    result = structural_gate(None)
    assert result.status is FinalResultStatus.NEEDS_REVIEW
    assert result.reason_codes == (
        "all_automated_checks_passed",
        "global_structure_evidence_missing",
    )
    assert result.structural_verification is not None
    assert result.structural_verification.verdict is StructuralVerdict.UNVERIFIED
    from test_result_gate import gate

    absent = apply_result_gate(gate(None, require_global_structure=True))
    assert absent.status is FinalResultStatus.NEEDS_REVIEW
    assert absent.structural_verification is not None


@pytest.mark.parametrize("field", ["source_inventory_complete", "candidate_inventory_complete"])
def test_incomplete_inventory_refuses_pass(field: str) -> None:
    result = structural_gate(comparison(**{field: False}))
    assert result.status is FinalResultStatus.NEEDS_REVIEW
    assert result.reason_codes == (
        "all_automated_checks_passed",
        "global_structure_inventory_incomplete",
    )


@pytest.mark.parametrize("field", ["protected_identity", "layout"])
@pytest.mark.parametrize("status", ["failed", "unverifiable"])
def test_identity_and_layout_each_require_affirmative_preservation(field: str, status: str) -> None:
    result = structural_gate(comparison(**{field: status}))
    assert result.status is (
        FinalResultStatus.NOT_COMPLETED if status == "failed" else FinalResultStatus.NEEDS_REVIEW
    )
    assert result.reason_codes == (
        "all_automated_checks_passed",
        f"global_structure_{field}_changed"
        if status == "failed"
        else f"global_structure_{field}_unverifiable",
    )


def test_sum_equal_replacement_cannot_hide_loss_and_addition() -> None:
    result = structural_gate(
        comparison(
            objects=[
                {
                    "object_id": "source-person",
                    "description": "Original person",
                    "source_count": 1,
                    "candidate_count": 0,
                },
                {
                    "object_id": "added-person",
                    "description": "Different person",
                    "source_count": 0,
                    "candidate_count": 1,
                },
            ]
        )
    )
    assert result.status is FinalResultStatus.NOT_COMPLETED
    assert result.reason_codes == ("all_automated_checks_passed", "global_structure_object_lost")


@pytest.mark.parametrize(
    "field",
    [
        "schema_version",
        "source_inventory_complete",
        "candidate_inventory_complete",
        "objects",
        "protected_identity",
        "layout",
        "inventory_evidence",
        "identity_evidence",
        "layout_evidence",
    ],
)
def test_each_structural_key_is_required(field: str) -> None:
    raw = comparison().model_dump(mode="json")
    del raw[field]
    with pytest.raises(ValidationError):
        StructuralComparison.model_validate(raw)


@pytest.mark.parametrize("bad", [True, -1, 1.0, "1", None])
def test_invalid_counts_refused(bad: object) -> None:
    row = comparison().objects[0].model_dump()
    row["source_count"] = bad
    with pytest.raises(ValidationError):
        StructuralObjectCount.model_validate(row)


@pytest.mark.parametrize("field", ["inventory_evidence", "identity_evidence", "layout_evidence"])
def test_blank_structural_evidence_refused(field: str) -> None:
    with pytest.raises(ValidationError):
        comparison(**{field: "  "})


def test_duplicates_and_empty_object_rows_refused() -> None:
    row = comparison().objects[0].model_dump()
    with pytest.raises(ValidationError, match="unique"):
        comparison(objects=[row, row])
    with pytest.raises(ValidationError):
        comparison(objects=[row | {"source_count": 0, "candidate_count": 0}])


def test_constructed_or_copied_malformed_evidence_cannot_pass() -> None:
    evidence = comparison()
    row = evidence.objects[0].model_copy(update={"source_count": True})
    invalid = evidence.model_copy(update={"objects": (row,)})
    assert evaluate_global_structure(invalid).verdict is StructuralVerdict.UNVERIFIED
    assert evaluate_global_structure(evidence.model_dump()).verdict is StructuralVerdict.UNVERIFIED
    assert structural_gate(invalid).status is FinalResultStatus.NEEDS_REVIEW


def test_hard_failures_and_configured_trust_are_preserved() -> None:
    assert (
        structural_gate(None, mandatory_status="violated").status is FinalResultStatus.NOT_COMPLETED
    )
    result = structural_gate(comparison(), same_model=True)
    assert result.status is FinalResultStatus.NEEDS_REVIEW
    assert result.reason_codes == (
        "visual_evidence_not_trusted",
        "global_structure_evidence_untrusted_or_misbound",
    )
    from test_result_gate import gate, visual_report

    report = visual_report()
    report = report.model_copy(
        update={
            "payload": report.payload.model_copy(update={"structural_comparison": comparison()}),
            "provenance": report.provenance.model_copy(update={"candidate_sha256": "f" * 64}),
        }
    )
    result = apply_result_gate(gate(report, require_global_structure=True))
    assert result.status is FinalResultStatus.FAILED
    assert result.structural_verification is not None
    assert result.structural_verification.verdict is StructuralVerdict.UNVERIFIED


@given(
    counts=st.lists(
        st.tuples(st.integers(0, 100), st.integers(0, 100)).filter(lambda pair: pair != (0, 0)),
        max_size=12,
    ),
    source_complete=st.booleans(),
    candidate_complete=st.booleans(),
    identity=st.sampled_from(list(PreservationStatus)),
    layout=st.sampled_from(list(PreservationStatus)),
)
def test_structural_decision_allowlist_property(
    counts: list[tuple[int, int]],
    source_complete: bool,
    candidate_complete: bool,
    identity: PreservationStatus,
    layout: PreservationStatus,
) -> None:
    evidence = comparison(
        objects=[
            {
                "object_id": f"object-{index}",
                "description": "Observed object",
                "source_count": source,
                "candidate_count": candidate,
            }
            for index, (source, candidate) in enumerate(counts)
        ],
        source_inventory_complete=source_complete,
        candidate_inventory_complete=candidate_complete,
        protected_identity=identity,
        layout=layout,
    )
    allowed = (
        bool(counts) and source_complete and candidate_complete and all(a == b for a, b in counts)
    )
    allowed = (
        allowed and identity is PreservationStatus.PASSED and layout is PreservationStatus.PASSED
    )
    assert (evaluate_global_structure(evidence).verdict is StructuralVerdict.UNCHANGED) is allowed


@given(count=st.integers(1, 100))
def test_each_allowlist_conjunct_is_independently_necessary(count: int) -> None:
    good = comparison(
        objects=[
            {
                "object_id": "object-1",
                "description": "Observed object",
                "source_count": count,
                "candidate_count": count,
            }
        ]
    )
    assert evaluate_global_structure(good).verdict is StructuralVerdict.UNCHANGED
    variants = [
        good.model_copy(update={key: False})
        for key in ("source_inventory_complete", "candidate_inventory_complete")
    ]
    variants.extend(
        good.model_copy(update={key: status})
        for key in ("protected_identity", "layout")
        for status in (PreservationStatus.FAILED, PreservationStatus.UNVERIFIABLE)
    )
    row = good.objects[0]
    variants.extend(
        good.model_copy(update={"objects": (row.model_copy(update={"candidate_count": value}),)})
        for value in (count - 1, count + 1)
    )
    assert all(
        evaluate_global_structure(item).verdict is not StructuralVerdict.UNCHANGED
        for item in variants
    )
    assert evaluate_global_structure(None).verdict is StructuralVerdict.UNVERIFIED


@pytest.mark.parametrize("protocol", ["observation_first_v1", "full_payload_v06"])
@pytest.mark.asyncio
async def test_both_verifier_protocols_capture_global_comparison(
    protocol: Literal["observation_first_v1", "full_payload_v06"],
) -> None:
    from test_visual_verifier import (
        RecordingTransport,
        valid_output,
        verification_request,
        verifier,
    )

    from image_correction.visual_verifier import VisualVerifierSettings

    request = verification_request().model_copy(
        update={"region_scope_summary": {"region-1": {"support_kind": "global"}}}
    )
    if protocol == "full_payload_v06":
        reply = valid_output() | {"structural_comparison": comparison().model_dump(mode="json")}
        response: object = reply
    else:
        reply = {
            "r0": {
                "requirement": request.requirements[0].text,
                "evidence": "Cap emblem visible.",
                "answer": "yes - clearly shown",
            },
            "p0": {
                "requirement": f"keep as in SOURCE: {request.preservation_goals[0].text}",
                "evidence": "Person and background unchanged.",
                "answer": "yes - still the same",
            },
            "other": {"evidence": "No damage.", "answer": "no other damage"},
            "structural_comparison": comparison().model_dump(mode="json"),
        }
        response = json.dumps(reply)
    transport = RecordingTransport(response)
    instance = verifier(
        transport,
        settings=VisualVerifierSettings(
            verifier_provider_id="local",
            timeout_seconds=90.0,
            independence_scope="trust_all",
            protocol=protocol,
            verifier_model_id="qwen-model",
            max_response_bytes=1048576,
            max_prompt_bytes=294912,
            max_images=66,
        ),
    )
    report = await instance.verify_live(request)
    assert report.payload.structural_comparison == comparison()
    assert len(transport.calls) == 1
    call = transport.calls[0]
    assert "structural_comparison" in call.response_schema["properties"]
    assert "source_count" in call.user_text and "candidate_count" in call.user_text
    assert "Inventory every visible object" in call.system_text
    assert [image.data for image in call.images[:2]] == [
        request.source.data,
        request.candidate.data,
    ]
    if protocol == "observation_first_v1":
        assert call.prompt_revision == "OBSERVATION_VERIFY_V03"
        assert report.provenance.prompt_revision == call.prompt_revision
    # Both parsers preserve absent evidence as unknown; neither invents a comparison.
    del reply["structural_comparison"]
    transport.response = json.dumps(reply) if protocol == "observation_first_v1" else reply
    assert (await instance.verify_live(request)).payload.structural_comparison is None


def test_completed_unverified_is_terminal_and_nonpass() -> None:
    from image_correction.correction_jobs import _ALLOWED_TRANSITIONS, CorrectionJobState

    assert CorrectionJobState.COMPLETED_UNVERIFIED.is_terminal
    assert (
        CorrectionJobState.COMPLETED_UNVERIFIED
        in _ALLOWED_TRANSITIONS[CorrectionJobState.CANDIDATE_RUNNING]
    )
    assert CorrectionJobState.COMPLETED_UNVERIFIED not in _ALLOWED_TRANSITIONS.get(
        CorrectionJobState.PLANNING, ()
    )
    assert not _ALLOWED_TRANSITIONS.get(CorrectionJobState.COMPLETED_UNVERIFIED)


@pytest.mark.parametrize("field", ["source_inventory_complete", "candidate_inventory_complete"])
@pytest.mark.parametrize("value", [1, "true", None])
def test_inventory_completeness_requires_explicit_boolean(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        comparison(**{field: value})


def test_structural_inventory_protocol_bound_refuses_overflow() -> None:
    from image_correction.verification_contracts import MAX_VERIFICATION_ITEMS

    rows = [
        {
            "object_id": f"object-{index}",
            "description": "Observed object",
            "source_count": 1,
            "candidate_count": 1,
        }
        for index in range(MAX_VERIFICATION_ITEMS + 1)
    ]
    with pytest.raises(ValidationError):
        comparison(objects=rows)


@pytest.mark.parametrize("field", ["protected_identity", "layout"])
@pytest.mark.parametrize("value", ["unknown", "Passed", "p\u0430ssed", True])
def test_structural_status_allowlist_refuses_lookalikes(field: str, value: object) -> None:
    # The third spelling contains a Cyrillic a: wire enums remain exact.
    with pytest.raises(ValidationError):
        comparison(**{field: value})


@pytest.mark.parametrize("revoked", [False, True])
def test_unverified_completion_retains_terminal_reference_guards(
    project_tmp: Path, revoked: bool
) -> None:
    from test_auto_reference_artifacts import populate
    from test_correction_jobs import store

    from image_correction.correction_jobs import CorrectionJobState

    job_store = store(project_tmp)
    job, _, _ = populate(job_store)
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.CANDIDATE_RUNNING,
    ):
        job = job_store.transition(job.job_id, state, expected_etag=job.etag)
    if revoked:
        job_store.purge_auto_reference_images(job.job_id, reason="rights_revoked")
    result = job_store.transition(
        job.job_id,
        CorrectionJobState.COMPLETED_UNVERIFIED,
        expected_etag=job.etag,
        reason_code="global_structure_evidence_missing",
    )
    assert result.state is (
        CorrectionJobState.FAILED if revoked else CorrectionJobState.COMPLETED_UNVERIFIED
    )
    assert result.reason_code == (
        "auto_reference_authority_revoked" if revoked else "global_structure_evidence_missing"
    )
    assert result.state.is_terminal
    assert job_store.auto_reference_purge_state(job.job_id) == "completed"
