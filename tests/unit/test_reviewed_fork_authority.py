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
from hypothesis import given
from hypothesis import strategies as st

import image_correction.correction_review_operator as operator_module
import image_correction.language_fields as fields_module
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.requirement_ledger import LanguageItemRecord
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from image_correction.reviewed_ledger import reviewed_child_matches
from image_correction.reviewed_plan_lineage import (
    ReviewedLedgerLineage,
    decode_lineage,
    encode_lineage,
    reviewed_authority_from_lineage,
)
from tests.support.reviewed_fork_profile import HUMAN_REVIEWED_PACKET, required_language_fields
from tests.unit.test_generation_polarity_per_item import _ledger as polarity_ledger
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_reviewed_fork import _decision, _refuse_fork, _register
from tests.unit.test_reviewed_ledger_simulation import _parent, _v2, fork_reviewed_child

NOT_ALLOWED = "ledger_negative_operation_not_allowed"


@given(
    absent=st.sets(st.sampled_from([1, 2])),
    corrupt=st.sampled_from([None, 1, 2]),
)
def test_only_missing_coordinates_may_be_omitted_at_a_bound_digest(
    absent: set[int],
    corrupt: int | None,
) -> None:
    _, ledger = polarity_ledger(
        "a cup, not blue, never striped",
        [
            ("entity", "a cup", None),
            ("negative", "not blue", None),
            ("negative", "never striped", None),
        ],
        negation_quotes={1: "not", 2: "never"},
        scopes={1: ("predicate", [0]), 2: ("predicate", [0])},
    )
    data = ledger.model_dump(mode="json")
    rows = data["language_fields"]["items"]
    for index in absent:
        del rows[index]["negation_span"]
    stored = type(ledger).model_validate(data)
    assert reviewed_child_matches(ledger, stored, legacy=False, child_sha256=stored.sha256)
    if absent:
        assert not reviewed_child_matches(ledger, stored, legacy=False, child_sha256=ledger.sha256)
    if corrupt is not None:
        for wrong in (None, (0, 1)):
            rows[corrupt]["negation_span"] = wrong
            altered = type(ledger).model_validate(data)
            assert not reviewed_child_matches(
                ledger, altered, legacy=False, child_sha256=altered.sha256
            )
    rows[0]["negation_span"] = None
    explicit_null = type(ledger).model_validate(data)
    assert not reviewed_child_matches(
        ledger, explicit_null, legacy=False, child_sha256=explicit_null.sha256
    )
    del rows[0]["negation_span"]
    rows.reverse()
    changed = type(ledger).model_validate(data)
    assert not reviewed_child_matches(ledger, changed, legacy=False, child_sha256=changed.sha256)


_NEGATIVE_TEXT = "red cup, a table not blue"
_NEGATIVE_ROWS = [
    {
        "segment": 0,
        "kind": "entity",
        "excerpt": "red cup",
        "atomic": True,
        "polarity": "affirmative",
        "plain_noun_phrase": True,
    },
    {
        "segment": 0,
        "kind": "entity",
        "excerpt": "a table",
        "atomic": True,
        "polarity": "affirmative",
        "plain_noun_phrase": True,
    },
    {
        "segment": 0,
        "kind": "negative",
        "excerpt": "not blue",
        "atomic": True,
        "depends_on": [1],
        "negative_target": "predicate",
        "polarity": "negative",
        "negation_quote": "not",
    },
]


def _full_plan(h: Any) -> dict[str, Any]:
    """The fixture auditor lists one row: list all three, only the red cup is wrong."""
    plan: dict[str, Any] = h.plan_payload
    base = plan["requirements"][0]
    plan["requirements"] = [
        {
            **base,
            "id": r.id,
            "kind": r.kind.value,
            "text": r.text,
            "depends_on": list(r.depends_on),
            "status": "violated" if r.text == "red cup" else "satisfied",
            "observation_type": "not_observed" if r.kind.value == "negative" else "visible",
            "source": {"kind": "user_prompt", "ref": "original_prompt", "span": r.source.excerpt},
            **(
                {"negative_target": r.negative_target, "requested_edit": r.requested_edit}
                if r.negative_target is not None
                else {}
            ),
        }
        for r in h.ledger.requirements
    ]
    plan["edits"][0]["requirement_ids"] = [
        r.id for r in h.ledger.requirements if r.text == "red cup"
    ]
    return plan


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", ["old", "current", "wrong"])
async def test_reviewed_negative_child_replays_only_checked_coordinates(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, stored: str
) -> None:
    """Simulate the old writer and a faulty writer only while minting the child."""
    current = fields_module._item_record

    def record(*args: Any, **kwargs: Any) -> LanguageItemRecord:
        verdict = current(*args, **kwargs)
        if verdict.negation_span is None or stored == "current":
            return verdict
        return verdict.model_copy(update={"negation_span": None if stored == "old" else (0, 1)})

    with monkeypatch.context() as scope:
        scope.setattr(fields_module, "_item_record", record)
        h, proposal = await _parent(
            project_tmp,
            project_root,
            monkeypatch,
            text=_NEGATIVE_TEXT,
            requirements=_NEGATIVE_ROWS,
            language_fields=required_language_fields(),
        )
        result = fork_reviewed_child(
            h.composition,
            _v2(h, proposal, reviewed_plan=_full_plan(h), **HUMAN_REVIEWED_PACKET),
            evaluated_at=datetime.now(UTC),
            second_reader=Judge(),
        )
    try:
        if stored == "current":
            raw = proposal.model_dump(mode="json")
            row = raw["payload"]["requirements"][-1]
            row.pop("negation_quote")
            row["negation_evidence"] = {"complete": True, "count": 1, "quotes": ["not"]}
            with pytest.raises(ValueError, match="negation_evidence"):
                type(proposal).model_validate(raw)
        decision = _decision(h, result.child_job_id, "fields")
        if stored == "wrong":
            with pytest.raises(
                operator_module.OperatorReviewError, match="ledger_lineage_binding_mismatch"
            ):
                _register(h, decision)
            return
        assert _register(h, decision) == ("authorization-fields", True)
        registry = h.composition.registry
        assert registry.resolve("authorization-fields", actor_id="actor-1") is not None

        # Exercise the cold registry path independently of operator registration.
        with monkeypatch.context() as scope:

            def corrupt(*args: Any, **kwargs: Any) -> LanguageItemRecord:
                verdict = current(*args, **kwargs)
                if verdict.negation_span is None:
                    return verdict
                if stored == "old":
                    return verdict.model_copy(update={"start": 0})
                return verdict.model_copy(update={"negation_span": (0, 1)})

            scope.setattr(fields_module, "_item_record", corrupt)
            with pytest.raises(
                ReviewedAuthorizationError, match="ledger lineage recomputation changed"
            ):
                registry.resolve("authorization-fields", actor_id="actor-1")
    finally:
        await h.runtime.close()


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
async def test_an_off_profile_without_model_polarity_refuses_even_a_removal(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(project_tmp, project_root, monkeypatch)
    try:
        _refuse_fork(
            h,
            _v2(h, proposal, reviewed_plan=_removal_plan(h.plan_payload)),
            "ledger_negation_unsupported",
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_an_off_profile_child_refuses_a_non_removal_edit_at_the_fork(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, proposal = await _parent(project_tmp, project_root, monkeypatch)
    try:
        _refuse_fork(h, _v2(h, proposal), "ledger_negation_unsupported")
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
        payload = _lineage_bytes(h, result.child_job_id)
        review = decode_lineage(payload).ledger_review
        assert isinstance(review, ReviewedLedgerLineage) and review.authority_basis is None
        assert review.second_reader_affirmed is False
        raw = json.loads(payload)["ledger_review"]
        assert "authority_basis" not in raw and "second_reader_affirmed" not in raw
        assert encode_lineage(decode_lineage(payload)) == payload
        assert reviewed_authority_from_lineage(review) is None
        # Registration loads the stored child through the registry's own recomputation, which is
        # the load path every later resolution repeats; it refuses the non-removal edit because
        # a legacy lineage carries no authority basis.
        with pytest.raises(
            operator_module.OperatorReviewError, match="ledger_negation_unsupported"
        ):
            _register(h, _decision(h, result.child_job_id, "stored"))
    finally:
        await h.runtime.close()
