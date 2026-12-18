"""T-PLACE-NA (decision 502, R-261): the independent verifier judges placer-``not_applicable`` ids.

A non-visual clause next to an ADD ("thêm cái đèn vào góc, không khí ấm cúng") may pass when the
independent post-edit verifier itself answers ``not_applicable`` for it, while two things stay
true: F1 stays closed (a placer can never make a negative, count, second-kind or attribute
clause pass by writing ``not_applicable``) and a placement passes only after independent
verification. Tests are ordered as the pre-mortem catalogue (rows 1-17), the Hypothesis
properties, then the F1 sibling forms. Doubles are labelled test-only stand-ins; nothing here is
live VLM or editor evidence.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from test_correction_pipeline import (
    PRESERVATIONS,
    edit_plan_payload,
    edit_request,
    pipeline_input,
    reviewed_plan,
)
from test_placement_verification import (
    HAIKU,
    PLACER,
    SHA,
    check_facts,
    judge,
    verifier_facts,
)
from test_placement_verification_coordinator import LISTED, run
from test_result_gate import PRESERVATIONS as GATE_PRESERVATIONS
from test_result_gate import gate, visual_report

from image_correction import placement_verification as pv
from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.candidate_coordinator import _placement_verification_policy
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineInput, SupportStatus
from image_correction.deterministic_composite import PreservationStrategyName
from image_correction.editor_contracts import RequirementBinding, RequirementDisposition
from image_correction.observation_verify import (
    NOT_APPLICABLE_ANSWER,
    OTHER_KEY,
    ObservationVerifyError,
    assemble_verification_payload,
    verification_schema,
)
from image_correction.placement_authority import (
    _PLACEMENT_RESOLUTION_KEY,
    RegistryResolvedPlacement,
)
from image_correction.result_gate import FinalResultStatus, apply_result_gate
from image_correction.verification_contracts import (
    FrozenRequirement,
    VerificationPayload,
    VerificationValidationContext,
)
from image_correction.visual_verifier import (
    VerificationRequirementInput,
    observation_prompt,
)

NA_POLICY = pv.PlacementVerificationPolicy(
    "independent", (pv.ListedVerifier(*HAIKU),), frozenset({"global"})
)
MOOD = "a mood cannot be shown"
# The kinds a ledger may carry; the policy itself refuses the first two (F1; decisions 309, 316).
NEVER_EXEMPT = ("negative", "count")
OTHER_KINDS = ("attribute", "entity", "relation", "event", "identity")


def na_checks(**changes: Any) -> pv.CheckFacts:
    """q0 satisfied, q1 a placer-not_applicable id the verifier itself judged not_applicable."""

    values: dict[str, Any] = {
        "requirements": (("q0", "satisfied"), ("q1", "not_applicable")),
        "placer_not_applicable": ("q1",),
        "kinds": (("q0", "entity"), ("q1", "global")),
        "evidence": (("q0", "seen"), ("q1", MOOD)),
        "frozen_open": ("q1",),
        "automatic_boxes": True,
    }
    values.update(changes)
    return check_facts(**values)


def na_judge(**changes: Any) -> pv.PlacementJudgement:
    values: dict[str, Any] = {"policy": NA_POLICY, "checks": na_checks()}
    values.update(changes)
    return judge(**values)


def with_kind(kind: str) -> pv.CheckFacts:
    return na_checks(kinds=(("q0", "entity"), ("q1", kind)))


def accepted(judgement: pv.PlacementJudgement) -> tuple[str, ...]:
    assert judgement.evidence is not None
    return judgement.evidence.accepted_not_applicable


# Judge level: the pre-mortem rows.


def test_the_cozy_mood_clause_passes_with_the_verifiers_own_not_applicable() -> None:
    judgement = na_judge()
    assert judgement.verified and accepted(judgement) == ("q1",)
    record = judgement.evidence.record()  # type: ignore[union-attr]
    assert record["accepted_not_applicable"] == ["q1"]
    assert record["checked_requirement_ids"] == ["q0", "q1"]
    # The satisfied path is unchanged: no accepted id, no extra key in the record.
    plain = judge()
    record = plain.evidence.record()  # type: ignore[union-attr]
    assert plain.verified and "accepted_not_applicable" not in record


def test_p1_a_mood_typed_attribute_is_refused_while_the_policy_lists_only_global() -> None:
    # The planner typing "cozy" as an attribute keeps the clause required (over-refusal, Q3).
    refused = na_judge(checks=with_kind("attribute"))
    assert refused.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    assert na_judge(checks=with_kind("global")).verified
    # The profile, not the source, decides which kind may be judged: listing it passes.
    listing = pv.PlacementVerificationPolicy(
        "independent", (pv.ListedVerifier(*HAIKU),), frozenset({"attribute"})
    )
    assert na_judge(policy=listing, checks=with_kind("attribute")).verified


@pytest.mark.parametrize("kind", [*OTHER_KINDS, *NEVER_EXEMPT])
def test_p2_the_unaccented_or_accented_mood_never_decides_only_the_stored_kind_does(
    kind: str,
) -> None:
    # "am cung" and "ấm cúng" reach the judge as the same stored ledger kind: no prompt text is
    # an input of the judge, so a spelling variant cannot move a clause onto the exempt list.
    judgement = na_judge(checks=with_kind(kind))
    assert not judgement.verified
    assert judgement.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)


def test_row_4_and_5_a_policy_listing_a_negative_or_count_kind_cannot_exist() -> None:
    for kind in NEVER_EXEMPT:
        with pytest.raises(ValueError, match="not_applicable kinds are invalid"):
            pv.PlacementVerificationPolicy(
                "independent", (pv.ListedVerifier(*HAIKU),), frozenset({"global", kind})
            )
    for bad in (["global"], {"global"}, frozenset({3})):
        with pytest.raises(ValueError, match="not_applicable kinds are invalid"):
            pv.PlacementVerificationPolicy(
                "independent",
                (pv.ListedVerifier(*HAIKU),),
                bad,  # type: ignore[arg-type]
            )


def test_p7_a_flag_the_frozen_job_does_not_hold_cannot_be_accepted() -> None:
    # Forged or mismatched flag: the plan says not_applicable but the frozen registry did not
    # keep the row open (or the reverse), so the verifier's own verdict counts for nothing.
    closed = na_judge(checks=na_checks(frozen_open=()))
    assert closed.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    unplanned = na_judge(checks=na_checks(placer_not_applicable=()))
    assert unplanned.reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)
    other_row = na_judge(checks=na_checks(frozen_open=("q0",)))
    assert other_row.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    not_automatic = na_judge(checks=na_checks(automatic_boxes=False))
    assert not_automatic.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)


def test_row_8_an_unflagged_row_answered_not_applicable_never_passes() -> None:
    # q0 was never the placer's not_applicable id: its verdict must be satisfied.
    judgement = na_judge(
        checks=na_checks(requirements=(("q0", "not_applicable"), ("q1", "not_applicable")))
    )
    assert judgement.reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)


def test_p9_same_provider_different_model_under_trust_all_is_refused_on_the_na_path() -> None:
    # trust_all makes the provenance independent for another model of the placer's provider;
    # the not_applicable path still demands a different provider (Q2).
    same_provider = verifier_facts(
        verifier=("local", "qwen35-7b"),
        members=(("local", "qwen35-7b"),),
        relation="same_provider_different_model",
        independent=True,
    )
    policy = pv.PlacementVerificationPolicy(
        "independent", (pv.ListedVerifier("local", "qwen35-7b"),), frozenset({"global"})
    )
    refused = na_judge(policy=policy, verifier=same_provider)
    assert refused.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    # The decision-502 satisfied path for the same verifier is unchanged.
    assert judge(policy=policy, verifier=same_provider).verified
    for relation in ("same_model", "same_provider_different_model"):
        assert not na_judge(verifier=verifier_facts(relation=relation)).verified


def test_row_10_a_merged_escalation_member_that_is_the_placer_is_refused() -> None:
    merged = verifier_facts(members=(HAIKU, PLACER))
    assert na_judge(verifier=merged).reasons == (pv.REASON_NOT_INDEPENDENT,)
    # A member that differs from the placer only by spelling is the same model for independence.
    assert na_judge(verifier=verifier_facts(members=(HAIKU, ("local", " QWEN35-2B")))).reasons == (
        pv.REASON_NOT_INDEPENDENT,
    )


def test_p11_the_judge_defaults_to_no_accepted_ids_for_a_pre_change_state() -> None:
    # A job resumed from state frozen before this change has no flag and no profile kinds.
    legacy = pv.PlacementVerificationPolicy("independent", (pv.ListedVerifier(*HAIKU),))
    assert legacy.not_applicable_kinds == frozenset()
    assert na_judge(policy=legacy).reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    assert (
        pv.CheckFacts(
            full_pass=True,
            trusted=True,
            decision_candidate_sha256=SHA,
            requirements=(("q0", "satisfied"),),
            preservation=("passed",),
            required_ids=("q0",),
        ).frozen_open
        == ()
    )


@pytest.mark.parametrize("note", ["", "   ", "\t\n", chr(0x200B), f" {chr(0x200B)}{chr(0xA0)} "])
def test_row_15_blank_or_zero_width_evidence_is_refused(note: str) -> None:
    judgement = na_judge(checks=na_checks(evidence=(("q0", "seen"), ("q1", note))))
    assert judgement.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    missing = na_judge(checks=na_checks(evidence=(("q0", "seen"),)))
    assert missing.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)


@pytest.mark.parametrize(
    "note",
    [
        ".",
        "?!...,;:-",
        "•©→+=",
        "ㅤ",
        "ᅟ",
        "ᅠ",
        "ﾠ",
        "่́̀",
        "‍⁠﻿",
        f"ㅤ {chr(0x115F)}\t{chr(0xFFA0)}　",
        ". ㅤ -",
    ],
    ids=[
        "dot",
        "punctuation",
        "symbols",
        "hangul-filler",
        "choseong-filler",
        "jungseong-filler",
        "halfwidth-filler",
        "combining-marks",
        "format-only",
        "filler-plus-space",
        "punctuation-plus-filler",
    ],
)
def test_n1_evidence_without_a_visible_letter_or_digit_is_refused(note: str) -> None:
    judgement = na_judge(checks=na_checks(evidence=(("q0", "seen"), ("q1", note))))
    assert judgement.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)


@pytest.mark.parametrize(
    "note",
    [
        "không khí ấm cúng không thể thấy được trong ảnh",
        "บรรยากาศอบอุ่นไม่สามารถแสดงในภาพ",
        "7",
        ". ㅤ mood",
    ],
    ids=["vietnamese", "thai", "digit", "letter-after-filler"],
)
def test_n1_real_evidence_in_any_script_still_counts(note: str) -> None:
    judgement = na_judge(checks=na_checks(evidence=(("q0", "seen"), ("q1", note))))
    assert judgement.verified, judgement.reasons
    assert accepted(judgement) == ("q1",)


def test_n2_every_merged_escalation_member_must_be_a_different_provider() -> None:
    # A merged escalation whose second verifier shares the planner's provider (a different
    # model, listed, not a placer) is independent for the satisfied path (decision 502) but
    # cannot confirm a placer-not_applicable id.
    sibling = ("local", "qwen35-7b")
    policy = pv.PlacementVerificationPolicy(
        "independent",
        (pv.ListedVerifier(*HAIKU), pv.ListedVerifier(*sibling)),
        frozenset({"global"}),
    )
    merged = verifier_facts(members=(HAIKU, sibling))
    assert judge(policy=policy, verifier=merged).verified
    refused = na_judge(policy=policy, verifier=merged)
    assert refused.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    other = ("gemini", "gemini-judge")
    clean = pv.PlacementVerificationPolicy(
        "independent",
        (pv.ListedVerifier(*HAIKU), pv.ListedVerifier(*other)),
        frozenset({"global"}),
    )
    assert na_judge(policy=clean, verifier=verifier_facts(members=(HAIKU, other))).verified


def test_p16_the_verdict_text_is_not_a_license_and_a_failed_gate_still_refuses() -> None:
    # A not_applicable whose evidence describes a violation passes only for a listed kind; for
    # any other kind the kind check refuses it. The reply text never lifts the gate: a verifier
    # that reports a new issue makes the result gate give less than the full pass.
    violation = (("q0", "seen"), ("q1", "the item is missing"))
    assert na_judge(checks=with_kind("entity")).reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    entity_note = na_checks(kinds=(("q0", "entity"), ("q1", "entity")), evidence=violation)
    assert na_judge(checks=entity_note).reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    assert na_judge(checks=na_checks(full_pass=False)).reasons == (
        pv.REASON_VERIFICATION_INCOMPLETE,
    )
    assert na_judge(checks=na_checks(trusted=False)).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)


def test_row_17_a_missing_report_or_checks_never_passes() -> None:
    assert na_judge(verifier=None).reasons == (pv.REASON_VERIFICATION_MISSING,)
    assert na_judge(checks=None).reasons == (pv.REASON_VERIFICATION_MISSING,)


def test_a_duplicated_report_row_or_omitted_open_row_never_passes() -> None:
    twice = na_checks(
        requirements=(("q0", "satisfied"), ("q1", "not_applicable"), ("q1", "not_applicable"))
    )
    assert na_judge(checks=twice).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)
    omitted = na_checks(requirements=(("q0", "satisfied"),))
    assert na_judge(checks=omitted).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)


@pytest.mark.parametrize("status", ["violated", "unverifiable", "Not_Applicable", "n/a", ""])
def test_a_placer_not_applicable_id_answered_otherwise_is_refused(status: str) -> None:
    changed = na_checks(requirements=(("q0", "satisfied"), ("q1", status)))
    assert not na_judge(checks=changed).verified


def test_the_exemption_is_per_id_so_one_unconfirmed_id_blocks_the_pass() -> None:
    both = na_checks(
        requirements=(("q0", "not_applicable"), ("q1", "not_applicable")),
        placer_not_applicable=("q0", "q1"),
        kinds=(("q0", "entity"), ("q1", "global")),
        evidence=(("q0", "x"), ("q1", MOOD)),
        frozen_open=("q0", "q1"),
    )
    assert na_judge(checks=both).reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    listing = pv.PlacementVerificationPolicy(
        "independent", (pv.ListedVerifier(*HAIKU),), frozenset({"global", "entity"})
    )
    judgement = na_judge(policy=listing, checks=both)
    assert judgement.verified and accepted(judgement) == ("q0", "q1")


# check_facts: the facts come from stored evidence and the frozen state.


def stored_facts(**changes: Any) -> pv.CheckFacts | None:
    from test_placement_verification import EDITS, KINDS, REQUIREMENTS, _decision, _visual

    plan = [dict(item) for item in REQUIREMENTS]
    plan[0]["status"] = "not_applicable"
    values: dict[str, Any] = {
        "decision": _decision(),
        "visual": _visual(
            {"e": "not_applicable", "c": "satisfied", "r": "satisfied"}, evidence={"e": MOOD}
        ),
        "stored_requirements": plan,
        "stored_edits": EDITS,
        "ledger_kinds": {**KINDS, "e": "global"},
        "frozen_open": ("e",),
        "automatic_boxes": True,
    }
    values.update(changes)
    return pv.check_facts(**values)


def test_check_facts_carries_the_ledger_kind_the_evidence_and_the_frozen_state() -> None:
    facts = stored_facts()
    assert facts is not None and facts.plan_bound
    assert facts.placer_not_applicable == ("e",)
    assert dict(facts.kinds)["e"] == "global" and dict(facts.evidence)["e"] == MOOD
    assert facts.frozen_open == ("e",) and facts.automatic_boxes is True
    policy = pv.PlacementVerificationPolicy(
        "independent", (pv.ListedVerifier(*HAIKU),), frozenset({"global"})
    )
    assert judge(policy=policy, checks=facts).verified
    # The ledger kind is the stored one: a clause the ledger typed entity is not exempt.
    typed = stored_facts(ledger_kinds={"e": "entity", "c": "count", "r": "relation"})
    assert typed is not None
    assert judge(policy=policy, checks=typed).reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)


def test_check_facts_never_reads_a_truthy_non_bool_as_an_automatic_job() -> None:
    for value in (1, "yes", object()):
        facts = stored_facts(automatic_boxes=value)
        assert facts is not None and facts.automatic_boxes is False


# Config and policy.


def test_the_policy_is_built_from_the_profile_list_and_nothing_else() -> None:
    from image_correction.config import PostEditVerificationSettings

    block = PostEditVerificationSettings.model_validate(
        {
            "pass_policy": "independent",
            "verifiers": [{"provider_id": "claude", "model_id": "claude-haiku-5-5"}],
            "not_applicable_kinds": ["global", "attribute"],
        }
    )
    policy = _placement_verification_policy(SimpleNamespace(post_edit_verification=block))
    assert policy.not_applicable_kinds == frozenset({"global", "attribute"})


# Contracts and the result gate.


def test_p11_a_frozen_requirement_from_before_the_change_defaults_to_closed() -> None:
    old = FrozenRequirement.model_validate(
        {"requirement_id": "q1", "mandatory": True, "applicable": False}
    )
    assert old.placer_not_applicable is False
    assert "placer_not_applicable" not in old.model_dump(mode="json")
    open_row = FrozenRequirement(requirement_id="q1", mandatory=True, placer_not_applicable=True)
    assert open_row.model_dump(mode="json")["placer_not_applicable"] is True
    for flag in (1, "true", None):
        with pytest.raises(ValidationError):
            FrozenRequirement.model_validate(
                {"requirement_id": "q1", "mandatory": True, "placer_not_applicable": flag}
            )


def test_a_flagged_requirement_that_is_not_applicable_cannot_exist() -> None:
    with pytest.raises(ValidationError, match="stays open"):
        FrozenRequirement(
            requirement_id="q1", mandatory=True, applicable=False, placer_not_applicable=True
        )


def flagged_requirements(flag: bool) -> tuple[FrozenRequirement, FrozenRequirement]:
    return (
        FrozenRequirement(requirement_id="mandatory-1", mandatory=True, placer_not_applicable=flag),
        FrozenRequirement(requirement_id="optional-1", mandatory=False),
    )


def not_applicable_report(requirement_id: str = "mandatory-1") -> Any:
    report = visual_report()
    checks = tuple(
        item.model_copy(update={"status": RequirementStatus.NOT_APPLICABLE})
        if item.requirement_id == requirement_id
        else item
        for item in report.payload.checks
    )
    return report.model_copy(
        update={"payload": report.payload.model_copy(update={"checks": checks})}
    )


def test_gate_coverage_accepts_not_applicable_on_a_flagged_row_only() -> None:
    report = not_applicable_report()
    flagged = apply_result_gate(gate(report, requirements=flagged_requirements(True)))
    assert "verification_applicability_invalid" not in flagged.reason_codes
    # An applicable row that is not flagged must still be answered, never not_applicable.
    plain = apply_result_gate(gate(report, requirements=flagged_requirements(False)))
    assert plain.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert "verification_applicability_invalid" in plain.reason_codes
    # Another row answering not_applicable is no coverage either, flagged row or not.
    other = apply_result_gate(
        gate(not_applicable_report("optional-1"), requirements=flagged_requirements(True))
    )
    assert "verification_applicability_invalid" in other.reason_codes


def test_the_payload_contract_allows_not_applicable_only_on_a_flagged_open_row() -> None:
    report = not_applicable_report()
    raw = report.payload.model_dump(mode="json")

    def validate(flag: bool) -> VerificationPayload:
        context = VerificationValidationContext(
            requirements=flagged_requirements(flag), preservation_goals=GATE_PRESERVATIONS
        )
        return VerificationPayload.validate_payload(raw, context=context)

    assert validate(True).checks[0].status is RequirementStatus.NOT_APPLICABLE
    with pytest.raises(ValueError, match="cannot be marked not_applicable"):
        validate(False)


# The verifier request: a uniform offer, an application-owned flag.


def requirement_input(**changes: Any) -> VerificationRequirementInput:
    values: dict[str, Any] = {
        "requirement_id": "q1",
        "kind": "global",
        "text": "The room feels cozy.",
        "mandatory": True,
    }
    values.update(changes)
    return VerificationRequirementInput(**values)


def test_the_request_input_defaults_off_and_keeps_both_flags_off_the_wire() -> None:
    plain = requirement_input()
    assert (plain.placer_not_applicable, plain.offer_not_applicable) == (False, False)
    dumped = plain.model_dump(mode="json")
    assert "placer_not_applicable" not in dumped and "offer_not_applicable" not in dumped
    both = requirement_input(placer_not_applicable=True, offer_not_applicable=True)
    assert both.model_dump(mode="json")["offer_not_applicable"] is True


@pytest.mark.parametrize("kind", ["negative", "count"])
def test_the_offer_is_never_made_on_a_negative_or_count_row(kind: str) -> None:
    with pytest.raises(ValidationError, match="never offered on a negative or count row"):
        requirement_input(kind=kind, offer_not_applicable=True, count_text="2 lamps")
    with pytest.raises(ValidationError):
        requirement_input(kind="entity", offer_not_applicable=True, count_source=True)


def test_an_offer_or_flag_on_an_inapplicable_row_is_refused() -> None:
    for flag in ("offer_not_applicable", "placer_not_applicable"):
        with pytest.raises(ValidationError, match="applicable requirement"):
            requirement_input(applicable=False, **{flag: True})


def observation_request(*rows: VerificationRequirementInput) -> Any:
    from test_visual_verifier import verification_request

    base = verification_request()
    return base.model_copy(update={"requirements": rows, "references": ()})


def test_the_observation_schema_offers_the_answer_uniformly_on_listed_kinds() -> None:
    flagged = requirement_input(
        requirement_id="q1", placer_not_applicable=True, offer_not_applicable=True
    )
    unflagged = requirement_input(
        requirement_id="q2", text="The lamp is warm.", kind="global", offer_not_applicable=True
    )
    unlisted = requirement_input(requirement_id="q3", text="A lamp.", kind="entity")
    request = observation_request(flagged, unflagged, unlisted)
    prompt = observation_prompt(request)
    properties = prompt.response_schema["properties"]
    # Blind: the flagged and the unflagged listed row carry the identical answer enum.
    assert NOT_APPLICABLE_ANSWER in properties["r0"]["properties"]["answer"]["enum"]
    assert properties["r0"]["properties"]["answer"] == properties["r1"]["properties"]["answer"]
    assert NOT_APPLICABLE_ANSWER not in properties["r2"]["properties"]["answer"]["enum"]
    assert "nothing that CANDIDATE could visibly show" in prompt.system_text
    # No offered row, no extra system text: a call without the feature is unchanged.
    plain = observation_prompt(observation_request(unlisted))
    assert "nothing that CANDIDATE could visibly show" not in plain.system_text
    assert NOT_APPLICABLE_ANSWER not in json.dumps(plain.response_schema)


def test_row_3_13_14_the_answer_token_is_exact_and_only_offered_rows_may_use_it() -> None:
    rows = (("q1", "The room feels cozy.", True, True, RequirementKind.GLOBAL),)
    goals = (("keep-1", "lakeside house", True),)

    def reply(answer: str) -> dict[str, Any]:
        return {
            "r0": {"requirement": "The room feels cozy.", "evidence": MOOD, "answer": answer},
            "p0": {
                "requirement": "keep as in SOURCE: lakeside house",
                "evidence": "Unchanged.",
                "answer": "yes - still the same",
            },
            OTHER_KEY: {"evidence": "Nothing else changed.", "answer": "no other damage"},
        }

    def assemble(answer: str, **offer: Any) -> dict[str, Any]:
        return assemble_verification_payload(
            reply(answer), requirements=rows, preservation_goals=goals, **offer
        )

    offer = {"offered_ids": frozenset({"q1"}), "placer_not_applicable_ids": frozenset({"q1"})}
    assert assemble(NOT_APPLICABLE_ANSWER, **offer)["checks"][0]["status"] == "not_applicable"
    for token in (
        NOT_APPLICABLE_ANSWER + "\n",
        f" {NOT_APPLICABLE_ANSWER}",
        NOT_APPLICABLE_ANSWER.upper(),
        "N/A",
        "none",
        "skip",
        "not applicable",
    ):
        with pytest.raises(ObservationVerifyError, match="not allowed"):
            assemble(token, **offer)
    # Not offered: the token is not in the enum at all.
    with pytest.raises(ObservationVerifyError, match="not allowed"):
        assemble(NOT_APPLICABLE_ANSWER)


def test_row_8_an_offered_unflagged_row_answered_not_applicable_reads_unverifiable() -> None:
    rows = (("q1", "The room feels cozy.", True, True, RequirementKind.GLOBAL),)
    value = {
        "r0": {
            "requirement": "The room feels cozy.",
            "evidence": MOOD,
            "answer": NOT_APPLICABLE_ANSWER,
        },
        OTHER_KEY: {"evidence": "Nothing else changed.", "answer": "no other damage"},
    }
    payload = assemble_verification_payload(
        value,
        requirements=rows,
        preservation_goals=(),
        offered_ids=frozenset({"q1"}),
        placer_not_applicable_ids=frozenset(),
    )
    assert payload["checks"][0]["status"] == "unverifiable"
    # The same reply on a flagged row stays not_applicable, and an unknown id is refused.
    flagged = assemble_verification_payload(
        value,
        requirements=rows,
        preservation_goals=(),
        offered_ids=frozenset({"q1"}),
        placer_not_applicable_ids=frozenset({"q1"}),
    )
    assert flagged["checks"][0]["status"] == "not_applicable"
    with pytest.raises(ObservationVerifyError, match="unknown requirement"):
        assemble_verification_payload(
            value,
            requirements=rows,
            preservation_goals=(),
            offered_ids=frozenset({"q1"}),
            placer_not_applicable_ids=frozenset({"zz"}),
        )


@pytest.mark.parametrize("kind", [RequirementKind.NEGATIVE, RequirementKind.COUNT])
def test_rows_4_5_the_schema_refuses_an_offer_on_a_negative_or_count_row(
    kind: RequirementKind,
) -> None:
    with pytest.raises(ObservationVerifyError, match="plain row"):
        verification_schema((("no plants", True, kind),), (), offered=frozenset({0}))
    with pytest.raises(ObservationVerifyError, match="plain row"):
        verification_schema(
            (("a lamp", False, RequirementKind.ENTITY),), (), offered=frozenset({0})
        )
    with pytest.raises(ObservationVerifyError, match="plain row"):
        verification_schema((("a lamp", True, RequirementKind.ENTITY),), (), offered=frozenset({4}))
    with pytest.raises(ObservationVerifyError, match="plain row"):
        verification_schema(
            (("a lamp", True, RequirementKind.ENTITY),),
            (),
            offered=frozenset({0}),
            generation=True,
        )


def test_the_full_payload_protocol_shows_the_offer_and_never_the_placer_flag() -> None:
    import asyncio

    from test_visual_verifier import RecordingTransport, valid_output, verifier

    flagged = requirement_input(
        requirement_id="requirement-1",
        text="The cap has the approved emblem.",
        kind="global",
        placer_not_applicable=True,
        offer_not_applicable=True,
    )
    request = observation_request(flagged)
    output = valid_output()
    output["checks"] = [output["checks"][0] | {"status": "not_applicable"}]  # type: ignore[index]
    transport = RecordingTransport(output)
    report = asyncio.run(verifier(transport).verify_live(request))
    assert report.payload.checks[0].status is RequirementStatus.NOT_APPLICABLE
    text = transport.calls[0].user_text
    assert '"offer_not_applicable":true' in text and "placer_not_applicable" not in text


def test_the_same_reply_on_an_unflagged_row_is_a_contract_failure_not_a_pass() -> None:
    import asyncio

    from test_visual_verifier import RecordingTransport, valid_output, verifier

    from image_correction.visual_verifier import VisualVerifierError

    request = observation_request(
        requirement_input(
            requirement_id="requirement-1",
            text="The cap has the approved emblem.",
            kind="global",
            offer_not_applicable=True,
        )
    )
    output = valid_output()
    output["checks"] = [output["checks"][0] | {"status": "not_applicable"}]  # type: ignore[index]
    with pytest.raises(VisualVerifierError) as error:
        asyncio.run(verifier(RecordingTransport(output)).verify_live(request))
    assert error.value.code == "visual_verifier_output_invalid"


def test_generation_verification_has_no_placer_not_applicable_rows() -> None:
    from image_correction.visual_verifier import GenerationVerificationRequest

    for flag in ("placer_not_applicable", "offer_not_applicable"):
        row = requirement_input(**{flag: True})
        with pytest.raises(ValidationError):
            GenerationVerificationRequest.model_validate(
                {
                    "request_id": "g1",
                    "original_prompt": "a lamp",
                    "requirements": [row.model_dump()],
                }
            )


# The pipeline verifier opens the rows.


def pipeline_verifier(kinds: frozenset[str]) -> Any:
    from image_correction.visual_composition import PipelineVisualVerifier

    verifier = object.__new__(PipelineVisualVerifier)
    verifier._not_applicable_kinds = kinds  # type: ignore[attr-defined]
    return verifier


def test_the_pipeline_verifier_offers_uniformly_and_flags_only_the_open_rows() -> None:
    from image_correction.visual_composition import VisualCompositionError

    closed = requirement_input(requirement_id="q1", applicable=False)
    open_row = requirement_input(requirement_id="q2")
    listed = requirement_input(requirement_id="q3", text="A warm light.")
    unlisted = requirement_input(requirement_id="q4", kind="entity", text="A lamp.")
    negative = requirement_input(requirement_id="q5", kind="negative", text="No plants.")
    counted = requirement_input(
        requirement_id="q6", kind="count", text="2 lamps", count_text="2 lamps"
    )
    rows = (closed, open_row, listed, unlisted, negative, counted)
    opened = pipeline_verifier(frozenset({"global", "negative", "count"}))._open_rows(
        rows, frozenset({"q1", "q2"}), frozenset()
    )
    by_id = {item.requirement_id: item for item in opened}
    # q1 was frozen inapplicable and flagged: it becomes an asked (applicable) open row.
    assert by_id["q1"].applicable and by_id["q1"].placer_not_applicable
    assert by_id["q2"].placer_not_applicable and by_id["q2"].offer_not_applicable
    assert by_id["q3"].offer_not_applicable and not by_id["q3"].placer_not_applicable
    assert not by_id["q4"].offer_not_applicable
    # A profile that listed negative or count (it cannot) still gets no offer on those rows.
    assert not by_id["q5"].offer_not_applicable and not by_id["q6"].offer_not_applicable
    with pytest.raises(VisualCompositionError):
        pipeline_verifier(frozenset({"global"}))._open_rows(rows, frozenset({"zz"}), frozenset())
    # A row pending a reference is not asked yet, so it is never opened.
    pending = pipeline_verifier(frozenset({"global"}))._open_rows(
        (open_row,), frozenset({"q2"}), frozenset({"q2"})
    )
    assert not pending[0].placer_not_applicable


def test_without_listed_kinds_the_pipeline_verifier_offers_nothing() -> None:
    rows = (requirement_input(requirement_id="q2"),)
    opened = pipeline_verifier(frozenset())._open_rows(rows, frozenset({"q2"}), frozenset())
    assert opened[0].placer_not_applicable and not opened[0].offer_not_applicable


# The pipeline input: the third frozen state, minted for an automatic boxes placement only.


def mood_plan() -> Any:
    payload = edit_plan_payload()
    payload["requirements"].append(  # type: ignore[attr-defined]
        {
            "id": "q2",
            "kind": "global",
            "text": "The mood is cozy.",
            "source": {"kind": "user_prompt", "ref": "original_prompt", "span": "a person"},
            "depends_on": [],
            "status": "not_applicable",
            "evidence": "A mood cannot be shown.",
            "observation_type": "not_applicable",
        }
    )
    return reviewed_plan(payload)


def input_with(
    requirements: tuple[FrozenRequirement, ...], **changes: Any
) -> CorrectionPipelineInput:
    replay = mood_plan()
    values: dict[str, Any] = {
        "job_id": "job-1",
        "reviewed_plan": replay,
        "config_sha256": replay.provenance.config_sha256,
        "support_status": SupportStatus.READY,
        "edit_request": edit_request(replay),
        "requirements": requirements,
        "preservation_goals": PRESERVATIONS,
        "requested_preservation_mode": "semantic",
        "preservation_strategy": PreservationStrategyName.NATIVE_ONLY,
    }
    return CorrectionPipelineInput(**{**values, **changes})


def frozen(
    q2_applicable: bool, q2_flag: bool, q1_flag: bool = False
) -> tuple[FrozenRequirement, ...]:
    return (
        FrozenRequirement(requirement_id="q1", mandatory=True, placer_not_applicable=q1_flag),
        FrozenRequirement(
            requirement_id="q2",
            mandatory=True,
            applicable=q2_applicable,
            placer_not_applicable=q2_flag,
        ),
    )


def test_p7_the_open_state_is_legal_only_for_an_automatic_not_applicable_plan_row() -> None:
    assert input_with(frozen(False, False)).automatic_placement is False
    opened = input_with(frozen(True, True), automatic_placement=True)
    assert opened.automatic_placement is True
    # The pre-change shape: an unflagged applicable row for a plan not_applicable is refused.
    for requirements, flag in (
        (frozen(True, False), False),
        (frozen(True, False), True),
        # Flagged without the automatic placement job (F4, editor-placed, human review).
        (frozen(True, True), False),
        # Flagged on a row the plan did not write not_applicable (violated q1).
        (frozen(False, False, q1_flag=True), True),
        (frozen(True, True, q1_flag=True), True),
    ):
        with pytest.raises(ValueError, match="applicability"):
            input_with(requirements, automatic_placement=flag)


def test_p7_a_flag_on_an_id_absent_from_the_plan_is_refused() -> None:
    absent = (
        *frozen(True, True),
        FrozenRequirement(requirement_id="zz", mandatory=True, placer_not_applicable=True),
    )
    with pytest.raises(ValueError, match="complete reviewed plan"):
        input_with(absent, automatic_placement=True)


def test_p11_a_pre_change_pipeline_input_has_no_automatic_placement() -> None:
    work = pipeline_input()
    assert work.automatic_placement is False
    assert "automatic_placement" not in work.model_dump(mode="json")
    assert all(item.placer_not_applicable is False for item in work.requirements)
    with pytest.raises(ValidationError):
        CorrectionPipelineInput.model_validate(
            {**{k: getattr(work, k) for k in type(work).model_fields}, "automatic_placement": 1}
        )


def test_the_withheld_kwargs_pass_the_open_ids_only_when_there_are_any() -> None:
    from image_correction.correction_pipeline import _withheld_kwargs

    assert _withheld_kwargs(pipeline_input()) == {}
    opened = input_with(frozen(True, True), automatic_placement=True)
    request = opened.edit_request
    assert request is not None
    assert [item.requirement_id for item in request.requirements] == ["q1"]
    open_kwargs = {"placer_not_applicable_ids": frozenset({"q2"})}
    assert _withheld_kwargs(opened) == {**open_kwargs, "withheld_requirement_ids": ("q2",)}

    # If the editor already sees the reviewed row, verification only needs its placer flag.
    goal = RequirementBinding(
        requirement_id="q2",
        text="The mood is cozy.",
        disposition=RequirementDisposition.PROTECT,
        mandatory=True,
    )
    with_row = request.model_copy(update={"requirements": (*request.requirements, goal)})
    assert _withheld_kwargs(opened.model_copy(update={"edit_request": with_row})) == open_kwargs


# The registry mint and the support assembly.


def test_the_registry_authority_is_automatic_only_when_minted_so() -> None:
    from test_missing_object_placement import _support_placement_authority  # noqa: F401

    now = datetime.now(UTC)

    def build(**changes: Any) -> RegistryResolvedPlacement:
        values: dict[str, Any] = {
            "job_id": "j",
            "actor_id": "a",
            "proposal_id": "p",
            "proposal_sha256": "a" * 64,
            "config_sha256": "b" * 64,
            "policy_sha256": "c" * 64,
            "plan_sha256": "d" * 64,
            "edit_ids": frozenset({"e"}),
            "region_ids": frozenset({"r"}),
            "deadline_at": now + timedelta(minutes=1),
            "evaluated_at": now,
            "service_id": "s",
            "capability_id": "c",
            "editor_seed": None,
            "_key": _PLACEMENT_RESOLUTION_KEY,
        }
        values.update(changes)
        return RegistryResolvedPlacement(**values)

    assert build().automatic is False
    assert build(automatic=True).automatic is True
    for bad in (1, "yes", None):
        with pytest.raises(TypeError, match="automatic flag"):
            build(automatic=bad)
    with pytest.raises(TypeError, match="registry resolution"):
        build(automatic=True, _key=object())


def test_support_assembly_opens_a_row_only_for_an_automatic_authority() -> None:
    import test_missing_object_placement as base

    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.editor_contracts import MaskTransport
    from image_correction.support_assembly import assemble_correction_pipeline_input

    executor = base.SamExecutor((base._mask((0, 4, 8, 8)),))
    request = base._frozen_support_request(base.ON_TABLE, MaskTransport.NATIVE_MASK, executor.masks)
    plan = request.reviewed_plan.plan
    # Test-only: the entity row is relabelled not_applicable the way a placer would write it.
    marked = replace(
        request,
        reviewed_plan=request.reviewed_plan.model_copy(
            update={
                "plan": plan.model_copy(
                    update={
                        "requirements": tuple(
                            item.model_copy(update={"status": RequirementStatus.NOT_APPLICABLE})
                            if item.kind is RequirementKind.ENTITY
                            else item
                            for item in plan.requirements
                        )
                    }
                )
            }
        ),
    )
    entity = next(item.id for item in plan.requirements if item.kind is RequirementKind.ENTITY)

    def authority(automatic: bool | None) -> Any:
        if automatic is None:
            return None
        now = datetime.now(UTC)
        assert marked.evidence is not None and marked.capabilities is not None
        return RegistryResolvedPlacement(
            job_id=marked.job_id,
            actor_id="reviewer-1",
            proposal_id="proposal-na",
            proposal_sha256="a" * 64,
            config_sha256=marked.reviewed_plan.provenance.config_sha256,
            policy_sha256=base.assembly_module.policy_sha256(marked.policy),
            plan_sha256=marked.reviewed_plan.provenance.plan_sha256,
            edit_ids=frozenset(edit.id for edit in marked.reviewed_plan.plan.edits),
            region_ids=marked.evidence.approved_placement_region_ids,
            deadline_at=now + timedelta(minutes=1),
            evaluated_at=now,
            service_id="editor-na",
            capability_id=marked.capabilities.capability_id,
            editor_seed=marked.editor_seed,
            automatic=automatic,
            _key=_PLACEMENT_RESOLUTION_KEY,
        )

    def flags(automatic: bool | None) -> tuple[Any, ...]:
        work = assemble_correction_pipeline_input(
            marked,
            sam_executor=executor,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            min_host_contact_fraction=base.DEV_HOST_CONTACT,
            placement_authority=authority(automatic),
            host_contact_base_fraction=1.0,
        )
        row = next(item for item in work.requirements if item.requirement_id == entity)
        return (row.applicable, row.placer_not_applicable, work.automatic_placement)

    assert flags(True) == (True, True, True)
    # An F4 child resolution, a missing authority: the row stays inapplicable as planned.
    assert flags(False) == (False, False, False)
    assert flags(None) == (False, False, False)


# The coordinator, end to end: real stored evidence, the real result gate, labelled doubles.


def open_not_applicable(result: Any, requirement_id: str = "q0", note: str = MOOD) -> Any:
    """The report answers the open id not_applicable and the frozen registry keeps it open."""

    from test_result_gate import BLOCK_OPTIONAL_CHECKS

    from image_correction.result_gate import CandidateExecutionStatus, ResultGateInput

    visual = result.visual_report
    status = type(visual.payload.checks[0].status).NOT_APPLICABLE
    checks = tuple(
        item.model_copy(update={"status": status, "evidence": note})
        if item.requirement_id == requirement_id
        else item
        for item in visual.payload.checks
    )
    report = visual.model_copy(
        update={"payload": visual.payload.model_copy(update={"checks": checks})}
    )
    registries = result.frozen_registries
    registries = registries.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(update={"placer_not_applicable": True})
                if item.requirement_id == requirement_id
                else item
                for item in registries.requirements
            )
        }
    )
    decision = apply_result_gate(
        ResultGateInput(
            execution_status=CandidateExecutionStatus.READY,
            requirements=registries.requirements,
            preservation_goals=registries.preservation_goals,
            preservation_mode="semantic",
            optional_policy=BLOCK_OPTIONAL_CHECKS,
            technical_report=result.technical_report,
            visual_report=report,
        )
    )
    return result.model_copy(
        update={
            "visual_report": report,
            "frozen_registries": registries,
            "final_decision": decision,
        }
    )


def mark_entity_not_applicable(plan: dict[str, Any]) -> None:
    plan["requirements"][0]["status"] = "not_applicable"


def policy_for(kinds: frozenset[str]) -> pv.PlacementVerificationPolicy:
    return replace(LISTED, not_applicable_kinds=kinds)


async def settle(project_tmp: Path, name: str, kinds: frozenset[str], **changes: Any) -> Any:
    mutate = changes.pop("mutate", open_not_applicable)
    return await run(
        project_tmp,
        name,
        policy=policy_for(kinds),
        mutate_result=mutate,
        plan_changes=mark_entity_not_applicable,
        **changes,
    )


@pytest.mark.asyncio
async def test_the_coordinator_completes_an_open_not_applicable_the_policy_lists(
    project_tmp: Path,
) -> None:
    from test_automatic_mode import disposition

    store, final = await settle(project_tmp, "na-listed", frozenset({"entity"}))
    assert final.state is CorrectionJobState.COMPLETED, disposition(store, final.job_id)
    record = disposition(store, final.job_id)
    assert pv.PLACEMENT_INDEPENDENTLY_VERIFIED in record["reason_codes"]
    assert record["placement_verification"]["accepted_not_applicable"] == ["q0"]
    assert len(record["placement_verification"]["checked_requirement_ids"]) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kinds", [frozenset(), frozenset({"global"}), frozenset({"attribute", "relation"})]
)
async def test_the_coordinator_refuses_an_open_not_applicable_of_an_unlisted_kind(
    project_tmp: Path, kinds: frozenset[str]
) -> None:
    from test_placement_verification_coordinator import assert_refused

    store, final = await settle(project_tmp, "na-unlisted", kinds)
    assert_refused(store, final, pv.REASON_UNCONFIRMED_NOT_APPLICABLE)


@pytest.mark.asyncio
async def test_the_coordinator_refuses_blank_evidence_even_for_a_listed_kind(
    project_tmp: Path,
) -> None:
    from test_placement_verification_coordinator import assert_refused

    def blank(result: Any) -> Any:
        return open_not_applicable(result, note=" ")

    store, final = await settle(project_tmp, "na-blank", frozenset({"entity"}), mutate=blank)
    assert_refused(store, final, pv.REASON_UNCONFIRMED_NOT_APPLICABLE)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provenance",
    [
        {"verifier_provider_id": "qwen", "verifier_model_id": "qwen-large"},
    ],
)
async def test_the_coordinator_refuses_a_verifier_that_is_not_a_different_provider(
    project_tmp: Path, provenance: dict[str, Any]
) -> None:
    from test_automatic_mode import disposition

    policy = replace(
        LISTED,
        verifiers=(pv.ListedVerifier("qwen", "qwen-large"),),
        not_applicable_kinds=frozenset({"entity"}),
    )
    store, final = await run(
        project_tmp,
        "na-same-provider",
        policy=policy,
        mutate_result=open_not_applicable,
        plan_changes=mark_entity_not_applicable,
        provenance={"independence_scope": "trust_all", **provenance},
    )
    record = disposition(store, final.job_id)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED, record
    assert pv.PLACEMENT_INDEPENDENTLY_VERIFIED not in record["reason_codes"]


@pytest.mark.asyncio
async def test_an_open_not_applicable_never_passes_without_a_placement_judgement(
    project_tmp: Path,
) -> None:
    # The unjudged guard: with no placement policy the automatic pass is refused, never
    # reached through the gate's coverage alone.
    from test_automatic_mode import disposition

    store, final = await run(
        project_tmp,
        "na-no-policy",
        policy=None,
        mutate_result=open_not_applicable,
        plan_changes=mark_entity_not_applicable,
    )
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert (
        pv.PLACEMENT_INDEPENDENTLY_VERIFIED not in disposition(store, final.job_id)["reason_codes"]
    )


@pytest.mark.asyncio
async def test_n3_a_pass_holding_an_open_not_applicable_is_blocked_by_the_guard_alone(
    project_tmp: Path,
) -> None:
    # No planning artifact is frozen, so the job holds no automatic placement: G17 and the
    # decision-502 pass condition both stay out of the way and only
    # ``_answered_open_not_applicable`` stands between the gate's coverage and the pass.
    from test_automatic_mode import disposition

    store, final = await run(
        project_tmp,
        "na-guard-alone",
        policy=policy_for(frozenset({"entity"})),
        seeded=False,
        mutate_result=open_not_applicable,
        plan_changes=mark_entity_not_applicable,
    )
    record = disposition(store, final.job_id)
    assert final.state is not CorrectionJobState.COMPLETED, record
    assert final.reason_code != "candidate_accepted_automatically"
    assert pv.PLACEMENT_INDEPENDENTLY_VERIFIED not in record["reason_codes"]


def test_the_open_row_guard_reads_only_the_frozen_flag_and_the_report() -> None:
    from image_correction.candidate_coordinator import _answered_open_not_applicable

    class Check:
        def __init__(self, requirement_id: str, status: RequirementStatus) -> None:
            self.requirement_id, self.status = requirement_id, status

    def result(frozen_flag: bool, status: RequirementStatus, report: bool = True) -> Any:
        from types import SimpleNamespace

        registries = SimpleNamespace(
            requirements=(SimpleNamespace(requirement_id="q", placer_not_applicable=frozen_flag),)
        )
        visual = SimpleNamespace(payload=SimpleNamespace(checks=(Check("q", status),)))
        return SimpleNamespace(
            frozen_registries=registries, visual_report=visual if report else None
        )

    assert _answered_open_not_applicable(result(True, RequirementStatus.NOT_APPLICABLE))
    assert not _answered_open_not_applicable(result(False, RequirementStatus.NOT_APPLICABLE))
    assert not _answered_open_not_applicable(result(True, RequirementStatus.SATISFIED))
    assert not _answered_open_not_applicable(result(True, RequirementStatus.NOT_APPLICABLE, False))


# Hypothesis: strict monotonicity and no exemption leak (the oracle equivalence is in
# test_placement_verification.py::test_verified_iff_every_condition_holds).

NA_BREAKERS: dict[str, dict[str, Any]] = {
    "kind_attribute": {"checks": with_kind("attribute")},
    "kind_negative": {"checks": with_kind("negative")},
    "kind_count": {"checks": with_kind("count")},
    "blank_evidence": {"checks": na_checks(evidence=(("q0", "seen"), ("q1", " ")))},
    "no_evidence": {"checks": na_checks(evidence=())},
    "unflagged_plan": {"checks": na_checks(placer_not_applicable=())},
    "frozen_closed": {"checks": na_checks(frozen_open=())},
    "not_automatic": {"checks": na_checks(automatic_boxes=False)},
    "same_provider": {"verifier": verifier_facts(relation="same_provider_different_model")},
    "same_model": {"verifier": verifier_facts(relation="same_model")},
    "member_is_placer": {"verifier": verifier_facts(members=(HAIKU, PLACER))},
    "policy_without_kind": {
        "policy": pv.PlacementVerificationPolicy(
            "independent", (pv.ListedVerifier(*HAIKU),), frozenset({"entity"})
        )
    },
    "legacy_policy": {
        "policy": pv.PlacementVerificationPolicy("independent", (pv.ListedVerifier(*HAIKU),))
    },
    "gate_not_full": {"checks": na_checks(full_pass=False)},
    "other_candidate": {"checks": na_checks(decision_candidate_sha256="d" * 64)},
    "preservation_failed": {"checks": na_checks(preservation=("failed",))},
    "plan_unbound": {"checks": na_checks(plan_bound=False)},
}


@given(st.lists(st.sampled_from(sorted(NA_BREAKERS)), min_size=1, max_size=4))
def test_property_any_broken_na_condition_turns_a_verified_pass_into_a_refusal(
    picked: list[str],
) -> None:
    assert na_judge().verified
    merged: dict[str, Any] = {}
    for name in picked:
        # Breakers on the same input overlap: the later one replaces the earlier checks, so
        # the single-breaker case is checked first and the merged case stays refused too.
        assert not na_judge(**NA_BREAKERS[name]).verified
        merged.update(NA_BREAKERS[name])
    assert not na_judge(**merged).verified


@given(
    kind=st.sampled_from([*OTHER_KINDS, *NEVER_EXEMPT]),
    listed=st.sets(st.sampled_from(["global", "entity", "relation", "event"])),
    status=st.sampled_from(["satisfied", "violated", "unverifiable", "not_applicable"]),
)
def test_property_no_exemption_leaks_beyond_the_listed_global_kind(
    kind: str, listed: set[str], status: str
) -> None:
    # With ``not_applicable_kinds == {global}`` no other kind is ever accepted as
    # not_applicable; any other listing never exempts a negative or count kind.
    policy = pv.PlacementVerificationPolicy(
        "independent", (pv.ListedVerifier(*HAIKU),), frozenset(listed)
    )
    checks = na_checks(
        requirements=(("q0", "satisfied"), ("q1", status)), kinds=(("q0", "entity"), ("q1", kind))
    )
    judgement = judge(policy=policy, checks=checks)
    if status == "not_applicable" and kind in NEVER_EXEMPT:
        assert not judgement.verified
    if status == "not_applicable" and kind != "global" and listed <= {"global"}:
        assert not judgement.verified
    if status != "satisfied" and status != "not_applicable":
        assert not judgement.verified
    if judgement.verified and status == "not_applicable":
        assert kind in listed and kind not in NEVER_EXEMPT


# F1 sibling forms through the stored facts: negation, quantity, second kind, attribute and
# identity binding each stay required, whatever the placer wrote.


def sibling_facts(kind: str, *, mark: bool = True) -> pv.CheckFacts | None:
    from test_placement_verification import _decision, _visual

    plan = [
        {"id": "e", "status": "satisfied", "kind": "entity"},
        {"id": "c", "status": "violated", "kind": "count"},
        {"id": "x", "status": "not_applicable" if mark else "satisfied", "kind": kind},
    ]
    return pv.check_facts(
        decision=_decision(),
        visual=_visual({"e": "satisfied", "c": "satisfied", "x": "not_applicable"}),
        stored_requirements=plan,
        stored_edits=[{"operation": "add", "requirement_ids": ["c"]}],
        ledger_kinds={"e": "entity", "c": "count", "x": kind},
        frozen_open=("x",),
        automatic_boxes=True,
    )


@pytest.mark.parametrize(
    "kind", ["negative", "count", "attribute", "relation", "event", "identity", "entity"]
)
def test_f1_a_clause_marked_not_applicable_by_the_placer_passes_only_for_a_listed_kind(
    kind: str,
) -> None:
    facts = sibling_facts(kind)
    assert facts is not None and facts.plan_bound
    assert judge(policy=NA_POLICY, checks=facts).verified is False
    # Listing the kind is the single route to a pass, and negative and count cannot be listed.
    if kind in NEVER_EXEMPT:
        with pytest.raises(ValueError):
            replace(NA_POLICY, not_applicable_kinds=frozenset({kind}))
    else:
        listing = replace(NA_POLICY, not_applicable_kinds=frozenset({kind}))
        assert judge(policy=listing, checks=facts).verified


def test_f1_an_unmarked_clause_the_verifier_calls_not_applicable_never_passes() -> None:
    facts = sibling_facts("global", mark=False)
    assert facts is not None
    assert judge(policy=NA_POLICY, checks=facts).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)


def test_f1_identity_binding_a_report_for_other_ids_never_passes() -> None:
    swapped = na_checks(requirements=(("q0", "satisfied"), ("q9", "not_applicable")))
    assert na_judge(checks=swapped).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)
    renamed = na_checks(placer_not_applicable=("q9",), frozen_open=("q9",))
    assert not na_judge(checks=renamed).verified
