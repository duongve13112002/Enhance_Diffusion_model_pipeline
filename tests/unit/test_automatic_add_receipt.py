"""R-193: the operator binds the stored automatic placement receipt to its request.

The store is a labelled double that serves the stored PLANNING_EVIDENCE bytes of the CPU
placement fixture; no planner call or live receipt is involved.
"""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import correction_review_operator as operator
from image_correction.correction_jobs import CorrectionArtifactKind
from tests.unit.reviewed_placement_fixtures import PlacementFixture, placement_fixture

MISMATCH = "automatic placement receipt does not bind this request"


def composition_for(evidence: bytes) -> Any:
    artifact = SimpleNamespace(kind=CorrectionArtifactKind.PLANNING_EVIDENCE, artifact_id="a1")
    store = SimpleNamespace(
        artifacts_for_job=lambda _job_id: [artifact],
        # No stored job: route 0, so the bundle's own planning evidence binds (287a).
        get_job=lambda _job_id: None,
        read_artifact=lambda _artifact_id: evidence,
    )
    return SimpleNamespace(runtime=SimpleNamespace(store=store))


def verify(fx: PlacementFixture, evidence: bytes, **bundle: str) -> None:
    request = fx.proposal.parent_request
    values = {
        "source_sha256": request.source_sha256,
        "original_prompt_sha256": hashlib.sha256(request.original_prompt.encode()).hexdigest(),
    }
    values.update(bundle)
    operator._verify_automatic_placement_receipt(
        composition_for(evidence),
        SimpleNamespace(),  # type: ignore[arg-type]
        "job-1",
        SimpleNamespace(**values),  # type: ignore[arg-type]
        request,
    )


def tampered(fx: PlacementFixture, field: str, value: str) -> bytes:
    raw = json.loads(fx.stopped_evidence_bytes)
    raw["placement_receipt"][field] = value
    return json.dumps(raw).encode("utf-8")


@pytest.fixture(autouse=True)
def planner_receipt_is_checked_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(operator, "_verify_planner_receipt", lambda *_args: None)


def test_the_stored_receipt_of_the_same_request_binds() -> None:
    fx = placement_fixture("A3")
    verify(fx, fx.stopped_evidence_bytes)


@pytest.mark.parametrize(
    "field", ["request_id", "source_sha256", "original_prompt_sha256", "plan_sha256"]
)
def test_each_tampered_receipt_field_is_refused(field: str) -> None:
    fx = placement_fixture("A3")
    value = "another-request" if field == "request_id" else "f" * 64
    with pytest.raises(operator.OperatorReviewError, match=MISMATCH):
        verify(fx, tampered(fx, field, value))


@pytest.mark.parametrize("field", ["source_sha256", "original_prompt_sha256"])
def test_a_bundle_that_differs_from_the_receipt_is_refused(field: str) -> None:
    fx = placement_fixture("A3")
    with pytest.raises(operator.OperatorReviewError, match=MISMATCH):
        verify(fx, fx.stopped_evidence_bytes, **{field: "e" * 64})
