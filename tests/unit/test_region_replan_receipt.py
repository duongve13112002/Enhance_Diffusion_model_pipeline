"""Receipt authorization of a re-planned bundle with the real ``QwenAuditService`` receipts.

The receipts and their reply artifacts are written by the real service (the labelled scripted
transport of ``test_observation_audit`` stands in for the model only). The resolved settings are
a labelled minimal double: the checks read the response-size bound, the project paths and the
configured planner model. An accepted re-plan's receipt lives in ``vlm/replan-region-NN`` and is
accepted only for a bundle whose evidence ends in an ``in_region`` attempt NN.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import vlm_selection
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.correction_review_operator import (
    OperatorReviewError,
    _verify_planner_receipt,
    _verify_qwen_live_receipt,
)
from image_correction.paths import ProjectPaths
from image_correction.region_replan import RegionReplanAttempt, RegionReplanEvidence
from tests.unit.region_replan_fixtures import MASK_SHA, digest
from tests.unit.test_region_replan_audit import _audited, _edit, _hint

MODEL = "qwen35-2b"


def _resolved(root: Path) -> Any:
    vision = SimpleNamespace(max_response_bytes=1_000_000)
    return SimpleNamespace(
        settings=SimpleNamespace(
            require_vision=lambda: vision,
            requirement_planner=SimpleNamespace(audit_provider_id="local"),
        ),
        project_paths=ProjectPaths(root),
    )


def _evidence(*outcomes: str) -> RegionReplanEvidence:
    """Attempt 0 is the first plan (outside); each further outcome is one re-plan attempt."""

    attempts = [RegionReplanAttempt(index=0, plan_sha256=digest("plan-0"), outcome="out_of_region")]
    for index, outcome in enumerate(outcomes, start=1):
        attempts.append(
            RegionReplanAttempt(
                index=index,
                plan_sha256=digest(f"plan-{index}"),
                outcome=outcome,  # type: ignore[arg-type]
                detail={"crashed": "planner_unavailable", "malformed": "reply_invalid"}.get(
                    outcome
                ),
            )
        )
    return RegionReplanEvidence(
        schema_version="region-replan-evidence-v1",
        max_attempts=len(outcomes),
        user_mask_sha256=MASK_SHA,
        attempts=tuple(attempts),
    )


class _Receipts:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        service, invocation, first, _ = _audited(root, [_edit("meadow"), _edit("pond")])
        self.first = first.qwen_live_receipt
        self.replans = {
            attempt: service.replan_region(
                invocation,
                verdicts=first.observation,
                hint=_hint("fox"),
                attempt=attempt,
                timeout_seconds=30.0,
            ).qwen_live_receipt
            for attempt in (1, 2)
        }
        assert self.first is not None and all(item is not None for item in self.replans.values())
        self.resolved = _resolved(root)
        self.output_dir = invocation.request.output_dir
        # The audit stage reads the configured local identity through ``vlm_selection``.
        monkeypatch.setattr(
            vlm_selection, "configured_planner_identity", lambda _r: ("planner", MODEL)
        )

    def verify(self, receipt: QwenAuditExecutionReceipt | None, evidence: Any) -> None:
        bundle = SimpleNamespace(
            qwen_live_receipt=receipt, audit_receipt=None, region_replan=evidence
        )
        _verify_qwen_live_receipt(self.resolved, bundle, self.output_dir)  # type: ignore[arg-type]


@pytest.fixture
def receipts(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> _Receipts:
    return _Receipts(project_tmp, monkeypatch)


def test_the_replan_receipts_live_in_their_own_directories(receipts: _Receipts) -> None:
    assert (
        receipts.first is not None
        and "replan-region" not in receipts.first.response_artifact_relative_path
    )
    for attempt, receipt in receipts.replans.items():
        assert receipt is not None
        assert f"replan-region-{attempt:02d}" in receipt.response_artifact_relative_path


def test_the_first_audit_receipt_authorizes_a_bundle_without_a_replan(
    receipts: _Receipts,
) -> None:
    receipts.verify(receipts.first, None)


def test_the_first_audit_receipt_authorizes_a_bundle_whose_replans_all_failed(
    receipts: _Receipts,
) -> None:
    receipts.verify(receipts.first, _evidence("out_of_region", "crashed"))


@pytest.mark.parametrize(
    ("outcomes", "accepted"),
    [(("in_region",), 1), (("out_of_region", "in_region"), 2)],
)
def test_an_accepted_replan_receipt_authorizes_its_own_bundle(
    receipts: _Receipts, outcomes: tuple[str, ...], accepted: int
) -> None:
    receipts.verify(receipts.replans[accepted], _evidence(*outcomes))


def test_the_accepted_replan_receipt_of_another_attempt_is_refused(receipts: _Receipts) -> None:
    evidence = _evidence("out_of_region", "in_region")

    with pytest.raises(OperatorReviewError, match="outside the reviewed run"):
        receipts.verify(receipts.replans[1], evidence)


def test_the_first_audit_receipt_is_refused_once_a_replan_was_accepted(
    receipts: _Receipts,
) -> None:
    with pytest.raises(OperatorReviewError, match="outside the reviewed run"):
        receipts.verify(receipts.first, _evidence("in_region"))


@pytest.mark.parametrize("last", ["out_of_region", "crashed", "malformed"])
def test_a_replan_receipt_is_refused_when_the_last_attempt_is_not_in_region(
    receipts: _Receipts, last: str
) -> None:
    evidence = _evidence(last)

    with pytest.raises(OperatorReviewError, match="outside the reviewed run"):
        receipts.verify(receipts.replans[1], evidence)


def test_a_replan_receipt_is_refused_without_any_evidence(receipts: _Receipts) -> None:
    with pytest.raises(OperatorReviewError, match="outside the reviewed run"):
        receipts.verify(receipts.replans[1], None)


@pytest.mark.parametrize("attempt", [0, -1, True, "1", 1.0])
def test_a_region_attempt_must_be_a_positive_integer(receipts: _Receipts, attempt: Any) -> None:
    with pytest.raises(OperatorReviewError, match="outside the reviewed run"):
        _verify_planner_receipt(
            receipts.resolved, receipts.replans[1], receipts.output_dir, region_attempt=attempt
        )


def test_a_region_attempt_cannot_combine_with_a_placement_route(receipts: _Receipts) -> None:
    with pytest.raises(OperatorReviewError, match="outside the reviewed run"):
        _verify_planner_receipt(
            receipts.resolved,
            receipts.replans[1],
            receipts.output_dir,
            replan_route=1,
            region_attempt=1,
        )
