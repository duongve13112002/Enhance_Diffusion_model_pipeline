"""Decision 1012-B class 1: a ``needs_human`` row covered by an executable sibling, and replay aids.

The fold reads only ledger structure (change kind, source segment); every case here is a labelled
test double, never live-model evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import EditOperationKind, RequirementStatus
from image_correction.audit_plan import ObservationType as Obs
from image_correction.change_kinds import ChangeKind
from image_correction.contracts import CorrectionPolicy
from image_correction.observation_audit import (
    EditProposal,
    ObservationAuditError,
    ObservationVerdict,
    _routes_to_review,
    assemble_audit_plan,
    edit_schema,
    fold_covered_needs_human,
    parse_edit_proposals,
)
from image_correction.requirement_ledger import RequirementLedger
from tests.support.planner_payload import model_item, model_ledger
from tests.unit.test_observation_audit import (
    ScriptedTransport,
    _invocation,
    _service,
    ledger,
    observations,
)

PROMPT = "twilight and golden hour"
TWO_SEGMENTS = "twilight.\ngolden hour"
WRONG = ObservationVerdict(RequirementStatus.VIOLATED, Obs.VISIBLE, "Seen.")


def policy(**changes: object) -> CorrectionPolicy:
    return CorrectionPolicy.model_validate({"allow_global_edit": True, **changes})


def _global_pair(
    *, second_kind: str | None = "lighting_or_time", same_segment: bool = True
) -> RequirementLedger:
    """Two global rows, ``twilight`` then ``golden hour``, cut from one segment or from two."""

    prompt = PROMPT if same_segment else TWO_SEGMENTS
    items = [
        model_item(prompt, "twilight", "global", change_kind="lighting_or_time"),
        model_item(
            prompt,
            "golden hour",
            "global",
            change_kind=second_kind,
            segment=0 if same_segment else 1,
        ),
    ]
    return model_ledger(prompt, items)


def _parse(
    trusted: RequirementLedger, first: str, second: str, **policy_changes: object
) -> dict[int, EditProposal]:
    # Row order is the ledger's, so the reply is keyed by ledger index.
    order = {"twilight": first, "golden hour": second}
    reply = {
        f"r{i}": {
            "requirement": row.text,
            "instruction": "Warm twilight light over the whole scene.",
            "action": order[row.text],
            "target": "scene",
        }
        for i, row in enumerate(trusted.requirements)
    }
    return parse_edit_proposals(
        trusted, reply, tuple(range(len(trusted.requirements))), policy(**policy_changes)
    )


def _both_wrong(trusted: RequirementLedger) -> tuple[ObservationVerdict, ...]:
    return tuple(WRONG for _ in trusted.requirements)


def test_needs_human_row_rides_the_sibling_whole_image_edit() -> None:
    trusted = _global_pair()
    proposals = _parse(trusted, "whole_image", "needs_human")

    assert {item.scope for item in proposals.values()} == {"whole_image"}
    assert not _routes_to_review(trusted, _both_wrong(trusted), proposals)
    plan = assemble_audit_plan(
        ledger=trusted, verdicts=_both_wrong(trusted), proposals=proposals, policy=policy()
    )
    assert plan["recommendation"] == "edit"
    assert len(plan["edits"]) == 1
    assert plan["edits"][0]["operation"] == EditOperationKind.GLOBAL.value
    assert plan["edits"][0]["change_kind"] == ChangeKind.LIGHTING_OR_TIME.value
    assert {row.id for row in trusted.requirements} == set(plan["edits"][0]["requirement_ids"])


def test_the_model_answer_for_the_executable_row_is_kept_whichever_row_carries_it() -> None:
    trusted = _global_pair()
    proposals = _parse(trusted, "needs_human", "whole_image")

    assert {item.scope for item in proposals.values()} == {"whole_image"}


@pytest.mark.parametrize(
    "case",
    ["other_segment", "other_kind", "untagged", "no_executable_sibling", "global_edit_refused"],
)
def test_needs_human_stays_a_review_exit_without_a_structural_cover(case: str) -> None:
    if case == "other_segment":
        trusted = _global_pair(same_segment=False)
    elif case == "other_kind":
        trusted = _global_pair(second_kind="style")
    elif case == "untagged":
        trusted = _global_pair(second_kind=None)
    else:
        trusted = _global_pair()
    if case == "no_executable_sibling":
        proposals = _parse(trusted, "needs_human", "needs_human")
    elif case == "global_edit_refused":
        # Without the request's global-edit permission neither row may name whole_image.
        with pytest.raises(ObservationAuditError, match="global_edit_not_permitted"):
            _parse(trusted, "whole_image", "needs_human", allow_global_edit=False)
        proposals = _parse(trusted, "needs_human", "needs_human", allow_global_edit=False)
    else:
        proposals = _parse(trusted, "whole_image", "needs_human")

    assert any(item.scope == "needs_human" for item in proposals.values())
    assert _routes_to_review(trusted, _both_wrong(trusted), proposals)
    plan = assemble_audit_plan(
        ledger=trusted,
        verdicts=_both_wrong(trusted),
        proposals=proposals,
        policy=policy(allow_global_edit=case != "global_edit_refused"),
    )
    assert plan["recommendation"] == "review"
    assert not plan["edits"]


VN04_PROMPT = "doi nen phia sau thanh Vinh Ha Long"
# Verbatim from runs/lr779/edit-arms/lr779-edit-vn-04-r12 (edit_proposals-02 and observations-01).
VN04_R12_EDIT_REPLY = (
    '{"r1":{"requirement":"Vinh Ha Long","instruction":"Replace the grey street wall and sidewalk '
    "background with Ha Long Bay scenery: limestone karst islands rising from calm green-blue bay "
    'water, keeping the woman, her outfit, and her pose unchanged.","action":"needs_human",'
    '"target":"Background behind the woman: grey urban street wall"}}'
)


def _vn04_ledger() -> RequirementLedger:
    """The saved run kept no ledger: two whole-image background rows is an assumption, not proof."""

    items = [
        model_item(VN04_PROMPT, "nen phia sau", "global", change_kind="background"),
        model_item(VN04_PROMPT, "Vinh Ha Long", "global", change_kind="background"),
    ]
    return model_ledger(VN04_PROMPT, items, edit_instruction=True)


def test_vn04_r12_single_row_reply_stays_a_review_exit_without_an_executable_sibling() -> None:
    trusted = _vn04_ledger()
    verdicts = (
        ObservationVerdict(RequirementStatus.SATISFIED, Obs.VISIBLE, "Seen."),
        WRONG,
    )
    proposals = parse_edit_proposals(
        trusted, json.loads(VN04_R12_EDIT_REPLY), (1,), policy(max_extra_vlm_calls=0)
    )

    assert proposals[1].scope == "needs_human"
    assert _routes_to_review(trusted, verdicts, proposals)
    plan = assemble_audit_plan(
        ledger=trusted, verdicts=verdicts, proposals=proposals, policy=policy()
    )
    assert plan["recommendation"] == "review"


def test_vn04_r5_shape_executable_row_plus_needs_human_row_assembles_one_edit() -> None:
    trusted = _vn04_ledger()
    reply = json.loads(VN04_R12_EDIT_REPLY)
    reply["r0"] = {
        "requirement": "nen phia sau",
        "instruction": "Replace the background with Ha Long Bay scenery, keeping the woman.",
        "action": "whole_image",
        "target": "scene",
    }
    proposals = parse_edit_proposals(trusted, reply, (0, 1), policy(max_extra_vlm_calls=0))

    assert {item.scope for item in proposals.values()} == {"whole_image"}
    plan = assemble_audit_plan(
        ledger=trusted, verdicts=(WRONG, WRONG), proposals=proposals, policy=policy()
    )
    assert plan["recommendation"] == "edit"
    assert [edit["change_kind"] for edit in plan["edits"]] == ["background"]


def test_global_edit_override_and_refusal_change_the_enum() -> None:
    trusted = _global_pair()
    allowed = edit_schema(trusted, (0, 1), policy())["properties"]
    denied = edit_schema(trusted, (0, 1), policy(allow_global_edit=False))["properties"]
    for key in ("r0", "r1"):
        assert "whole_image" in allowed[key]["properties"]["action"]["enum"]
        assert "whole_image" not in denied[key]["properties"]["action"]["enum"]


def test_an_untagged_row_is_never_offered_whole_image_even_when_global_edit_is_allowed() -> None:
    # The dead end the scout found (`_row_actions`) is the R-259 fail-closed invariant: an
    # untagged row cannot be bound to an edit (`_proposal_admissible_reason`, `ChangeKindGate`),
    # so offering it `whole_image` would only move the review exit one gate later.
    trusted = ledger(tagged=False).model_copy(update={"planner_payload_version": "6"})
    schema = edit_schema(trusted, (3,), policy())["properties"]
    assert schema["r3"]["properties"]["action"]["enum"] == ["needs_human", "already_ok"]


_KINDS = st.sampled_from([None, ChangeKind.LIGHTING_OR_TIME, ChangeKind.STYLE])
_SEGMENTS = st.sampled_from(["text", "tag[1]", "tag[2]"])
_SCOPES = st.sampled_from(["whole_image", "needs_human", "existing_object", "already_ok"])


def _proposal(scope: str, index: int) -> EditProposal:
    return EditProposal(  # type: ignore[arg-type]
        scope, f"target {index}", None, f"instruction {index}"
    )


def _segment(row: SimpleNamespace) -> str:
    return str(row.segment)


@given(data=st.data(), size=st.integers(min_value=1, max_value=8))
def test_fold_covered_needs_human_follows_only_ledger_structure(
    data: st.DataObject, size: int
) -> None:
    segments = [data.draw(_SEGMENTS, label="segment") for _ in range(size)]
    rows = [
        SimpleNamespace(
            segment=segments[i],
            source=SimpleNamespace(locator=f"{segments[i]}[{i}:{i + 1}]"),
            change_kind=data.draw(_KINDS, label="kind"),
        )
        for i in range(size)
    ]
    proposals = {i: _proposal(data.draw(_SCOPES, label="scope"), i) for i in range(size)}
    eligible = data.draw(st.sets(st.sampled_from(range(size))), label="eligible")

    folded = fold_covered_needs_human(rows, proposals, eligible)

    assert folded.keys() == proposals.keys()
    for index, original in proposals.items():
        row = rows[index]
        siblings = [
            other
            for other, proposal in proposals.items()
            if proposal.scope == "whole_image"
            and rows[other].change_kind is not None
            and rows[other].change_kind == row.change_kind
            and _segment(rows[other]) == _segment(row)
        ]
        foldable = (
            index in eligible and original.scope == "needs_human" and row.change_kind is not None
        )
        if foldable and siblings:
            assert folded[index] in {proposals[other] for other in siblings}
            assert folded[index].scope == "whole_image"
        else:
            assert folded[index] is original
    # Folding never chains: the result is a fixed point.
    assert fold_covered_needs_human(rows, folded, eligible) == folded


def test_audit_keeps_the_ledger_and_plan_beside_the_raw_replies(project_tmp: Path) -> None:
    trusted = ledger(tagged=True)
    edit_reply = {
        "r3": {
            "requirement": "twilight",
            "instruction": "Change the lighting to twilight.",
            "action": "whole_image",
            "target": "scene",
        }
    }
    transport = ScriptedTransport(
        [
            json.dumps(
                observations(
                    "yes - clearly shown",
                    "yes - clearly shown",
                    "yes - it is absent",
                    "no - shown but different",
                )
            ),
            json.dumps(edit_reply),
        ]
    )
    invocation = _invocation(project_tmp, trusted, "diagnostics-replay")
    execution = _service(project_tmp, transport, "observation_first_v1").audit(invocation)

    directory = (project_tmp / invocation.request.output_dir) / "vlm"
    saved_ledger = next(directory.glob("requirement_ledger-*.json"))
    saved_plan = next(directory.glob("audit_plan-*.json"))
    kept_ledger = json.loads(saved_ledger.read_bytes())
    assert [row["id"] for row in kept_ledger["requirements"]] == [
        row.id for row in trusted.requirements
    ]
    kept_plan = json.loads(saved_plan.read_bytes())
    assert kept_plan["recommendation"] == execution.plan.recommendation.value
    assert [row["id"] for row in kept_plan["requirements"]] == [
        row.id for row in trusted.requirements
    ]
    # The receipt names only the raw replies; the replay aids never join it.
    assert {Path(item.relative_path).name for item in execution.raw_response_artifacts}.isdisjoint(
        {saved_ledger.name, saved_plan.name}
    )
