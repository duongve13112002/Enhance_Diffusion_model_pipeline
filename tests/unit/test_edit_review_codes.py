"""Closed observation diagnostics keep the same fail-closed plan, without copying prompt text."""

from image_correction.audit_plan import EditOperationKind, RegionSelection
from image_correction.observation_audit import EditProposal, assemble_audit_plan
from tests.unit.test_observation_audit import (
    ABSENT,
    SAT,
    WRONG,
    _verdicts,
    ledger,
    policy,
)


def test_refusal_distinguishes_missing_proposal_from_unsupported_scope() -> None:
    trusted = ledger()
    verdicts = _verdicts(SAT, SAT, ABSENT, WRONG)
    for proposals, code in (
        ({}, "edit_proposal_missing"),
        (
            {3: EditProposal("needs_human", "scene", None, "Private text.")},
            "edit_scope_or_placement_unsupported",
        ),
    ):
        reasons: list[str] = []
        plan = assemble_audit_plan(
            ledger=trusted, verdicts=verdicts, proposals=proposals, review_codes=reasons
        )
        assert reasons == [code]
        assert plan["recommendation"] == "review" and not plan["edits"]
        assert plan == assemble_audit_plan(ledger=trusted, verdicts=verdicts, proposals=proposals)


def test_ungrounded_operation_stays_in_review_without_exposing_the_instruction() -> None:
    reasons: list[str] = []
    proposal = EditProposal(
        "existing_object",
        "fox",
        EditOperationKind.ATTRIBUTE,
        "Private instruction.",
        selection=RegionSelection.ONE,
    )
    plan = assemble_audit_plan(
        ledger=ledger(tagged=False),
        verdicts=_verdicts(WRONG, SAT, ABSENT, SAT),
        proposals={0: proposal},
        policy=policy(),
        review_codes=reasons,
    )
    assert reasons == ["edit_operation_not_admissible"]
    assert plan["recommendation"] == "review" and not plan["edits"]


def test_no_op_does_not_report_a_failed_edit() -> None:
    reasons: list[str] = []
    plan = assemble_audit_plan(
        ledger=ledger(), verdicts=_verdicts(SAT, SAT, ABSENT, SAT), review_codes=reasons
    )
    assert not reasons and not plan["edits"] and not plan["open_questions"]
