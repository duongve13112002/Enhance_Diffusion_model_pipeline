"""T-LEDGER-FOLD fix round 1 (decision 562): the carrier rule, the residue rule, scripts, N1.

One bug class, "the fold deletes or narrows words that state the order or its limits":

* the event fold drops a flagged command event only when its order survives in a retained carrier
  of its segment (``_order_has_carrier``), else the event stays and the job goes to review;
* the negative re-span narrows only when every letter or digit it leaves out lies inside a flagged
  command-event span (``_only_command_words_remain``): an exception, a number or a new object keeps
  the span;
* the entity of the object a violated negative takes away is neither preserved nor required to
  stay after the edit (``replaced_entity_ids``), the negative carries the check.

Shapes are labelled generated stand-ins (no live planner output) except the saved edit8 reply.
"""

from __future__ import annotations

import ast
import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from image_correction.audit_plan import (
    EditOperationKind,
    ObservationType,
    RequirementKind,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind
from image_correction.correction_jobs_api import DurableCorrectionDispatcher
from image_correction.observation_audit import (
    EditProposal,
    ObservationVerdict,
    assemble_audit_plan,
    preservation_goals,
)
from image_correction.prompt_segments import segment_prompt
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    FoldedFragment,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    repair_raises_edit_command,
)
from image_correction.requirement_reconciliation import replaced_entity_ids
from image_correction.result_gate import (
    BLOCK_OPTIONAL_CHECKS,
    CandidateExecutionStatus,
    FinalResultStatus,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.support_assembly import frozen_requirements
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationPayload,
    VerificationProvenance,
    VerificationReport,
    VerificationValidationContext,
)
from tests.unit import ledger_fold_shapes as shapes
from tests.unit.test_ledger_fold import (
    BOWL,
    PHO,
    WRONG,
    edit10,
    folded_plan,
    texts,
)
from tests.unit.test_result_gate import technical_report

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "image_correction"
V = RequirementStatus

# (excerpt, kind, change_kind, flagged, depends_on as row indexes or None)
Spec = tuple[str, str, str, bool, tuple[int, ...] | None]


def build(prompt: str, specs: tuple[Spec, ...], *, fold: bool = True) -> RequirementLedger:
    """A ledger over ``prompt``; each excerpt is placed at its first occurrence, in its segment."""

    envelope = shapes.envelope(prompt)
    segments = segment_prompt(envelope)
    items: list[dict[str, Any]] = []
    for excerpt, kind, change, flagged, deps in specs:
        start = prompt.index(excerpt)
        segment = next(item.index for item in segments if item.start <= start < item.end)
        item: dict[str, Any] = {
            "segment": segment,
            "kind": kind,
            "excerpt": excerpt,
            "change_kind": change,
        }
        if flagged:
            item["requested_edit"] = True
        if deps is not None:
            item["depends_on"] = list(deps)
        items.append(item)
    payload = RequirementPlannerPayload.model_validate(
        {"contract_version": "3", "stage": "requirement_planning", "requirements": items}
    )
    return ledger_from_planner_payload(
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        edit_instruction=fold,
    )


def reasons(ledger: RequirementLedger) -> list[str]:
    return [fragment.reason for fragment in ledger.folded_fragments]


# --- Ruling 1(a): the order of a dropped event survives in a retained carrier. -----------------

HAT = "Remove the hat from the cat."
HAT_BASE: tuple[Spec, ...] = (
    ("the hat", "entity", "object_remove", False, None),
    ("the cat", "entity", "layout", False, None),
    ("Remove", "event", "object_remove", True, (0, 1)),
)


def test_a_flagged_event_that_is_the_only_carrier_of_a_removal_stays() -> None:
    # Reviewer A probe A: flag on the event alone, no negative. Dropping it would leave no
    # requirement that orders the removal, and "the hat is present" would read as satisfied.
    kept = build(HAT, HAT_BASE)
    assert ("event", "Remove") in texts(kept)
    assert kept.folded_fragments == ()


def test_the_same_event_is_dropped_when_a_flagged_negative_carries_the_order() -> None:
    dropped = build(HAT, (*HAT_BASE, ("the hat", "negative", "object_remove", True, (0,))))
    assert ("event", "Remove") not in texts(dropped)
    assert ("negative", "the hat") in texts(dropped)
    assert reasons(dropped) == ["edit_verb_event"]


def test_an_unflagged_negative_is_not_a_carrier() -> None:
    kept = build(HAT, (*HAT_BASE, ("the hat", "negative", "object_remove", False, (0,))))
    assert ("event", "Remove") in texts(kept)


def test_the_saved_edit8_reply_flagging_only_the_event_keeps_the_event() -> None:
    # The real Haiku 5.5 reply of demo 2 edit8: the flag sits on the event "Đổi" and no negative
    # exists, so the order has no other carrier and the job must go to review.
    fixture = ROOT / "tests" / "fixtures" / "planner_flag" / "edit8_reply.json"
    saved = json.loads(fixture.read_text(encoding="utf-8"))
    reply = json.loads(saved["response_text"])
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "stage": "requirement_planning",
            "requirements": reply["plan"]["requirements"],
        }
    )
    ledger = ledger_from_planner_payload(
        original=shapes.envelope(shapes.EDIT_PROMPT),
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="claude-primary-merged",
        attempts=(),
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
        edit_instruction=True,
    )
    assert ("event", "Đổi") in texts(ledger)
    assert ledger.folded_fragments == ()


ADD = "Add a dog"


def test_an_add_event_needs_a_retained_object_add_requirement() -> None:
    carried = build(
        ADD,
        (
            ("a dog", "entity", "object_add", False, None),
            ("Add", "event", "object_add", True, (0,)),
        ),
    )
    assert reasons(carried) == ["edit_verb_event"]
    alone = build(
        ADD,
        (
            ("a dog", "entity", "layout", False, None),
            ("Add", "event", "object_add", True, (0,)),
        ),
    )
    assert ("event", "Add") in texts(alone) and alone.folded_fragments == ()


def test_a_carrier_in_another_segment_is_not_a_carrier() -> None:
    prompt = "Remove hat. Keep dog."
    specs: tuple[Spec, ...] = (
        ("hat", "entity", "object_remove", False, None),
        ("Remove", "event", "object_remove", True, (0,)),
        ("dog", "entity", "layout", False, None),
        ("dog", "negative", "object_remove", True, (2,)),
    )
    ledger = build(prompt, specs)
    assert ("event", "Remove") in texts(ledger)
    assert ledger.folded_fragments == ()


def test_demo_two_edit10_and_edit9_still_fold_with_the_simulated_flags() -> None:
    folded = edit10(fold=True)
    assert reasons(folded) == [
        "edit_verb_event",
        "requested_edit_negative_respan",
        "edit_verb_event",
    ]
    nine = shapes.ledger(shapes.EDIT_PROMPT, shapes.EDIT9_V22, edit_instruction=True)
    assert reasons(nine) == ["edit_verb_event", "edit_verb_event"]


def test_the_saved_edit10_shape_without_a_flagged_verb_event_keeps_the_negative_span() -> None:
    # The saved V21 reply has no event for "Đổi": the residue of "Đổi bát mì" is then unflagged
    # text, the span stays and only the "thành" event (carried by the negative) folds.
    saved = shapes.ledger(shapes.EDIT_PROMPT, shapes.EDIT10_V22, edit_instruction=True)
    assert ("negative", "Đổi bát mì") in texts(saved)
    assert reasons(saved) == ["edit_verb_event"]


# --- Ruling 1(b): an exception, a number or a new object inside the negative keeps its span. ----

ZWSP, ZWJ, RLE, PDF, RLM = (chr(code) for code in (0x200B, 0x200D, 0x202B, 0x202C, 0x200F))


def fullwidth(text: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if c.isascii() and c.isalpha() else c for c in text)


# (name, verb, extra, target, joiner): "<verb><j><extra><j><target>" with the verb flagged.
SCRIPTS = [
    ("en", "Remove", "except", "the cat", " "),
    ("vi", "Xóa", "ngoại trừ", "con mèo", " "),
    (
        "vi-nfd",
        unicodedata.normalize("NFD", "Xóa"),
        unicodedata.normalize("NFD", "ngoại trừ"),
        unicodedata.normalize("NFD", "con mèo"),
        " ",
    ),
    ("zh", "删除", "除了", "猫", ""),
    ("ja", "削除", "以外", "猫", ""),
    ("ar", "احذف", "باستثناء", "القطة", " "),
    ("he", "הסר", "מלבד", "החתול", " "),
    ("th", "ลบ", "ยกเว้น", "แมว", ""),
    ("fullwidth", fullwidth("Remove"), fullwidth("except"), fullwidth("the cat"), " "),
    ("zwsp-zwj", "Remove" + ZWSP, "ex" + ZWJ + "cept" + ZWSP, "the" + ZWSP + " cat", " "),
    ("bidi", RLE + "Remove" + PDF, RLM + "except" + RLM, "the cat", " "),
    ("astral", chr(0x1F600) + "Remove", "except", "the cat", " "),
]


def shape(verb: str, extra: str, target: str, joiner: str, *, with_extra: bool) -> tuple[str, Any]:
    middle = f"{extra}{joiner}" if with_extra else ""
    prompt = f"{verb}{joiner}{middle}{target}"
    specs: tuple[Spec, ...] = (
        (target, "entity", "object_remove", False, None),
        (verb, "event", "object_remove", True, (0,)),
        (prompt, "negative", "object_remove", True, None),
    )
    return prompt, specs


@pytest.mark.parametrize(("name", "verb", "extra", "target", "joiner"), SCRIPTS)
def test_the_verb_alone_is_narrowed_and_an_exception_keeps_the_span(
    name: str, verb: str, extra: str, target: str, joiner: str
) -> None:
    prompt, specs = shape(verb, extra, target, joiner, with_extra=False)
    narrowed = build(prompt, specs)
    assert ("negative", target) in texts(narrowed), name
    assert reasons(narrowed) == ["edit_verb_event", "requested_edit_negative_respan"], name
    unfolded = build(prompt, specs, fold=False)
    assert narrowed.coverage_verdict is unfolded.coverage_verdict, name
    prompt, specs = shape(verb, extra, target, joiner, with_extra=True)
    kept = build(prompt, specs)
    assert ("negative", prompt) in texts(kept), name
    assert "requested_edit_negative_respan" not in reasons(kept), name


@pytest.mark.parametrize(
    ("prompt", "entity", "verb"),
    [
        ("Remove two apples", "apples", "Remove"),
        ("Replace with a dog", "a dog", "Replace"),
        ("Xóa hai quả táo", "quả táo", "Xóa"),
        ("删除两个苹果", "苹果", "删除"),
    ],
)
def test_a_number_word_or_a_new_object_inside_the_negative_keeps_the_span(
    prompt: str, entity: str, verb: str
) -> None:
    # Reviewer A-F2 / B-F1: no count item exists, so only the residue rule can notice the words.
    specs: tuple[Spec, ...] = (
        (entity, "entity", "object_remove", False, None),
        (verb, "event", "object_remove", True, (0,)),
        (prompt, "negative", "object_remove", True, None),
    )
    ledger = build(prompt, specs)
    assert ("negative", prompt) in texts(ledger)
    assert "requested_edit_negative_respan" not in reasons(ledger)


def test_the_residue_must_be_a_flagged_event_not_just_any_event() -> None:
    prompt = "Remove dogs"
    unflagged: tuple[Spec, ...] = (
        ("dogs", "entity", "object_remove", False, None),
        ("Remove", "event", "object_remove", False, (0,)),
        ("Remove dogs", "negative", "object_remove", True, None),
    )
    ledger = build(prompt, unflagged)
    assert ("negative", "Remove dogs") in texts(ledger)
    assert ledger.folded_fragments == ()


def test_a_flagged_event_in_another_segment_does_not_cover_the_residue() -> None:
    prompt = "Remove. Remove dogs"
    specs: tuple[Spec, ...] = (
        ("dogs", "entity", "object_remove", False, None),
        ("Remove", "event", "object_remove", True, None),
        ("Remove dogs", "negative", "object_remove", True, None),
    )
    ledger = build(prompt, specs)
    # The event "Remove" resolves to the first occurrence (segment 0): it covers no residue of the
    # negative in segment 1.
    assert ("negative", "Remove dogs") in texts(ledger)


# --- Degenerate prompts and the 512 cap. -------------------------------------------------------


def test_a_one_word_prompt_folds_nothing() -> None:
    ledger = build("Cat", (("Cat", "entity", "object_add", False, None),))
    assert ledger.folded_fragments == () and texts(ledger) == [("entity", "Cat")]


def test_a_ledger_at_the_512_item_cap_folds_without_overflow() -> None:
    words = [f"item{index}" for index in range(509)]
    prompt = "Remove cat " + " ".join(words)
    specs: tuple[Spec, ...] = (
        ("cat", "entity", "object_remove", False, None),
        *((word, "entity", "layout", False, None) for word in words),
        ("Remove", "event", "object_remove", True, (0,)),
        ("Remove cat", "negative", "object_remove", True, None),
    )
    assert len(specs) == 512
    unfolded = build(prompt, specs, fold=False)
    folded = build(prompt, specs)
    assert len(unfolded.requirements) == 512 and len(folded.requirements) == 511
    assert reasons(folded) == ["edit_verb_event", "requested_edit_negative_respan"]


# --- Accepted residual B-F2, pinned visibly. ---------------------------------------------------


def test_a_wrongly_flagged_depicted_action_is_dropped_accepted_residual() -> None:
    # B-F2 (accepted, decision 561 Option A): only the model's flag separates an edit command from
    # a depicted action, so a wrongly flagged "catching" is dropped. The offsets stay recorded in
    # the folded fragments and the dropped words stay covered; nothing re-checks the action.
    prompt = "Add a dog catching a ball"
    specs: tuple[Spec, ...] = (
        ("a dog", "entity", "object_add", False, None),
        ("a ball", "entity", "object_add", False, None),
        ("catching", "event", "object_add", True, (0, 1)),
    )
    ledger = build(prompt, specs)
    assert ("event", "catching") not in texts(ledger)
    assert [(f.reason, f.start, f.end) for f in ledger.folded_fragments] == [
        ("edit_verb_event", prompt.index("catching"), prompt.index("catching") + len("catching"))
    ]


# --- B-F6: a refused reply keeps no fold record. -----------------------------------------------


def test_a_reply_the_binder_blocks_records_no_folded_fragment() -> None:
    # Segment 0 folds ("Remove" beside the flagged negative); in segment 1 "cap" occurs twice, so
    # the explicit binding of "blue" to it is ambiguous (``binding_ambiguous``, blocking). The
    # blocked ledger keeps no requirement and no fold record; the one-cap control folds.
    specs: tuple[Spec, ...] = (
        ("hat", "entity", "object_remove", False, None),
        ("Remove", "event", "object_remove", True, (0,)),
        ("hat", "negative", "object_remove", True, (0,)),
        ("cap", "entity", "layout", False, None),
        ("blue", "attribute", "attribute", False, (3,)),
    )
    blocked = build("Remove the hat\nKeep a blue cap and a red cap", specs)
    assert blocked.requirements == () and blocked.folded_fragments == ()
    ok = build("Remove the hat\nKeep a blue cap", specs)
    assert ok.requirements and ok.folded_fragments  # the control folds


# --- RB1 / RB2: the repair hold and the atomic-credit limit. -----------------------------------


def fragment(start: int, end: int) -> FoldedFragment:
    return FoldedFragment(
        reason="edit_verb_event",
        kind=RequirementKind.EVENT,
        start=start,
        end=end,
        change_kind=ChangeKind.OBJECT_REPLACE,
    )


@pytest.mark.parametrize(
    ("span", "raised"),
    [((0, 3), False), ((1, 3), False), ((0, 5), True), ((2, 5), True), ((6, 9), True)],
)
def test_a_repaired_fold_must_lie_inside_a_first_reply_flagged_span(
    span: tuple[int, int], raised: bool
) -> None:
    # Overlap is not containment: a repair that widens or shifts the flagged span raised the flag.
    assert repair_raises_edit_command(frozenset({(0, 3)}), [fragment(*span)]) is raised
    assert repair_raises_edit_command(frozenset(), [fragment(*span)]) is True


def test_a_span_above_the_atomic_limit_is_never_credited_to_hide_its_words() -> None:
    # RB2: the dropped event and the narrowed negative are long, so their words stay uncovered and
    # the coverage verdict is the unfolded one (not trusted); crediting them would hide the words.
    prompt = "Remove alpha bravo charlie delta echo"
    specs: tuple[Spec, ...] = (
        ("echo", "entity", "object_remove", False, None),
        ("Remove alpha bravo charlie delta", "event", "object_remove", True, (0,)),
        (prompt, "negative", "object_remove", True, None),
    )
    unfolded = build(prompt, specs, fold=False)
    folded = build(prompt, specs)
    assert folded.coverage_verdict is unfolded.coverage_verdict
    assert folded.coverage_verdict is not CoverageVerdict.TRUSTED


# --- Ruling 2 (N1): the removed or replaced object is neither preserved nor required after. ------


def row(identifier: str, kind: RequirementKind, text: str, status: V) -> tuple[Any, ...]:
    return (identifier, kind, text, status)


E, N = RequirementKind.ENTITY, RequirementKind.NEGATIVE


def test_replaced_entity_ids_names_only_a_satisfied_entity_of_a_violated_negative() -> None:
    rows = [
        row("e1", E, "bowl", V.SATISFIED),
        row("n1", N, "bowl", V.VIOLATED),
        row("e2", E, "cup", V.SATISFIED),
        row("n2", N, "cup", V.SATISFIED),
        row("e3", E, "plate", V.VIOLATED),
        row("n3", N, "plate", V.VIOLATED),
        row("e4", E, "dish", V.SATISFIED),
        row("n4", N, "other", V.VIOLATED),
        row("c1", RequirementKind.COUNT, "bowl", V.SATISFIED),
    ]
    assert replaced_entity_ids(rows) == {"e1"}
    assert replaced_entity_ids([]) == frozenset()


def folded_edit10_plan() -> tuple[RequirementLedger, Any]:
    return folded_plan({PHO: WRONG, BOWL: WRONG})


def test_the_replaced_bowl_is_not_preserved_and_the_unchanged_rest_is() -> None:
    ledger, plan = folded_edit10_plan()
    assert plan.edits
    for edit in plan.edits:
        assert "bát mì" not in edit.preserve_content
        assert "bàn" in edit.preserve_content

    def verdicts(*, bowl_gone: bool) -> tuple[ObservationVerdict, ...]:
        out = []
        for item in ledger.requirements:
            key = (item.kind.value, item.text)
            if item.kind is RequirementKind.NEGATIVE:
                state = (V.VIOLATED, ObservationType.VISIBLE)
                if bowl_gone:
                    state = (V.SATISFIED, ObservationType.NOT_OBSERVED)
            elif key == PHO:
                state = (V.VIOLATED, ObservationType.VISIBLE)
            else:
                state = (V.SATISFIED, ObservationType.VISIBLE)
            out.append(ObservationVerdict(*state, "Seen."))
        return tuple(out)

    assert "bát mì" not in preservation_goals(ledger, verdicts(bowl_gone=False))
    # No violated negative: the entity is an ordinary fact to keep.
    assert "bát mì" in preservation_goals(ledger, verdicts(bowl_gone=True))


def test_the_auto_reference_preserve_list_follows_the_shared_rule() -> None:
    from image_correction.auto_reference_synthesis import _preserve_list

    ledger = edit10(fold=True)
    states = [
        (V.VIOLATED, ObservationType.VISIBLE)
        if (i.kind.value, i.text) in (PHO, BOWL)
        else (V.SATISFIED, ObservationType.VISIBLE)
        for i in ledger.requirements
    ]
    proposals = {
        index: EditProposal("existing_object", "noodle bowl", EditOperationKind.REPLACE, "Swap.")
        for index, (status, _) in enumerate(states)
        if status is V.VIOLATED
    }
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=tuple(ObservationVerdict(s, o, "Seen.") for s, o in states),
        proposals=proposals,
    )
    assert payload["edits"]
    for edit in payload["edits"]:
        assert _preserve_list(payload) == edit["preserve_content"]
    assert "bát mì" not in _preserve_list(payload)
    assert "một" not in _preserve_list(payload)  # pending count: no fact to preserve


def checks(frozen: tuple[FrozenRequirement, ...], answers: dict[str, str]) -> VerificationReport:
    technical = technical_report()
    goals = (FrozenPreservationGoal(preservation_id="preserve-1", mandatory=True),)
    raw = {
        "schema_version": "0.5",
        "stage": "verify",
        "checks": [
            {
                "requirement_id": item.requirement_id,
                "status": answers[item.requirement_id] if item.applicable else "not_applicable",
                "evidence": "Seen in the candidate.",
            }
            for item in frozen
        ],
        "preservation_checks": [
            {"preservation_id": "preserve-1", "status": "passed", "evidence": "Kept."}
        ],
        "new_issues": [],
        "uncertainties": [],
        "recommendation": "accept",
    }
    payload = VerificationPayload.validate_payload(
        raw, context=VerificationValidationContext(requirements=frozen, preservation_goals=goals)
    )
    provenance = VerificationProvenance(
        independence_scope="model",
        verifier_provider_id="gemini",
        verifier_model_id="judge-model",
        planner_provider_id="qwen",
        planner_model_id="planner-model",
        evidence_source="live_service",
        prompt_revision="V06",
        prompt_sha256="a" * 64,
        source_sha256=technical.source_sha256,  # type: ignore[attr-defined]
        candidate_sha256=technical.candidate_sha256,  # type: ignore[attr-defined]
    )
    return VerificationReport(payload=payload, provenance=provenance)


def post_edit_status(frozen: tuple[FrozenRequirement, ...], answers: dict[str, str]) -> Any:
    goals = (FrozenPreservationGoal(preservation_id="preserve-1", mandatory=True),)
    return apply_result_gate(
        ResultGateInput.model_validate(
            {
                "execution_status": CandidateExecutionStatus.READY,
                "requirements": frozen,
                "preservation_goals": goals,
                "preservation_mode": "semantic",
                "optional_policy": BLOCK_OPTIONAL_CHECKS,
                "technical_report": technical_report(),
                "visual_report": checks(frozen, answers),
            }
        )
    ).status


def test_a_faithful_replacement_meets_the_intent_and_an_unchanged_bowl_does_not() -> None:
    ledger, plan = folded_edit10_plan()
    frozen = frozen_requirements(plan, automatic_boxes=False)
    by_text = {(item.kind.value, item.text): item.id for item in ledger.requirements}
    bowl_entity, bowl_negative = by_text[("entity", "bát mì")], by_text[BOWL]
    flags = {item.requirement_id: item for item in frozen}
    assert flags[bowl_entity].applicable is False and flags[bowl_entity].mandatory is True
    assert flags[bowl_negative].applicable is True and flags[bowl_negative].mandatory is True
    assert sum(not item.applicable for item in frozen) == 1
    faithful = {item.requirement_id: "satisfied" for item in frozen}
    assert post_edit_status(frozen, faithful) is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    unchanged = {**faithful, bowl_negative: "violated", by_text[PHO]: "violated"}
    assert post_edit_status(frozen, unchanged) is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
    bowl_only = {**faithful, bowl_negative: "violated"}
    assert post_edit_status(frozen, bowl_only) is FinalResultStatus.NOT_COMPLETED
    # Before this fix the same plan froze the bowl entity applicable: the faithful edit then reads
    # "the bowl must still be there" as violated and the job is not completed.
    old = tuple(
        FrozenRequirement(requirement_id=item.requirement_id, mandatory=True) for item in frozen
    )
    gone = {**faithful, bowl_entity: "violated"}
    assert post_edit_status(old, gone) is FinalResultStatus.NOT_COMPLETED


def test_a_plan_without_a_violated_negative_freezes_every_row_applicable() -> None:
    ledger, plan = folded_plan({PHO: WRONG})
    frozen = frozen_requirements(plan, automatic_boxes=False)
    assert all(item.applicable for item in frozen)
    assert len(frozen) == len(ledger.requirements)


# --- A-F3 / B-F7: the edit-job marker is submitted by the Images Edit entry only. ---------------


class _Probe:
    async def _submit(self, *arguments: Any) -> str:
        return "submitted"


def _envelope(edit_job: str | None) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(request=SimpleNamespace(edit_job=edit_job, request_id="job-1"))


@pytest.mark.parametrize(
    ("edit_job", "edit_entry", "allowed"),
    [(None, False, True), ("edit-v1", True, True), ("edit-v1", False, False), (None, True, False)],
)
def test_the_dispatcher_admits_the_marker_only_from_the_images_edit_entry(
    edit_job: str | None, edit_entry: bool, allowed: bool
) -> None:
    import asyncio

    async def run() -> Any:
        return await DurableCorrectionDispatcher.submit(
            _Probe(),  # type: ignore[arg-type]
            _envelope(edit_job),
            b"",
            "actor",
            edit_entry=edit_entry,
        )

    if allowed:
        assert asyncio.run(run()) == "submitted"
    else:
        with pytest.raises(ValueError, match="edit_job is set exactly by the Images Edit entry"):
            asyncio.run(run())


def test_the_in_process_submission_refuses_a_marked_request() -> None:
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import create_autospec

    from image_correction.correction_jobs_api import PriorGenerationMaterial

    request = SimpleNamespace(
        edit_job="edit-v1",
        request_id="inproc-x",
        explicit_reference_ids=(),
        upstream_metadata={},
    )
    envelope = SimpleNamespace(request=request, reference_bundle=None)

    async def run() -> Any:
        return await DurableCorrectionDispatcher.submit_in_process(
            _Probe(),  # type: ignore[arg-type]
            envelope,  # type: ignore[arg-type]
            b"",
            "actor",
            prior=create_autospec(PriorGenerationMaterial, instance=True),
        )

    with pytest.raises(ValueError, match="not admissible"):
        asyncio.run(run())


def test_only_the_images_edit_entry_passes_edit_entry_true() -> None:
    callers = []
    for path in sorted(SRC.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg == "edit_entry":
                        callers.append(path.name)
    assert callers == ["edit_e2e_service.py"]


def _replaced_entity_plan(payload: dict[str, Any]) -> None:
    base = payload["requirements"][0]
    text = "Fix the target item."
    entity = {**base, "id": "q1", "kind": "entity", "status": "satisfied", "text": text}
    negative = {**base, "id": "q2", "kind": "negative", "status": "violated", "text": text}
    payload["requirements"] = [entity, negative]
    payload["edits"][0]["requirement_ids"] = ["q2"]


def test_support_assembly_the_pipeline_input_and_the_visual_context_agree_on_the_replaced_row() -> (
    None
):
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.requirement_reconciliation import plan_inapplicable_requirement_ids
    from image_correction.support_assembly import assemble_correction_pipeline_input
    from tests.unit import test_support_assembly as sa

    executor = sa.SamExecutor((sa._mask((1, 1, 5, 6)),))
    request = sa._approved(sa.with_plan(sa._request(), _replaced_entity_plan), executor)
    work = assemble_correction_pipeline_input(
        request, sam_executor=executor, preservation_strategy=NATIVE_ONLY_PRESERVATION
    )
    # The CorrectionPipelineInput validator accepts the frozen rows only if it reads the same rule.
    assert [(r.requirement_id, r.mandatory, r.applicable) for r in work.requirements] == [
        ("q1", True, False),
        ("q2", True, True),
    ]
    assert plan_inapplicable_requirement_ids(work.reviewed_plan.plan.requirements) == ("q1",)
