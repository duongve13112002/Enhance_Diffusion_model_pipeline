"""CPU regression for the r13 entity-target refusal and repair lineage (R-261)."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerRequirementItem,
    _scope_free_contextual_declarations,
    decode_planner_reply,
    planner_binding_failures,
    repair_changes_selectors,
)
from image_correction.requirement_planner import (
    PlannerServiceDecision,
    RequirementPlannerService,
    _reply_negative_scopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.claude_fixtures import FakeClient, client, message, profile, settings
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_v16_binding import reply, row
from tests.unit.test_requirement_planner import invocation

PROMPT = "Exactly four orange traffic cones in a row on an empty parking lot."
CONE, COUNT, LAYOUT, LOT, ATTRIBUTE, RELATION = range(6)


def _valid_graph() -> dict[str, Any]:
    graph = reply(
        row("orange traffic cones", "entity", change_kind="object_add", plain_noun_phrase=True),
        row(
            "Exactly four orange traffic cones",
            "count",
            change_kind="count",
            depends_on=[CONE],
            count_basis="total",
            count_value=4,
            count_unit="single",
            count_quote="Exactly four",
            count_noun_quote="orange traffic cones",
        ),
        row("in a row", "global", change_kind="layout"),
        row("parking lot", "entity", change_kind="background", plain_noun_phrase=True),
        row("empty", "attribute", depends_on=[LOT]),
        row(
            "on an empty parking lot",
            "relation",
            change_kind="layout",
            depends_on=[CONE, LOT],
            relation_type="on",
            relation_anchor=LOT,
        ),
        language=["en"],
    )
    for item in graph["requirements"]:
        item["polarity"] = "affirmative"
        if "depends_on" in item:
            item.update(negative_target="none", requested_edit=False)
    return graph


class _ReplySequence(FakeClient):
    def __init__(self, *replies: dict[str, Any]) -> None:
        super().__init__()
        self._replies = iter(replies)

    async def create(self, **kwargs: Any) -> Any:
        self.reply = message(json.dumps(next(self._replies)))
        return await super().create(**kwargs)


@pytest.mark.asyncio
async def test_r13_prompt_only_repair_reaches_trusted_generation(project_tmp: Path) -> None:
    repaired = _valid_graph()
    refused = deepcopy(repaired)
    refused["requirements"][ATTRIBUTE]["depends_on"] = [COUNT]
    refused["requirements"][RELATION].update(depends_on=[CONE, COUNT], relation_anchor=COUNT)
    fake = _ReplySequence(refused, repaired)
    roles = profile()["roles"]
    roles["planner_primary"]["repair_attempts"] = 1
    transport, _, _ = client(
        project_tmp, fake=fake, configured=settings(roles=roles, response_format_mode="prompt_only")
    )
    service: RequirementPlannerService = make_requirement_planner_service(
        primary=ClaudeRequirementPlannerProvider(transport),
        wire_revision="v16",
        include_source_image=False,
        primary_repair_attempts=1,
        max_attempts=2,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )
    result = await service.plan(invocation(raw=PROMPT, allow_cloud=True))
    first, retry = result.ledger.planner_attempts
    assert first.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert first.schema_error_codes == ("binding_target_kind",)
    assert retry.attempt is PlannerAttemptKind.REPAIR
    assert retry.outcome is PlannerAttemptOutcome.SUCCEEDED
    assert len(fake.calls) == 2
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert is_trusted_generation_ledger(result.ledger)
    assert not result.ledger.source_selectors


@given(order=st.permutations(tuple(range(6))), bad_target=st.sampled_from((COUNT, LAYOUT)))
def test_partial_v16_repair_protects_valid_edges_by_source_identity(
    order: list[int], bad_target: int
) -> None:
    first = _valid_graph()
    first["requirements"][RELATION]["depends_on"] = [CONE, LOT, bad_target]
    original = env(PROMPT)
    baseline = _reply_negative_scopes(original, json.dumps(first), 64_000, wire_revision="v16")
    assert baseline.selectors.protected_declarations

    corrected = _valid_graph()
    positions = {old: new for new, old in enumerate(order)}
    corrected["requirements"] = [corrected["requirements"][index] for index in order]
    for item in corrected["requirements"]:
        if "depends_on" in item:
            item["depends_on"] = [positions[target] for target in item["depends_on"]]
        if "relation_anchor" in item:
            item["relation_anchor"] = positions[item["relation_anchor"]]
    assert not repair_changes_selectors(baseline, original, decode_planner_reply(corrected, "v16"))

    relation = corrected["requirements"][positions[RELATION]]
    relation["relation_anchor"] = positions[CONE]
    assert repair_changes_selectors(baseline, original, decode_planner_reply(corrected, "v16"))
    relation.update(depends_on=[positions[LOT]], relation_anchor=positions[LOT])
    assert repair_changes_selectors(baseline, original, decode_planner_reply(corrected, "v16"))


def test_partial_projection_keeps_command_coverage_of_non_entities() -> None:
    graph = _valid_graph()
    graph["requirements"].append(
        row(
            "Exactly",
            "event",
            "command",
            requested_edit=True,
            negative_target="none",
            depends_on=[CONE],
            covered_by=[COUNT],
        )
    )
    original = env(PROMPT)
    before = _scope_free_contextual_declarations(original, graph)
    graph["requirements"][-1]["covered_by"] = [LAYOUT]
    after = _scope_free_contextual_declarations(original, graph)
    assert before is not None and after is not None and not before <= after


COMMAND, OTHER_COMMAND = range(6, 8)
GRAPH_DAMAGE: dict[str, dict[int, dict[str, Any]]] = {
    "planner_binding_duplicate": {RELATION: {"depends_on": [CONE, CONE, LOT]}},
    "planner_binding_self": {RELATION: {"depends_on": [CONE, LOT, RELATION]}},
    "planner_binding_range": {RELATION: {"depends_on": [CONE, LOT, -1, 8]}},
    "planner_binding_cycle": {LOT: {"depends_on": [RELATION]}},
    "planner_binding_kind": {LAYOUT: {"depends_on": [CONE]}},
    "planner_binding_target_kind": {RELATION: {"depends_on": [CONE, LOT, COUNT]}},
    "planner_coverage_kind": {ATTRIBUTE: {"covered_by": [COUNT]}},
    "planner_coverage_duplicate": {COMMAND: {"covered_by": [COUNT, COUNT]}},
    "planner_coverage_self": {COMMAND: {"covered_by": [COUNT, COMMAND]}},
    "planner_coverage_range": {COMMAND: {"covered_by": [COUNT, -1, 8]}},
    "planner_coverage_target_kind": {COMMAND: {"covered_by": [COUNT, OTHER_COMMAND]}},
}
RELATION_DAMAGE = (
    "anchor-outside-dependencies",
    "anchor-out-of-range",
    "anchor-negative-index",
    "anchor-to-non-entity",
    "anchor-to-self",
    "anchor-without-relation-type",
    "anchor-on-wrong-kind",
)


def _edge_repair(case: str) -> tuple[dict[str, Any], dict[str, Any]]:
    corrected = _valid_graph()
    if case.startswith("planner_coverage_"):
        corrected["requirements"].extend(
            row(
                excerpt,
                "event",
                "command",
                requested_edit=True,
                negative_target="none",
                depends_on=[CONE],
                covered_by=[COUNT],
            )
            for excerpt in ("Exactly", "four")
        )
    if case == "anchor-outside-dependencies":
        corrected["requirements"][RELATION].update(depends_on=[CONE], relation_anchor=CONE)
    first = deepcopy(corrected)
    relation = first["requirements"][RELATION]
    if case in GRAPH_DAMAGE:
        for index, changes in GRAPH_DAMAGE[case].items():
            first["requirements"][index].update(changes)
    elif case == "anchor-outside-dependencies":
        relation["relation_anchor"] = LOT
    elif case == "anchor-out-of-range":
        relation["relation_anchor"] = len(first["requirements"])
    elif case == "anchor-negative-index":
        relation["relation_anchor"] = -1
    elif case == "anchor-to-non-entity":
        relation.update(depends_on=[CONE, LOT, COUNT], relation_anchor=COUNT)
    elif case == "anchor-to-self":
        relation.update(depends_on=[CONE, LOT, RELATION], relation_anchor=RELATION)
    elif case == "anchor-without-relation-type":
        relation.pop("relation_type")
    elif case == "anchor-on-wrong-kind":
        first["requirements"][ATTRIBUTE].update(relation_type="on", relation_anchor=LOT)
    return first, corrected


@pytest.mark.parametrize("case", [*GRAPH_DAMAGE, *RELATION_DAMAGE])
def test_v16_repairs_each_illegal_edge_form(case: str) -> None:
    first, corrected = _edge_repair(case)
    if case in GRAPH_DAMAGE:
        rows = tuple(PlannerRequirementItem.model_validate(item) for item in first["requirements"])
        assert case in {code for code, _, _ in planner_binding_failures(rows)}
        with pytest.raises(ValidationError):
            decode_planner_reply(first, "v16")

    original = env(PROMPT)
    baseline = _reply_negative_scopes(original, json.dumps(first), 64_000, wire_revision="v16")
    assert not repair_changes_selectors(baseline, original, decode_planner_reply(corrected, "v16"))


@given(
    case=st.sampled_from([*GRAPH_DAMAGE, *RELATION_DAMAGE]),
    extra_bad_edges=st.lists(st.sampled_from((COUNT, LAYOUT, RELATION, 9)), max_size=3),
    data=st.data(),
)
def test_v16_repair_releases_illegal_edges_and_protects_legal_declarations(
    case: str, extra_bad_edges: list[int], data: st.DataObject
) -> None:
    first, corrected = _edge_repair(case)
    first["requirements"][RELATION]["depends_on"].extend(extra_bad_edges)
    original = env(PROMPT)
    baseline = _reply_negative_scopes(original, json.dumps(first), 64_000, wire_revision="v16")
    order = data.draw(st.permutations(range(len(corrected["requirements"]))))
    positions = {old: new for new, old in enumerate(order)}
    corrected["requirements"] = [corrected["requirements"][old] for old in order]
    for item in corrected["requirements"]:
        for field in ("depends_on", "covered_by"):
            if field in item:
                item[field] = [positions[target] for target in item[field]]
        if "relation_anchor" in item:
            item["relation_anchor"] = positions[item["relation_anchor"]]
    assert not repair_changes_selectors(baseline, original, decode_planner_reply(corrected, "v16"))

    changed_peer = deepcopy(corrected)
    changed_peer["requirements"][positions[COUNT]]["depends_on"] = [positions[LOT]]
    assert repair_changes_selectors(baseline, original, decode_planner_reply(changed_peer, "v16"))

    if (
        first["requirements"][RELATION]["relation_anchor"] == LOT
        and first["requirements"][RELATION].get("relation_type") is not None
        and LOT in first["requirements"][RELATION]["depends_on"]
    ):
        changed_anchor = deepcopy(corrected)
        changed_anchor["requirements"][positions[RELATION]]["relation_anchor"] = positions[CONE]
        assert repair_changes_selectors(
            baseline, original, decode_planner_reply(changed_anchor, "v16")
        )

    if case.startswith("planner_coverage_"):
        changed_coverage = deepcopy(corrected)
        changed_coverage["requirements"][positions[COMMAND]]["covered_by"] = [positions[LAYOUT]]
        assert repair_changes_selectors(
            baseline, original, decode_planner_reply(changed_coverage, "v16")
        )

    corrected["requirements"][positions[LAYOUT]]["change_kind"] = "style"
    assert repair_changes_selectors(baseline, original, decode_planner_reply(corrected, "v16"))


def test_v16_partial_coverage_requires_a_readable_event_flag() -> None:
    first, corrected = _edge_repair("planner_coverage_target_kind")
    first["requirements"][OTHER_COMMAND]["requested_edit"] = "ambiguous"
    original = env(PROMPT)
    baseline = _reply_negative_scopes(original, json.dumps(first), 64_000, wire_revision="v16")
    assert not repair_changes_selectors(baseline, original, decode_planner_reply(corrected, "v16"))


def test_v16_anchor_repair_keeps_root_metadata_and_requires_a_valid_final_anchor() -> None:
    first, corrected = _edge_repair("anchor-outside-dependencies")
    original = env(PROMPT)
    baseline = _reply_negative_scopes(original, json.dumps(first), 64_000, wire_revision="v16")
    assert repair_changes_selectors(baseline, original, decode_planner_reply(first, "v16"))
    corrected["language"] = ["fr"]
    assert repair_changes_selectors(baseline, original, decode_planner_reply(corrected, "v16"))
