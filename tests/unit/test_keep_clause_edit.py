"""A keep clause of an edit is one bound constraint, from planner to placement (R-261, R-267).

The stored forms of the two live jobs of 29 December, rebuilt from their content-free planner
records: X01 (``gen-88100672770b4818a28fcd3a``) and X03 (``gen-c27d6f21507042a8997d5c16``). The
rebuilt X01 rows mint the stored requirement ids, so the stored audit replies replay unchanged.

Invariants: the type of a ledger row, never its words, decides that it is a constraint; a
constraint that is violated or unclear never passes and still blocks; a repair reproduces exactly
the completed scope; add rows only ever join, by subject or by label.

Labelled doubles only (scripted transport and planner); no model, GPU or network call.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.generation_acceptance import (
    GenerationAcceptanceError,
    attested_violation_rows,
    build_generation_verification_request,
    judge_candidate,
)
from image_correction.language_fields import attach_language_record
from image_correction.observation_audit import (
    ATTESTED_VIOLATION_EVIDENCE,
    AttestedViolation,
    PlacementCode,
    PlacementSession,
    _add_groups,
    _assemble_editor_placed,
    _placement_negative_indices,
    apply_attested_violations,
    parse_edit_proposals,
    parse_observations,
    placement_groups,
    placement_schema,
    render_placement_call,
    violated_indices,
)
from image_correction.observation_verify import (
    GEN_COUNT_VERIFY_REVISION,
    GEN_PREDICATE_REVISIONS,
)
from image_correction.planner_attribution import classify_ledger_failure_cause
from image_correction.requirement_ledger import (
    CompletedScopeBaseline,
    ExtractionMethod,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
    negative_scope_baseline,
    repair_changes_selectors,
)
from image_correction.requirement_planner import (
    PlannerServiceDecision,
    render_requirement_planner_prompt,
)
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.support.planner_payload import prompt_envelope
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    NEGATIVE_VIOLATED,
    UNCLEAR,
    ScriptedTransport,
    generation_candidate,
    real_verifier,
)
from tests.unit.test_missing_object_placement import LIMITS, add, approved
from tests.unit.test_planner_fresh_attempts import LabelledClaudeDouble
from tests.unit.test_requirement_planner import invocation

RESPECTED = "yes - constraint respected"
BROKEN = "no - constraint violated"

X01_PROMPT = "Đặt một bát phở bò như ảnh mẫu lên phần trống bên phải. Giữ nguyên ly nước."
X01_COUNT = "req_ffafa47b5d4659de88986cb7"
X01_BOWL = "req_64b5bb210f4a5f1f7662ab31"
X01_LOOK = "req_cbaf2e484768bcd58fbd6e47"
X01_ON = "req_39396dfdab0742f06188919f"
X01_AREA = "req_b7ae7207b2a4346bb67f643d"
X01_KEEP = "req_0346f43b110d6e7e504268f7"
X01_GLASS = "req_10620f8008b57eec13fd4891"

X03_PROMPT = (
    "Change only the roof of the left cabin to match the red tiles in the reference. "
    "Leave the other cabin and sky unchanged."
)
KEEP_BOTH = "Leave the other cabin and sky unchanged."


def row(kind: str, excerpt: str, segment: int = 0, **fields: Any) -> dict[str, Any]:
    dependent = kind not in ("entity", "global", "negative")
    body = {
        "segment": segment,
        "excerpt": excerpt,
        "kind": kind,
        "atomic": True,
        "polarity": "affirmative",
        **({"negative_target": "none"} if dependent else {}),
        **fields,
    }
    return {name: value for name, value in body.items() if value is not None}


def keep(excerpt: str, depends_on: list[int], segment: int = 1, **fields: Any) -> dict[str, Any]:
    return row(
        "negative",
        excerpt,
        segment,
        **{
            "depends_on": depends_on,
            "negative_target": "predicate",
            "requested_edit": False,
            "change_kind": "attribute",
            **fields,
        },
    )


def reply(rows: list[dict[str, Any]], *non_visual: str) -> dict[str, Any]:
    return {
        "contract_version": "5",
        "stage": "requirement_planning",
        "requirements": rows,
        "non_visual": [{"segment": 0, "excerpt": text} for text in non_visual],
        "coverage_complete": True,
        "source_selectors": [],
    }


def edit_ledger(prompt: str, body: dict[str, Any], *, anchor_roles: bool) -> RequirementLedger:
    original = prompt_envelope(prompt)
    payload = decode_planner_reply(body, "v15", anchor_roles=anchor_roles)
    analysis = analyse_planner_reply(original, payload, edit_instruction=True)
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        order_verdicts=None,
        edit_instruction=True,
        analysis=analysis,
    )
    return attach_language_record(
        ledger, payload, original, max_quote_characters=256, source_spans=analysis.source_spans
    )


def x01_ledger(glass: str = "identity", **keep_fields: Any) -> RequirementLedger:
    bowl = "một bát phở bò"
    return edit_ledger(
        X01_PROMPT,
        reply(
            [
                row("entity", bowl, change_kind="object_add"),
                row(
                    "count",
                    bowl,
                    change_kind="count",
                    depends_on=[0],
                    count_basis="total",
                    count_value=1,
                    count_unit="single",
                    count_quote="một",
                    count_noun_quote="bát phở bò",
                ),
                row("entity", "phần trống bên phải", change_kind="layout"),
                row(
                    "relation",
                    "lên phần trống bên phải",
                    change_kind="object_add",
                    depends_on=[0, 2],
                    relation_type="on",
                    relation_anchor=2,
                    relation_anchor_role="free_region",
                ),
                row("attribute", "như ảnh mẫu", change_kind="attribute", depends_on=[0]),
                row("entity", "ly nước", 1, change_kind=glass),
                # As the job stored it: polarity negative, quote at 56 to 66, record status ok.
                keep(
                    "Giữ nguyên ly nước",
                    [5],
                    **{
                        "change_kind": "object_remove",
                        "polarity": "negative",
                        "negation_quote": "Giữ nguyên",
                        **keep_fields,
                    },
                ),
            ],
            "Đặt",
        ),
        anchor_roles=True,
    )


def x03_rows(*keeps: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        row("entity", "the left cabin", change_kind="attribute"),
        row("entity", "the roof", change_kind="attribute"),
        row("attribute", "red tiles", change_kind="attribute", depends_on=[1]),
        row("entity", "the other cabin", 1, change_kind="attribute"),
        row("entity", "sky", 1, change_kind="attribute"),
        *keeps,
    ]


def x03_split() -> list[dict[str, Any]]:
    return x03_rows(keep(KEEP_BOTH, [3]), keep(KEEP_BOTH, [4]))


def x03_single() -> list[dict[str, Any]]:
    return x03_rows(keep(KEEP_BOTH, [3, 4]))


def x03_reply(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return reply(rows, "Change only", "to match the", "in the reference")


def request_for(ledger: RequirementLedger, prompt: str, *, predicates: bool) -> Any:
    return build_generation_verification_request(
        job_id=JOB_ID,
        candidate=generation_candidate(0),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="local",
        planner_model_id="planner-double",
        predicates=predicates,
    )


async def verdict_for(
    ledger: RequirementLedger, prompt: str, answers: dict[str, str], *, predicates: bool = True
) -> tuple[Any, Any]:
    """The real request, rendering, parsing and judgement around one scripted reply."""

    request = request_for(ledger, prompt, predicates=predicates)
    keys = {item.requirement_id: f"r{i}" for i, item in enumerate(request.requirements)}
    transport = ScriptedTransport(
        {keys[name]: answer for name, answer in answers.items()},
        counts={
            keys[item.requirement_id]: {"counted": 0}
            for item in request.requirements
            if item.kind is RequirementKind.COUNT
        },
    )
    report = await real_verifier(transport).verify_generation_live(request)
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=generation_candidate(0),
        ledger=ledger,
        report=report,
        count_gate=LISTED_GATE,
        predicates=predicates,
    )
    return verdict, transport.calls[0]


# --- A: the question asked and how its answer is read ----------------------------------------


def test_the_rebuilt_x01_rows_mint_the_stored_requirement_ids() -> None:
    assert {item.id for item in x01_ledger().requirements} == {
        X01_COUNT,
        X01_BOWL,
        X01_LOOK,
        X01_ON,
        X01_AREA,
        X01_KEEP,
        X01_GLASS,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("predicates", [False, True])
@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (RESPECTED, RequirementStatus.SATISFIED),
        (BROKEN, RequirementStatus.VIOLATED),
        (UNCLEAR, RequirementStatus.UNVERIFIABLE),
    ],
)
async def test_x01_keep_row_is_asked_and_read_as_a_bound_constraint(
    answer: str, status: RequirementStatus, predicates: bool
) -> None:
    ledger = x01_ledger()
    verdict, call = await verdict_for(ledger, X01_PROMPT, {X01_KEEP: answer}, predicates=predicates)
    asked = next(
        body["properties"]
        for body in json.loads(call.user_text)["output_schema"]["properties"].values()
        if "Giữ nguyên" in str(body["properties"].get("requirement"))
    )
    assert asked["requirement"]["const"] == (
        "Giữ nguyên ly nước [Bound constraint. Required visible participants: "
        f"{X01_GLASS} (ly nước)]"
    )
    assert asked["answer"]["enum"] == [RESPECTED, BROKEN, UNCLEAR]
    assert "Forbidden predicate" not in call.user_text
    (check,) = (
        item for item in verdict.verification.payload.checks if item.requirement_id == X01_KEEP
    )
    assert check.status is status
    attested = {name for name, _, _ in attested_violation_rows(verdict, ledger)}
    # A violated keep constraint still blocks, and an unclear one never passes.
    assert (X01_KEEP in attested) is (status is RequirementStatus.VIOLATED)
    assert not verdict.passed or status is RequirementStatus.SATISFIED


@pytest.mark.asyncio
@pytest.mark.parametrize("predicates", [False, True])
async def test_a_forbidden_item_of_an_edit_keeps_its_wording_and_still_blocks(
    predicates: bool,
) -> None:
    prompt = "Add a cat. Keep the bench. No dog."
    ledger = edit_ledger(
        prompt,
        reply(
            [
                row("entity", "a cat", change_kind="object_add"),
                row("entity", "the bench", 1, change_kind="attribute"),
                keep("Keep the bench", [1]),
                row("entity", "dog", 2, change_kind="attribute"),
                keep("No dog", [3], 2, negative_target=3, polarity="negative"),
            ],
            "Add",
        ),
        anchor_roles=False,
    )
    forbidden = next(item.id for item in ledger.requirements if item.text == "No dog")
    held = next(item.id for item in ledger.requirements if item.text == "Keep the bench")
    verdict, call = await verdict_for(
        ledger,
        prompt,
        {forbidden: NEGATIVE_VIOLATED, held: RESPECTED},
        predicates=predicates,
    )
    assert "No dog [Excluded entity: " in call.user_text
    assert not verdict.passed
    assert {name for name, _, _ in attested_violation_rows(verdict, ledger)} == {forbidden}


@pytest.mark.asyncio
async def test_a_report_asked_with_the_other_polarity_attests_nothing_about_the_keep_row() -> None:
    ledger = x01_ledger()
    verdict, _ = await verdict_for(ledger, X01_PROMPT, {X01_KEEP: BROKEN, X01_BOWL: "no - missing"})
    report = verdict.verification
    old = report.model_copy(
        update={
            "provenance": report.provenance.model_copy(
                update={"prompt_revision": GEN_COUNT_VERIFY_REVISION}
            )
        }
    )
    assert report.provenance.prompt_revision in GEN_PREDICATE_REVISIONS
    attested = {
        name for name, _, _ in attested_violation_rows(replace(verdict, verification=old), ledger)
    }
    assert attested == {X01_BOWL}
    # Such a report is refused where it would decide a candidate.
    with pytest.raises(GenerationAcceptanceError, match="requirement_binding_mismatch"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=generation_candidate(0),
            ledger=ledger,
            report=old,
            count_gate=LISTED_GATE,
        )


def test_a_generation_ledger_keeps_its_profile_and_evidence_rule() -> None:
    ledger = x01_ledger()
    generation = ledger.model_copy(update={"edit_job": None})
    from image_correction.generation_acceptance import _ledger_rows, _predicate_ids

    assert _predicate_ids(ledger, False) == _predicate_ids(ledger, True) == (X01_KEEP,)
    assert _predicate_ids(generation, False) == _predicate_ids(generation, True) == ()
    labels = {name: text for name, _, text in _ledger_rows(generation)}
    assert "[Forbidden predicate. " in labels[X01_KEEP]


# --- B: the stored X01 replies reach the placement call as one object -------------------------

X01_OBSERVATIONS: dict[str, tuple[str, str]] = {
    X01_COUNT: ("No bowl of pho beef soup is visible.", "no - missing"),
    X01_BOWL: ("The requested added bowl is absent.", "no - missing"),
    X01_LOOK: ("SOURCE shows no such bowl to compare against.", "no - missing"),
    X01_ON: ("The right side of the table is empty.", "no - not happening"),
    X01_AREA: ("The right portion of the table is unoccupied.", "yes - clearly shown"),
    X01_KEEP: ("The glass of water remains on the left side.", RESPECTED),
    X01_GLASS: ("A clear glass of water sits on the left side.", "yes - clearly shown"),
}


def x01_source() -> ImageManifestEntry:
    return ImageManifestEntry("SOURCE", "source", "e" * 64, 1000, 1000)


def x01_targets() -> dict[str, str]:
    """The target the stored edit reply gave to each add row."""

    bowl = "bowl of pho bo beef noodle soup"
    return {
        X01_COUNT: bowl,
        X01_BOWL: bowl,
        X01_LOOK: bowl,
        X01_ON: "empty right side of the wooden table",
    }


def x01_audit(ledger: RequirementLedger, *attested: str) -> tuple[Any, Any]:
    """The stored observation and edit replies, read by the real parsers."""

    label = {
        item.id: item.text + (" (bound constraint; keep visible: ly nước)" * (item.id == X01_KEEP))
        for item in ledger.requirements
    }
    observed = {
        f"r{index}": {
            "requirement": label[item.id],
            "evidence": X01_OBSERVATIONS[item.id][0],
            "answer": X01_OBSERVATIONS[item.id][1],
            **(
                {
                    "anchor_observation": {
                        "role": "vacant_region",
                        "box_xyxy_1000": [560, 260, 980, 900],
                    }
                }
                if item.id == X01_AREA
                else {}
            ),
        }
        for index, item in enumerate(ledger.requirements)
    }
    verdicts = apply_attested_violations(
        ledger,
        parse_observations(
            ledger, observed, not_applicable_kinds=(), anchor_source_sha256=x01_source().sha256
        ),
        tuple(AttestedViolation(name, "claude", "direct") for name in attested),
    )
    rows = violated_indices(verdicts)
    proposed: dict[str, dict[str, Any]] = {}
    for index in rows:
        name = ledger.requirements[index].id
        if name == X01_KEEP:
            proposed[f"r{index}"] = {
                "requirement": label[name],
                "instruction": "Keep the glass of water unchanged and fully visible.",
                "action": "already_ok",
                "target": "glass of water",
            }
            continue
        proposed[f"r{index}"] = {
            "requirement": label[name],
            "instruction": "Add one bowl of pho on the empty right side.",
            "action": "add_missing_object",
            "target": x01_targets()[name],
            "target_requirement_id": X01_BOWL,
        }
    return verdicts, parse_edit_proposals(ledger, proposed, rows, approved())


AUTOMATIC = replace(LIMITS, max_placements_per_audit=64, automatic=True)


def x01_plan(ledger: RequirementLedger, *attested: str) -> tuple[Any, Any, Any]:
    verdicts, proposals = x01_audit(ledger, *attested)
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        policy=approved(),
        limits=AUTOMATIC,
    )
    return plan, verdicts, proposals


@pytest.mark.asyncio
async def test_the_stored_x01_replies_reach_one_placement_call() -> None:
    ledger = x01_ledger()
    missing = {X01_BOWL: "no - missing", X01_LOOK: "no - missing", X01_ON: "no - missing"}
    verdict, _ = await verdict_for(ledger, X01_PROMPT, {X01_KEEP: RESPECTED, **missing})
    attested = {name for name, _, _ in attested_violation_rows(verdict, ledger)}
    assert attested == {X01_BOWL, X01_LOOK, X01_ON}

    plan, verdicts, proposals = x01_plan(ledger, *sorted(attested))
    kept = next(i for i, item in enumerate(ledger.requirements) if item.id == X01_KEEP)
    assert verdicts[kept].status is RequirementStatus.SATISFIED
    assert verdicts[kept].evidence != ATTESTED_VIOLATION_EVIDENCE
    assert not plan.failures
    (group,) = plan.groups
    assert {ledger.requirements[index].id for index in group.indices} == set(x01_targets())
    assert group.target == "bowl of pho bo beef noodle soup"
    assert (group.relation, group.anchor_id) == ("on", X01_AREA)
    # The glass is a keep item; the clause about it bans no object.
    glass = next(i for i, item in enumerate(ledger.requirements) if item.id == X01_GLASS)
    assert glass in group.visible_keep_indices and group.forbidden_indices == ()

    call = PlacementSession(
        ledger=ledger, plan=plan, limits=AUTOMATIC, original_prompt=X01_PROMPT
    ).next_call()
    assert call is not None and call.groups == (group,)
    prompt, _ = render_placement_call(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        call=call,
        limits=AUTOMATIC,
        original_prompt=X01_PROMPT,
        source=x01_source(),
    )
    assert "bowl of pho bo beef noodle soup" in prompt.user_text


def ban_ledger(
    ban: str = "Do not place anything on the table",
    quote: str | None = "Do not",
    *,
    surface: str = "layout",
    lead: str = "Add a cup.",
    relation: bool = False,
) -> RequirementLedger:
    """An added cup and one predicate row that binds the existing table alone."""

    rows = [
        row("entity", "a cup", change_kind="object_add"),
        row("entity", "the table", 1, change_kind=surface),
        keep(
            ban,
            [1],
            change_kind="layout",
            polarity="affirmative" if quote is None else "negative",
            **({} if quote is None else {"negation_quote": quote}),
        ),
    ]
    if relation:
        rows.append(
            row(
                "relation",
                "on it",
                change_kind="object_add",
                depends_on=[0, 1],
                relation_type="on",
                relation_anchor=1,
            )
        )
    return edit_ledger(f"{lead} {ban}.", reply(rows, "Add"), anchor_roles=False)


def banned(ledger: RequirementLedger) -> list[str]:
    return [ledger.requirements[index].text for index in _placement_negative_indices(ledger)]


@pytest.mark.parametrize("surface", ["layout", "attribute", "identity"])
@pytest.mark.parametrize("quote", ["Do not", None], ids=["stated", "unproven"])
def test_a_ban_that_names_only_the_place_reaches_the_placement_reply(
    surface: str, quote: str | None
) -> None:
    ledger = ban_ledger(quote=quote, surface=surface)
    assert ledger.coverage_verdict.value == "trusted"
    cup, table, ban = (
        next(i for i, item in enumerate(ledger.requirements) if item.text == text)
        for text in ("a cup", "the table", "Do not place anything on the table")
    )
    seen = {
        cup: ("No cup is visible.", "no - missing"),
        table: ("A table is visible.", "yes - clearly shown"),
        ban: ("Nothing is on the table.", RESPECTED),
    }
    labels = {ban: " (bound constraint; keep visible: the table)"}
    verdicts = parse_observations(
        ledger,
        {
            f"r{index}": {
                "requirement": item.text + labels.get(index, ""),
                "evidence": seen[index][0],
                "answer": seen[index][1],
            }
            for index, item in enumerate(ledger.requirements)
        },
        not_applicable_kinds=(),
    )
    proposals = {cup: add("cup")}
    plan = placement_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        policy=approved(),
        limits=AUTOMATIC,
    )
    (group,) = plan.groups
    assert group.forbidden_indices == (ban,)
    assert "forbidden_conflict" in placement_schema(ledger, group, AUTOMATIC)["required"]
    prompt_text = "Add a cup. Do not place anything on the table."
    call = PlacementSession(
        ledger=ledger, plan=plan, limits=AUTOMATIC, original_prompt=prompt_text
    ).next_call()
    assert call is not None
    prompt, _ = render_placement_call(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        call=call,
        limits=AUTOMATIC,
        original_prompt=prompt_text,
        source=x01_source(),
    )
    listed = json.loads(prompt.user_text)["must_not_appear"]
    assert [item["item"] for item in listed] == [ledger.requirements[ban].text]


def test_only_complete_stored_evidence_takes_a_keep_clause_off_the_ban_list() -> None:
    assert banned(x01_ledger()) == []
    kept = ["Giữ nguyên ly nước"]
    # The form of the sibling job gen-40e946e827eb4b7eb0c18678: the record of the row is refused.
    unproven = x01_ledger("attribute", polarity="affirmative", negation_quote=None)
    assert banned(unproven) == kept
    assert banned(x01_ledger(polarity="affirmative", negation_quote=None)) == kept
    assert banned(x01_ledger(polarity="unknown", negation_quote=None)) == kept
    for participant in ("attribute", "layout", "object_add"):
        assert banned(x01_ledger(participant)) == kept
    # A quote that leaves words over, or that swallows the participant, proves nothing.
    assert banned(x01_ledger(negation_quote="Giữ")) == kept
    assert banned(x01_ledger(negation_quote="Giữ nguyên ly nước")) == kept
    assert banned(x01_ledger().model_copy(update={"language_fields": None})) == kept


def test_a_constraint_on_the_place_of_an_added_object_stays_a_ban() -> None:
    clause = "Keep the table"
    alone = ban_ledger(clause, "Keep", surface="identity")
    assert banned(alone) == []
    used = ban_ledger(clause, "Keep", surface="identity", lead="Add a cup on it.", relation=True)
    assert banned(used) == [clause]


@given(
    words=st.lists(st.sampled_from(["put", "gì", "ở", "上", "7"]), max_size=3),
    before=st.booleans(),
    surface=st.sampled_from(["identity", "attribute", "layout"]),
)
def test_property_a_clause_with_unexplained_words_is_always_a_ban(
    words: list[str], before: bool, surface: str
) -> None:
    rest = " ".join(words)
    parts = ("Never", rest, "the table") if before else ("Never", "the table", rest)
    ban = " ".join(part for part in parts if part)
    ledger = ban_ledger(ban, "Never", surface=surface)
    assert banned(ledger) == ([] if not words and surface == "identity" else [ban])


def test_a_violated_keep_row_still_blocks_every_add_row() -> None:
    ledger = x01_ledger()
    plan, _, _ = x01_plan(ledger, X01_BOWL, X01_KEEP)
    assert not plan.groups
    assert set(plan.failures.values()) == {PlacementCode.NOT_ATTEMPTED}


@pytest.mark.parametrize("named_last", [False, True])
def test_the_object_names_its_group_whatever_a_relation_row_is_called(named_last: bool) -> None:
    ledger = x01_ledger()
    if named_last:  # The odd label comes first in ledger order.
        ledger = ledger.model_copy(update={"requirements": tuple(reversed(ledger.requirements))})
    plan, _, _ = x01_plan(ledger)
    (group,) = plan.groups
    assert group.target == "bowl of pho bo beef noodle soup"


def test_editor_placed_mode_adds_the_x01_object_once() -> None:
    ledger = x01_ledger()
    _, proposals = x01_audit(ledger)
    base = _assemble_editor_placed(
        {"coverage_notes": "x"},
        ledger=ledger,
        proposals=proposals,
        violated=sorted(proposals),
        unresolved=False,
        open_questions=[],
        preserve={},
    )
    (edit,) = base["edits"]
    assert set(edit["requirement_ids"]) == set(x01_targets())
    assert [item["description"] for item in base["entities"]] == ["bowl of pho bo beef noodle soup"]


def test_two_subjects_under_one_label_are_still_refused() -> None:
    prompt = "Add a cup and a mug."
    ledger = edit_ledger(
        prompt,
        reply(
            [
                row("entity", "a cup", change_kind="object_add"),
                row("entity", "a mug", change_kind="object_add"),
            ],
            "Add",
            "and",
        ),
        anchor_roles=False,
    )
    missing = parse_observations(
        ledger,
        {
            f"r{index}": {
                "requirement": item.text,
                "evidence": "Not there.",
                "answer": "no - missing",
            }
            for index, item in enumerate(ledger.requirements)
        },
        not_applicable_kinds=(),
    )
    for labels, codes, groups in (
        (("cup", "cup"), {PlacementCode.TARGET_AMBIGUOUS}, 0),
        (("cup", "mug"), set(), 2),
    ):
        plan = placement_groups(
            ledger=ledger,
            verdicts=missing,
            proposals={index: add(label) for index, label in enumerate(labels)},
            policy=approved(),
            limits=AUTOMATIC,
        )
        assert set(plan.failures.values()) == codes and len(plan.groups) == groups


@given(
    st.lists(
        st.tuples(st.sampled_from([None, "a", "b", "c"]), st.sampled_from(["x", "y", "z"])),
        max_size=8,
    )
)
def test_property_add_rows_join_exactly_by_subject_or_label(
    rows: list[tuple[str | None, str]],
) -> None:
    subjects = {i: frozenset({s} if s else ()) for i, (s, _) in enumerate(rows)}
    labels = {i: label for i, (_, label) in enumerate(rows)}
    groups = _add_groups(range(len(rows)), subjects, labels)
    assert sorted(i for group in groups for i in group) == list(range(len(rows)))
    assert groups == sorted(groups) and all(list(g) == sorted(g) for g in groups)
    owner = {i: g for g in groups for i in g}
    for i, (subject, label) in enumerate(rows):
        for j, (other, name) in enumerate(rows):
            if label == name or (subject is not None and subject == other):
                assert owner[i] == owner[j]
    for group in groups:
        # Nothing joins without a chain of shared subjects or labels.
        reached = {group[0]}
        while True:
            near = {
                j
                for i in reached
                for j in group
                if labels[i] == labels[j] or subjects[i] & subjects[j]
            }
            if near <= reached:
                break
            reached |= near
        assert reached == set(group)


# --- C: the planner is told the rule, and one targeted repair may complete the row ------------


def edit_invocation() -> Any:
    return invocation(raw=X03_PROMPT).model_copy(
        update={"edit_instruction": True, "enhanced_prompt": None}
    )


async def plan_x03(*replies: list[dict[str, Any]], repair: int = 1) -> tuple[Any, Any]:
    provider = LabelledClaudeDouble(
        [json.dumps(x03_reply(rows), ensure_ascii=False) for rows in replies]
    )
    service = make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        local_attempts=1,
        max_attempts=1 + repair,
        primary_repair_attempts=repair,
        primary_fresh_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=256,
    )
    return await service.plan(edit_invocation()), provider


def keep_rows(ledger: RequirementLedger) -> list[tuple[str | None, set[str], bool]]:
    texts = {item.id: item.text for item in ledger.requirements}
    return [
        (item.negative_target, {texts[name] for name in item.depends_on}, item.requested_edit)
        for item in ledger.requirements
        if item.kind is RequirementKind.NEGATIVE
    ]


@pytest.mark.parametrize("wire", ["v15", "v16"])
def test_every_edit_planner_prompt_states_the_rule_the_binding_check_enforces(wire: Any) -> None:
    def rendered(edit: bool) -> str:
        return render_requirement_planner_prompt(
            edit_invocation().model_copy(update={"edit_instruction": edit}),
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            include_source_image=False,
            language_fields=True,
            count_noun=True,
            relation=True,
            wire_revision=wire,
        ).system_text

    rule = (
        "One clause is one such row, however many things it names: its depends_on lists the "
        "entity row of every one of them, never one row per thing."
    )
    assert rendered(True).count(rule) == 1
    assert rule not in rendered(False)


@pytest.mark.asyncio
async def test_the_single_x03_row_is_accepted_without_a_repair() -> None:
    result, provider = await plan_x03(x03_single(), repair=0)
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert keep_rows(result.ledger) == [("predicate", {"the other cabin", "sky"}, False)]


@pytest.mark.asyncio
@pytest.mark.parametrize("first", ["split", "partial"])
async def test_the_stored_x03_form_is_repaired_once(first: str) -> None:
    rows = x03_split() if first == "split" else x03_rows(keep(KEEP_BOTH, [4]))
    result, provider = await plan_x03(rows, x03_single())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert [item.outcome for item in result.ledger.planner_attempts] == [
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        PlannerAttemptOutcome.SUCCEEDED,
    ]
    assert keep_rows(result.ledger) == [("predicate", {"the other cabin", "sky"}, False)]


@pytest.mark.asyncio
async def test_the_split_x03_form_is_refused_when_repair_is_off() -> None:
    result, provider = await plan_x03(x03_split(), repair=0)
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert "planner_binding_negative_scope" in {item.code for item in result.ledger.diagnostics}


def flagged_removal() -> list[dict[str, Any]]:
    return x03_rows(
        keep(
            KEEP_BOTH,
            [4],
            negative_target=4,
            requested_edit=True,
            change_kind="object_remove",
        )
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "repaired",
    [
        x03_split(),
        x03_rows(keep(KEEP_BOTH, [3])),
        x03_rows(),
        x03_rows(keep(KEEP_BOTH, [0, 3, 4])),
        x03_rows(keep(KEEP_BOTH, [3], negative_target=3), keep(KEEP_BOTH, [4], negative_target=4)),
        flagged_removal(),
    ],
    ids=["same", "one-participant", "dropped", "foreign-participant", "excluded", "removal"],
)
async def test_a_repair_that_is_not_the_completed_row_is_never_trusted(
    repaired: list[dict[str, Any]],
) -> None:
    result, provider = await plan_x03(x03_split(), repaired)
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


def with_row(index: int, **change: Any) -> list[dict[str, Any]]:
    rows = x03_single()
    rows[index] = {**rows[index], **change}
    return rows


def without_red_tiles() -> list[dict[str, Any]]:
    rows = x03_single()
    del rows[2]
    rows[-1]["depends_on"] = [2, 3]
    return rows


def widened_repairs() -> dict[str, list[dict[str, Any]]]:
    """The completed keep row, plus one change the repair was not asked for."""

    return {
        "added-object": [
            *x03_single(),
            row("entity", "the reference", change_kind="object_add"),
        ],
        "added-attribute": [
            *x03_single(),
            row("attribute", "left", change_kind="attribute", depends_on=[0]),
        ],
        "added-removal": [
            *x03_single(),
            row(
                "negative",
                "the left cabin",
                change_kind="object_remove",
                requested_edit=True,
                negative_target=0,
                depends_on=[0],
            ),
        ],
        "removed-row": without_red_tiles(),
        "changed-kind": with_row(0, kind="global"),
        "changed-change-kind": with_row(1, change_kind="object_add"),
        "new-target": with_row(2, depends_on=[0]),
        "wider-target": with_row(2, depends_on=[0, 1]),
        "wider-region": with_row(1, excerpt="the roof of the left cabin"),
        "changed-polarity": with_row(4, polarity="negative", negation_quote="unchanged"),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("first", ["split", "partial"])
@pytest.mark.parametrize("name", list(widened_repairs()))
async def test_a_keep_repair_may_change_nothing_but_the_keep_clause(name: str, first: str) -> None:
    rows = x03_split() if first == "split" else x03_rows(keep(KEEP_BOTH, [4]))
    result, provider = await plan_x03(rows, widened_repairs()[name])
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.ledger.coverage_verdict.value != "trusted"


def scope_change(repaired: dict[str, Any], **options: Any) -> bool:
    original = prompt_envelope(X03_PROMPT)
    baseline = negative_scope_baseline(
        original,
        decode_planner_reply(x03_reply(x03_split()), "v15"),
        edit_instruction=True,
    )
    assert isinstance(baseline, CompletedScopeBaseline)
    return repair_changes_selectors(
        baseline, original, decode_planner_reply(repaired, "v15"), edit_instruction=True, **options
    )


def test_the_shared_hold_also_freezes_non_visual_text_and_coverage() -> None:
    """``repair_changes_selectors`` serves the standalone and the merged repair alike."""

    completed = x03_reply(x03_single())
    assert not scope_change(completed)
    hidden = {
        **completed,
        "non_visual": [*completed["non_visual"], {"segment": 0, "excerpt": "of"}],
    }
    assert scope_change(hidden)
    assert scope_change({**completed, "non_visual": completed["non_visual"][:-1]})
    assert scope_change({**completed, "coverage_complete": False})
    # The first reply read only a part of the clause, so its negation reading may change.
    reread = with_row(5, polarity="negative", negation_quote="unchanged")
    assert not scope_change(x03_reply(reread))


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [False, True])
async def test_a_repair_of_a_refused_count_may_not_add_an_object_either(extra: bool) -> None:
    def rows(**count: Any) -> list[dict[str, Any]]:
        cabin = keep("Leave the other cabin", [3], negative_target=3)
        return x03_rows(cabin, keep("sky unchanged", [4], negative_target=4, **count))

    added = [row("entity", "the reference", change_kind="object_add")] if extra else []
    result, provider = await plan_x03(
        rows(count_basis="total", count_value=2, count_unit="single"), [*rows(), *added]
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    refused = "planner_repair_changed_source_selectors" in {
        item.code for item in result.ledger.diagnostics
    }
    assert refused is extra
    assert (result.ledger.coverage_verdict.value == "trusted") is not extra


@pytest.mark.asyncio
async def test_a_reply_with_another_refusal_gets_no_repair_held_to_the_completion() -> None:
    broken = x03_split()
    broken[2] = {**broken[2], "excerpt": "blue tiles"}
    result, provider = await plan_x03(broken, x03_single())
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@given(
    named=st.lists(st.sets(st.sampled_from([3, 4]), min_size=1), min_size=1, max_size=3),
    extra=st.lists(
        st.tuples(
            st.sampled_from(["entity", "attribute", "global"]),
            st.sampled_from(["the reference", "tiles", "roof", "red", "the left cabin"]),
            st.sampled_from(["object_add", "object_replace", "attribute", "layout", "style"]),
        ),
        max_size=2,
    ),
    retagged=st.none()
    | st.tuples(
        st.integers(0, 4), st.sampled_from(["object_add", "object_replace", "layout", "identity"])
    ),
    dropped=st.none() | st.just(2),
)
def test_property_a_repair_never_adds_edit_authority(
    named: list[set[int]],
    extra: list[tuple[str, str, str]],
    retagged: tuple[int, str] | None,
    dropped: int | None,
) -> None:
    """Whatever the repair changes beside the keep clause, only the pure completion is admitted."""

    original = prompt_envelope(X03_PROMPT)
    first = x03_rows(*(keep(KEEP_BOTH, sorted(item)) for item in named))
    baseline = negative_scope_baseline(
        original, decode_planner_reply(x03_reply(first), "v15"), edit_instruction=True
    )
    assert baseline is not None
    if not isinstance(baseline, CompletedScopeBaseline):
        # Nothing was split or incomplete (exact repeats of the complete row fold on their own).
        assert all(item == {3, 4} for item in named)
        return
    rows = without_red_tiles() if dropped is not None else x03_single()
    if retagged is not None and retagged[0] < len(rows) - 1:
        rows[retagged[0]] = {**rows[retagged[0]], "change_kind": retagged[1]}
    for kind, excerpt, change_kind in extra:
        fields = {"depends_on": [0]} if kind == "attribute" else {}
        rows.append(row(kind, excerpt, change_kind=change_kind, **fields))
    changed = repair_changes_selectors(
        baseline,
        original,
        decode_planner_reply(x03_reply(rows), "v15"),
        edit_instruction=True,
    )
    assert changed is (rows != x03_single())


@pytest.mark.parametrize(
    "change",
    [
        {"requested_edit": True, "change_kind": "object_remove", "negative_target": 4},
        {"negative_target": 4},
    ],
)
def test_only_unflagged_predicate_rows_are_completed(change: dict[str, Any]) -> None:
    rows = x03_rows(keep(KEEP_BOTH, [3]), keep(KEEP_BOTH, [4], **change))
    payload = decode_planner_reply(x03_reply(rows), "v15")
    assert (
        negative_scope_baseline(prompt_envelope(X03_PROMPT), payload, edit_instruction=True) is None
    )


@given(
    order=st.permutations(range(5)),
    named=st.lists(st.sets(st.sampled_from([3, 4]), min_size=1), min_size=1, max_size=3),
)
def test_property_the_scope_to_reproduce_is_the_single_complete_row(
    order: list[int], named: list[set[int]]
) -> None:
    """Whatever the split, the participants named and the item order, one scope is demanded."""

    def moved(rows: list[dict[str, Any]]) -> dict[str, Any]:
        place = {old: new for new, old in enumerate(order)}
        entities = [copy.deepcopy(rows[old]) for old in order]
        body = [*entities, *copy.deepcopy(rows[5:])]
        for item in body:
            if "depends_on" in item:
                item["depends_on"] = [place[old] for old in item["depends_on"]]
        return x03_reply(body)

    original = prompt_envelope(X03_PROMPT)
    baselines = [
        negative_scope_baseline(
            original, decode_planner_reply(moved(rows), "v15"), edit_instruction=True
        )
        for rows in (
            x03_rows(*(keep(KEEP_BOTH, sorted(item)) for item in named)),
            x03_single(),
        )
    ]
    assert baselines[0] is not None and baselines[1] is not None
    assert baselines[0].declared == baselines[1].declared
    assert baselines[0].repair_skip_reason is None


# --- the recorded cause ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "code", ["planner_binding_negative_scope", "planner_repair_skipped_undeclared_negative"]
)
def test_a_scope_refusal_is_not_blamed_on_the_model_by_a_fixed_mapping(code: str) -> None:
    assert classify_ledger_failure_cause(code) == "unclassified"
