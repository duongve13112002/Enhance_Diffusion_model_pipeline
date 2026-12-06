# ruff: noqa: RUF001
# Exact multilingual and confusable fixture text is intentional.
"""T-E2d: binding of text carriers in the ledger and the repair holds around them.

Fail-closed invariants under test (pre-mortem ``.tmp/agy-work/pm-e2d/REVIEW.md`` items in names):

* a planner item tagged ``text`` whose excerpt cannot be bound to the prompt (translated,
  transliterated, hallucinated, wrong segment) refuses the whole reply: ``binding_unbound``, status
  ``needs_review``, no requirement, so the text result can never read as "no text was asked"
  (9, 10, 12). Unresolved text is also counted; an NFD prompt with an NFC excerpt binds the
  same span (1, decision 631);
* a text that occurs twice in its segment is not guessed: it is ``binding_ambiguous`` (8);
* an untyped legacy negative without edit intent drops its text tag (15);
* a repair may keep, but never add, move or drop, a text carrier of a readable first reply (23-25);
  a first reply without readable declarations gives no baseline (26).

The merged-VLM Claude route is the labelled ``RouteDouble`` and the planner provider a scripted
double; nothing here is live evidence. English, Vietnamese and Chinese; no keyword table.
"""

# Quote characters and decomposed letters are the test data here, not typos.

from __future__ import annotations

import asyncio
import json
import unicodedata
from typing import Any

import pytest

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.merged_vlm_repair import REPAIR_CHANGED_TEXT
from image_correction.planner_attribution import LEDGER_CAUSE_TABLE
from image_correction.prompt_segments import segment_prompt
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptKind,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    resolve_planner_payload,
    text_carrier_spans,
)
from image_correction.requirement_planner import REPAIR_CHANGED_TEXT_CODE
from tests.support.planner_payload import (
    current_planner_reply,
    require_stated_edges,
    uncovered_segments,
)
from tests.unit.test_merged_vlm_repair_edit_flag import (
    RUNNERS,
    Runner,
    item,
    route_for,
    run,
)
from tests.unit.test_merged_vlm_repair_edit_flag import (
    reply as merged_reply,
)
from tests.unit.test_planner_binding_invariants import PROVIDERS
from tests.unit.test_planner_contract_v3 import env, invocation, planner_service

TEXT = "text"
# (excerpt, kind, change_kind or None, extras)
Item = tuple[str, str, str | None, dict[str, Any]]


def entry(excerpt: str, kind: str, change: str | None = None, **extra: Any) -> Item:
    return (excerpt, kind, change, extra)


def stray(excerpt: str, kind: str, change: str | None = None, **extra: Any) -> Item:
    """A quote that binds nothing (translated, invented, wrong segment) or two spans (repeated).

    The model's reading of it is not atomic; the ledger refuses the quote before it reads the
    declaration, so each test asserts the unbound or ambiguous outcome it was written for.
    """

    return entry(excerpt, kind, change, atomic=False, **extra)


# These fixtures test text carriers and binding, not entity references: a dependent item states
# an explicit empty entity list instead of a participant the model was never shown.
NO_ENTITY: tuple[int, ...] = ()


def body(items: list[Item], *, segment: int = 0, prompt: str | None = None) -> dict[str, Any]:
    """A current reply, or a v3 replay when the fixture declares an untyped negative.

    These tests exercise how the ledger treats a quote that does not bind (translated, invented,
    repeated), so the quotes are NOT checked here: the test asserts the bound or unbound outcome.
    Edges are checked: a dependent item states ``depends_on`` (no default). ``coverage_complete`` is
    written only when ``prompt`` is given and every segment holds an atomic item.
    """

    requirements: list[dict[str, Any]] = []
    for excerpt, kind, change, extra in items:
        row: dict[str, Any] = {"segment": segment, "atomic": True, "kind": kind, "excerpt": excerpt}
        if change is not None:
            row["change_kind"] = change
        row.update(extra)
        if "depends_on" in row:
            row["depends_on"] = list(row["depends_on"])
        require_stated_edges(row)
        requirements.append(row)
    result: dict[str, Any] = {"contract_version": "3", "stage": "requirement_planning"}
    if prompt is not None and not uncovered_segments(prompt, requirements):
        result["coverage_complete"] = True
    result["requirements"] = requirements
    if any(row["kind"] == "negative" and "negative_target" not in row for row in requirements):
        return result
    return current_planner_reply(result)


def payload(
    items: list[Item], *, segment: int = 0, prompt: str | None = None
) -> RequirementPlannerPayload:
    return RequirementPlannerPayload.model_validate(body(items, segment=segment, prompt=prompt))


def ledger(text: str, items: list[Item], *, segment: int = 0) -> RequirementLedger:
    # Relaxed coverage so that a handful of items per prompt yields a trusted ledger: these tests
    # are about the text items, not about word coverage.
    return ledger_from_planner_payload(
        edit_instruction=False,
        original=env(text),
        enhanced=None,
        payload=payload(items, segment=segment, prompt=text),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        order_verdicts=None,
    )


def codes(text: str, items: list[Item], *, segment: int = 0) -> list[str]:
    return [
        found.code
        for found in resolve_planner_payload(
            env(text), payload(items, segment=segment, prompt=text)
        )[1]
    ]


def trusted(value: RequirementLedger) -> bool:
    return (
        value.status is LedgerStatus.COMPLETE and value.coverage_verdict is CoverageVerdict.TRUSTED
    )


# --- an unbound text item leaves a trace (pre-mortems 9, 10, 1, 12) ----------------------------


@pytest.mark.parametrize(
    ("prompt", "excerpt"),
    [
        ('Biển hiệu ghi "CÀ PHÊ SỮA ĐÁ"', "ICED MILK COFFEE"),
        ('Biển hiệu ghi "CÀ PHÊ SỮA ĐÁ"', "CA PHE SUA DA"),
        ('Sign reading "EXIT"', "LỐI RA"),
        ("牌子写着“禁止吸烟”", "NO SMOKING"),
        ("牌子写着“禁止吸烟”", "JIN ZHI XI YAN"),
        ("A vintage bakery shop", "NHÀ SÁCH"),
    ],
)
def test_pre_mortem_9_a_translated_or_invented_text_item_refuses_the_reply(
    prompt: str, excerpt: str
) -> None:
    value = ledger(
        prompt,
        [
            entry(prompt.split()[0], "entity"),
            entry(excerpt, "identity", TEXT, depends_on=NO_ENTITY),
        ],
    )
    assert value.status is LedgerStatus.NEEDS_REVIEW and not trusted(value)
    assert value.requirements == ()
    assert [found.code for found in value.diagnostics] == ["planner_binding_unbound"]
    assert value.unbound_text_items == 1
    found_codes = codes(prompt, [entry(excerpt, "identity", TEXT, depends_on=NO_ENTITY)])
    assert {"excerpt_not_found", "binding_unbound", "text_unbound"} <= set(found_codes)


def test_pre_mortem_1_an_nfd_prompt_with_an_nfc_excerpt_binds_the_same_span() -> None:
    prompt = unicodedata.normalize("NFD", 'Quán ghi "PHỞ BÒ"')
    excerpt = unicodedata.normalize("NFC", "PHỞ BÒ")
    assert prompt != unicodedata.normalize("NFC", prompt)
    value = ledger(
        prompt, [entry("Quán", "entity"), entry(excerpt, "identity", TEXT, depends_on=NO_ENTITY)]
    )
    # Measured: the A2 binder compares NFC text (decision 631), so the carrier binds and is kept.
    assert trusted(value) and value.unbound_text_items == 0
    assert [found.change_kind for found in value.requirements] == [None, ChangeKind.TEXT]


def test_a_flagged_negative_text_item_that_cannot_be_bound_refuses_the_reply_too() -> None:
    value = ledger(
        'Đổi chữ "MỞ CỬA" thành "ĐÓNG CỬA"',
        [
            entry("MỞ CỬA", "negative", TEXT, requested_edit=True, depends_on=NO_ENTITY),
            stray("OPEN DOOR", "identity", TEXT, depends_on=NO_ENTITY),
            entry("ĐÓNG CỬA", "identity", TEXT, depends_on=NO_ENTITY),
        ],
    )
    assert value.status is LedgerStatus.NEEDS_REVIEW and value.requirements == ()
    assert [found.code for found in value.diagnostics] == ["planner_binding_unbound"]
    assert value.unbound_text_items == 1


def test_an_unbound_item_that_is_not_text_is_not_counted() -> None:
    value = ledger(
        "A red cup", [entry("cup", "entity", "attribute"), stray("mug", "entity", "style")]
    )
    assert value.unbound_text_items == 0
    plain = ledger(
        "A red cup", [entry("cup", "entity"), stray("mug", "identity", depends_on=NO_ENTITY)]
    )
    assert plain.unbound_text_items == 0


def test_pre_mortem_15_a_plain_negative_never_carries_a_text_tag() -> None:
    prompt = "Một quán trà cổ điển, không có chữ viết."
    value = ledger(
        prompt,
        [
            entry("quán trà", "entity"),
            entry("không có chữ viết", "negative", TEXT, depends_on=NO_ENTITY),
        ],
    )
    negative = next(found for found in value.requirements if found.kind is RequirementKind.NEGATIVE)
    assert negative.change_kind is None and not negative.requested_edit
    assert value.unbound_text_items == 0
    unfound = ledger(
        prompt,
        [entry("quán trà", "entity"), stray("no text", "negative", TEXT, depends_on=NO_ENTITY)],
    )
    assert unfound.unbound_text_items == 0


def test_the_ledger_dump_omits_a_zero_unbound_count_and_binds_a_positive_count() -> None:
    clean = ledger("A red cup", [entry("cup", "entity")])
    assert "unbound_text_items" not in clean.model_dump(mode="json")
    bad = ledger(
        "A red cup",
        [entry("cup", "entity"), stray("COFFEE", "identity", TEXT, depends_on=NO_ENTITY)],
    )
    assert bad.model_dump(mode="json")["unbound_text_items"] == 1
    assert bad.status is LedgerStatus.NEEDS_REVIEW and bad.requirements == ()
    assert bad.sha256 != clean.sha256


def test_pre_mortem_12_an_excerpt_is_looked_for_only_in_its_own_segment() -> None:
    prompt = 'Front of the store.\nOn the door, write "WELCOME".'
    segments = segment_prompt(env(prompt))
    assert len(segments) >= 2
    holder = next(found.index for found in segments if "WELCOME" in found.text)
    other = next(found.index for found in segments if found.index != holder)
    wrong = ledger(
        prompt, [entry("WELCOME", "identity", TEXT, depends_on=NO_ENTITY)], segment=other
    )
    assert wrong.status is LedgerStatus.NEEDS_REVIEW and wrong.requirements == ()
    assert "planner_binding_unbound" in {found.code for found in wrong.diagnostics}
    assert wrong.unbound_text_items == 1
    assert "segment_invalid" not in codes(
        prompt, [entry("WELCOME", "identity", TEXT, depends_on=NO_ENTITY)], segment=holder
    )
    right = ledger(
        prompt, [entry("WELCOME", "identity", TEXT, depends_on=NO_ENTITY)], segment=holder
    )
    assert right.unbound_text_items == 0


# --- a text twice in one segment is not guessed (pre-mortem 8) ---------------------------------


@pytest.mark.parametrize(
    ("prompt", "old", "new"),
    [
        (
            'Change the left sign from "STOP" to "GO", but keep the right sign as "STOP".',
            "STOP",
            "GO",
        ),
        (
            'Đổi chữ "CÀ PHÊ" trên cửa thành "TRÀ", giữ nguyên chữ "CÀ PHÊ" trên bảng hiệu.',
            "CÀ PHÊ",
            "TRÀ",
        ),
        ("把门上的“咖啡”改成“茶”，保留招牌上的“咖啡”。", "咖啡", "茶"),
    ],
)
def test_pre_mortem_8_a_text_occurring_twice_fails_closed_as_ambiguous(
    prompt: str, old: str, new: str
) -> None:
    items = [
        entry(old, "negative", TEXT, requested_edit=True, depends_on=NO_ENTITY),
        entry(new, "identity", TEXT, depends_on=NO_ENTITY),
    ]
    assert "binding_ambiguous" in codes(prompt, items)
    assert "binding_ambiguous" in BLOCKING_PLANNER_ISSUES
    value = ledger(prompt, items)
    assert not trusted(value) and value.requirements == ()
    spans = {(found.source.start, found.source.end) for found in value.requirements}
    assert len(spans) == len(value.requirements)


def test_a_text_occurring_once_binds_with_its_polarity() -> None:
    prompt = 'Change the sign from "OPEN" to "CLOSED"'
    value = ledger(
        prompt,
        [
            entry(
                "OPEN",
                "negative",
                TEXT,
                negative_target="text",
                requested_edit=True,
                depends_on=NO_ENTITY,
            ),
            entry("CLOSED", "identity", TEXT, depends_on=NO_ENTITY),
        ],
    )
    assert trusted(value) and value.unbound_text_items == 0
    by_text = {found.text: found for found in value.requirements}
    assert by_text['"OPEN"'].kind is RequirementKind.NEGATIVE and by_text['"OPEN"'].requested_edit
    assert (
        by_text["CLOSED"].kind is RequirementKind.IDENTITY and not by_text["CLOSED"].requested_edit
    )


def test_a_text_tag_on_another_kind_stays_bound_as_r259_binds_it() -> None:
    value = ledger("A blue sign", [entry("A blue sign", "entity", TEXT)])
    assert value.unbound_text_items == 0
    assert value.requirements[0].change_kind is ChangeKind.TEXT


# --- the carriers of a readable first reply (pre-mortems 23-26) --------------------------------

SIGN = 'The sign says "OPEN NOW" above the door.'
HEAD = [
    entry("The sign", "entity"),
    entry("says", "event", depends_on=NO_ENTITY),
    entry("above", "relation", depends_on=NO_ENTITY),
]
DOOR = entry("the door", "entity")
OPEN_NOW = entry("OPEN NOW", "identity", TEXT, depends_on=NO_ENTITY)
# A first reply that claims coverage_complete=false is readable but untrusted, so every provider
# repairs it. A conflict is not used for this: since cbebd5be its items stay bound obligations
# that a repair must keep (binding_duplicate_conflict), which would decide the repair hold.


def carriers(items: list[Item]) -> frozenset[Any] | None:
    return text_carrier_spans(env(SIGN), payload(items, prompt=SIGN))


def test_the_carrier_spans_of_a_reply_are_its_joined_text_spans() -> None:
    spans = carriers([*HEAD, OPEN_NOW])
    assert spans is not None and len(spans) == 1
    ((segment, start, end, polarity),) = spans
    assert SIGN[start:end] == "OPEN NOW" and polarity == "present" and segment
    split = carriers(
        [
            *HEAD,
            entry("OPEN", "identity", TEXT, depends_on=NO_ENTITY),
            entry("NOW", "identity", TEXT, depends_on=NO_ENTITY),
        ]
    )
    assert split == spans
    assert carriers(HEAD) == frozenset()
    assert text_carrier_spans(env(SIGN), None) is None


def reply_json(items: list[Item], prompt: str = SIGN, *, complete: bool = True) -> dict[str, Any]:
    """A reply; ``complete=False`` is the model's own claim that it left something uncovered."""

    result = {**body(items, prompt=prompt), "non_visual": []}
    if not complete:
        result["coverage_complete"] = False
    return result


def planned(provider: str, first: list[Item], second: list[Item]) -> Any:
    """A planner run whose first reply says coverage_complete=false, so every provider repairs."""

    scripted = PROVIDERS[provider](
        [json.dumps(reply_json(first, complete=False)), json.dumps(reply_json(second))]
    )
    work = invocation(raw=SIGN, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    # Only a Claude primary has a configured repair; a Qwen primary always repairs once.
    result = asyncio.run(
        planner_service(scripted, repair=1 if provider == "claude" else 0).plan(work)
    )
    return result


def diagnostic_codes(result: Any) -> set[str]:
    return {found.code for found in result.ledger.diagnostics}


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_a_repair_that_keeps_the_carriers_is_trusted(provider: str) -> None:
    result = planned(provider, [*HEAD, OPEN_NOW], [*HEAD, OPEN_NOW, DOOR])
    assert trusted(result.ledger)
    assert REPAIR_CHANGED_TEXT_CODE not in diagnostic_codes(result)


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_pre_mortem_23_a_repair_cannot_add_a_text_carrier(provider: str) -> None:
    added = entry("the door", "identity", TEXT, depends_on=NO_ENTITY)
    result = planned(provider, [*HEAD, OPEN_NOW], [*HEAD, OPEN_NOW, added])
    assert not trusted(result.ledger)
    assert REPAIR_CHANGED_TEXT_CODE in diagnostic_codes(result)


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_pre_mortem_23_a_repair_cannot_add_a_carrier_to_a_first_reply_without_any(
    provider: str,
) -> None:
    result = planned(provider, HEAD, [*HEAD, OPEN_NOW, DOOR])
    assert not trusted(result.ledger)
    assert REPAIR_CHANGED_TEXT_CODE in diagnostic_codes(result)


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_pre_mortem_24_a_repair_cannot_move_or_widen_a_carrier(provider: str) -> None:
    narrowed = [
        *HEAD,
        entry("OPEN", "identity", TEXT, depends_on=NO_ENTITY),
        entry("NOW", "entity"),
        DOOR,
    ]
    moved = [
        entry("The sign", "identity", TEXT, depends_on=NO_ENTITY),
        *HEAD[1:],
        entry("OPEN NOW", "entity"),
        DOOR,
    ]
    for repaired in (narrowed, moved):
        result = planned(provider, [*HEAD, OPEN_NOW], repaired)
        assert not trusted(result.ledger)
        assert diagnostic_codes(result) & {
            REPAIR_CHANGED_TEXT_CODE,
            "planner_repair_dropped_requirement",
        }


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_pre_mortem_25_a_repair_cannot_drop_a_carrier(provider: str) -> None:
    for dropped in (
        entry("OPEN NOW", "identity", depends_on=NO_ENTITY),
        entry("OPEN NOW", "identity", "style", depends_on=NO_ENTITY),
    ):
        result = planned(provider, [*HEAD, OPEN_NOW], [*HEAD, dropped, DOOR])
        assert not trusted(result.ledger)
        assert diagnostic_codes(result) & {
            REPAIR_CHANGED_TEXT_CODE,
            "planner_repair_dropped_requirement",
        }


def test_pre_mortem_26_an_unreadable_first_reply_can_recover_typed_text() -> None:

    scripted = PROVIDERS["claude"](
        ["not json at all", json.dumps(reply_json([*HEAD, OPEN_NOW, DOOR]))]
    )
    work = invocation(raw=SIGN, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    result = asyncio.run(planner_service(scripted, repair=1).plan(work))
    assert trusted(result.ledger)
    assert scripted.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.planner_attempts[-1].negative_repair_baseline == "absent"


def test_the_new_repair_code_is_attributed_to_the_model() -> None:
    assert LEDGER_CAUSE_TABLE["planner_repair_changed_text"] == "model"
    assert REPAIR_CHANGED_TEXT_CODE == "planner_repair_changed_text"


# --- the same hold on the merged-VLM strict repair (both Claude arms) ---------------------------

MERGED_PROMPT = "hat OPEN"


def reply(*items: dict[str, Any], complete: bool = True) -> Any:
    rows = current_planner_reply({"requirements": items})["requirements"]
    return merged_reply(*rows, complete=complete)


def text_item(excerpt: str) -> dict[str, Any]:
    return item(excerpt, "identity", change_kind=TEXT, depends_on=NO_ENTITY)


def merged_first() -> Any:
    # Unconfirmed coverage prompts a repair while both declared obligations stay bound.
    return reply(text_item("OPEN"), item("hat", "entity"), complete=False)


@RUNNERS
def test_a_merged_repair_that_keeps_the_carrier_is_accepted(runner: Runner) -> None:
    route = route_for(runner, merged_first(), reply(text_item("OPEN"), item("hat", "entity")))
    outcome = run(runner(route, MERGED_PROMPT))
    assert outcome.failure is None and outcome.ledger_trusted and len(route.calls) == 2


@RUNNERS
@pytest.mark.parametrize(
    "repaired",
    [
        [text_item("OPEN"), text_item("hat")],
        [item("OPEN", "identity", depends_on=NO_ENTITY), item("hat", "entity")],
        [text_item("hat"), item("OPEN", "entity")],
        [item("hat", "entity"), item("OPEN", "entity")],
    ],
    ids=["added", "tag-lost", "moved", "dropped"],
)
def test_a_merged_repair_cannot_add_move_or_drop_a_carrier(
    runner: Runner, repaired: list[dict[str, Any]]
) -> None:
    route = route_for(runner, merged_first(), reply(*repaired))
    outcome = run(runner(route, MERGED_PROMPT))
    assert outcome.failure == REPAIR_CHANGED_TEXT and not outcome.ledger_trusted
    assert outcome.reply is None and len(route.calls) == 2


@RUNNERS
def test_an_unreadable_first_merged_reply_can_recover_typed_text(runner: Runner) -> None:
    route = route_for(runner, "not json at all", reply(text_item("OPEN"), item("hat", "entity")))
    outcome = run(runner(route, MERGED_PROMPT))
    assert outcome.failure is None and outcome.ledger_trusted and len(route.calls) == 2
    assert outcome.attempts[-1].negative_repair_baseline == "absent"
