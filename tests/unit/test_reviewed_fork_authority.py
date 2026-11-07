"""T-LANG-MODEL-FIRST S4: legacy and ``fields_v1`` reviewed children at fork, register and load.

The committed profiles keep ``language_fields.mode: off``, so a child forked under them has the
legacy shape (no authority basis, no checked record): it keeps removal authority and loses every
non-removal edit. A child forked under a ``required`` profile with a person as first reader and a
labelled judge double as the second records ``fields_v1`` and its verdict. A stored pre-change
child with a non-removal plan can only be produced by switching the fork guard off for the fork
(a labelled simulation of the old code); the registry then refuses it on load with the migration
message. Nothing here is live evidence.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import image_correction.correction_review_operator as operator_module
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from image_correction.reviewed_plan_lineage import (
    ReviewedLedgerLineage,
    decode_lineage,
    encode_lineage,
    reviewed_authority_from_lineage,
)
from tests.support.reviewed_fork_profile import HUMAN_REVIEWED_PACKET, required_language_fields
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_reviewed_fork import _decision, _refuse_fork, _register
from tests.unit.test_reviewed_ledger_simulation import _parent, _v2, fork_reviewed_child

NOT_ALLOWED = "ledger_negative_operation_not_allowed"


def _removal_plan(plan: dict[str, Any]) -> dict[str, Any]:
    # The parent plan's one edit becomes a removal of the same requirement and support.
    removal = copy.deepcopy(plan)
    removal["edits"][0].update(operation="remove", change_instruction="Remove the audited object.")
    return removal


def _lineage_bytes(h: Any, child_job_id: str) -> bytes:
    record = next(
        item
        for item in h.runtime.store.artifacts_for_job(child_job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    )
    return bytes(h.runtime.store.read_artifact(record.artifact_id))


@pytest.mark.asyncio
async def test_an_off_profile_child_is_the_legacy_shape_and_keeps_removal(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(project_tmp, project_root, monkeypatch)
    try:
        result = fork_reviewed_child(
            h.composition,
            _v2(h, proposal, reviewed_plan=_removal_plan(h.plan_payload)),
            evaluated_at=datetime.now(UTC),
        )
        payload = _lineage_bytes(h, result.child_job_id)
        review = decode_lineage(payload).ledger_review
        assert review is not None
        # Legacy bytes: the new fields are absent, never encoded as null or false.
        assert review.authority_basis is None and review.second_reader_affirmed is False
        raw = json.loads(payload)["ledger_review"]
        assert "authority_basis" not in raw and "second_reader_affirmed" not in raw
        assert encode_lineage(decode_lineage(payload)) == payload
        assert reviewed_authority_from_lineage(review) is None
        assert _register(h, _decision(h, result.child_job_id, "legacy"))[1] is True
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_an_off_profile_child_refuses_a_non_removal_edit_at_the_fork(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(project_tmp, project_root, monkeypatch)
    try:
        _refuse_fork(h, _v2(h, proposal), NOT_ALLOWED)
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_a_required_profile_child_records_the_basis_and_the_reader_verdict(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=required_language_fields()
    )
    try:
        judge = Judge()
        result = fork_reviewed_child(
            h.composition,
            _v2(h, proposal, **HUMAN_REVIEWED_PACKET),
            evaluated_at=datetime.now(UTC),
            second_reader=judge,
        )
        assert judge.timeouts == [7.5]
        payload = _lineage_bytes(h, result.child_job_id)
        review = decode_lineage(payload).ledger_review
        assert review is not None
        assert review.authority_basis == "fields_v1" and review.second_reader_affirmed is True
        authority = reviewed_authority_from_lineage(review)
        assert (
            authority is not None and authority.human_reviewed and authority.second_reader_affirmed
        )
        assert _register(h, _decision(h, result.child_job_id, "fields"))[1] is True
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_a_disagreeing_or_missing_reader_refuses_the_required_fork_before_a_write(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, language_fields=required_language_fields()
    )
    try:
        packet = _v2(h, proposal, **HUMAN_REVIEWED_PACKET)
        with pytest.raises(operator_module.OperatorReviewError, match="not_affirmed"):
            fork_reviewed_child(
                h.composition,
                packet,
                evaluated_at=datetime.now(UTC),
                second_reader=Judge("negated"),
            )
        with pytest.raises(operator_module.OperatorReviewError, match="unavailable"):
            fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
        assert h.runtime.store.get_job(packet.child_job_id) is None
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_a_stored_legacy_child_with_a_non_removal_edit_is_refused_on_load(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(project_tmp, project_root, monkeypatch)
    try:
        # Labelled simulation of the pre-change code: the fork and registration guards accepted
        # a non-removal edit under ``off`` (the guard is restored before the load below).
        with monkeypatch.context() as scope:
            scope.setattr(
                operator_module, "require_reviewed_negative_operations", lambda *a, **k: None
            )
            result = fork_reviewed_child(
                h.composition, _v2(h, proposal), evaluated_at=datetime.now(UTC)
            )
        review = decode_lineage(_lineage_bytes(h, result.child_job_id)).ledger_review
        assert isinstance(review, ReviewedLedgerLineage) and review.authority_basis is None
        # Registration loads the stored child through the registry's own recomputation, which is
        # the load path every later resolution repeats; it refuses with the migration message.
        with pytest.raises(
            ReviewedAuthorizationError, match="legacy_bundle_authority_retired: re-review"
        ):
            _register(h, _decision(h, result.child_job_id, "stored"))
    finally:
        await h.runtime.close()
