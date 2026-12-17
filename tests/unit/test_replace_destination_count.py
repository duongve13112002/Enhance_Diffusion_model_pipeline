"""A quantity on a replace destination binds to that destination (n6fixa, cause A of n6rca).

Two validators once disagreed on one row shape: ``effective_count_edit`` accepted a count row typed
``object_add`` as an edit count, while ``_operation_facts`` refused it as an operation attachment
when its single parent was the replace destination. The recorded Haiku repair reply of
``lr779-edit-vn-02-r12`` ("Đổi bát mì trên bàn thành một bát phở bò.") is the real case.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.add_counts import EDIT_COUNT_VERDICT_REQUIRED, PromptCountVerdict
from image_correction.audit_plan import (
    EditOperationKind,
    ObservationType,
    RequirementKind,
    RequirementStatus,
)
from image_correction.change_kinds import ChangeKind
from image_correction.observation_audit import (
    ObservationVerdict,
    _audit_counts_authorized,
    _intent_actions,
    _requirement_rows,
    _target_requirement_id,
    assemble_audit_plan,
    edit_schema,
    parse_edit_proposals,
    remove_count_offered,
)
from image_correction.planner_failure_replay import load_saved_reply
from image_correction.requirement_ledger import (
    CoverageVerdict,
    PlannerAttemptKind,
    RequirementLedger,
    operation_facts,
)
from image_correction.requirement_planner import (
    PlannerServiceDecision,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.support.planner_payload import prompt_envelope
from tests.unit.test_observation_audit import policy
from tests.unit.test_operation_completeness import _bind, _diagnostics, _payload
from tests.unit.test_planner_v16_binding import _run_v49_recorded_reply
from tests.unit.test_source_selectors import _row

VN02_PROMPT = "Đổi bát mì trên bàn thành một bát phở bò."
CONFLICT = "planner_operation_attachment_conflict"


def _swap(source: str, destination: str, link: str) -> list[dict[str, Any]]:
    """Source (0), destination (1) and the swap link (2) of one replacement."""

    return [
        _row(source, "entity", "object_replace"),
        _row(destination, "entity", "object_add"),
        _row(link, "relation", "object_replace", depends_on=[0, 1], negative_target="none"),
    ]


def _count(excerpt: str, parents: list[int], change_kind: str = "object_add") -> dict[str, Any]:
    return _row(excerpt, "count", change_kind, depends_on=parents, negative_target="none")


def _bound_source(ledger: RequirementLedger, row_id: str) -> str | None:
    """The replacement source a ledger row is bound to (the facts need a trusted ledger)."""

    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    return operation_facts(ledger).replacements.sources.get(row_id)


def _id(ledger: RequirementLedger, text: str) -> str:
    """The id of the one row whose bound text is ``text`` (rows are ordered by position)."""

    (row,) = (item for item in ledger.requirements if item.text == text)
    return row.id


def _capture_body() -> dict[str, Any]:
    capture = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "planner_replace_count"
        / "vn02_r12_repair_reply.json"
    )
    saved = load_saved_reply(capture.read_bytes())
    assert saved.coverage_issue_codes == ("operation_attachment_conflict",)
    body = json.loads(saved.response_text)
    assert isinstance(body, dict)
    return body


def _service_ledger(body: dict[str, Any]) -> RequirementLedger:
    result = _run_v49_recorded_reply("vn02-r12", VN02_PROMPT, body, stage_count_review=True)
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    ledger: RequirementLedger = result.ledger
    return ledger


def test_recorded_vn_02_r12_repair_reply_resolves() -> None:
    """The saved reply was refused as operation_attachment_conflict; it now binds and completes."""

    body = _capture_body()
    count = body["requirements"][3]
    assert (count["kind"], count["change_kind"], count["count_basis"]) == (
        "count",
        "object_add",
        "added",
    )
    assert count["depends_on"] == [2]
    ledger = _service_ledger(body)
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert CONFLICT not in _diagnostics(ledger)
    by_kind = {(row.kind, row.change_kind): row for row in ledger.requirements}
    source = by_kind[(RequirementKind.ENTITY, ChangeKind.OBJECT_REPLACE)]
    count_row = by_kind[(RequirementKind.COUNT, ChangeKind.OBJECT_ADD)]
    sources = operation_facts(ledger).replacements.sources
    assert sources[count_row.id] == source.id
    # The retained table stays out of the edit.
    retained = by_kind[(RequirementKind.ENTITY, ChangeKind.ATTRIBUTE)]
    assert retained.id not in sources


def _typed_count_body(count_basis: str, change_kind: str) -> dict[str, Any]:
    """The recorded reply with its count row retyped; the basis is set for both forms alike."""

    body = copy.deepcopy(_capture_body())
    count = next(row for row in body["requirements"] if row["kind"] == "count")
    count["change_kind"] = change_kind
    count["count_basis"] = count_basis
    return body


def _audit_view(ledger: RequirementLedger, count_basis: str) -> dict[str, Any]:
    """What every consumer of a replacement-bound count row does with it (audit stage included)."""

    facts = operation_facts(ledger)
    sources = facts.replacements.sources
    rows = ledger.requirements
    count_idx = next(i for i, row in enumerate(rows) if row.kind is RequirementKind.COUNT)
    count_row = rows[count_idx]
    source = sources[count_row.id]
    (shown,) = _requirement_rows(ledger, (count_idx,))
    added = frozenset(
        row.id
        for row in rows
        if row.kind is RequirementKind.ENTITY and row.change_kind is ChangeKind.OBJECT_ADD
    )
    # The retained table and the command event are not part of the violated set (as in vn-02).
    violated = tuple(
        i
        for i, row in enumerate(rows)
        if row.kind is not RequirementKind.EVENT
        and not (row.kind is RequirementKind.ENTITY and row.change_kind is ChangeKind.ATTRIBUTE)
    )
    dest_idx = next(
        i
        for i, row in enumerate(rows)
        if row.kind is RequirementKind.ENTITY and row.change_kind is ChangeKind.OBJECT_ADD
    )
    schema = edit_schema(ledger, violated, policy(), count_removal=True)["properties"]
    count_schema = schema[f"r{count_idx}"]
    reply = {
        f"r{i}": {
            "requirement": schema[f"r{i}"]["properties"]["requirement"]["const"],
            "instruction": "Replace the bowl of noodles with one bowl of beef pho.",
            "action": "existing_object:replace",
            "target": "bát mì",
            "target_requirement_id": source,
            "source_selector_box_xyxy_norm": [0.1, 0.1, 0.4, 0.4],
        }
        for i in violated
    }
    parsed = parse_edit_proposals(ledger, reply, violated, policy(), count_removal=True)
    start = VN02_PROMPT.index("một")
    noun = VN02_PROMPT.index("bát phở bò")

    def verdict(basis: str) -> PromptCountVerdict:
        return PromptCountVerdict(
            prompt_sha256=ledger.original_prompt_sha256,
            target_ids=(rows[dest_idx].id,),
            basis=basis,
            unit="single",
            value=1,
            value_high=None,
            quantity_span=(start, start + len("một")),
            noun_span=(noun, noun + len("bát phở bò")),
        )

    other = "total" if count_basis == "added" else "added"
    # The source (and the negative restating it) is visible; the destination side is missing.
    visible = {source} | {row.id for row in rows if row.kind is RequirementKind.NEGATIVE}
    found = tuple(
        ObservationVerdict(
            RequirementStatus.VIOLATED if i in violated else RequirementStatus.SATISFIED,
            ObservationType.NOT_OBSERVED
            if i in violated and row.id not in visible
            else ObservationType.VISIBLE,
            "Checked.",
        )
        for i, row in enumerate(rows)
    )

    def plan(verdicts: tuple[PromptCountVerdict, ...]) -> dict[str, Any]:
        return assemble_audit_plan(
            ledger=ledger,
            verdicts=found,
            proposals=parsed,
            placements=None,
            original_prompt=VN02_PROMPT,
            count_verdicts=verdicts,
        )

    matching, refused = plan((verdict(count_basis),)), plan((verdict(other),))
    return {
        "sources": sources,
        "source": source,
        "row": {k: v for k, v in shown.items() if k not in {"change_kind", "id"}},
        "intent": _intent_actions(count_row, added, sources),
        "target": _target_requirement_id(count_row, added, sources),
        "remove_count_offered": remove_count_offered(ledger, count_idx, count_removal=True),
        "schema_required": sorted(count_schema["required"]),
        "schema_actions": count_schema["properties"]["action"]["enum"],
        "parsed": (parsed[count_idx].operation, parsed[count_idx].remove_count),
        "authorized": _audit_counts_authorized(
            ledger, violated, parsed, {}, VN02_PROMPT, (verdict(count_basis),)
        ),
        "authorized_wrong_basis": _audit_counts_authorized(
            ledger, violated, parsed, {}, VN02_PROMPT, (verdict(other),)
        ),
        "authorized_no_verdict": _audit_counts_authorized(
            ledger, violated, parsed, {}, VN02_PROMPT, ()
        ),
        "plan": (matching["recommendation"], matching["open_questions"], len(matching["edits"])),
        "plan_refused": (refused["recommendation"], refused["open_questions"]),
    }


@pytest.mark.parametrize("count_basis", ["added", "total"])
def test_bound_destination_count_reaches_every_consumer_like_a_typed_count(
    count_basis: str,
) -> None:
    """The object_add form equals the typed count form, same basis, in every consumer.

    That covers the ledger map, the audit row, the intent actions, the remove-count offer, the edit
    schema and parser, the count authorizer and the assembled audit plan: n6reva F1 was one of
    them (the authorizer) treating only the typed form as a replacement-bound count.
    """

    ledger = _service_ledger(_typed_count_body(count_basis, "object_add"))
    typed = _service_ledger(_typed_count_body(count_basis, "count"))
    facts = operation_facts(ledger)
    assert not facts.problems and not facts.replacements.unresolved
    view, reference = _audit_view(ledger, count_basis), _audit_view(typed, count_basis)
    assert view == reference
    assert view["remove_count_offered"] is False
    assert "remove_count" not in view["schema_required"]
    assert view["schema_actions"] == ["existing_object:replace", "needs_human"]
    assert view["parsed"] == (EditOperationKind.REPLACE, None)
    assert view["authorized"] is True
    assert view["authorized_wrong_basis"] is False
    assert view["authorized_no_verdict"] is False
    assert view["plan"] == ("edit", [], 1), view["plan"]
    assert view["plan_refused"] == ("review", [EDIT_COUNT_VERDICT_REQUIRED])


def _destination_cases() -> list[Any]:
    """(prompt, source, destination, link, quantity) in several languages."""

    return [
        pytest.param("mug with two cups", "mug", "cups", "with", "two cups", id="en"),
        pytest.param("ghế thành 3 cái sofa", "ghế", "sofa", "thành", "3 cái sofa", id="vi"),
        pytest.param("Stuhl durch drei Sessel", "Stuhl", "Sessel", "durch", "drei Sessel", id="de"),
        pytest.param("コップをカップ二つに", "コップ", "カップ", "を", "カップ二つ", id="ja"),
        pytest.param("sillas por 3 mesas", "sillas", "mesas", "por", "3 mesas", id="es"),
    ]


@pytest.mark.parametrize("change_kind", ["object_add", "count"])
@pytest.mark.parametrize(
    ("prompt", "source", "destination", "link", "quantity"), _destination_cases()
)
def test_quantity_on_the_destination_binds_to_the_destination(
    prompt: str, source: str, destination: str, link: str, quantity: str, change_kind: str
) -> None:
    rows = [*_swap(source, destination, link), _count(quantity, [1], change_kind)]
    ledger = _bind(prompt, _payload(*rows))
    assert CONFLICT not in _diagnostics(ledger), ledger.diagnostics
    assert _bound_source(ledger, _id(ledger, quantity)) == _id(ledger, source)


@pytest.mark.parametrize("change_kind", ["object_add", "count", "object_remove"])
@pytest.mark.parametrize(
    ("shape", "parents"),
    [
        ("source_side", [0]),
        ("two_parents", [0, 1]),
        ("destination_and_retained", [1, 3]),
    ],
)
def test_other_quantity_shapes_stay_refused(
    shape: str, parents: list[int], change_kind: str
) -> None:
    prompt = "mug with two cups desk"
    rows = [*_swap("mug", "cups", "with"), _row("desk", "entity", "attribute")]
    rows.append(_count("two cups", parents, change_kind))
    ledger = _bind(prompt, _payload(*rows))
    assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED, shape
    assert CONFLICT in _diagnostics(ledger), (shape, ledger.diagnostics)


@pytest.mark.parametrize("change_kind", ["object_add", "count"])
def test_quantity_on_a_retained_entity_is_never_bound_to_the_source(change_kind: str) -> None:
    prompt = "cup with mug two desks"
    rows = [*_swap("cup", "mug", "with"), _row("desks", "entity", "attribute")]
    rows.append(_count("two desks", [3], change_kind))
    ledger = _bind(prompt, _payload(*rows))
    assert CONFLICT not in _diagnostics(ledger), ledger.diagnostics
    assert _bound_source(ledger, _id(ledger, "two desks")) is None


@pytest.mark.parametrize("change_kind", ["object_add", "count"])
def test_quantity_on_a_removal_target_is_never_bound_to_the_source(change_kind: str) -> None:
    prompt = "cup with mug remove two plates"
    rows = [
        *_swap("cup", "mug", "with"),
        _row("plates", "entity", "object_remove"),
        _row(
            "remove two plates",
            "negative",
            "object_remove",
            depends_on=[3],
            negative_target=3,
            requested_edit=True,
        ),
        _count("two plates", [3], change_kind),
    ]
    ledger = _bind(prompt, _payload(*rows))
    assert CONFLICT not in _diagnostics(ledger), ledger.diagnostics
    assert _bound_source(ledger, _id(ledger, "two plates")) is None


def test_edit_planner_prompt_states_how_a_destination_quantity_is_declared() -> None:
    envelope = prompt_envelope("Replace the cup with two cups.")

    def render(edit: bool, retag: bool = False) -> Any:
        return render_requirement_planner_prompt_for_envelopes(
            envelope,
            None,
            source_image=None,
            edit_instruction=edit,
            attempt=PlannerAttemptKind.REPAIR if retag else PlannerAttemptKind.NORMAL,
            previous_content="{}" if retag else None,
            wire_revision="v16",
            operation_retag_allowed=retag,
        )

    sentence = "A quantity on an object_add replacement destination is a count row"
    assert sentence in render(True).system_text
    assert render(True).prompt_revision == "REQUIREMENT_LEDGER_V50"
    assert render(True, retag=True).prompt_revision == "REQUIREMENT_LEDGER_RETAG_REPAIR_V53"
    assert sentence not in render(False).system_text
    assert render(False).prompt_revision == "REQUIREMENT_LEDGER_V51"


@given(
    parents=st.lists(
        st.sampled_from(["source", "destination", "retained", "other_add"]),
        max_size=3,
        unique=True,
    ).map(sorted),
    change_kind=st.sampled_from(
        ["object_add", "count", "attribute", "object_remove", "object_replace", "layout"]
    ),
    count_basis=st.sampled_from([None, "added", "total"]),
)
def test_count_row_binds_iff_its_single_parent_is_the_destination(
    parents: list[str], change_kind: str, count_basis: str | None
) -> None:
    """A count row reaches the source only through the destination, never otherwise."""

    index = {"source": 0, "destination": 1, "retained": 3, "other_add": 4}
    quantity = _count("two wolves", [index[name] for name in parents], change_kind)
    if count_basis is not None:
        quantity.update(
            count_basis=count_basis,
            count_value=2,
            count_unit="single",
            count_quote="two",
            count_noun_quote="wolves",
        )
    rows = [
        *_swap("fox", "wolves", "with"),
        _row("desk", "entity", "attribute"),
        _row("cat", "entity", "object_add"),
        quantity,
    ]
    ledger = _bind("fox with two wolves desk cat", _payload(*rows))
    count_id = _id(ledger, "two wolves")
    expected_bound = parents == ["destination"] and change_kind in {"object_add", "count"}
    touches_operation = bool({"source", "destination"} & set(parents))
    if expected_bound:
        assert CONFLICT not in _diagnostics(ledger), ledger.diagnostics
        assert _bound_source(ledger, count_id) == _id(ledger, "fox")
    elif touches_operation:
        # An object_replace count row is a second operation endpoint, refused under its own code.
        refusals = {CONFLICT, "planner_operation_endpoint_conflict"}
        assert refusals & _diagnostics(ledger), (parents, change_kind, ledger.diagnostics)
        assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    elif ledger.coverage_verdict is CoverageVerdict.TRUSTED:
        # Attached only to retained or unrelated entities: never bound to the replacement source.
        assert operation_facts(ledger).replacements.sources.get(count_id) is None
