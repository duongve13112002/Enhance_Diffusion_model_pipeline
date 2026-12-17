"""CPU contracts for source-grounded standalone planning."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from copy import deepcopy
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import Phase, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.add_counts import (
    EDIT_COUNT_VERDICT_REQUIRED,
    CountForm,
    CountReading,
    PromptCountVerdict,
)
from image_correction.audit_plan import RequirementKind
from image_correction.claude_schema import project_claude_response_schema
from image_correction.gemini_flash_lite_planner import (
    _project_provider_json_schema,
    _provider_response_json_schema,
)
from image_correction.generation_keyword_gate import KeywordGate
from image_correction.generation_keywords import extract_generation_keywords
from image_correction.generation_planning import (
    is_trusted_generation_ledger,
    plan_generation_prompt,
)
from image_correction.observation_audit import (
    PlacementCode,
    PlacementGroup,
    PlacementReply,
    validate_placement,
)
from image_correction.planner_failure_capture import CAPTURE_SCHEMA_VERSION, reply_sha256
from image_correction.planner_failure_replay import load_saved_reply, replay_saved_reply
from image_correction.planner_schema_diagnostics import PlannerSchemaClassification
from image_correction.planner_wire_schema import (
    EXCERPT_CHARACTER_PATTERN,
    project_requirement_planner_wire_schema,
    requirement_planner_wire_schema_sha256,
)
from image_correction.prompt_segments import PromptSegment, contextual_excerpt_occurrences
from image_correction.requirement_ledger import (
    OPERATION_REPAIR_CHANGED,
    CoverageVerdict,
    ExtractionMethod,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
    decode_contextual_repair_baseline,
    decode_planner_reply,
    ledger_from_planner_payload,
    negative_scope_baseline,
    planner_segments,
    repair_changes_selectors,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.generation_polarity import PLANNER_IDENTITY
from tests.unit.test_auto_reference_keywords import SETTINGS as RETRIEVAL_SETTINGS
from tests.unit.test_generation_keyword_evidence import JOB, _record, preflight, reasons
from tests.unit.test_missing_object_placement import LIMITS
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_requirement_planner import ScriptedProvider, invocation


def row(excerpt: str, kind: str, role: str = "final", **fields: Any) -> dict[str, Any]:
    return {
        "segment": 0,
        "excerpt": excerpt,
        "kind": kind,
        "atomic": True,
        "change_kind": "attribute",
        "role": role,
        "left_context": "",
        "right_context": "",
        **fields,
    }


def reply(*rows: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {
        "contract_version": "6",
        "stage": "requirement_planning",
        "coverage_complete": True,
        "non_visual": [],
        "source_selectors": [],
        "requirements": list(rows),
        **fields,
    }


def test_r4_relation_uses_unique_context() -> None:
    prompt = "Exactly four orange traffic cones in a row on an empty parking lot."
    source = env(prompt)
    rows = [
        row("orange traffic cones", "entity"),
        row("parking lot", "entity"),
        row("on", "relation", negative_target="none", depends_on=[0, 1]),
    ]
    legacy = [
        {k: v for k, v in item.items() if k not in {"role", "left_context", "right_context"}}
        for item in rows
    ]
    _, issues = resolve_planner_payload(
        source,
        RequirementPlannerPayload.model_validate(reply(*legacy, contract_version="5")),
    )
    assert any(issue.code == "binding_ambiguous" for issue in issues)
    rows[2].update(left_context="row ", right_context=" an empty")
    bound, issues = resolve_planner_payload(
        source, RequirementPlannerPayload.model_validate(reply(*rows))
    )
    assert not issues
    relation = next(item for item in bound if item.kind is RequirementKind.RELATION)
    assert (relation.start, relation.end) == (43, 45)


@pytest.mark.parametrize("key", ["left_context", "right_context", "role"])
def test_v6_requires_explicit_locator_and_role(key: str) -> None:
    entity = row("cones", "entity")
    del entity[key]
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(reply(entity))


def test_legacy_version_cannot_borrow_v6_authority() -> None:
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(
            reply(row("cones", "entity"), contract_version="5")
        )


def test_v6_edit_cannot_omit_preservation_text() -> None:
    source = env("A bicycle beside the wall, keep the rest unchanged.")
    payload = RequirementPlannerPayload.model_validate(
        reply(row("A bicycle beside the wall", "global"))
    )
    _, issues = resolve_planner_payload(source, payload, edit_instruction=True)
    assert any(issue.code == "segment_uncovered" for issue in issues)


def selector(excerpt: str, carrier: int, target: int, anchor: int) -> dict[str, Any]:
    return {
        "segment": 0,
        "excerpt": excerpt,
        "left_context": "",
        "right_context": "",
        "edit_carrier": carrier,
        "source_target": target,
        "retained_anchors": [anchor],
    }


def negative(excerpt: str, change: str, target: int) -> dict[str, Any]:
    return row(
        excerpt,
        "negative",
        "negative",
        change_kind=change,
        depends_on=[target],
        requested_edit=True,
        negative_target=target,
    )


def command(
    excerpt: str, change: str, participants: list[int], covers: list[int]
) -> dict[str, Any]:
    return row(
        excerpt,
        "event",
        "command",
        change_kind=change,
        depends_on=participants,
        requested_edit=True,
        negative_target="none",
        covered_by=covers,
    )


def preserve(excerpt: str, anchor: int) -> dict[str, Any]:
    return row(
        excerpt,
        "negative",
        "preservation",
        change_kind="attribute",
        depends_on=[anchor],
        negative_target="predicate",
    )


def replay_cases() -> list[tuple[str, str, bool, dict[str, Any], str]]:
    # Evidence-derived reconstructions from .tmp/planbind/TASK.md. These are
    # gold declarations and deliberately do not claim to recover the replies.
    return [
        (
            "gen-cnt-01",
            "Exactly four orange traffic cones in a row on an empty parking lot.",
            False,
            reply(
                row("orange traffic cones", "entity"),
                row("an empty parking lot", "entity"),
                row(
                    "Exactly four orange traffic cones",
                    "count",
                    depends_on=[0],
                    negative_target="none",
                ),
                row("in a row", "attribute", depends_on=[0], negative_target="none"),
                row(
                    "on",
                    "relation",
                    depends_on=[0, 1],
                    negative_target="none",
                    left_context="row ",
                    right_context=" an empty",
                ),
            ),
            "ambiguous",
        ),
        (
            "obj-02-r3",
            "Remove the bicycle leaning against the wall.",
            True,
            reply(
                row("the bicycle", "entity", change_kind="object_remove"),
                row("wall", "entity", "retained", change_kind="attribute"),
                negative("Remove the bicycle", "object_remove", 0),
                command("Remove", "object_remove", [0], [2]),
                source_selectors=[selector("leaning against the wall", 2, 0, 1)],
            ),
            "carrier",
        ),
        (
            "cnt-02",
            "Remove one of the birds from the wire.",
            True,
            reply(
                row("the birds", "entity", change_kind="object_remove"),
                row("wire", "entity", "retained", change_kind="attribute"),
                row(
                    "one of the birds",
                    "count",
                    "counted_removal",
                    change_kind="object_remove",
                    negative_target="none",
                    depends_on=[0],
                    count_basis="removed",
                    count_value=1,
                    count_unit="single",
                    count_quote="one",
                    count_noun_quote="birds",
                ),
                command("Remove", "object_remove", [0], [2]),
                source_selectors=[selector("from the wire", 2, 0, 1)],
            ),
            "carrier",
        ),
        (
            "vn-02",
            "Đổi bát mì trên bàn thành một bát phở bò.",
            True,
            reply(
                row("bát mì", "entity", change_kind="object_replace"),
                row("bàn", "entity", "retained", change_kind="attribute"),
                negative("Đổi bát mì", "object_replace", 0),
                row("một bát phở bò", "entity", change_kind="object_add"),
                command("thành", "object_replace", [0, 3], [2, 3]),
                source_selectors=[selector("trên bàn", 2, 0, 1)],
            ),
            "relation",
        ),
        (
            "neg-01",
            "Remove all the people from the beach and keep the rest unchanged.",
            True,
            reply(
                row("all the people", "entity", change_kind="object_remove"),
                row("beach", "entity", "retained", change_kind="attribute"),
                negative("Remove all the people", "object_remove", 0),
                preserve("and keep the rest unchanged", 1),
                source_selectors=[selector("from the beach", 2, 0, 1)],
            ),
            "uncovered",
        ),
        (
            "neg-03",
            "Chỉ xóa chiếc xe máy ở góc trái, đừng thêm hay đổi gì khác.",
            True,
            reply(
                row("chiếc xe máy", "entity", change_kind="object_remove"),
                row("góc trái", "entity", "retained", change_kind="attribute"),
                negative("Chỉ xóa chiếc xe máy", "object_remove", 0),
                preserve("đừng thêm hay đổi gì khác", 1),
                source_selectors=[selector("ở góc trái", 2, 0, 1)],
            ),
            "negative_target",
        ),
    ]


def unsafe_reply(body: dict[str, Any], change: str) -> dict[str, Any]:
    unsafe = deepcopy(body)
    rows = unsafe["requirements"]
    if change == "ambiguous":
        rows[-1].update(left_context="", right_context="")
    elif change == "carrier":
        unsafe["source_selectors"][0]["edit_carrier"] = 3
    elif change == "uncovered":
        rows.pop()
    elif change == "relation":
        rows.append(
            row(
                "trên bàn",
                "relation",
                change_kind="attribute",
                depends_on=[0, 1],
                negative_target="none",
            )
        )
    elif change == "negative_target":
        rows[2]["negative_target"] = "predicate"
    return unsafe


def reconstructed_legacy(job: str, body: dict[str, Any]) -> dict[str, Any]:
    baseline = deepcopy(body)
    baseline["contract_version"] = "5"
    rows = baseline["requirements"]
    selectors = baseline["source_selectors"]
    if job == "obj-02-r3":
        rows.append(
            row(
                "leaning against the wall",
                "relation",
                change_kind="pose",
                depends_on=[0, 1],
                negative_target="none",
            )
        )
    elif job == "cnt-02":
        selectors[0]["edit_carrier"] = 3
        rows[3].pop("covered_by")
    elif job == "vn-02":
        selectors[0]["edit_carrier"] = 4
    elif job == "neg-01":
        rows.pop()
        rows.append(command("Remove", "object_remove", [0], [2]))
        rows[-1].pop("covered_by")
    elif job == "neg-03":
        rows[2]["negative_target"] = "predicate"
    for item in [*rows, *selectors, *baseline["non_visual"]]:
        for key in ("role", "left_context", "right_context"):
            item.pop(key, None)
    return baseline


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("job", "raw", "edit", "body", "change"),
    [pytest.param(*case, id=case[0]) for case in replay_cases()],
)
async def test_reconstructed_v16_replay(
    job: str, raw: str, edit: bool, body: dict[str, Any], change: str
) -> None:
    legacy = reconstructed_legacy(job, body)
    if job == "neg-03":
        with pytest.raises(ValidationError) as error:
            decode_planner_reply(legacy, "v15")
        assert any("negative_target" in item["type"] for item in error.value.errors())
    else:
        analysis = analyse_planner_reply(
            env(raw), decode_planner_reply(legacy, "v15"), edit_instruction=edit
        )
        codes = {issue.code for issue in analysis.issues}
        expected = {
            "gen-cnt-01": {"binding_ambiguous"},
            "obj-02-r3": {"binding_negative_scope", "binding_selector_scope"},
            "cnt-02": {"binding_selector_scope", "binding_unbound"},
            "vn-02": {
                "binding_selector_scope",
                "binding_selector_target_missing",
                "binding_selector_target_conflict",
            },
            "neg-01": {"binding_unbound"},
        }
        assert codes & expected[job], (job, codes)

    request = invocation(raw=raw).model_copy(update={"edit_instruction": edit})
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body, ensure_ascii=False)])
    service = make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=1,
        primary_repair_attempts=0,
    )
    admitted = await service.plan(request)
    if job == "cnt-02":
        assert admitted.decision is PlannerServiceDecision.NEEDS_REVIEW
        assert [item.code for item in admitted.ledger.diagnostics] == [EDIT_COUNT_VERDICT_REQUIRED]
        assert not admitted.ledger.source_selectors
    else:
        assert admitted.ledger.coverage_verdict is CoverageVerdict.TRUSTED, (
            job,
            admitted.ledger.diagnostics,
        )
    assert admitted.ledger.planner_payload_version == "6"
    assert provider.calls == [PlannerAttemptKind.NORMAL]

    unsafe_text = json.dumps(unsafe_reply(body, change), ensure_ascii=False)
    try:
        decode_planner_reply(json.loads(unsafe_text), "v16")
    except ValidationError:
        # Decision 990: a reply the payload model refuses with repairable labels gets the one
        # repair; the repair here is the same unsafe reply, refused again, which ends the unit.
        whole_refusal = True
    else:
        whole_refusal = False
    unsafe = ScriptedProvider(
        PlannerProviderKind.LOCAL, [unsafe_text, unsafe_text] if whole_refusal else [unsafe_text]
    )
    refusal = await make_requirement_planner_service(
        qwen=unsafe,
        wire_revision="v16",
        include_source_image=False,
        # gen-cnt-01 (binding_ambiguous) and neg-01 (segment_uncovered with valid selectors)
        # remain repair-eligible when max_attempts >= 2; this fixture tests a 1-reply refusal.
        max_attempts=1 if job in {"gen-cnt-01", "neg-01"} else 2,
        primary_repair_attempts=0,
    ).plan(request)
    assert refusal.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert refusal.ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    assert unsafe.calls == (
        [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
        if whole_refusal
        else [PlannerAttemptKind.NORMAL]
    )


def _on_wire(body: dict[str, Any], revision: str) -> dict[str, Any]:
    body = deepcopy(body)
    if revision == "v15":
        body["contract_version"] = "5"
        for item in (*body["requirements"], *body["source_selectors"], *body["non_visual"]):
            for key in ("role", "left_context", "right_context"):
                item.pop(key, None)
    return body


@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize("language_fields", [False, True], ids=["off", "required"])
@pytest.mark.parametrize("claim", [1, 99], ids=["matches", "inflated"])
def test_counted_selector_needs_an_independent_original_prompt_verdict(
    wire: Any, language_fields: bool, claim: int
) -> None:
    _, raw, _, gold, _ = replay_cases()[2]
    assert gold["requirements"][2]["count_quote"] == "one"
    body = _on_wire(gold, wire)
    body["requirements"][2]["count_value"] = claim
    if language_fields:
        for item in body["requirements"]:
            item["polarity"] = "affirmative"
    original = env(raw)
    payload = decode_planner_reply(body, wire)
    analysis = analyse_planner_reply(original, payload, edit_instruction=True)
    target = analysis._admission.trace.source_selectors[0].source_target
    start = raw.index("one")
    noun = raw.index("birds")
    verdict = PromptCountVerdict(
        original.sha256,
        (target,),
        "removed",
        "single",
        1,
        None,
        (start, start + 3),
        (noun, noun + 5),
    )

    def build(*verdicts: PromptCountVerdict) -> Any:
        return ledger_from_planner_payload(
            original=original,
            enhanced=None,
            payload=payload,
            extraction_method=ExtractionMethod.LOCAL,
            provider_id="local",
            attempts=(),
            edit_instruction=True,
            order_verdicts=None,
            analysis=analysis,
            count_verdicts=verdicts,
        )

    if wire == "v15":
        historical = build()
        assert historical.coverage_verdict is CoverageVerdict.TRUSTED
        assert historical.source_selectors[0].remove_count == claim
        return

    for unusable in (
        (),
        (replace(verdict, prompt_sha256="a" * 64),),
        (replace(verdict, quantity_span=(start + 1, start + 3)),),
        (replace(verdict, target_ids=("req_other",)),),
        (replace(verdict, basis="total"),),
    ):
        held = build(*unusable)
        assert not held.source_selectors
        assert [item.code for item in held.diagnostics] == [EDIT_COUNT_VERDICT_REQUIRED]
    checked = build(verdict)
    if claim == 1:
        assert checked.coverage_verdict is CoverageVerdict.TRUSTED
        assert checked.source_selectors[0].remove_count == 1
    else:
        assert not checked.source_selectors
        assert [item.code for item in checked.diagnostics] == [EDIT_COUNT_VERDICT_REQUIRED]


@pytest.mark.asyncio
@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize("mode", ["off", "required"])
async def test_runtime_count_refusal_mints_no_selector_in_either_language_mode(
    wire: Any, mode: str
) -> None:
    _, raw, _, gold, _ = replay_cases()[2]
    body = _on_wire(gold, wire)
    body["requirements"][2]["count_value"] = 99
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body)])
    result = await make_requirement_planner_service(
        qwen=provider,
        wire_revision=wire,
        include_source_image=False,
        max_attempts=1,
        primary_repair_attempts=0,
        language_fields_mode=mode,
        language_fields_max_quote_characters=64 if mode == "required" else None,
    ).plan(invocation(raw=raw).model_copy(update={"edit_instruction": True}))
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    if wire == "v15" and mode == "required":
        assert EDIT_COUNT_VERDICT_REQUIRED not in {item.code for item in result.ledger.diagnostics}
        return
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not result.ledger.source_selectors
    if wire == "v15" and mode == "off":
        assert result.ledger.planner_attempts[0].outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
    else:
        assert EDIT_COUNT_VERDICT_REQUIRED in {item.code for item in result.ledger.diagnostics}


@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize("form", [CountForm.DELTA, CountForm.TOTAL])
def test_add_delta_and_total_use_only_prompt_grounded_reader_agreement(
    wire: Any, form: CountForm
) -> None:
    raw = "Add one cat." if form is CountForm.DELTA else "Make it one cat."
    original = env(raw)
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        order_verdicts=None,
        attempts=(),
        edit_instruction=True,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="local",
        payload=decode_planner_reply(
            _on_wire(reply(row(raw.rstrip("."), "entity", change_kind="object_add")), wire),
            wire,
        ),
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    cat = ledger.requirements[0].id
    amount, noun = raw.index("one"), raw.index("cat")
    verdict = PromptCountVerdict(
        original.sha256,
        (cat,),
        "added" if form is CountForm.DELTA else "total",
        "single",
        1,
        None,
        (amount, amount + 3),
        (noun, noun + 3),
    )
    group = PlacementGroup(
        slot=0, target="cat", indices=(0,), keep_indices=(), forbidden_indices=()
    )
    placed = PlacementReply(
        visible_count=0,
        existing_boxes=(),
        anchor=None,
        anchor_keep_index=None,
        keep_boxes={},
        scene_boxes=(),
        forbidden_conflict=None,
        new_boxes=((0.2, 0.2, 0.4, 0.4),),
        status="proposed",
        reading=CountReading(form, 1, "one cat"),
    )
    assert (
        validate_placement(
            ledger,
            group,
            placed,
            LIMITS,
            original_prompt=raw,
            count_verdicts=(verdict,),
        ).code
        is None
    )
    if wire == "v15":
        assert validate_placement(ledger, group, placed, LIMITS, original_prompt=raw).code is None
        return
    for reply_, evidence in (
        (placed, ()),
        (replace(placed, reading=replace(placed.reading, value=99)), (verdict,)),
        (placed, (replace(verdict, basis="removed"),)),
        (placed, (replace(verdict, noun_span=(amount, amount + 3)),)),
    ):
        assert (
            validate_placement(
                ledger,
                group,
                reply_,
                LIMITS,
                original_prompt=raw,
                count_verdicts=evidence,
            ).code
            is PlacementCode.COUNT_VERDICT_REQUIRED
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize("fault", ["binding_range", "ambiguous_on"])
async def test_selector_free_generation_uses_existing_repair_slot(wire: Any, fault: str) -> None:
    _, raw, _, gold, _ = replay_cases()[0]
    repaired = _on_wire(gold, wire)
    relation = next(item for item in repaired["requirements"] if item["kind"] == "relation")
    if wire == "v15":
        relation["excerpt"] = "on an empty parking lot"
    first = deepcopy(repaired)
    bad = next(item for item in first["requirements"] if item["kind"] == "relation")
    if fault == "binding_range":
        bad["depends_on"] = [bad["depends_on"][0], len(first["requirements"]) + 1]
    else:
        bad["excerpt"] = "on"
        if wire == "v16":
            bad.update(left_context="", right_context="")
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(first), json.dumps(repaired)]
    )
    result = await make_requirement_planner_service(
        qwen=provider,
        wire_revision=wire,
        include_source_image=False,
        local_attempts=2,
        max_attempts=2,
        primary_repair_attempts=0,
    ).plan(invocation(raw=raw).model_copy(update={"edit_instruction": False}))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED, result.ledger.diagnostics


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        ("negative", "planner_repair_skipped_undeclared_negative"),
        ("unknown", "planner_repair_skipped_unreadable_scope"),
    ],
)
async def test_v16_repair_holds_when_protected_scopes_cannot_be_read(
    damage: str, reason: str
) -> None:
    _, raw, _, body, _ = replay_cases()[0]
    body["requirements"][-1]["depends_on"] = [0, 9]
    if damage == "negative":
        body["requirements"].append(negative("unbound scope", "object_remove", 0))
    else:
        body.pop("source_selectors")
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body)])
    result = await make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        include_source_image=False,
        local_attempts=2,
        max_attempts=2,
        primary_repair_attempts=0,
    ).plan(invocation(raw=raw).model_copy(update={"edit_instruction": False}))
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert result.ledger.planner_attempts[0].repair_skip_reason == reason


@pytest.mark.asyncio
async def test_v16_whole_refusal_with_unreadable_selectors_gets_one_repair() -> None:
    """Decision 990: the selector baseline of a refused reply is unreadable and is not invented.

    The first reply is refused by the payload model with repairable labels, so it gets the one
    repair as a fresh reply; a repair refused again is final.
    """

    _, raw, _, body, _ = replay_cases()[0]
    body["requirements"][-1]["depends_on"] = [0, 9]
    body["source_selectors"] = [selector("from the wire", 2, 0, 1)]
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body), json.dumps(body)])
    result = await make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        include_source_image=False,
        local_attempts=2,
        max_attempts=2,
        primary_repair_attempts=0,
    ).plan(invocation(raw=raw).model_copy(update={"edit_instruction": False}))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.planner_attempts[0].repair_skip_reason is None
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.asyncio
async def test_scope_free_repair_holds_resolved_declaration_metadata() -> None:
    _, raw, _, good, _ = replay_cases()[0]
    first = deepcopy(good)
    first["requirements"][-1].update(left_context="", right_context="")
    good["requirements"][0]["change_kind"] = "style"
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(first), json.dumps(good)])
    result = await make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        include_source_image=False,
        local_attempts=2,
        max_attempts=2,
        primary_repair_attempts=0,
    ).plan(invocation(raw=raw).model_copy(update={"edit_instruction": False}))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


def test_two_contextual_occurrences_never_pick_first() -> None:
    @settings(max_examples=16, phases=(Phase.generate,))
    @given(st.tuples(st.booleans(), st.booleans(), st.booleans(), st.booleans()))
    def both_occurrences_are_visible(bits: tuple[bool, bool, bool, bool]) -> None:
        size = 1 + sum(1 << i for i, bit in enumerate(bits) if bit)
        focus = "a" * size
        raw = f"x{focus}y x{focus}y"
        (segment,) = planner_segments(env(raw))
        matches = contextual_excerpt_occurrences(raw, segment, focus, "x", "y")
        assert matches == ((1, 1 + size), (size + 4, 2 * size + 4))

    both_occurrences_are_visible()


@pytest.mark.parametrize(
    ("raw", "focus", "left", "right", "expected"),
    [
        pytest.param("x e\u0301 y", "é", "x ", " y", ((2, 4),), id="nfd"),
        pytest.param("x e\u0301 y", "e", "x ", "\u0301 y", (), id="combining-seam"),
        pytest.param("x \u1100\u1161 y", "\u1161", "x \u1100", " y", (), id="hangul-seam"),
        pytest.param("中猫中猫", "猫", "中猫中", "", ((3, 4),), id="cjk"),
        pytest.param("🚲 x 🚲 y", "🚲", "x ", " y", ((4, 5),), id="astral"),
    ],
)
def test_context_maps_to_exact_raw_focus(
    raw: str, focus: str, left: str, right: str, expected: tuple[tuple[int, int], ...]
) -> None:
    (segment,) = planner_segments(env(raw))
    assert contextual_excerpt_occurrences(raw, segment, focus, left, right) == expected


@pytest.mark.parametrize(
    ("raw", "focus", "left", "right", "unsafe", "span", "code"),
    [
        pytest.param(
            "xoa con ma ben trai",
            "con ma",
            "xoa ",
            " ben trai",
            {"excerpt": "con má"},
            (4, 10),
            "excerpt_not_found",
            id="unaccented-vi",
        ),
        pytest.param(
            "xóa con má bên trái",
            "con má",
            "xóa ",
            " bên trái",
            {"left_context": "xoa "},
            (4, 10),
            "excerpt_not_found",
            id="accented-vi",
        ),
        pytest.param(
            "mot ca\u0301i mu\u0303 mau do",
            "cái mũ",
            "mot ",
            " mau do",
            {"excerpt": "cai mu"},
            (4, 12),
            "excerpt_not_found",
            id="nfd-vi",
        ),
        pytest.param(
            "🚲 👩‍👩‍👧 beside 👩",
            "👩‍👩‍👧",
            "🚲 ",
            " beside",
            {"excerpt": "👩", "left_context": "", "right_context": ""},
            (2, 7),
            "binding_ambiguous",
            id="astral-zwj",
        ),
        pytest.param(
            "LTR אבג next אבג",
            "אבג",
            "next ",
            "",
            {"excerpt": "גבא"},
            (13, 16),
            "excerpt_not_found",
            id="bidi-logical-order",
        ),
        pytest.param(
            "LTR אבג next אבג",
            "אבג",
            "LTR ",
            " next",
            {"left_context": "LTR \u202e"},
            (4, 7),
            "excerpt_not_found",
            id="bidi-forged-control",
        ),
    ],
)
def test_unicode_locator_admits_exact_provenance_and_refuses_unsafe_twin(
    raw: str,
    focus: str,
    left: str,
    right: str,
    unsafe: dict[str, str],
    span: tuple[int, int],
    code: str,
) -> None:
    source = env(raw)
    item = row(focus, "entity", left_context=left, right_context=right)
    bound, _ = resolve_planner_payload(source, decode_planner_reply(reply(item), "v16"))
    (entity,) = bound
    assert (entity.start, entity.end) == span
    assert unicodedata.normalize("NFC", raw[entity.start : entity.end]) == focus
    bound, issues = resolve_planner_payload(
        source, decode_planner_reply(reply(item | unsafe), "v16")
    )
    assert not bound
    assert code in {issue.code for issue in issues}


def test_v16_context_keeps_unicode_scalars_and_refuses_lone_surrogates() -> None:
    body = reply(row("🐦", "entity", left_context="🚲 "))
    verified = decode_planner_reply(json.loads(json.dumps(body)), "v16")
    assert verified.requirements[0].source_context == ("🚲 ", "")
    body["requirements"][0]["right_context"] = "\ud800"
    with pytest.raises(ValidationError):
        decode_planner_reply(json.loads(json.dumps(body)), "v16")


def test_hosted_and_local_decoder_pins_active_version() -> None:
    body = reply(row("cones", "entity"))
    assert decode_planner_reply(body, "v16").contract_version == "6"
    with pytest.raises(ValidationError, match="revision mismatch"):
        decode_planner_reply(body, "v15")
    legacy = reply({"segment": 0, "excerpt": "cones", "kind": "entity"}, contract_version="5")
    with pytest.raises(ValidationError, match="revision mismatch"):
        decode_planner_reply(legacy, "v16")


def test_context_is_never_coverage_credit() -> None:
    source = env("A wheel, keep the rest unchanged")
    payload = RequirementPlannerPayload.model_validate(
        reply(row("A wheel", "entity", right_context=", keep the rest unchanged"))
    )
    _, issues = resolve_planner_payload(source, payload, edit_instruction=True)
    assert any(issue.code == "segment_uncovered" for issue in issues)


def test_repair_cannot_move_a_resolved_occurrence() -> None:
    source = env("left hat and hat right")
    first = RequirementPlannerPayload.model_validate(
        reply(row("hat", "entity", left_context="left "))
    )
    baseline = negative_scope_baseline(source, first)
    assert baseline is not None and baseline.selectors.declaration_sha256
    same_focus = RequirementPlannerPayload.model_validate(
        reply(row("hat", "entity", right_context=" and"))
    )
    assert not repair_changes_selectors(baseline, source, same_focus)
    other_focus = RequirementPlannerPayload.model_validate(
        reply(row("hat", "entity", right_context=" right"))
    )
    assert repair_changes_selectors(baseline, source, other_focus)


def test_swap_repair_cannot_exchange_resolved_roles() -> None:
    _, raw, _, body, _ = next(case for case in replay_cases() if case[0] == "vn-02")
    source = env(raw)
    first = RequirementPlannerPayload.model_validate(body)
    baseline = negative_scope_baseline(source, first)
    assert baseline is not None
    changed = deepcopy(body)
    changed["requirements"][3]["excerpt"] = "bát phở bò"
    assert repair_changes_selectors(
        baseline, source, RequirementPlannerPayload.model_validate(changed)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["absent", "explicit_null", "move_scope"])
async def test_v16_decision_795_only_repairs_an_absent_target(damage: str) -> None:
    raw = "Fox with no hat."
    corrected = reply(
        row("Fox", "entity"),
        row("hat", "entity"),
        row("no hat", "negative", "negative", depends_on=[1], negative_target=1),
        non_visual=[{"segment": 0, "excerpt": "with", "left_context": "", "right_context": ""}],
    )
    first = deepcopy(corrected)
    omitted = first["requirements"][2]
    if damage == "explicit_null":
        omitted["negative_target"] = None
    else:
        del omitted["negative_target"]
    if damage == "move_scope":
        corrected["requirements"][2]["excerpt"] = "with no hat"
    transport = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(first), json.dumps(corrected)]
    )
    planner = make_requirement_planner_service(
        qwen=transport,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=2,
        primary_repair_attempts=0,
    )
    result = await planner.plan(invocation(raw=raw))
    ledger = result.ledger
    assert transport.calls == (
        [PlannerAttemptKind.NORMAL]
        if damage == "explicit_null"
        else [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    )
    assert ledger.planner_attempts[0].outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
    assert (result.decision is PlannerServiceDecision.COMPLETE) is (damage == "absent")
    if damage == "absent":
        exclusion = next(
            item for item in ledger.requirements if item.kind is RequirementKind.NEGATIVE
        )
        target = next(item for item in ledger.requirements if item.text == "hat")
        assert exclusion.negative_target == target.id
        assert ledger.planner_attempts[-1].negative_repair_baseline == "recoverable"
    else:
        assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED
        if damage == "explicit_null":
            assert ledger.planner_attempts[0].repair_skip_reason is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("unsafe", [False, True], ids=["one-retag", "unapproved-second-change"])
async def test_v16_decision_856_only_retags_the_original_entity(unsafe: bool) -> None:
    raw = "her jacket dark green"
    first = reply(
        row("her jacket", "entity", change_kind="object_replace"),
        row("dark green", "attribute", depends_on=[0], negative_target="none"),
    )
    corrected = deepcopy(first)
    corrected["requirements"][0]["change_kind"] = "attribute"
    if unsafe:
        corrected["requirements"][1]["excerpt"] = "jacket dark green"
    transport = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(first), json.dumps(corrected)]
    )
    planner = make_requirement_planner_service(
        qwen=transport,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=2,
        primary_repair_attempts=0,
    )
    planning = invocation(raw=raw).model_copy(update={"edit_instruction": True})
    result = await planner.plan(planning)
    ledger = result.ledger
    assert transport.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert ledger.planner_attempts[0].outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    if unsafe:
        assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
        assert OPERATION_REPAIR_CHANGED in {item.code for item in ledger.diagnostics}
        assert ledger.operation_retag is None
    else:
        assert result.decision is PlannerServiceDecision.COMPLETE
        assert ledger.operation_retag is not None
        entity = next(item for item in ledger.requirements if item.kind is RequirementKind.ENTITY)
        assert (entity.source.start, entity.source.end) == (0, 10)
        assert ledger.operation_retag.entity_id == entity.id


def test_context_cannot_cross_a_segment_boundary() -> None:
    raw = "owlbear"
    first = PromptSegment(0, "first", 0, 3, "owl", None)
    assert not contextual_excerpt_occurrences(raw, first, "owl", "", "bear")


def test_selector_command_is_refused_by_active_decoder() -> None:
    body = next(case[3] for case in replay_cases() if case[0] == "obj-02-r3")
    with pytest.raises(ValidationError, match="carrier role invalid"):
        decode_planner_reply(unsafe_reply(body, "carrier"), "v16")


def test_repair_preserves_declared_role() -> None:
    source = env("owl")
    first = RequirementPlannerPayload.model_validate(reply(row("owl", "entity", "retained")))
    after = RequirementPlannerPayload.model_validate(reply(row("owl", "entity", "final")))
    baseline = negative_scope_baseline(source, first)
    assert baseline is not None
    assert repair_changes_selectors(baseline, source, after)


def test_repair_digest_uses_bound_identities_after_index_remap() -> None:
    _, raw, _, body, _ = next(case for case in replay_cases() if case[0] == "obj-02-r3")
    source = env(raw)
    baseline = negative_scope_baseline(source, decode_planner_reply(body, "v16"))
    assert baseline is not None
    after = deepcopy(body)
    rows = after["requirements"]
    rows[0], rows[1] = rows[1], rows[0]
    rows[2].update(depends_on=[1], negative_target=1)
    rows[3]["depends_on"] = [1]
    after["source_selectors"][0].update(source_target=1, retained_anchors=[0])
    assert not repair_changes_selectors(baseline, source, decode_planner_reply(after, "v16"))


def test_v16_does_not_relax_unspaced_selector_boundary() -> None:
    source = env("去車旁牆")
    body = reply(
        row("車", "entity", change_kind="object_remove"),
        row("牆", "entity", "retained"),
        negative("去車", "object_remove", 0),
        source_selectors=[selector("旁牆", 2, 0, 1)],
    )
    _, issues = resolve_planner_payload(
        source, decode_planner_reply(body, "v16"), edit_instruction=True
    )
    assert any(issue.code == "binding_selector_scope" for issue in issues)


def test_saved_v6_reply_cannot_be_restored_under_other_revision() -> None:
    body = json.dumps(reply(row("owl", "entity")))
    raw = {
        "schema_version": CAPTURE_SCHEMA_VERSION,
        "response_text": body,
        "response_sha256": reply_sha256(body),
        "provider_id": "test",
        "model_id": "test",
        "attempt": "first",
        "path": "local",
        "planner_payload_version": "6",
    }
    saved = load_saved_reply(json.dumps(raw).encode())
    assert replay_saved_reply(saved, max_response_bytes=4096).category == "valid"
    downgraded = replay_saved_reply(
        replace(saved, planner_payload_version="5"), max_response_bytes=4096
    )
    assert downgraded.category == "payload_validation"
    with pytest.raises(ValueError, match="digest"):
        load_saved_reply(json.dumps(raw | {"response_text": body + " "}).encode())


@pytest.mark.parametrize("language_fields", [False, True])
def test_each_provider_projects_the_same_v16_binding_fields(language_fields: bool) -> None:
    base = project_requirement_planner_wire_schema(
        [0, 1], EXCERPT_CHARACTER_PATTERN, language_fields=language_fields, wire_revision="v16"
    )
    for schema in (
        base,
        project_claude_response_schema(base),
        _project_provider_json_schema(base, {}),
    ):
        root = schema["properties"]
        version = root["contract_version"]
        assert version.get("const") == "6" or version.get("enum") == ["6"]
        for name in ("requirements", "source_selectors", "non_visual"):
            item = root[name]["items"]
            for branch in item.get("anyOf", (item,)):
                assert {"left_context", "right_context"} <= set(branch["required"])
                if name == "requirements":
                    assert "role" in branch["required"]


def test_v15_gemini_schema_restores_reviewed_base_bytes() -> None:
    # clearstate added "clear" to PlannerClarification.interpretation (and updated its docstring
    # included in the model JSON schema description).
    encoded = json.dumps(_provider_response_json_schema()).encode()
    assert len(encoded) == 5107
    assert hashlib.sha256(encoded).hexdigest() == (
        "99578ea6af9f687f8cca716a309ea03f8716a70b945ec3ec684f15032e6c493c"
    )


def test_v15_wire_and_claude_prompt_projection_pins() -> None:
    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def canonical(data: Any) -> bytes:
        return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

    rows = []
    for fields in (False, True):
        for attempt, retag in (
            (PlannerAttemptKind.NORMAL, False),
            (PlannerAttemptKind.REPAIR, False),
            (PlannerAttemptKind.REPAIR, True),
        ):
            prompt = render_requirement_planner_prompt_for_envelopes(
                env("red fox"),
                None,
                source_image=None,
                edit_instruction=retag,
                attempt=attempt,
                previous_content="{}" if attempt is PlannerAttemptKind.REPAIR else None,
                language_fields=fields,
                count_noun=fields,
                relation=fields,
                operation_retag_allowed=retag,
                wire_revision="v15",
            )
            schema = prompt.response_schema
            rows.append(
                [
                    prompt.prompt_revision,
                    prompt.sha256,
                    digest(prompt.system_text.encode()),
                    digest(prompt.user_text.encode()),
                    digest(canonical(schema)),
                    digest(canonical(project_claude_response_schema(schema))),
                    requirement_planner_wire_schema_sha256(schema),
                ]
            )
    assert (
        digest(canonical(rows))
        == "15af57ce66931200cc1f882eb9b5e7a21e162cc737e5c91682a5e6ee2df3ee88"
    )


@pytest.mark.asyncio
async def test_generation_planning_keeps_bound_relation_and_total_count() -> None:
    _, raw, _, body, _ = replay_cases()[0]
    rows = body["requirements"]
    for item in rows:
        item["polarity"] = "affirmative"
    rows[2].update(
        count_basis="total",
        count_value=4,
        count_unit="single",
        count_quote="four",
        count_noun_quote="orange traffic cones",
    )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body)])
    service = make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=1,
        primary_repair_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )
    ledger = await plan_generation_prompt(
        service, request_id="test-contextual-generation", original_prompt=raw, allow_cloud=False
    )
    assert is_trusted_generation_ledger(ledger)
    relation = next(item for item in ledger.requirements if item.kind is RequirementKind.RELATION)
    assert (relation.source.start, relation.source.end) == (43, 45)
    assert len(relation.depends_on) == 2
    assert ledger.language_fields is not None
    (count,) = [item.count for item in ledger.language_fields.items if item.count is not None]
    assert (count.basis, count.value, count.noun_quote) == ("total", 4, "orange traffic cones")


@pytest.mark.asyncio
async def test_evidence_hash_binds_span_not_string() -> None:
    raw = "left hat and hat right"

    async def digest(**context: str) -> str:
        provider = ScriptedProvider(
            PlannerProviderKind.LOCAL, [json.dumps(reply(row("hat", "entity", **context)))]
        )
        ledger = await plan_generation_prompt(
            make_requirement_planner_service(
                qwen=provider,
                wire_revision="v16",
                include_source_image=False,
                max_attempts=1,
                primary_repair_attempts=0,
            ),
            request_id="test-span-evidence",
            original_prompt=raw,
            allow_cloud=False,
        )
        assert is_trusted_generation_ledger(ledger)
        assert ledger.requirements[0].text == "hat"
        return ledger.sha256

    left = await digest(left_context="left ")
    assert left == await digest(right_context=" and")
    assert left != await digest(right_context=" right")


async def _v6_count_ledger(quantity: str, value: int) -> tuple[str, RequirementLedger]:
    raw = f"{quantity} cats."
    body = reply(
        row("cats", "entity", polarity="affirmative", plain_noun_phrase=True),
        row(
            f"{quantity} cats",
            "count",
            depends_on=[0],
            negative_target="none",
            polarity="affirmative",
            count_basis="total",
            count_value=value,
            count_unit="single",
            count_quote=quantity,
            count_noun_quote="cats",
        ),
    )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(body)])
    provider_id, model_id = PLANNER_IDENTITY
    provider.descriptor = provider.descriptor.model_copy(
        update={"provider_id": provider_id, "model_id": model_id}
    )
    ledger = await plan_generation_prompt(
        make_requirement_planner_service(
            qwen=provider,
            wire_revision="v16",
            include_source_image=False,
            max_attempts=1,
            primary_repair_attempts=0,
            language_fields_mode="required",
            language_fields_max_quote_characters=64,
        ),
        request_id="test-count-retrieval",
        original_prompt=raw,
        allow_cloud=False,
    )
    assert is_trusted_generation_ledger(ledger)
    return raw, ledger


@pytest.mark.asyncio
@pytest.mark.parametrize(("quantity", "value"), [("Two", 2), ("Zero", 0)])
async def test_trusted_v6_count_ledger_reaches_retrieval(quantity: str, value: int) -> None:
    raw, ledger = await _v6_count_ledger(quantity, value)
    extraction = extract_generation_keywords(
        ledger,
        original=env(raw),
        planner_settings=RETRIEVAL_SETTINGS,
        gate=KeywordGate(max_characters=64),
        max_keywords=8,
    )
    assert extraction.failure is None
    if value == 0:
        assert not extraction.candidates
        assert [item.reason for item in extraction.excluded] == ["count_zero"]
    else:
        assert [item.query for item in extraction.candidates] == ["cats"]


@pytest.mark.asyncio
async def test_zero_references_model_reading_missing_after_trusted_ledger_refuses() -> None:
    _, ledger = await _v6_count_ledger("Two", 2)
    record = _record()
    record["original_prompt_sha256"] = ledger.original_prompt_sha256
    del record["merged_vlm"]
    del record["retrieval"]["keyword_decisions"]
    del record["retrieval"]["keyword_resolution"]
    with pytest.raises(preflight._CheckError) as caught:
        preflight.check_references(
            {"job_id": JOB, "record": record},
            {"reference_trim": record["retrieval"]["reference_trim"]},
            lambda *_: (),
            (),
            retrieval_mode="auto",
            zero_reference_allowed_reasons=(reasons.REASON_NO_CONCEPT,),
        )
    assert caught.value.code == "asset_count_unavailable"
    assert caught.value.detail["reason"] == "no_merged_retrieval_record"


def test_v16_prompt_guidance_covers_count_boundary_negatives_and_quantifier_splits() -> None:
    v16 = render_requirement_planner_prompt_for_envelopes(
        env("Năm quả trứng trong một cái rổ tre, không nhiều hơn không ít hơn."),
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        language_fields=True,
        count_noun=True,
        relation=True,
        wire_revision="v16",
    )
    v15 = render_requirement_planner_prompt_for_envelopes(
        env("red fox"),
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        language_fields=True,
        count_noun=True,
        relation=True,
        wire_revision="v15",
    )
    assert v16.prompt_revision == "REQUIREMENT_LEDGER_V51"
    assert v15.prompt_revision == "REQUIREMENT_LEDGER_V53"
    assert "negative_target predicate" in v16.system_text
    assert "never use an integer negative_target unless that entity" in v16.system_text
    assert "Keep leading quantifiers and classifiers out of entity spans" in v16.system_text
    assert "Never emit a bare quantifier alone as a count excerpt" in v16.system_text
    assert "Wire v16:" not in v15.system_text


@pytest.mark.asyncio
async def test_v16_exact_count_boundary_clause_and_quantifier_split() -> None:
    raw = "Năm quả trứng trong một cái rổ tre, không nhiều hơn không ít hơn."
    trusted_body = reply(
        row(
            "quả trứng",
            "entity",
            change_kind="object_add",
            polarity="affirmative",
            plain_noun_phrase=True,
        ),
        row(
            "Năm quả trứng",
            "count",
            change_kind="count",
            depends_on=[0],
            negative_target="none",
            requested_edit=False,
            polarity="affirmative",
            count_basis="total",
            count_value=5,
            count_unit="single",
            count_quote="Năm",
            count_noun_quote="quả trứng",
        ),
        row(
            "cái rổ tre",
            "entity",
            change_kind="object_add",
            polarity="affirmative",
            plain_noun_phrase=True,
        ),
        row(
            "trong một cái rổ tre",
            "relation",
            change_kind="layout",
            depends_on=[0, 2],
            negative_target="none",
            requested_edit=False,
            polarity="affirmative",
            relation_type="in",
            relation_anchor=2,
        ),
        row(
            "không nhiều hơn không ít hơn.",
            "negative",
            role="preservation",
            change_kind="count",
            depends_on=[0],
            negative_target="predicate",
            requested_edit=False,
            polarity="negative",
            negation_quote="không nhiều hơn không ít hơn",
        ),
        language=["vi"],
    )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(trusted_body)])
    provider_id, model_id = PLANNER_IDENTITY
    provider.descriptor = provider.descriptor.model_copy(
        update={"provider_id": provider_id, "model_id": model_id}
    )
    service = make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=1,
        primary_repair_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )
    result = await service.plan(invocation(raw=raw))
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert is_trusted_generation_ledger(result.ledger)
    egg = next(item for item in result.ledger.requirements if item.text == "quả trứng")
    boundary = next(
        item for item in result.ledger.requirements if item.kind is RequirementKind.NEGATIVE
    )
    assert boundary.negative_target == "predicate"
    assert boundary.depends_on == (egg.id,)
    assert not boundary.requested_edit
    assert boundary.change_kind is None

    # Q2 invariant: out-of-span integer negative_target still blocks and skips repair.
    bad_body = deepcopy(trusted_body)
    bad_body["requirements"][-1]["negative_target"] = 0
    bad_provider = ScriptedProvider(
        PlannerProviderKind.LOCAL, [json.dumps(bad_body), json.dumps(trusted_body)]
    )
    bad_result = await make_requirement_planner_service(
        qwen=bad_provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=2,
        primary_repair_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    ).plan(invocation(raw=raw))
    assert bad_provider.calls == [PlannerAttemptKind.NORMAL]
    assert bad_result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert (
        bad_result.ledger.planner_attempts[0].repair_skip_reason
        == "planner_repair_skipped_undeclared_negative"
    )

    # Bare quantifier-only count excerpt fails count_noun_not_in_item and prevents admission.
    bare_body = deepcopy(trusted_body)
    bare_body["requirements"][1]["excerpt"] = "Năm"
    bare_body["requirements"][1]["right_context"] = " quả"
    bare_provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(bare_body)])
    bare_provider.descriptor = bare_provider.descriptor.model_copy(
        update={"provider_id": provider_id, "model_id": model_id}
    )
    bare_ledger = await plan_generation_prompt(
        make_requirement_planner_service(
            qwen=bare_provider,
            wire_revision="v16",
            include_source_image=False,
            max_attempts=1,
            primary_repair_attempts=0,
            language_fields_mode="required",
            language_fields_max_quote_characters=64,
        ),
        request_id="test-bare-quantifier",
        original_prompt=raw,
        allow_cloud=False,
    )
    assert bare_ledger.language_fields is not None
    assert "count_noun_not_in_item" in bare_ledger.language_fields.items[1].reasons
    egg = next(item for item in bare_ledger.requirements if item.text == "quả trứng")
    extraction = extract_generation_keywords(
        bare_ledger,
        original=env(raw),
        planner_settings=RETRIEVAL_SETTINGS,
        gate=KeywordGate(max_characters=64),
        max_keywords=8,
    )
    assert egg.id not in {item.requirement_id for item in extraction.candidates}
    assert any(
        item.requirement_id == egg.id and item.reason == "negation_scope_unproven"
        for item in extraction.excluded
    )


@pytest.mark.asyncio
async def test_v6_swap_connector_with_source_selectors_passes_and_keeps_spatial_strict() -> None:
    raw = "Đổi chiếc cốc sứ bên trái thành ly thủy tinh."
    base_rows = [
        row(
            "Đổi",
            "event",
            role="command",
            change_kind="object_replace",
            requested_edit=True,
            depends_on=[1],
            covered_by=[2],
            negative_target="none",
            left_context="",
            right_context=" chiếc",
        ),
        row(
            "chiếc cốc sứ",
            "entity",
            role="final",
            change_kind="object_replace",
            left_context="Đổi ",
            right_context=" bên",
        ),
        row(
            "chiếc cốc sứ",
            "negative",
            role="negative",
            change_kind="object_replace",
            requested_edit=True,
            negative_target=1,
            depends_on=[1],
            left_context="Đổi ",
            right_context=" bên",
        ),
        row(
            "thành",
            "relation",
            role="swap",
            change_kind="object_replace",
            depends_on=[1, 4],
            negative_target="none",
            left_context="trái ",
            right_context=" ly",
        ),
        row(
            "ly thủy tinh",
            "entity",
            role="final",
            change_kind="object_add",
            left_context="thành ",
            right_context=".",
        ),
    ]
    selector = {
        "segment": 0,
        "excerpt": "bên trái",
        "left_context": "sứ ",
        "right_context": " thành",
        "edit_carrier": 2,
        "source_target": 1,
        "retained_anchors": [],
    }
    valid_body = reply(*base_rows, source_selectors=[selector])
    service = make_requirement_planner_service(
        qwen=ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(valid_body)]),
        wire_revision="v16",
        include_source_image=False,
        max_attempts=1,
        primary_repair_attempts=0,
    )
    edit_work = invocation("vn-02-swap", raw=raw).model_copy(update={"edit_instruction": True})
    result = await service.plan(edit_work)
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert len(result.ledger.source_selectors) == 1
    source_entity = next(item for item in result.ledger.requirements if item.text == "chiếc cốc sứ")
    assert source_entity.id in result.ledger.negative_carrier_ids()

    # Negative control A: an object_replace relation lacking an OBJECT_ADD destination is not a
    # swap connector and must still trigger binding_negative_scope.
    non_swap_body = deepcopy(valid_body)
    non_swap_body["source_selectors"] = []
    non_swap_body["requirements"][4]["change_kind"] = "attribute"
    _, non_swap_issues = resolve_planner_payload(
        env(raw),
        decode_planner_reply(non_swap_body, "v16"),
        edit_instruction=True,
    )
    assert any(issue.code == "binding_negative_scope" for issue in non_swap_issues)

    # Negative control B: a spatial/attribute relation referencing the covered source must still
    # trigger binding_negative_scope alongside a valid swap connector.
    spatial_raw = "Đổi chiếc cốc sứ trên bàn thành ly thủy tinh."
    spatial_rows = [
        row(
            "Đổi",
            "event",
            role="command",
            change_kind="object_replace",
            requested_edit=True,
            depends_on=[1],
            covered_by=[2],
            negative_target="none",
            left_context="",
            right_context=" chiếc",
        ),
        row(
            "chiếc cốc sứ",
            "entity",
            role="final",
            change_kind="object_replace",
            left_context="Đổi ",
            right_context=" trên",
        ),
        row(
            "chiếc cốc sứ",
            "negative",
            role="negative",
            change_kind="object_replace",
            requested_edit=True,
            negative_target=1,
            depends_on=[1],
            left_context="Đổi ",
            right_context=" trên",
        ),
        row(
            "trên",
            "relation",
            role="final",
            change_kind="attribute",
            depends_on=[1, 4],
            negative_target="none",
            left_context="sứ ",
            right_context=" bàn",
        ),
        row(
            "bàn",
            "entity",
            role="retained",
            change_kind="attribute",
            left_context="trên ",
            right_context=" thành",
        ),
        row(
            "thành",
            "relation",
            role="swap",
            change_kind="object_replace",
            depends_on=[1, 6],
            negative_target="none",
            left_context="bàn ",
            right_context=" ly",
        ),
        row(
            "ly thủy tinh",
            "entity",
            role="final",
            change_kind="object_add",
            left_context="thành ",
            right_context=".",
        ),
    ]
    _, spatial_issues = resolve_planner_payload(
        env(spatial_raw),
        decode_planner_reply(reply(*spatial_rows), "v16"),
        edit_instruction=True,
    )
    assert any(issue.code == "binding_negative_scope" for issue in spatial_issues)


@pytest.mark.asyncio
async def test_v6_repair_baseline_recovers_count_flag_error_while_refusing_new_flags() -> None:
    raw = "Remove three red apples."
    valid_body = reply(
        row(
            "three red apples",
            "entity",
            role="final",
            change_kind="object_remove",
            left_context="Remove ",
            right_context=".",
        ),
        row(
            "three red apples",
            "count",
            role="counted_removal",
            change_kind="object_remove",
            count_basis="removed",
            count_value=3,
            count_unit="single",
            count_quote="three",
            count_noun_quote="apples",
            depends_on=[0],
            negative_target="none",
            left_context="Remove ",
            right_context=".",
        ),
        row(
            "Remove",
            "event",
            role="command",
            change_kind="object_remove",
            requested_edit=True,
            covered_by=[1],
            depends_on=[0],
            negative_target="none",
            left_context="",
            right_context=" three",
        ),
    )
    flagged_count_body = deepcopy(valid_body)
    flagged_count_body["requirements"][1]["requested_edit"] = True

    # Strict reply decoder must keep refusing requested_edit on non-flaggable kinds.
    with pytest.raises(ValidationError):
        decode_planner_reply(flagged_count_body, "v16")

    # Repair baseline decoder strips only the invalid non-flaggable flag while keeping event flags.
    baseline = decode_contextual_repair_baseline(flagged_count_body)
    assert baseline is not None
    assert baseline.requirements[1].requested_edit is False
    assert baseline.requirements[2].requested_edit is True

    # Full planner service repair (via local schema failure and Claude-style response failure).
    bad_json = json.dumps(flagged_count_body)
    good_json = json.dumps(valid_body)
    claude_descriptor = PlannerProviderDescriptor(
        provider_id="claude-planner",
        provider_kind=PlannerProviderKind.CLAUDE,
        model_id="claude-haiku-5-5",
        deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
        production_eligible=True,
        structured_repair=True,
        cloud_first=True,
        local_runtime=False,
        credential_ref="claude-service-key",
    )
    local_provider = ScriptedProvider(PlannerProviderKind.LOCAL, [bad_json, good_json])
    local_result = await make_requirement_planner_service(
        qwen=local_provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=2,
        local_attempts=2,
        primary_repair_attempts=0,
        stage_count_review=True,
    ).plan(invocation("cnt-02-local", raw=raw).model_copy(update={"edit_instruction": True}))
    assert local_result.decision is PlannerServiceDecision.COMPLETE, local_result.ledger.diagnostics
    assert local_result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert [frag.reason for frag in local_result.ledger.folded_fragments] == ["edit_verb_event"]

    claude_provider = ScriptedProvider(
        PlannerProviderKind.LOCAL,
        [
            PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE,
                response_sha256=reply_sha256(bad_json),
                schema_classification=PlannerSchemaClassification(
                    category="payload_validation",
                    codes=("requested_edit_not_negative",),
                    locations=("requirements.count",),
                ),
                refused_content=bad_json,
            ),
            good_json,
        ],
    )
    claude_provider.descriptor = claude_descriptor
    claude_result = await make_requirement_planner_service(
        qwen=claude_provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=2,
        primary_repair_attempts=1,
        stage_count_review=True,
    ).plan(
        invocation("cnt-02-claude", raw=raw, allow_cloud=True).model_copy(
            update={"edit_instruction": True}
        )
    )
    assert claude_result.ledger.diagnostics == ()
    assert claude_result.decision is PlannerServiceDecision.COMPLETE
    assert claude_result.ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert "planner_repair_dropped_requirement" not in {
        d.code for d in claude_result.ledger.diagnostics
    }
    assert [frag.reason for frag in claude_result.ledger.folded_fragments] == ["edit_verb_event"]

    # Negative control: a repair that introduces a newly flagged command event must still refuse.
    two_verb_raw = "Remove and erase three red apples."
    att1_unflagged_erase = reply(
        row(
            "three red apples",
            "entity",
            role="final",
            change_kind="object_remove",
            left_context="erase ",
            right_context=".",
        ),
        row(
            "three red apples",
            "count",
            role="counted_removal",
            change_kind="object_remove",
            requested_edit=True,
            count_basis="removed",
            count_value=3,
            count_unit="single",
            count_quote="three",
            count_noun_quote="apples",
            depends_on=[0],
            negative_target="none",
            left_context="erase ",
            right_context=".",
        ),
        row(
            "Remove",
            "event",
            role="command",
            change_kind="object_remove",
            requested_edit=True,
            covered_by=[1],
            depends_on=[0],
            negative_target="none",
            left_context="",
            right_context=" and",
        ),
        row(
            "erase",
            "event",
            role="final",
            change_kind="object_remove",
            requested_edit=False,
            depends_on=[0],
            negative_target="none",
            left_context="and ",
            right_context=" three",
        ),
        non_visual=[
            {
                "segment": 0,
                "excerpt": "and",
                "left_context": "Remove ",
                "right_context": " erase",
            }
        ],
    )
    att2_new_command_flag = deepcopy(att1_unflagged_erase)
    del att2_new_command_flag["requirements"][1]["requested_edit"]
    att2_new_command_flag["requirements"][3].update(
        role="command", requested_edit=True, covered_by=[1]
    )
    rejected = await make_requirement_planner_service(
        qwen=ScriptedProvider(
            PlannerProviderKind.LOCAL,
            [json.dumps(att1_unflagged_erase), json.dumps(att2_new_command_flag)],
        ),
        wire_revision="v16",
        include_source_image=False,
        max_attempts=2,
        local_attempts=2,
        primary_repair_attempts=0,
        stage_count_review=True,
    ).plan(invocation("cnt-02-neg", raw=two_verb_raw).model_copy(update={"edit_instruction": True}))
    assert rejected.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert "planner_repair_dropped_requirement" in {d.code for d in rejected.ledger.diagnostics}


def _v49_captured_cases() -> tuple[
    tuple[str, str, dict[str, object], str, dict[str, object], bool], ...
]:
    """Return captured A13 V48 failures paired with V49 conforming encodings."""

    import copy

    obj02_broken: dict[str, object] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "requirements": [
            {
                "segment": 0,
                "excerpt": "the bicycle",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Remove ",
                "right_context": " leaning against the wall.",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "the wall",
                "kind": "entity",
                "change_kind": "background",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "leaning against ",
                "right_context": ".",
                "role": "retained",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "leaning against the wall",
                "kind": "relation",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0, 1],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "Remove the bicycle ",
                "right_context": ".",
                "role": "final",
                "relation_type": "other",
                "relation_anchor": 1,
            },
            {
                "segment": 0,
                "excerpt": "the bicycle",
                "kind": "negative",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "polarity": "affirmative",
                "left_context": "Remove ",
                "right_context": " leaning against the wall.",
                "role": "negative",
            },
            {
                "segment": 0,
                "excerpt": "Remove",
                "kind": "event",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "requested_edit": True,
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " the bicycle leaning against the wall.",
                "role": "command",
                "covered_by": [3],
            },
        ],
        "non_visual": [],
        "coverage_complete": True,
        "source_selectors": [],
        "language": ["en"],
        "clarification": {"interpretation": "clear", "question": "None needed."},
    }
    obj02_reqs = copy.deepcopy(obj02_broken["requirements"])
    assert isinstance(obj02_reqs, list)
    obj02_reqs.pop(2)
    obj02_reqs[3]["covered_by"] = [2]
    obj02_conforming = {
        **obj02_broken,
        "requirements": obj02_reqs,
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "leaning against the wall",
                "left_context": "Remove the bicycle ",
                "right_context": ".",
                "edit_carrier": 2,
                "source_target": 0,
                "retained_anchors": [1],
            }
        ],
    }

    neg03_broken: dict[str, object] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "requirements": [
            {
                "segment": 0,
                "excerpt": "xe máy",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Chỉ xóa chiếc ",
                "right_context": " ở góc trái, đừng thêm hay đổi gì khác.",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "góc trái",
                "kind": "entity",
                "change_kind": "layout",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Chỉ xóa chiếc xe máy ở ",
                "right_context": ", đừng thêm hay đổi gì khác.",
                "role": "retained",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "ở góc trái",
                "kind": "relation",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0, 1],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "relation_type": "other",
                "relation_anchor": 1,
                "left_context": "Chỉ xóa chiếc xe máy ",
                "right_context": ", đừng thêm hay đổi gì khác.",
                "role": "final",
            },
            {
                "segment": 0,
                "excerpt": "chiếc xe máy",
                "kind": "negative",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "polarity": "affirmative",
                "left_context": "Chỉ xóa ",
                "right_context": " ở góc trái, đừng thêm hay đổi gì khác.",
                "role": "negative",
            },
            {
                "segment": 0,
                "excerpt": "xóa",
                "kind": "event",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [],
                "negative_target": "none",
                "requested_edit": True,
                "polarity": "affirmative",
                "left_context": "Chỉ ",
                "right_context": " chiếc xe máy ở góc trái, đừng thêm hay đổi gì khác.",
                "role": "command",
                "covered_by": [3],
            },
        ],
        "non_visual": [
            {"segment": 0, "excerpt": "Chỉ", "left_context": "", "right_context": " xóa"},
            {
                "segment": 0,
                "excerpt": "đừng thêm hay đổi gì khác",
                "left_context": "ở góc trái, ",
                "right_context": ".",
            },
        ],
        "coverage_complete": True,
        "source_selectors": [],
        "language": ["vi"],
        "clarification": {"interpretation": "clear", "question": "No clarification needed."},
    }
    neg03_reqs = copy.deepcopy(neg03_broken["requirements"])
    assert isinstance(neg03_reqs, list)
    neg03_reqs.pop(2)
    neg03_reqs[3]["covered_by"] = [2]
    neg03_conforming = {
        **neg03_broken,
        "requirements": neg03_reqs,
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "ở góc trái",
                "left_context": "Chỉ xóa chiếc xe máy ",
                "right_context": ", đừng thêm hay đổi gì khác.",
                "edit_carrier": 2,
                "source_target": 0,
                "retained_anchors": [1],
            }
        ],
    }

    neg01_broken: dict[str, object] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "requirements": [
            {
                "segment": 0,
                "excerpt": "people",
                "kind": "entity",
                "change_kind": "object_remove",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Remove all the ",
                "right_context": " from the beach and keep the rest unchanged.",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "beach",
                "kind": "entity",
                "change_kind": "background",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Remove all the people from the ",
                "right_context": " and keep the rest unchanged.",
                "role": "retained",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "Remove all the people",
                "kind": "negative",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " from the beach and keep the rest unchanged.",
                "role": "negative",
            },
            {
                "segment": 0,
                "excerpt": "Remove",
                "kind": "event",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [2],
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " all the people from the beach and keep the rest unchanged.",
                "role": "command",
            },
            {
                "segment": 0,
                "excerpt": "from the beach",
                "kind": "relation",
                "change_kind": "background",
                "atomic": True,
                "depends_on": [0, 1],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "Remove all the people ",
                "right_context": " and keep the rest unchanged.",
                "role": "final",
                "relation_type": "other",
                "relation_anchor": 1,
            },
        ],
        "non_visual": [
            {
                "segment": 0,
                "excerpt": "and keep the rest unchanged.",
                "left_context": "Remove all the people from the beach ",
                "right_context": "",
            }
        ],
        "coverage_complete": True,
        "source_selectors": [],
        "language": ["en"],
        "clarification": {
            "interpretation": "clear",
            "question": (
                "None needed: remove all people on the beach and keep everything else unchanged."
            ),
        },
    }
    neg01_reqs = copy.deepcopy(neg01_broken["requirements"])
    assert isinstance(neg01_reqs, list)
    neg01_reqs.pop(4)
    neg01_conforming = {
        **neg01_broken,
        "requirements": neg01_reqs,
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "from the beach",
                "left_context": "Remove all the people ",
                "right_context": " and keep the rest unchanged.",
                "edit_carrier": 2,
                "source_target": 0,
                "retained_anchors": [1],
            }
        ],
    }

    vn02_broken: dict[str, object] = {
        "contract_version": "6",
        "stage": "requirement_planning",
        "language": ["vi"],
        "clarification": {"interpretation": "clear", "question": "No clarification needed."},
        "requirements": [
            {
                "segment": 0,
                "excerpt": "bát mì",
                "kind": "entity",
                "change_kind": "object_replace",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "Đổi ",
                "right_context": " trên bàn thành một bát phở bò.",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "bàn",
                "kind": "entity",
                "change_kind": "layout",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "trên ",
                "right_context": " thành một bát phở bò.",
                "role": "retained",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "bát mì",
                "kind": "negative",
                "change_kind": "object_remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "requested_edit": True,
                "polarity": "affirmative",
                "left_context": "Đổi ",
                "right_context": " trên bàn thành một bát phở bò.",
                "role": "negative",
            },
            {
                "segment": 0,
                "excerpt": "bát phở bò",
                "kind": "entity",
                "change_kind": "object_add",
                "atomic": True,
                "polarity": "affirmative",
                "left_context": "thành một ",
                "right_context": ".",
                "role": "final",
                "plain_noun_phrase": True,
            },
            {
                "segment": 0,
                "excerpt": "một bát phở bò",
                "kind": "count",
                "change_kind": "count",
                "atomic": True,
                "depends_on": [3],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "thành ",
                "right_context": ".",
                "role": "final",
                "count_basis": "total",
                "count_value": 1,
                "count_unit": "single",
                "count_quote": "một",
                "count_noun_quote": "bát phở bò",
            },
            {
                "segment": 0,
                "excerpt": "phở bò",
                "kind": "identity",
                "change_kind": "identity",
                "atomic": True,
                "depends_on": [3],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "một bát ",
                "right_context": ".",
                "role": "final",
            },
            {
                "segment": 0,
                "excerpt": "thành",
                "kind": "relation",
                "change_kind": "object_replace",
                "atomic": True,
                "depends_on": [0, 3],
                "negative_target": "none",
                "requested_edit": False,
                "polarity": "affirmative",
                "left_context": "bàn ",
                "right_context": " một bát phở bò.",
                "role": "swap",
                "relation_type": "other",
                "relation_anchor": 3,
            },
            {
                "segment": 0,
                "excerpt": "Đổi",
                "kind": "event",
                "change_kind": "object_replace",
                "atomic": True,
                "depends_on": [],
                "negative_target": "none",
                "requested_edit": True,
                "covered_by": [0, 2, 3, 6],
                "polarity": "affirmative",
                "left_context": "",
                "right_context": " bát mì trên bàn thành một bát phở bò.",
                "role": "command",
            },
        ],
        "non_visual": [],
        "coverage_complete": True,
        "source_selectors": [
            {
                "segment": 0,
                "excerpt": "trên bàn",
                "edit_carrier": 2,
                "source_target": 0,
                "retained_anchors": [1],
                "left_context": "bát mì ",
                "right_context": " thành một bát phở bò.",
            }
        ],
    }
    vn02_reqs = copy.deepcopy(vn02_broken["requirements"])
    assert isinstance(vn02_reqs, list)
    vn02_reqs[2]["change_kind"] = "object_replace"
    vn02_reqs.pop(5)
    vn02_reqs[6]["covered_by"] = [0, 2, 3, 5]
    vn02_conforming = {**vn02_broken, "requirements": vn02_reqs}

    return (
        (
            "edit-obj-02-r8",
            "Remove the bicycle leaning against the wall.",
            obj02_broken,
            "binding_negative_scope",
            obj02_conforming,
            False,
        ),
        (
            "edit-neg-03-r11",
            "Chỉ xóa chiếc xe máy ở góc trái, đừng thêm hay đổi gì khác.",
            neg03_broken,
            "binding_negative_scope",
            neg03_conforming,
            False,
        ),
        (
            "edit-neg-01-r5",
            "Remove all the people from the beach and keep the rest unchanged.",
            neg01_broken,
            "binding_negative_scope",
            neg01_conforming,
            False,
        ),
        (
            "edit-vn-02-r9",
            "Đổi bát mì trên bàn thành một bát phở bò.",
            vn02_broken,
            "operation_attachment_conflict",
            vn02_conforming,
            True,
        ),
    )


def _v49_original_envelope(case_id: str, prompt_text: str) -> Any:
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

    return build_prompt_envelope(
        prompt_id=f"orig-{case_id}",
        role=PromptRole.ORIGINAL,
        raw_content=prompt_text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _run_v49_recorded_reply(
    case_id: str,
    prompt_text: str,
    reply_payload: dict[str, object],
    *,
    stage_count_review: bool,
) -> Any:
    import asyncio
    import hashlib
    import json

    from image_correction.requirement_planner import (
        PlannerDeploymentMode,
        PlannerProviderCompletion,
        PlannerProviderDescriptor,
        PlannerProviderKind,
        RenderedPlannerPrompt,
        RequirementPlanningInvocation,
    )
    from tests.config_factories import make_requirement_planner_service

    class _RecordedProvider:
        descriptor = PlannerProviderDescriptor(
            provider_id="local_qwen",
            provider_kind=PlannerProviderKind.LOCAL,
            model_id="qwen-recorded",
            deployment_mode=PlannerDeploymentMode.MANAGED_LOCAL,
            production_eligible=True,
            structured_repair=False,
            cloud_first=False,
            local_runtime=True,
        )

        async def complete(
            self,
            *,
            invocation: RequirementPlanningInvocation,
            prompt: RenderedPlannerPrompt,
            attempt: PlannerAttemptKind,
            deadline: float | None = None,
            work_deadline: float | None = None,
        ) -> PlannerProviderCompletion:
            assert prompt.wire_revision == "v16"
            assert prompt.prompt_revision == "REQUIREMENT_LEDGER_V50"
            raw = json.dumps(reply_payload, ensure_ascii=False)
            return PlannerProviderCompletion(
                provider_id=self.descriptor.provider_id,
                model_id=self.descriptor.model_id,
                content=raw,
                sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            )

    service = make_requirement_planner_service(
        primary=_RecordedProvider(),
        include_source_image=False,
        primary_repair_attempts=0,
        local_attempts=1,
        max_attempts=1,
        wire_revision="v16",
        language_fields_mode="required",
        language_fields_max_quote_characters=128,
        stage_count_review=stage_count_review,
    )
    envelope = _v49_original_envelope(case_id, prompt_text)
    return asyncio.run(
        service.plan(
            RequirementPlanningInvocation(
                request_id=case_id,
                allow_cloud=False,
                original_prompt=envelope,
                enhanced_prompt=None,
                source_image=None,
                edit_instruction=True,
            )
        )
    )


def test_v49_captured_broken_edit_replies_remain_refused() -> None:
    import copy

    from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED
    from image_correction.requirement_ledger import (
        CoverageVerdict,
        analyse_planner_reply,
        decode_planner_reply,
    )
    from image_correction.requirement_planner import PlannerServiceDecision

    cases = _v49_captured_cases()
    for case_id, prompt_text, broken, expected_code, _, count_review in cases:
        payload = decode_planner_reply(broken, "v16")
        original = _v49_original_envelope(case_id, prompt_text)
        analysis = analyse_planner_reply(original, payload, edit_instruction=True)
        assert expected_code in {issue.code for issue in analysis.issues}, case_id
        result = _run_v49_recorded_reply(
            case_id, prompt_text, broken, stage_count_review=count_review
        )
        assert result.decision is PlannerServiceDecision.NEEDS_REVIEW, case_id
        assert result.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW, case_id

    _, vn02_prompt, vn02_broken, _, vn02_conforming, _ = cases[-1]
    # Preserving R-259: keeping spurious #5 identity on the object_add replacement entity must
    # still refuse with operation_attachment_conflict even after fixing #2 negative.
    identity_kept = copy.deepcopy(vn02_broken)
    identity_reqs = identity_kept["requirements"]
    assert isinstance(identity_reqs, list)
    identity_reqs[2]["change_kind"] = "object_replace"
    identity_analysis = analyse_planner_reply(
        _v49_original_envelope("vn02-identity-kept", vn02_prompt),
        decode_planner_reply(identity_kept, "v16"),
        edit_instruction=True,
    )
    assert "operation_attachment_conflict" in {i.code for i in identity_analysis.issues}
    identity_res = _run_v49_recorded_reply(
        "vn02-identity-kept", vn02_prompt, identity_kept, stage_count_review=True
    )
    assert identity_res.decision is PlannerServiceDecision.NEEDS_REVIEW

    # Line 5677 invariant: a COUNT row mis-tagged as change_kind="attribute" remains refused.
    count_attr = copy.deepcopy(vn02_conforming)
    count_attr_reqs = count_attr["requirements"]
    assert isinstance(count_attr_reqs, list)
    count_attr_reqs[4]["change_kind"] = "attribute"
    count_attr_analysis = analyse_planner_reply(
        _v49_original_envelope("vn02-count-attr", vn02_prompt),
        decode_planner_reply(count_attr, "v16"),
        edit_instruction=True,
    )
    assert "operation_attachment_conflict" in {i.code for i in count_attr_analysis.issues}

    # EDIT_COUNT_VERDICT_REQUIRED remains enforced when stage_count_review is False.
    no_stage_res = _run_v49_recorded_reply(
        "vn02-no-count-review", vn02_prompt, vn02_conforming, stage_count_review=False
    )
    assert no_stage_res.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert no_stage_res.ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
    assert EDIT_COUNT_VERDICT_REQUIRED in {diag.code for diag in no_stage_res.ledger.diagnostics}


def test_v49_conforming_edit_replies_bind_trusted_without_blocking_issues() -> None:
    from image_correction.requirement_ledger import (
        CoverageVerdict,
        analyse_planner_reply,
        decode_planner_reply,
        resolve_planner_payload,
    )
    from image_correction.requirement_planner import PlannerServiceDecision

    for case_id, prompt_text, _, _, conforming, count_review in _v49_captured_cases():
        payload = decode_planner_reply(conforming, "v16")
        original = _v49_original_envelope(case_id, prompt_text)
        _, resolve_issues = resolve_planner_payload(original, payload, edit_instruction=True)
        assert resolve_issues == (), case_id
        analysis = analyse_planner_reply(original, payload, edit_instruction=True)
        blocking = [issue for issue in analysis.issues if issue.blocking]
        assert blocking == [], case_id
        result = _run_v49_recorded_reply(
            case_id, prompt_text, conforming, stage_count_review=count_review
        )
        assert result.decision is PlannerServiceDecision.COMPLETE, case_id
        assert result.ledger.coverage_verdict is CoverageVerdict.TRUSTED, case_id


def test_v49_edit_prompt_active_with_structural_rules() -> None:
    from image_correction.requirement_planner import (
        PlannerAttemptKind,
        render_requirement_planner_prompt_for_envelopes,
    )

    envelope = _v49_original_envelope("v49-check", "Remove the bicycle leaning against the wall.")
    edit_prompt = render_requirement_planner_prompt_for_envelopes(
        envelope,
        None,
        source_image=None,
        edit_instruction=True,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        wire_revision="v16",
    )
    gen_prompt = render_requirement_planner_prompt_for_envelopes(
        envelope,
        None,
        source_image=None,
        edit_instruction=False,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        wire_revision="v16",
    )
    assert edit_prompt.prompt_revision == "REQUIREMENT_LEDGER_V50"
    assert gen_prompt.prompt_revision == "REQUIREMENT_LEDGER_V51"
    assert "object_remove or object_replace entity" in edit_prompt.system_text
    assert "put that locating phrase only in source_selectors" in edit_prompt.system_text
    assert "entity row with role retained listed in retained_anchors" in edit_prompt.system_text
    assert "binding_negative_scope" in edit_prompt.system_text
    assert "must use change_kind object_replace, never object_remove" in edit_prompt.system_text
    assert (
        "Reserve kind identity strictly for proper named persons, characters, brands, designs, or"
        " places" in edit_prompt.system_text
    )
    assert "never as a separate identity row on an object_add replacement entity" in (
        edit_prompt.system_text
    )
