"""Pure contract tests for the reviewed-fork lineage codec and its semantic rules."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.editor_contracts import MAX_BINDINGS
from image_correction.evaluation_replay import HISTORICAL_LUNA_MODEL_ID, PlannerEvidenceSource
from image_correction.reviewed_plan_lineage import (
    MAX_LINEAGE_BYTES,
    LineageChild,
    LineageParent,
    LineageReference,
    ReviewedPlanLineage,
    ReviewedPlanSource,
    decode_lineage,
    encode_lineage,
    lineage_sha256,
    require_aware,
)

PLAN = "3" * 64
SEMANTIC = "8" * 64
RECEIPT = QwenAuditExecutionReceipt(
    request_id="parent-1",
    source_sha256="1" * 64,
    original_prompt_sha256="2" * 64,
    plan_sha256=PLAN,
    model_id="qwen35-2b",
    response_stage="audit_plan",
    response_sha256="4" * 64,
    response_artifact_relative_path="runs/parent-1/vlm/response.json",
)


def _parent(*, failed: bool = False, **changes: Any) -> LineageParent:
    values: dict[str, Any] = {
        "job_id": "parent-1",
        "actor_id": "actor-1",
        "request_sha256": "5" * 64,
        "state": "needs_review" if failed else "awaiting_plan_review",
        "evidence_kind": "planning_evidence" if failed else "plan_review_bundle",
        "evidence_sha256": "6" * 64,
        "output_dir": "runs/parent-1",
        "ledger_id": "ledger-1",
        "ledger_sha256": "7" * 64,
        "plan_sha256": None if failed else PLAN,
        "semantic_content_sha256": None if failed else SEMANTIC,
        "qwen_model_id": "qwen35-2b",
        "qwen_receipt": None if failed else RECEIPT,
        "failure_codes": ("audit_execution_failed",) if failed else (),
    }
    values.update(changes)
    return LineageParent.model_validate(values)


def _child(**changes: Any) -> LineageChild:
    values: dict[str, Any] = {
        "job_id": "child-1",
        "actor_id": "actor-1",
        "request_sha256": "9" * 64,
        "policy_sha256": "a" * 64,
        "config_sha256": "b" * 64,
        "service_id": "sdxl-images-edit",
        "capability_id": "capability-1",
        "reference_bundle_sha256": None,
        "expires_at": None,
    }
    values.update(changes)
    return LineageChild.model_validate(values)


def _reference(**changes: Any) -> LineageReference:
    values: dict[str, Any] = {
        "reference_asset_id": "asset-w",
        "reference_version_id": "version-w",
        "reference_sha256": "c" * 64,
        "binding_ids": ("binding-w",),
        "requirement_ids": ("requirement-1",),
    }
    values.update(changes)
    return LineageReference.model_validate(values)


def _lineage(**changes: Any) -> ReviewedPlanLineage:
    values: dict[str, Any] = {
        "schema_version": "reviewed-plan-lineage-v1",
        "lineage_id": "lineage-1",
        "parent": _parent(),
        "child": _child(),
        "plan_source": ReviewedPlanSource.QWEN_LIVE_PARENT,
        "planner_provider_id": "llama-cpp",
        "planner_model_id": "qwen35-2b",
        "reviewer_id": "reviewer-1",
        "reviewed_at": datetime(2026, 10, 3, 8, 0, tzinfo=UTC),
        "plan_sha256": PLAN,
        "semantic_content_sha256": SEMANTIC,
        "references": (),
    }
    values.update(changes)
    return ReviewedPlanLineage.model_validate(values)


def test_lineage_round_trips_through_canonical_bytes() -> None:
    lineage = _lineage()
    encoded = encode_lineage(lineage)

    assert decode_lineage(encoded) == lineage
    assert encoded == json.dumps(
        json.loads(encoded), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    assert lineage_sha256(lineage) == lineage_sha256(decode_lineage(encoded))
    pretty = json.dumps(json.loads(encoded), indent=2).encode("utf-8")
    # Decoding accepts equivalent JSON, but only the canonical bytes re-encode equal;
    # the runtime and operator refuse non-canonical durable payloads on that basis.
    assert decode_lineage(pretty) == lineage
    assert encode_lineage(decode_lineage(pretty)) != pretty


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        (b"", "byte bound"),
        (b"{" + b" " * MAX_LINEAGE_BYTES + b"}", "byte bound"),
        (b'{"lineage_id":"x","lineage_id":"y"}', "duplicate keys"),
        (b'{"lineage_id":NaN}', "non-finite"),
    ],
    ids=["empty", "oversized", "duplicate-key", "non-finite"],
)
def test_decode_refuses_unbounded_duplicate_or_non_finite_payloads(
    payload: bytes, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        decode_lineage(payload)


def test_decode_and_encode_refuse_untyped_inputs() -> None:
    encoded = encode_lineage(_lineage())
    with pytest.raises(ValueError, match="byte bound"):
        decode_lineage(bytearray(encoded))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        encode_lineage(object())  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        decode_lineage(encoded.replace(b'"lineage-1"', b'"lineage-1","extra":1', 1))


@pytest.mark.parametrize(
    ("failed", "changes", "match"),
    [
        (False, {"qwen_receipt": None}, "live Qwen receipt"),
        (False, {"failure_codes": ("audit_execution_failed",)}, "failure codes"),
        (False, {"evidence_kind": "planning_evidence"}, "evidence kind"),
        (False, {"qwen_model_id": "other-qwen"}, "differs from its receipt"),
        (False, {"semantic_content_sha256": None}, "always has an audit plan"),
        (
            False,
            {"job_id": "other-parent"},
            "belongs to another job or plan",
        ),
        (True, {"qwen_receipt": RECEIPT}, "live Qwen receipt"),
        (True, {"failure_codes": ()}, "failure codes"),
        (True, {"failure_codes": ("a", "a")}, "unique"),
        (True, {"semantic_content_sha256": SEMANTIC}, "semantic digest requires"),
        (
            True,
            {"plan_sha256": PLAN, "semantic_content_sha256": SEMANTIC},
            "no stored plan content",
        ),
    ],
)
def test_parent_shape_binds_state_evidence_and_receipt(
    failed: bool, changes: dict[str, Any], match: str
) -> None:
    with pytest.raises(ValidationError, match=match):
        _parent(failed=failed, **changes)


def test_failed_parent_may_record_the_unreviewed_plan_digest() -> None:
    parent = _parent(failed=True, plan_sha256=PLAN)
    assert parent.plan_sha256 == PLAN and parent.semantic_content_sha256 is None


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"child": _child(job_id="parent-1")}, "distinct child job"),
        ({"child": _child(request_sha256="5" * 64)}, "distinct child job"),
        ({"child": _child(actor_id="actor-2")}, "cannot change the job actor"),
        ({"plan_sha256": "d" * 64}, "exact receipt-bound plan"),
        ({"planner_model_id": "other-qwen"}, "exact receipt-bound plan"),
        (
            {
                "references": (_reference(),),
                "child": _child(reference_bundle_sha256="e" * 64),
            },
            "exact receipt-bound plan",
        ),
        ({"references": (_reference(),)}, "exactly the child reference bundle"),
        ({"child": _child(reference_bundle_sha256="e" * 64)}, "exactly the child reference"),
        (
            {
                "plan_source": ReviewedPlanSource.REVIEWER_CORRECTED,
                "planner_provider_id": "human-review",
                "planner_model_id": "reviewer-1",
            },
            "must change a reviewed parent plan",
        ),
        (
            {
                "plan_source": ReviewedPlanSource.REVIEWER_CORRECTED,
                "parent": _parent(failed=True),
                "plan_sha256": "d" * 64,
            },
            "must change a reviewed parent plan",
        ),
        (
            {
                "plan_source": ReviewedPlanSource.STRONGER_MODEL_SIMULATION,
                "planner_model_id": "claude-opus-5-5",
                "plan_sha256": "d" * 64,
            },
            "only after the parent Qwen failed",
        ),
        (
            {
                "plan_source": ReviewedPlanSource.STRONGER_MODEL_SIMULATION,
                "parent": _parent(failed=True),
                "planner_model_id": "qwen35-2b",
            },
            "other than the parent Qwen",
        ),
        (
            {
                "plan_source": ReviewedPlanSource.STRONGER_MODEL_SIMULATION,
                "parent": _parent(failed=True),
                "planner_provider_id": "codex",
                "planner_model_id": HISTORICAL_LUNA_MODEL_ID,
            },
            "historical Luna identity",
        ),
        (
            {
                "plan_source": ReviewedPlanSource.REVIEWER_CORRECTED,
                "plan_sha256": "d" * 64,
                "planner_model_id": HISTORICAL_LUNA_MODEL_ID,
            },
            "historical Luna identity",
        ),
    ],
)
def test_lineage_semantics_refuse_relabelled_or_unbound_forks(
    changes: dict[str, Any], match: str
) -> None:
    with pytest.raises(ValidationError, match=match):
        _lineage(**changes)


def test_lineage_accepts_each_truthful_plan_source() -> None:
    corrected = _lineage(
        plan_source=ReviewedPlanSource.REVIEWER_CORRECTED,
        planner_provider_id="human-review",
        planner_model_id="reviewer-1",
        plan_sha256="d" * 64,
        child=_child(reference_bundle_sha256="e" * 64),
        references=(_reference(),),
    )
    simulated = _lineage(
        plan_source=ReviewedPlanSource.STRONGER_MODEL_SIMULATION,
        parent=_parent(failed=True),
        planner_provider_id="anthropic",
        planner_model_id="claude-opus-5-5",
        plan_sha256="d" * 64,
    )
    assert corrected.plan_source.evidence_source is PlannerEvidenceSource.REVIEWER_CORRECTED
    assert simulated.plan_source.evidence_source is PlannerEvidenceSource.AGENT_SIMULATION
    assert ReviewedPlanSource.QWEN_LIVE_PARENT.evidence_source is PlannerEvidenceSource.QWEN_LIVE
    assert decode_lineage(encode_lineage(corrected)) == corrected


def test_lineage_references_are_sorted_unique_and_complete() -> None:
    with pytest.raises(ValidationError, match="sorted and unique"):
        _reference(binding_ids=("binding-b", "binding-a"))
    with pytest.raises(ValidationError, match="sorted and unique"):
        _reference(requirement_ids=("requirement-1", "requirement-1"))
    corrected: dict[str, Any] = {
        "plan_source": ReviewedPlanSource.REVIEWER_CORRECTED,
        "planner_model_id": "reviewer-1",
        "plan_sha256": "d" * 64,
        "child": _child(reference_bundle_sha256="e" * 64),
    }
    with pytest.raises(ValidationError, match="sorted and unique by asset"):
        _lineage(
            **corrected,
            references=(_reference(reference_asset_id="b"), _reference(reference_asset_id="a")),
        )


@pytest.mark.parametrize("field", ["binding_ids", "requirement_ids"])
def test_lineage_reference_lists_share_the_edit_request_bound(field: str) -> None:
    # c13le fix 1 (F3): the lists are subsets of the request's binding and requirement lists,
    # bounded at MAX_BINDINGS; the former 64 cap refused 65 admitted ids.
    ids = tuple(sorted(f"id-{index:04d}" for index in range(65)))
    assert getattr(_reference(**{field: ids}), field) == ids
    widest = tuple(sorted(f"id-{index:04d}" for index in range(MAX_BINDINGS)))
    assert len(getattr(_reference(**{field: widest}), field)) == MAX_BINDINGS
    with pytest.raises(ValidationError, match="at most"):
        _reference(**{field: tuple(sorted(f"id-{index:04d}" for index in range(MAX_BINDINGS + 1)))})


def test_require_aware_refuses_naive_times() -> None:
    aware = datetime(2026, 10, 3, tzinfo=UTC)
    assert require_aware(aware, "review time") is aware
    with pytest.raises(ValueError, match="review time must include a timezone"):
        require_aware(datetime(2026, 10, 3), "review time")
