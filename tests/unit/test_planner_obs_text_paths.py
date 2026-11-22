"""MERGE-E2D: every E2d text path is also a T-PLANNER-OBS record.

R-262, R-261, R-263, R-259, R-028.

Invariants (the merge of the text carriers with the per-attempt planner detail):
- a text the planner meant but the prompt does not place once (several places, a translation, a
  conflicting duplicate) refuses the reply AND is recorded: its attempt carries a detail with a
  blocking ``binding_ambiguous`` / ``binding_unbound`` / ``binding_duplicate_conflict`` issue
  naming the item, or a closed ``no_detail_reason`` when nothing parsed (since ``cbebd5be`` the
  binder emits no ``text_unbound``; measured 2026-11-22, ``.tmp/c09b/measure_text_unbound.py``:
  an unbound text item ends ``needs_review`` with requirements 0 and ``unbound_text_items`` 0);
- a skipped item has no span (length and sha256 only); a bound item sits at its final span, also
  after a carrier relocation; the detail never holds prompt or excerpt text;
- ``text_unbound`` stays one value of the single closed code set, never blocking, and stored
  attempts that predate it still load;
- the three resolver wrappers keep their parents' shapes over one core.

English, Vietnamese; the merged-VLM Claude route is the labelled ``RouteDouble`` and the planner
provider a scripted double (never live evidence).
"""

# Decomposed and accented letters are the test data here, not typos.

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any, get_args

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.generation_planning import planner_evidence
from image_correction.merged_vlm_repair import REPAIR_CHANGED_TEXT
from image_correction.planner_attribution import LEDGER_CAUSE_TABLE, attribute_ledger
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    LedgerStatus,
    PlannerAttemptDetail,
    PlannerAttemptEvidence,
    PlannerAttemptOutcome,
    PlannerDetailIssue,
    PlannerIssueCode,
    RequirementPlannerPayload,
    analyse_planner_reply,
    require_attempt_evidence,
    resolve_planner_credit,
    resolve_planner_payload,
    resolve_planner_payload_traced,
)
from image_correction.requirement_planner import REPAIR_CHANGED_TEXT_CODE
from tests.support.planner_payload import require_stated_edges
from tests.unit.test_merged_vlm_repair_edit_flag import RUNNERS, Runner, route_for, run
from tests.unit.test_merged_vlm_repair_edit_flag import item as merged_item
from tests.unit.test_merged_vlm_repair_edit_flag import reply as merged_reply
from tests.unit.test_planner_attempt_detail import FIXTURES, envelope, strings_of
from tests.unit.test_planner_binding_invariants import PROVIDERS
from tests.unit.test_planner_contract_v3 import invocation, planner_service
from tests.unit.test_text_binding import NO_ENTITY, entry, ledger, reply_json, stray

# These fixtures test text paths, not entity references: a dependent item states an explicit
# empty entity list (no participant) instead of a default the builder would invent.
NO_EDGE: dict[str, Any] = {"depends_on": []}
TEXT = {"change_kind": "text", **NO_EDGE}
ABSENT = {"change_kind": "text", "requested_edit": True, **NO_EDGE}
# "OPEN" stands at two quoted places: no exact-case or quote rule can choose one.
TWICE = 'The left sign says "OPEN" and the right sign says "OPEN".'
# The longer text contains the shorter one: the shorter one's single place is the second quote.
NESTED = 'The sign says "OPEN NOW" and the old one says "OPEN".'
REMOVE_TWICE = "Remove cafe from the sign beside a cafe wall"
SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"


def reply(*items: tuple[str, str] | tuple[str, str, dict[str, Any]]) -> Any:
    """A v3 reply for segment 0 as a model authors it: every item atomic, edges stated.

    The quotes are NOT checked: several tests here send a quote the prompt does not place once
    and assert the refusal. ``coverage_complete`` is the model's claim, true.
    """

    rows: list[dict[str, Any]] = []
    for item in items:
        row: dict[str, Any] = {
            "segment": 0,
            "atomic": True,
            "kind": item[0],
            "excerpt": item[1],
            **(item[2] if len(item) == 3 else {}),
        }
        require_stated_edges(row)
        rows.append(row)
    return RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "stage": "requirement_planning",
            "coverage_complete": True,
            "requirements": rows,
        }
    )


def analysed(raw: str, *items: Any) -> Any:
    return analyse_planner_reply(envelope(raw), reply(*items))


def issue_rows(analysis: Any, code: str) -> list[Any]:
    return [row for row in analysis.detail.issues if row.code == code]


# --- the single closed code set ---------------------------------------------------------------


def test_text_unbound_is_one_non_blocking_value_of_the_single_code_set() -> None:
    assert "text_unbound" in get_args(PlannerIssueCode)
    assert "text_unbound" not in BLOCKING_PLANNER_ISSUES
    assert set(get_args(PlannerIssueCode)) >= BLOCKING_PLANNER_ISSUES
    assert PlannerDetailIssue(code="text_unbound", blocking=False, segment=0).code == "text_unbound"
    with pytest.raises(ValidationError):
        PlannerDetailIssue(code="text_unbound", blocking=True, segment=0)


def test_the_ledger_module_defines_the_code_set_once() -> None:
    source = (SRC / "requirement_ledger.py").read_text(encoding="utf-8")
    assert source.count("\nPlannerIssueCode = Literal[") == 1
    assert source.count("\nBLOCKING_PLANNER_ISSUES:") == 1


def test_stored_attempts_that_predate_the_code_still_load_and_a_new_one_round_trips() -> None:
    stored = json.loads((FIXTURES / "pre_detail_attempts.json").read_text(encoding="utf-8"))
    for record in stored["planner_attempts"]:
        assert PlannerAttemptEvidence.model_validate(record).model_dump(mode="json") == record
    analysis = analysed(TWICE, ("identity", "OPEN", TEXT))
    dumped = analysis.detail.model_dump(mode="json")
    assert PlannerAttemptDetail.model_validate(dumped).model_dump(mode="json") == dumped
    # A record written before the code existed holds codes of the old set only.
    old = analysed("A red fox", ("entity", "A red fox")).detail.model_dump(mode="json")
    assert PlannerAttemptDetail.model_validate(old).model_dump(mode="json") == old


# --- path (a): a present text with several places ---------------------------------------------


def test_an_ambiguous_text_is_an_unlocated_item_and_a_blocking_named_issue() -> None:
    analysis = analysed(TWICE, ("identity", "OPEN", TEXT))
    found = analysis.detail.items[0]
    assert found.start is None and found.end is None
    assert found.excerpt_length == 4
    assert found.excerpt_sha256 == hashlib.sha256(b"OPEN").hexdigest()
    (row,) = issue_rows(analysis, "binding_ambiguous")
    assert (row.item, row.blocking, row.start, row.end) == (0, True, None, None)
    # Since cbebd5be the binder emits no text_unbound: the refusal is the generic binding code.
    assert not issue_rows(analysis, "text_unbound")
    assert analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE


def test_the_detail_of_a_skipped_text_holds_no_prompt_or_excerpt_text() -> None:
    dumped = analysed(TWICE, ("identity", "OPEN", TEXT)).detail.model_dump(mode="json")
    texts = strings_of(dumped)
    assert not any("OPEN" in value or "sign" in value for value in texts)


def test_an_ambiguous_text_refuses_the_whole_reply_and_leaves_no_requirement() -> None:
    # Measured (.tmp/c09b/measure_text_unbound.py): the old "other requirements stay trusted and
    # the text is counted" outcome is gone; the whole reply is refused and nothing is bound.
    value = ledger(
        TWICE,
        [entry("The left sign", "entity"), entry("OPEN", "identity", "text", depends_on=NO_ENTITY)],
    )
    assert value.status is LedgerStatus.NEEDS_REVIEW
    assert value.requirements == ()
    assert value.unbound_text_items == 0
    assert [found.code for found in value.diagnostics] == ["planner_binding_ambiguous"]


def test_a_text_with_one_place_is_located_at_its_span() -> None:
    raw = 'The sign says "OPEN" above the door.'
    analysis = analysed(raw, ("identity", "OPEN", TEXT))
    found = analysis.detail.items[0]
    assert (found.start, found.end) == (raw.index("OPEN"), raw.index("OPEN") + 4)
    assert not issue_rows(analysis, "text_unbound")


def test_a_text_inside_a_longer_text_is_ambiguous_and_never_relocated() -> None:
    # Before cbebd5be the shorter text moved to its one free place (the second quote); the A2
    # binder infers nothing from containment: both occurrences count and the quote is refused.
    analysis = analysed(NESTED, ("identity", "OPEN NOW", TEXT), ("identity", "OPEN", TEXT))
    longer, shorter = analysis.detail.items
    assert (longer.start, longer.end) == (NESTED.index("OPEN NOW"), NESTED.index("OPEN NOW") + 8)
    assert (shorter.start, shorter.end) == (None, None)
    (row,) = issue_rows(analysis, "binding_ambiguous")
    assert (row.item, row.blocking) == (1, True)
    assert not issue_rows(analysis, "text_unbound")


# --- path (b): a text that does not bind ------------------------------------------------------


def test_a_translated_text_gets_both_issues_and_stays_unlocated() -> None:
    raw = 'Biển hiệu ghi "CÀ PHÊ SỮA ĐÁ"'
    analysis = analysed(raw, ("identity", "ICED MILK COFFEE", TEXT))
    codes = {row.code for row in analysis.detail.issues}
    assert {"excerpt_not_found", "binding_unbound"} <= codes
    assert analysis.detail.items[0].start is None
    assert all(row.item == 0 for row in analysis.detail.issues if row.code == "binding_unbound")
    assert all(row.blocking for row in analysis.detail.issues if row.code == "binding_unbound")


def test_a_text_that_conflicts_with_a_duplicate_is_a_blocking_conflict_with_its_item() -> None:
    raw = 'The sign says "OPEN NOW" above the door.'
    analysis = analysed(
        raw,
        ("identity", "OPEN NOW", {"change_kind": "style", **NO_EDGE}),
        ("identity", "OPEN NOW", TEXT),
    )
    codes = {row.code for row in analysis.detail.issues}
    assert "binding_duplicate_conflict" in codes
    assert not issue_rows(analysis, "text_unbound")
    assert {row.item for row in issue_rows(analysis, "binding_duplicate_conflict")} <= {0, 1}
    assert analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE


# --- path (c): an ambiguous text to remove keeps the whole ledger untrusted ---------------------


def test_an_ambiguous_text_to_remove_blocks_and_still_records_detail() -> None:
    analysis = analysed(REMOVE_TWICE, ("negative", "cafe", ABSENT))
    codes = {row.code for row in analysis.detail.issues}
    assert "binding_ambiguous" in codes
    assert "text_unbound" not in codes
    assert analysis.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    assert analysis.detail.blocking_issue_count >= 1
    assert not any(found.requested_edit for found in analysis.bound), (
        "no edit is authorised from an ambiguous text"
    )


# --- the three wrappers over one core ---------------------------------------------------------


def _wrapper_args(raw: str = TWICE) -> tuple[Any, Any]:
    return envelope(raw), reply(("identity", "OPEN", TEXT))


def test_resolve_planner_payload_keeps_its_two_tuple() -> None:
    original, payload = _wrapper_args()
    result = resolve_planner_payload(original, payload)
    assert len(result) == 2
    bound, issues = result
    assert not bound and {found.code for found in issues} >= {"binding_ambiguous"}


def test_resolve_planner_payload_traced_keeps_its_trace() -> None:
    original, payload = _wrapper_args()
    bound, issues, trace = resolve_planner_payload_traced(original, payload)
    assert (bound, issues) == resolve_planner_payload(original, payload)
    assert trace.item_spans == (None,)
    assert trace.duplicate_of == (None,)


def test_resolve_planner_credit_keeps_its_credited_spans() -> None:
    original, payload = _wrapper_args()
    bound, issues, credited = resolve_planner_credit(original, payload)
    assert (bound, issues) == resolve_planner_payload(original, payload)
    # Measured: since cbebd5be an ambiguous text credits no span (the old fold credited both
    # places); a positive credit is covered by test_ledger_fold.py.
    assert tuple(credited) == ()


# --- planner route and merged route -----------------------------------------------------------


def _plan(provider: str, raw: str, first: list[Any], second: list[Any]) -> Any:
    scripted = PROVIDERS[provider]([json.dumps(reply_json(first)), json.dumps(reply_json(second))])
    work = invocation(raw=raw, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    return asyncio.run(
        planner_service(scripted, repair=1 if provider == "claude" else 0).plan(work)
    )


def _every_attempt_is_recorded(attempts: tuple[PlannerAttemptEvidence, ...]) -> None:
    assert attempts
    for attempt in attempts:
        require_attempt_evidence(attempt)
        if attempt.outcome in (
            PlannerAttemptOutcome.SUCCEEDED,
            PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
            PlannerAttemptOutcome.DOMAIN_FAILURE,
        ):
            assert attempt.detail is not None or attempt.no_detail_reason is not None


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_planner_route_ambiguous_text_reaches_the_record_with_detail(provider: str) -> None:
    items = [
        entry("The left sign", "entity"),
        entry("OPEN", "identity", "text", depends_on=NO_ENTITY),
    ]
    result = _plan(provider, TWICE, items, items)
    attempts = result.ledger.planner_attempts
    _every_attempt_is_recorded(attempts)
    assert any(
        row.code == "binding_ambiguous" and row.item == 1 and row.blocking
        for attempt in attempts
        if attempt.detail is not None
        for row in attempt.detail.issues
    )
    assert planner_evidence(result.ledger)["attempts"]
    # Measured: the reply is refused as a whole, not counted (unbound_text_items has no emitter).
    assert result.ledger.status is LedgerStatus.NEEDS_REVIEW
    assert result.ledger.unbound_text_items == 0


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_planner_route_repair_that_changes_a_text_keeps_detail_and_attribution(
    provider: str,
) -> None:
    sign = 'The sign says "OPEN NOW" above the door.'
    head = [
        entry("The sign", "entity"),
        entry("says", "event", depends_on=NO_ENTITY),
        entry("above", "relation", depends_on=NO_ENTITY),
    ]
    # The first reply holds a translated text that cannot bind (binding_unbound refuses it); the
    # repair binds another text, so the held carrier set grows: the repair changed a text. The
    # first reply keeps nothing the repair then drops, so the text hold is the one that decides.
    first = [*head, stray("ĐANG MỞ", "identity", "text", depends_on=NO_ENTITY)]
    second = [
        *head,
        entry("OPEN NOW", "identity", "text", depends_on=NO_ENTITY),
        entry("the door", "entity"),
    ]
    result = _plan(provider, sign, first, second)
    attempts = result.ledger.planner_attempts
    _every_attempt_is_recorded(attempts)
    assert all(attempt.detail is not None for attempt in attempts)
    assert any(
        row.code == "binding_unbound"
        for row in attempts[0].detail.issues  # type: ignore[union-attr]
    )
    assert REPAIR_CHANGED_TEXT_CODE in {found.code for found in result.ledger.diagnostics}
    assert planner_evidence(result.ledger)["attempts"]
    assert REPAIR_CHANGED_TEXT_CODE in LEDGER_CAUSE_TABLE
    attribution = attribute_ledger(result.ledger, trusted=False).as_record()
    assert attribution["untrusted_reason"] == REPAIR_CHANGED_TEXT_CODE
    assert attribution["deciding_attempt"] == len(attempts) - 1


def test_planner_route_unreadable_first_reply_owes_no_detail_and_no_record_gap() -> None:
    scripted = PROVIDERS["qwen"](["not json at all", json.dumps(reply_json([]))])
    work = invocation(raw=TWICE, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    result = asyncio.run(planner_service(scripted, repair=0).plan(work))
    _every_attempt_is_recorded(result.ledger.planner_attempts)
    first = result.ledger.planner_attempts[0]
    assert first.detail is None and first.outcome not in (
        PlannerAttemptOutcome.SUCCEEDED,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
    )


MERGED_TWICE = "hat OPEN and OPEN"


@RUNNERS
def test_merged_route_ambiguous_text_reaches_the_attempts_with_detail(runner: Runner) -> None:
    text = merged_item("OPEN", "identity", change_kind="text", depends_on=NO_ENTITY)
    # The quote is repeated on purpose: the reply is not authored-checked, the ledger refuses it.
    route = route_for(runner, merged_reply(text, merged_item("hat", "entity"), authored=False))
    outcome = run(runner(route, MERGED_TWICE))
    _every_attempt_is_recorded(outcome.attempts)
    assert any(
        row.code == "binding_ambiguous" and row.item == 0 and row.start is None
        for attempt in outcome.attempts
        if attempt.detail is not None
        for row in attempt.detail.issues
    )


@RUNNERS
def test_merged_route_repair_that_changes_a_text_still_records_every_attempt(
    runner: Runner,
) -> None:
    carrier = merged_item("OPEN", "identity", change_kind="text", depends_on=NO_ENTITY)
    conflict = (
        merged_item("hat", "entity", change_kind="attribute"),
        merged_item("hat", "entity", change_kind="text"),
    )
    route = route_for(
        runner,
        merged_reply(carrier, *conflict),
        merged_reply(merged_item("OPEN", "entity"), merged_item("hat", "entity")),
    )
    outcome = run(runner(route, "hat OPEN"))
    assert outcome.failure == REPAIR_CHANGED_TEXT
    _every_attempt_is_recorded(outcome.attempts)
    assert outcome.attempts[-1].detail is not None


@RUNNERS
def test_merged_route_unreadable_first_reply_records_every_attempt(runner: Runner) -> None:
    route = route_for(runner, "not json at all", merged_reply(merged_item("hat", "entity")))
    outcome = run(runner(route, "hat"))
    _every_attempt_is_recorded(outcome.attempts)


# --- no attempt is minted outside the writers that owe detail ---------------------------------


def test_only_the_known_modules_build_planner_attempts() -> None:
    builders = set()
    for path in sorted(SRC.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "PlannerAttemptEvidence"
            ):
                builders.add(path.name)
    # Each one parses through ``analyse_planner_reply`` or states a closed reason; a new builder
    # must join this list together with its own detail test.
    assert builders == {"merged_vlm_service.py", "prompt_enhancement.py", "requirement_planner.py"}
    for name in builders:
        source = (SRC / name).read_text(encoding="utf-8")
        assert "analyse_planner_reply" in source or "no_detail_reason" in source, name


# --- property: any reply over repeated texts is recorded without error ------------------------

PROMPT = 'Sign "OPEN" above the door, a cafe sign beside another cafe sign, "OPEN" again.'
EXCERPTS = ["OPEN", "cafe", "cafe sign", "Sign", "the door", "again", "not in the prompt"]
KINDS = [
    ("entity", {}),
    ("identity", NO_EDGE),
    ("identity", TEXT),
    ("negative", ABSENT),
    ("negative", NO_EDGE),
]


@settings(
    max_examples=120,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(
    st.lists(
        st.tuples(st.sampled_from(EXCERPTS), st.sampled_from(range(len(KINDS)))),
        min_size=1,
        max_size=7,
    )
)
def test_any_reply_over_repeated_texts_yields_a_valid_bounded_detail(
    rows: list[tuple[str, int]],
) -> None:
    items = [(KINDS[k][0], excerpt, KINDS[k][1]) for excerpt, k in rows]
    try:
        payload = reply(*items)
    except ValidationError:
        return  # a shape the reply parser already refuses (for example a duplicate tag)
    analysis = analyse_planner_reply(envelope(PROMPT), payload)
    detail = analysis.detail
    assert detail.item_count == len(items)
    for found in detail.items:
        if found.start is not None and found.end is not None:
            assert 0 <= found.start < found.end <= len(PROMPT)
            assert PROMPT[found.start : found.end] == items[found.index][1]
        else:
            assert found.excerpt_length == len(items[found.index][1])
    for row in detail.issues:
        assert row.code != "text_unbound"  # no emitter since cbebd5be
        if row.code in {"binding_unbound", "binding_ambiguous"}:
            assert row.item is not None and row.blocking is True
    assert not any(
        value in strings_of(detail.model_dump(mode="json")) for value in ("OPEN", "cafe", "Sign")
    )
