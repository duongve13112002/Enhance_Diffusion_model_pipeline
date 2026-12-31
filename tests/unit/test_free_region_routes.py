"""The vacancy exemption stays inside primary source-only automatic placement."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.auto_reference_synthesis import _reassemble_pending_placement
from image_correction.observation_audit import (
    _Binding,
    _corroborated_vacancy,
    observation_anchor_ids,
    parse_placement_reply,
)
from image_correction.requirement_ledger import BoundSourceSelector, RequirementKind
from image_correction.reviewed_placement import revalidate_proposal
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import test_missing_object_placement as placement
from tests.unit.reviewed_placement_fixtures import placement_fixture
from tests.unit.test_free_region_votes import OCCLUSION_CAP, VOTE_LIMITS, X01_BOX, _audited

pytestmark = pytest.mark.usefixtures("no_network", "explicit_count_models")


def test_reviewed_and_reference_reassembly_do_not_inherit_primary_vacancy(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _audited("local", project_tmp, monkeypatch, stage_case="no_attachment")
    assert case.replay(case.raw).boxes == (X01_BOX,)
    outcome = case.outcome
    evidence = outcome.placement_proposal
    anchor = outcome.placement_receipt.anchor_observation
    settings = placement_fixture("A3").proposal.placement_settings.model_copy(
        update={"max_occlusion_fraction": OCCLUSION_CAP}
    )
    reviewed = placement_fixture("A3").proposal.model_copy(
        update={
            "parent_request": case.request,
            "ledger": outcome.ledger,
            "evidence": evidence,
            "plan_payload": evidence.candidate_plan_payload,
            "placement_settings": settings,
            "prompt_revision": anchor.placement_calls[0].prompt_revision,
        }
    )
    with pytest.raises(ValueError, match="placement geometry or binding"):
        revalidate_proposal(reviewed)
    assert (
        _reassemble_pending_placement(
            proposal=evidence,
            updated_edits=evidence.edits,
            ledger=outcome.ledger,
            request=case.request,
            limits=replace(VOTE_LIMITS, automatic=True),
        )
        is None
    )


@pytest.mark.parametrize("use", ["source_target", "retained_anchor", "source_constraint"])
def test_a_vacancy_vote_cannot_exempt_a_region_bound_to_source_preservation(use: str) -> None:
    ledger, group, wire, witness = placement._vacant_region_case()
    reply = parse_placement_reply(ledger, group, VOTE_LIMITS, wire)
    assert reply.anchor is not None
    binding = _Binding(reply.anchor.relation, reply.anchor.name, witness.requirement_id)
    assert (
        _corroborated_vacancy(
            ledger, group, binding, reply, (reply.anchor.box,), (witness,), witness.source_sha256
        )
        == witness
    )

    anchor = next(row for row in ledger.requirements if row.id == witness.requirement_id)
    relation = next(row for row in ledger.requirements if row.kind is RequirementKind.RELATION)
    subject = ledger.requirements[group.indices[0]]
    if use == "source_constraint":
        constraint = relation.model_copy(
            update={
                "id": "fixture-source-constraint",
                "kind": RequirementKind.NEGATIVE,
                "depends_on": (anchor.id,),
                "negative_target": "predicate",
            }
        )
        ledger = ledger.model_copy(update={"requirements": (*ledger.requirements, constraint)})
    else:
        assert anchor.source.start is not None and anchor.source.end is not None
        selector = BoundSourceSelector(
            segment=0,
            start=anchor.source.start,
            end=anchor.source.end,
            excerpt=anchor.source.excerpt,
            edit_carrier=relation.id,
            source_target=anchor.id if use == "source_target" else subject.id,
            retained_anchors=(anchor.id,) if use == "retained_anchor" else (),
        )
        ledger = ledger.model_copy(
            update={"source_selectors": (selector,), "source_selector_count": 1}
        )

    assert (anchor.id in observation_anchor_ids(ledger)) is (use != "source_constraint")
    bound_witness = replace(witness, ledger_sha256=ledger.sha256)
    assert (
        _corroborated_vacancy(
            ledger,
            group,
            binding,
            reply,
            (reply.anchor.box,),
            (bound_witness,),
            witness.source_sha256,
        )
        is None
    )
