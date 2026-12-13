"""R-261, R-260: a count group on an entity-targeted negative (negspan / negfix, gen-neg-03 r31).

Invariant under test (fail closed): an integer-target negative whose count group is not the
restatement of absence (``total`` or ``at_most`` of zero, no upper bound) is never bound and its
count is never silently dropped; the one repair is trusted only when it equals the first reply
with those count fields cleared. A span or target change in the repair goes to review.
"""

from __future__ import annotations

import json
import unicodedata
from copy import deepcopy
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.planner_attribution import LEDGER_CAUSE_TABLE, attribute_ledger
from image_correction.requirement_ledger import (
    ABSENCE_COUNT_BASES,
    BLOCKING_PLANNER_ISSUES,
    NEGATIVE_COUNT_ISSUE,
    NEGATIVE_REPAIR_SKIPPED,
    PlannerAttemptKind,
    RequirementPlannerPayload,
    negative_count_conflicts,
    negative_scope_baseline,
    repair_changes_selectors,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    PlannerProviderKind,
    PlannerServiceDecision,
    _reply_negative_scopes,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.generation_polarity import PLANNER_IDENTITY
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_v16_binding import reply, row
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

PROMPT = "Một con phố nhỏ ở Hà Nội vào buổi sáng, không có xe máy và không có người đi bộ."
ZERO_TOTAL = {"count_basis": "total", "count_value": 0, "count_unit": "single"}
ZERO_AT_MOST = {"count_basis": "at_most", "count_value": 0, "count_unit": "single"}
REFUSED_GROUPS = [
    {"count_basis": "removed", "count_value": 1, "count_unit": "single"},
    {"count_basis": "removed", "count_value": 0, "count_unit": "single"},
    {"count_basis": "added", "count_value": 0, "count_unit": "single"},
    {"count_basis": "total", "count_value": 3, "count_unit": "single"},
    {"count_basis": "at_most", "count_value": 2, "count_unit": "single"},
    {"count_basis": "at_least", "count_value": 0, "count_unit": "single"},
    {"count_basis": "ordinal", "count_value": 0, "count_unit": "single"},
    {"count_basis": "range", "count_value": 0, "count_value_high": 2, "count_unit": "single"},
    {"count_basis": "at_most", "count_value": 0, "count_value_high": 1, "count_unit": "single"},
]


def rows(prompt: str, neg: dict[str, Any] | None = None, **flags: Any) -> list[dict[str, Any]]:
    """The eight rows of the recorded r31 planner detail, with ``neg`` on both negatives."""

    def at(text: str) -> str:
        return unicodedata.normalize("NFC", text) if prompt == PROMPT else text

    extra = neg or {}
    return [
        row(at("con phố nhỏ"), "entity", change_kind="object_add"),
        row(
            at("Một con phố nhỏ"),
            "count",
            change_kind="count",
            negative_target="none",
            depends_on=[0],
        ),
        row(
            at("Hà Nội"), "identity", change_kind="identity", negative_target="none", depends_on=[]
        ),
        row(at("vào buổi sáng"), "global", change_kind="lighting_or_time"),
        row(at("xe máy"), "entity", change_kind="count"),
        row(
            at("không có xe máy"),
            "negative",
            "negative",
            change_kind="count",
            negative_target=4,
            depends_on=[4],
            **extra,
            **flags,
        ),
        row(at("người đi bộ"), "entity", change_kind="count"),
        row(
            at("không có người đi bộ"),
            "negative",
            "negative",
            change_kind="count",
            negative_target=6,
            depends_on=[6],
            **extra,
            **flags,
        ),
    ]


def payload_of(prompt: str, neg: dict[str, Any] | None = None) -> RequirementPlannerPayload:
    return RequirementPlannerPayload.model_validate(reply(*rows(prompt, neg)))


def negative_issue_codes(prompt: str, neg: dict[str, Any] | None) -> list[set[str]]:
    _, issues = resolve_planner_payload(env(prompt), payload_of(prompt, neg))
    return [{i.code for i in issues if i.item == index} for index in (5, 7)]


def nfd_rows(neg: dict[str, Any] | None) -> list[dict[str, Any]]:
    out = rows(PROMPT, neg)
    for item in out:
        item["excerpt"] = unicodedata.normalize("NFD", item["excerpt"])
    return out


NFD_PROMPT = unicodedata.normalize("NFD", PROMPT)


def test_the_recorded_r31_rows_bind_eight_of_eight_without_count_fields() -> None:
    bound, issues = resolve_planner_payload(env(PROMPT), payload_of(PROMPT))
    assert not issues
    assert len(bound) == 8


@pytest.mark.parametrize("group", [ZERO_TOTAL, ZERO_AT_MOST], ids=["total0", "at_most0"])
def test_zero_absence_count_binds_every_row_and_adds_no_issue(group: dict[str, Any]) -> None:
    bound, issues = resolve_planner_payload(env(PROMPT), payload_of(PROMPT, group))
    assert not issues
    assert len(bound) == 8


@pytest.mark.parametrize(
    "group", REFUSED_GROUPS, ids=lambda g: f"{g['count_basis']}-{g['count_value']}"
)
def test_any_other_count_group_is_refused_with_the_count_code_not_the_span_code(
    group: dict[str, Any],
) -> None:
    assert negative_issue_codes(PROMPT, group) == [{NEGATIVE_COUNT_ISSUE}, {NEGATIVE_COUNT_ISSUE}]
    bound, issues = resolve_planner_payload(env(PROMPT), payload_of(PROMPT, group))
    assert all(i.blocking for i in issues if i.code == NEGATIVE_COUNT_ISSUE)
    assert len(bound) == 6


def test_nfd_prompt_behaves_like_nfc_for_both_count_outcomes() -> None:
    source = env(NFD_PROMPT)
    for group, expected in ((ZERO_TOTAL, set()), (REFUSED_GROUPS[0], {NEGATIVE_COUNT_ISSUE})):
        payload = RequirementPlannerPayload.model_validate(reply(*nfd_rows(group)))
        _, issues = resolve_planner_payload(source, payload)
        assert {i.code for i in issues if i.item in (5, 7)} == expected


def test_predicate_target_with_a_count_group_is_unchanged() -> None:
    body = rows(PROMPT)
    body[5].update(negative_target="predicate", **REFUSED_GROUPS[3])
    body[5]["depends_on"] = [4]
    _, issues = resolve_planner_payload(
        env(PROMPT), RequirementPlannerPayload.model_validate(reply(*body))
    )
    assert not [i for i in issues if i.item == 5]


def test_span_miss_keeps_the_span_code_and_wins_over_a_count_group() -> None:
    body = rows(PROMPT, REFUSED_GROUPS[0])
    body[7]["negative_target"] = 4
    body[7]["depends_on"] = [4]
    _, issues = resolve_planner_payload(
        env(PROMPT), RequirementPlannerPayload.model_validate(reply(*body))
    )
    assert {i.code for i in issues if i.item == 7} == {"binding_negative_target_span"}
    assert {i.code for i in issues if i.item == 5} == {NEGATIVE_COUNT_ISSUE}


def test_the_new_code_blocks_and_is_attributed_to_the_model() -> None:
    assert NEGATIVE_COUNT_ISSUE in BLOCKING_PLANNER_ISSUES
    assert LEDGER_CAUSE_TABLE[f"planner_{NEGATIVE_COUNT_ISSUE}"] == "model"


def test_a_count_refusal_is_repairable_and_a_span_miss_is_still_skipped() -> None:
    source = env(PROMPT)
    refused = payload_of(PROMPT, REFUSED_GROUPS[0])
    baseline = negative_scope_baseline(source, refused)
    assert baseline is not None and baseline.state == "recoverable"
    assert baseline.repair_skip_reason is None
    # The first reply's scope is its declarations apart from the refused count fields.
    clean = negative_scope_baseline(source, payload_of(PROMPT))
    assert clean is not None
    assert baseline.declared == clean.declared and len(baseline.declared) == 2
    assert baseline.selectors.declaration_sha256 == clean.selectors.declaration_sha256

    scopes = _reply_negative_scopes(
        source, json.dumps(reply(*rows(PROMPT, REFUSED_GROUPS[0]))), 1_000_000, wire_revision="v16"
    )
    assert scopes.repair_skip_reason is None and scopes.repair_evidence == "recoverable"

    span_miss = rows(PROMPT)
    span_miss[7]["negative_target"] = 4
    span_miss[7]["depends_on"] = [4]
    skipped = _reply_negative_scopes(
        source, json.dumps(reply(*span_miss)), 1_000_000, wire_revision="v16"
    )
    assert skipped.repair_skip_reason == NEGATIVE_REPAIR_SKIPPED


def test_a_repair_that_only_clears_the_count_fields_keeps_the_declaration_digest() -> None:
    source = env(PROMPT)
    baseline = negative_scope_baseline(source, payload_of(PROMPT, REFUSED_GROUPS[3]))
    assert baseline is not None
    assert not repair_changes_selectors(baseline, source, payload_of(PROMPT))
    moved = rows(PROMPT)
    moved[1]["count_basis"] = "total"
    moved[1].update(count_value=1, count_unit="single")
    assert repair_changes_selectors(
        baseline, source, RequirementPlannerPayload.model_validate(reply(*moved))
    )


counts = st.fixed_dictionaries(
    {
        "count_basis": st.sampled_from(
            ["total", "added", "removed", "at_least", "at_most", "range", "ordinal"]
        )
    },
    optional={
        "count_value": st.integers(min_value=0, max_value=4),
        "count_value_high": st.integers(min_value=0, max_value=6),
        "count_unit": st.sampled_from(["single", "pair", "dozen", "set", "group", "other"]),
    },
)


@settings(max_examples=40, deadline=None)
@given(group=counts)
def test_property_a_count_group_is_either_zero_absence_or_refused_never_dropped(
    group: dict[str, Any],
) -> None:
    payload = RequirementPlannerPayload.model_validate(reply(*rows(PROMPT, group)))
    item = payload.requirements[5]
    conflict = negative_count_conflicts(item)
    zero_absence = (
        group["count_basis"] in ABSENCE_COUNT_BASES
        and group.get("count_value") == 0
        and "count_value_high" not in group
    )
    assert conflict == (not zero_absence)
    bound, issues = resolve_planner_payload(env(PROMPT), payload)
    codes = {i.code for i in issues if i.item in (5, 7)}
    assert codes == ({NEGATIVE_COUNT_ISSUE} if conflict else set())
    assert len(bound) == (6 if conflict else 8)
    source = env(PROMPT)
    baseline = negative_scope_baseline(source, payload)
    assert baseline is not None
    clean = negative_scope_baseline(source, payload_of(PROMPT))
    assert clean is not None and baseline.declared == clean.declared
    if conflict:
        assert not repair_changes_selectors(baseline, source, payload_of(PROMPT))


def test_the_v16_prompt_states_the_rule_and_the_v15_prompt_is_unchanged() -> None:
    def render(revision: str) -> Any:
        return render_requirement_planner_prompt_for_envelopes(
            env(PROMPT),
            None,
            source_image=None,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            language_fields=True,
            count_noun=True,
            relation=True,
            wire_revision=revision,
        )

    v16, v15 = render("v16"), render("v15")
    assert v16.prompt_revision == "REQUIREMENT_LEDGER_V47"
    assert "never carries count_basis" in v16.system_text
    assert "never carries count_basis" not in v15.system_text
    assert v15.prompt_revision == "REQUIREMENT_LEDGER_V35"


def service(outputs: list[Any], *, attempts: int = 2) -> tuple[Any, ScriptedProvider]:
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [json.dumps(item) for item in outputs])
    provider_id, model_id = PLANNER_IDENTITY
    provider.descriptor = provider.descriptor.model_copy(
        update={"provider_id": provider_id, "model_id": model_id}
    )
    built = make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        include_source_image=False,
        max_attempts=attempts,
        primary_repair_attempts=0,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )
    return built, provider


@pytest.mark.asyncio
async def test_service_repair_that_clears_the_count_is_trusted_without_a_skip() -> None:
    first = reply(*rows(PROMPT, REFUSED_GROUPS[0]))
    built, provider = service([first, reply(*rows(PROMPT))])
    result = await built.plan(invocation(raw=PROMPT))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert is_trusted_generation_ledger(result.ledger)
    assert all(item.repair_skip_reason is None for item in result.ledger.planner_attempts)
    assert len(result.ledger.planner_attempts) == 2


def _review(result: Any) -> set[str]:
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not is_trusted_generation_ledger(result.ledger)
    return {item.code for item in result.ledger.diagnostics}


@pytest.mark.asyncio
async def test_service_repair_that_keeps_the_count_stays_untrusted() -> None:
    first = reply(*rows(PROMPT, REFUSED_GROUPS[0]))
    built, provider = service([first, deepcopy(first)])
    result = await built.plan(invocation(raw=PROMPT))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    _review(result)
    attribution = attribute_ledger(result.ledger, trusted=False)
    assert attribution.cause == "model"
    assert attribution.reason_code == f"planner_{NEGATIVE_COUNT_ISSUE}"
    assert result.ledger.planner_attempts[0].repair_skip_reason is None


@pytest.mark.asyncio
async def test_service_repair_that_retargets_or_moves_a_span_goes_to_review() -> None:
    first = reply(*rows(PROMPT, REFUSED_GROUPS[0]))
    retargeted = rows(PROMPT)
    retargeted[5].update(negative_target="predicate")
    moved = rows(PROMPT)
    moved[5]["excerpt"] = "có xe máy"
    for variant in (retargeted, moved):
        built, provider = service([first, reply(*variant)])
        result = await built.plan(invocation(raw=PROMPT))
        assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
        assert "planner_repair_changed_negative_scope" in _review(result)


@pytest.mark.asyncio
async def test_service_repair_that_drops_a_declared_negative_goes_to_review() -> None:
    first = reply(*rows(PROMPT, REFUSED_GROUPS[0]))
    kept = rows(PROMPT)[:6]
    built, _ = service([first, reply(*kept)])
    result = await built.plan(invocation(raw=PROMPT))
    assert "planner_repair_changed_negative_scope" in _review(result)
