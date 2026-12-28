"""The v16 wire schema offers each row only the roles its kind and change kind can carry (rolefix).

Live evidence 2026-12-11 (RCA negrca): Haiku, run ``prompt_only``, gave an excluded entity of a
negation prompt the role ``negative`` (captures 2a548f47, dc705d36, 2304453a, c9a86ed8) and the
validator refuses every such row, since an entity with change kind ``object_remove`` carries only
``final``. The wire schema gave every row the full seven-role enum, so nothing in the schema the
model reads said so. Wire v16.1 splits each row branch into the cells of the one role rule
(``role_rule``), narrowing ``kind``, ``change_kind`` and ``role`` together. The validator is
unchanged; these tests pin the cells against it.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from typing import Any, get_args

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.claude_client import ClaudeStageRequest
from image_correction.claude_schema import (
    compact_claude_planner_schema,
    project_claude_response_schema,
)
from image_correction.immutables import deep_thaw
from image_correction.planner_wire_schema import (
    CONTEXTUAL_PLANNER_WIRE_SCHEMA_REVISION,
    EXCERPT_CHARACTER_PATTERN,
    PLANNER_WIRE_SCHEMA_REVISION,
    planner_wire_schema_revision,
    project_requirement_planner_wire_schema,
    requirement_planner_wire_schema_sha256,
)
from image_correction.requirement_ledger import (
    _DEPENDENT_KINDS,
    PlannerAttemptKind,
    PlannerRequirementItem,
    PlannerRole,
    contextual_role_branches,
    contextual_role_conflicts,
    contextual_role_rule,
    decode_planner_reply,
    role_rule,
)
from image_correction.requirement_planner import render_requirement_planner_prompt_for_envelopes
from tests.unit.claude_fixtures import client
from tests.unit.claude_fixtures import settings as claude_settings
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_v16_role_conflict_repair import (
    captured_reply,
    repaired_reply,
    row_with_role,
)

FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "planner_v16_neg03_r26_fresh_reply.json"
)
ROLES: tuple[str, ...] = get_args(PlannerRole)


def wire_schema(*, language_fields: bool) -> dict[str, Any]:
    return project_requirement_planner_wire_schema(
        [0],
        EXCERPT_CHARACTER_PATTERN,
        language_fields=language_fields,
        count_noun=language_fields,
        relation=language_fields,
        wire_revision="v16",
    )


def branches_of(schema: dict[str, Any]) -> list[dict[str, Any]]:
    return list(schema["properties"]["requirements"]["items"]["anyOf"])


def cells_for(
    branches: list[dict[str, Any]], kind: str, change_kind: str | None
) -> list[dict[str, Any]]:
    return [
        branch
        for branch in branches
        if kind in branch["properties"]["kind"]["enum"]
        and change_kind in branch["properties"]["change_kind"]["enum"]
    ]


def offered_roles(branches: list[dict[str, Any]], kind: str, change_kind: str | None) -> set[str]:
    cells = cells_for(branches, kind, change_kind)
    assert len(cells) == 1, (kind, change_kind)
    return set(cells[0]["properties"]["role"]["enum"])


def flags_of(kind: RequirementKind) -> tuple[bool, ...]:
    return (False, True) if kind in _DEPENDENT_KINDS else (False,)


@pytest.fixture(scope="module", params=[False, True], ids=["plain", "language_fields"])
def branches(request: pytest.FixtureRequest) -> list[dict[str, Any]]:
    return branches_of(wire_schema(language_fields=request.param))


# ---- the kind-level helper ----------------------------------------------------------------------


def test_cells_partition_every_kind_and_change_kind_exactly_once() -> None:
    seen: list[tuple[RequirementKind, ChangeKind]] = []
    for dependent in (False, True):
        for cell in contextual_role_branches(dependent=dependent):
            assert cell.roles
            for kind in cell.kinds:
                assert (kind in _DEPENDENT_KINDS) == dependent
                seen.extend((kind, change_kind) for change_kind in cell.change_kinds)
    assert sorted(seen) == sorted((k, c) for k in RequirementKind for c in ChangeKind)


def test_every_cell_offers_exactly_the_roles_the_rule_allows_over_the_edit_flag() -> None:
    for dependent in (False, True):
        for cell in contextual_role_branches(dependent=dependent):
            for kind in cell.kinds:
                for change_kind in cell.change_kinds:
                    allowed = {
                        role
                        for flag in flags_of(kind)
                        for role in role_rule(kind, change_kind, flag)[0]
                    }
                    assert set(cell.roles) == allowed, (kind, change_kind)
                    assert list(cell.roles) == [role for role in ROLES if role in allowed]


def test_the_row_rule_is_the_kind_rule() -> None:
    row = PlannerRequirementItem.model_construct(
        kind=RequirementKind.EVENT, change_kind=ChangeKind.OBJECT_REPLACE, requested_edit=True
    )
    assert contextual_role_rule(row) == role_rule(
        RequirementKind.EVENT, ChangeKind.OBJECT_REPLACE, True
    )
    assert contextual_role_rule(row) == (("command",), "covered_by")


def test_an_entity_never_offers_negative_and_a_negative_offers_only_its_own_roles() -> None:
    for cell in contextual_role_branches(dependent=False):
        assert "negative" not in cell.roles
    negatives = [
        cell
        for cell in contextual_role_branches(dependent=True)
        if RequirementKind.NEGATIVE in cell.kinds
    ]
    assert [set(cell.roles) for cell in negatives] == [{"negative", "preservation"}]
    assert len(negatives[0].change_kinds) == len(ChangeKind)
    for cell in contextual_role_branches(dependent=True):
        if RequirementKind.NEGATIVE not in cell.kinds:
            assert "negative" not in cell.roles and "preservation" not in cell.roles


# ---- the emitted schema -------------------------------------------------------------------------


def test_the_schema_cells_are_disjoint_complete_and_carry_the_cell_enums(
    branches: list[dict[str, Any]],
) -> None:
    pairs: list[tuple[str, str]] = []
    for branch in branches:
        properties = branch["properties"]
        assert "role" in branch["required"]
        pairs.extend(
            (kind, change_kind)
            for kind in properties["kind"]["enum"]
            for change_kind in properties["change_kind"]["enum"]
        )
    assert sorted(pairs) == sorted((k.value, c.value) for k in RequirementKind for c in ChangeKind)
    for kind in RequirementKind:
        for change_kind in ChangeKind:
            expected = {
                role for flag in flags_of(kind) for role in role_rule(kind, change_kind, flag)[0]
            }
            assert offered_roles(branches, kind.value, change_kind.value) == expected


def test_the_schema_never_offers_the_slips_of_the_captures(branches: list[dict[str, Any]]) -> None:
    # An excluded entity (r25/r26/neg-01), a container entity ``retained`` and a depicted count
    # ``counted_removal`` (cnt-02 r18/r21), an edit-removed entity, a command-less event.
    assert offered_roles(branches, "entity", "object_remove") == {"final"}
    assert offered_roles(branches, "entity", "object_add") == {"final"}
    assert offered_roles(branches, "entity", "attribute") == {"final", "retained"}
    assert offered_roles(branches, "count", "count") == {"final"}
    assert offered_roles(branches, "count", "object_remove") == {"counted_removal"}
    assert offered_roles(branches, "negative", "object_remove") == {"negative", "preservation"}
    assert offered_roles(branches, "relation", "object_replace") == {"swap"}
    assert offered_roles(branches, "event", "object_replace") == {"swap", "command"}


def test_the_split_keeps_the_family_properties_of_each_branch(
    branches: list[dict[str, Any]],
) -> None:
    for branch in branches:
        dependent = "depends_on" in branch["properties"]
        kinds = {RequirementKind(kind) for kind in branch["properties"]["kind"]["enum"]}
        assert all((kind in _DEPENDENT_KINDS) == dependent for kind in kinds)
        assert ("requested_edit" in branch["properties"]) == dependent
        assert {"left_context", "right_context", "role"} <= set(branch["required"])


def test_the_wire_label_and_digest_tell_a_v16_1_report_from_an_older_one() -> None:
    assert CONTEXTUAL_PLANNER_WIRE_SCHEMA_REVISION == "requirement-planner-wire-v16.1"
    assert planner_wire_schema_revision(True, wire_revision="v16") == (
        CONTEXTUAL_PLANNER_WIRE_SCHEMA_REVISION
    )
    assert planner_wire_schema_revision(True, wire_revision="v15") == PLANNER_WIRE_SCHEMA_REVISION
    schema = wire_schema(language_fields=True)
    new = requirement_planner_wire_schema_sha256(
        schema, revision=CONTEXTUAL_PLANNER_WIRE_SCHEMA_REVISION
    )
    old = requirement_planner_wire_schema_sha256(schema, revision="requirement-planner-wire-v16")
    assert new != old
    # The v15 projection carries no role: the split touches the v16 block only.
    v15 = project_requirement_planner_wire_schema([0], EXCERPT_CHARACTER_PATTERN)
    assert len(v15["properties"]["requirements"]["items"]["anyOf"]) == 2
    assert all(
        "role" not in branch["properties"]
        for branch in v15["properties"]["requirements"]["items"]["anyOf"]
    )


def test_the_claude_compaction_offers_the_union_of_the_cells() -> None:
    schema = project_claude_response_schema(wire_schema(language_fields=True))
    compact_claude_planner_schema(schema)
    rows = [row["properties"] for row in schema["properties"]["requirements"]["items"]["anyOf"]]
    assert {role for row in rows for role in row["role"]["enum"]} == set(ROLES)
    assert {kind for row in rows for kind in row["kind"]["enum"]} == {
        kind.value for kind in RequirementKind
    }
    assert {kind for row in rows for kind in row["change_kind"]["enum"]} == {
        kind.value for kind in ChangeKind
    }
    for row in rows:
        assert len(row["role"]["enum"]) == len(set(row["role"]["enum"]))


def test_the_claude_compaction_refuses_cells_that_overlap() -> None:
    schema = project_claude_response_schema(wire_schema(language_fields=True))
    items = schema["properties"]["requirements"]["items"]["anyOf"]
    items.append(deepcopy(items[0]))
    with pytest.raises(ValueError, match="disjoint"):
        compact_claude_planner_schema(schema)


# ---- the property: what the validator accepts, the schema offers --------------------------------


SCHEMA_BRANCHES = branches_of(wire_schema(language_fields=True))


def accepted_rows() -> st.SearchStrategy[PlannerRequirementItem]:
    return st.builds(
        PlannerRequirementItem.model_construct,
        segment=st.just(0),
        kind=st.sampled_from(list(RequirementKind)),
        excerpt=st.just("x"),
        change_kind=st.sampled_from(list(ChangeKind)),
        requested_edit=st.booleans(),
        role=st.sampled_from(ROLES),
        covered_by=st.sampled_from([None, (), (0,)]),
        count_basis=st.sampled_from([None, "total", "removed"]),
    )


@settings(max_examples=500, deadline=None, derandomize=True)
@given(item=accepted_rows())
def test_property_a_role_the_validator_accepts_is_in_the_branch_enum(
    item: PlannerRequirementItem,
) -> None:
    """Over kind, change kind, edit flag and count basis: accepted implies offered."""
    assert item.change_kind is not None
    offered = offered_roles(SCHEMA_BRANCHES, item.kind.value, item.change_kind.value)
    if contextual_role_conflicts([item]) == ():
        assert item.role in offered
    # The converse for the sole roles that also need a field: the schema offers them too.
    allowed, need = contextual_role_rule(item)
    assert set(allowed) <= offered
    assert need is None or len(allowed) == 1


# ---- replay of the captures ---------------------------------------------------------------------


def fixture_reply() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def rows_outside_their_cell(
    body: dict[str, Any], schema_branches: list[dict[str, Any]]
) -> list[int]:
    return [
        position
        for position, row in enumerate(body["requirements"])
        if row["role"] not in offered_roles(schema_branches, row["kind"], row["change_kind"])
    ]


def test_the_r26_fresh_reply_is_refused_at_rows_4_and_6_and_the_schema_excludes_their_role(
    branches: list[dict[str, Any]],
) -> None:
    body = fixture_reply()
    with pytest.raises(ValidationError) as raised:
        decode_planner_reply(body, "v16")
    assert [item["type"] for item in raised.value.errors()] == ["planner_binding_kind"]
    rows = [PlannerRequirementItem.model_validate(row) for row in body["requirements"]]
    assert contextual_role_conflicts(rows) == (4, 6)
    # The schema the model reads offers rows 4 and 6 only the role the validator accepts.
    for position in (4, 6):
        row = body["requirements"][position]
        assert (row["kind"], row["change_kind"], row["role"]) == (
            "entity",
            "object_remove",
            "negative",
        )
        assert offered_roles(branches, row["kind"], row["change_kind"]) == {"final"}
    assert rows_outside_their_cell(body, branches) == [4, 6]
    for position in (4, 6):
        body["requirements"][position]["role"] = "final"
    assert rows_outside_their_cell(body, branches) == []
    decode_planner_reply(body, "v16")


@pytest.mark.parametrize(
    ("body", "position"),
    [
        (captured_reply(), 2),
        (row_with_role(repaired_reply(), 1, "retained"), 1),
    ],
    ids=["r18_depicted_count_counted_removal", "r21_container_entity_retained"],
)
def test_the_cnt_02_slips_are_outside_the_cell_the_schema_offers(
    body: dict[str, Any], position: int, branches: list[dict[str, Any]]
) -> None:
    assert rows_outside_their_cell(body, branches) == [position]
    rows = [PlannerRequirementItem.model_validate(row) for row in body["requirements"]]
    assert contextual_role_conflicts(rows) == (position,)


def iter_rule_cells() -> Iterator[tuple[RequirementKind, ChangeKind, bool]]:
    for kind in RequirementKind:
        for change_kind in ChangeKind:
            for flag in flags_of(kind):
                yield kind, change_kind, flag


@pytest.mark.parametrize(("kind", "change_kind", "flag"), list(iter_rule_cells()))
def test_every_role_the_rule_allows_is_offered_by_the_cell_of_its_row(
    kind: RequirementKind,
    change_kind: ChangeKind,
    flag: bool,
    branches: list[dict[str, Any]],
) -> None:
    """The edit-negation path included: a flagged negative, a flagged command, a removed entity."""
    allowed, _ = role_rule(kind, change_kind, flag)
    assert set(allowed) <= offered_roles(branches, kind.value, change_kind.value)


# ---- the schema reaches the model on the profile's route ----------------------------------------


def planner_stage() -> tuple[Any, ClaudeStageRequest]:
    rendered = render_requirement_planner_prompt_for_envelopes(
        env("Một con phố nhỏ, không có xe máy."),
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        language_fields=True,
        count_noun=True,
        relation=True,
        wire_revision="v16",
    )
    stage = ClaudeStageRequest(
        "planner",
        "rolefix-call",
        rendered.prompt_revision,
        rendered.system_text,
        rendered.user_text,
        rendered.response_schema,
        planner_payload_version="6",
    )
    return rendered, stage


def test_the_rendered_planner_prompt_carries_the_cells_and_the_new_label() -> None:
    rendered, _ = planner_stage()
    payload = json.loads(rendered.user_text)
    assert payload["output_schema_revision"] == CONTEXTUAL_PLANNER_WIRE_SCHEMA_REVISION
    embedded = branches_of(payload["output_schema"])
    assert embedded == branches_of(rendered.response_schema)
    # n7fix6: this is a generation job, which is offered no source-edit change kind.
    assert cells_for(embedded, "entity", "object_remove") == []
    assert offered_roles(embedded, "entity", "object_add") == {"final"}


def test_prompt_only_sends_the_cells_as_the_reply_schema_text(tmp_path: Path) -> None:
    """The profile's planner runs ``prompt_only``: the schema is text, not grammar."""
    transport, _, _ = client(
        tmp_path, configured=claude_settings(response_format_mode="prompt_only")
    )
    _, stage = planner_stage()
    sent, receipt = transport.prepare(stage)
    assert "format" not in sent.get("output_config", {})
    label, body = sent["messages"][0]["content"][-2]["text"].split("\n", 1)
    assert label == "REPLY_SCHEMA:"
    schema = json.loads(body)
    assert schema == deep_thaw(stage.schema)
    reaching = branches_of(schema)
    assert cells_for(reaching, "entity", "object_remove") == []
    assert offered_roles(reaching, "entity", "object_add") == {"final"}
    assert cells_for(reaching, "negative", "object_remove") == []
    assert offered_roles(reaching, "negative", "object_add") == {"negative", "preservation"}
    assert receipt["schema_sha256"] != ""


def test_json_schema_mode_still_compiles_within_the_provider_budget(tmp_path: Path) -> None:
    """The compact grammar keeps the two binding-kind families within the budget."""
    transport, _, _ = client(
        tmp_path, configured=claude_settings(response_format_mode="json_schema")
    )
    _, stage = planner_stage()
    sent, _ = transport.prepare(stage)
    assert sent["output_config"]["format"]["type"] == "json_schema"
    items = sent["output_config"]["format"]["schema"]["properties"]["requirements"]["items"]
    independent, dependent = items["anyOf"]
    assert "role" in independent["required"]
    assert "role" in dependent["required"]
    assert "depends_on" not in independent["properties"]
    assert "depends_on" in dependent["required"]
