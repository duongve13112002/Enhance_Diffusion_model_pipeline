"""T-E2d: binding of text carriers in the ledger and the repair holds around them.

Fail-closed invariants under test (pre-mortem ``.tmp/agy-work/pm-e2d/REVIEW.md`` items in names):

* a planner item tagged ``text`` whose excerpt cannot be bound to the prompt (translated,
  transliterated, hallucinated, NFD-versus-NFC, wrong segment) leaves a trace on the ledger,
  ``unbound_text_items``, so the text result can never read as "no text was asked" (9, 10, 12, 1);
* a text that occurs twice in its segment is not guessed: it is ``binding_ambiguous`` (8);
* a plain negative never carries a text tag (15);
* a repair may keep, but never add, move or drop, a text carrier of a readable first reply (23-25);
  an unreadable first reply gives no baseline, a recorded residual shared with R-259 (26).

The merged-VLM Claude route is the labelled ``RouteDouble`` and the planner provider a scripted
double; nothing here is live evidence. English, Vietnamese and Chinese; no keyword table.
"""

# Quote characters and decomposed letters are the test data here, not typos.
# ruff: noqa: RUF001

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
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    resolve_planner_payload,
    text_carrier_spans,
)
from image_correction.requirement_planner import REPAIR_CHANGED_TEXT_CODE
from tests.unit.test_merged_vlm_repair_edit_flag import (
    CONFLICT,
    RUNNERS,
    Runner,
    item,
    reply,
    route_for,
    run,
)
from tests.unit.test_planner_binding_invariants import PROVIDERS
from tests.unit.test_planner_contract_v3 import env, invocation, planner_service

TEXT = "text"
# (excerpt, kind, change_kind or None, extras)
Item = tuple[str, str, str | None, dict[str, Any]]


def entry(excerpt: str, kind: str, change: str | None = None, **extra: Any) -> Item:
    return (excerpt, kind, change, extra)


def body(items: list[Item], *, segment: int = 0) -> dict[str, Any]:
    requirements: list[dict[str, Any]] = []
    for excerpt, kind, change, extra in items:
        row: dict[str, Any] = {"segment": segment, "kind": kind, "excerpt": excerpt}
        if change is not None:
            row["change_kind"] = change
        requirements.append({**row, **extra})
    return {"contract_version": "3", "stage": "requirement_planning", "requirements": requirements}


def payload(items: list[Item], *, segment: int = 0) -> RequirementPlannerPayload:
    return RequirementPlannerPayload.model_validate(body(items, segment=segment))


def ledger(text: str, items: list[Item], *, segment: int = 0) -> RequirementLedger:
    # Relaxed coverage so that a handful of items per prompt yields a trusted ledger: these tests
    # are about the text items, not about word coverage.
    return ledger_from_planner_payload(
        edit_instruction=False,
        original=env(text),
        enhanced=None,
        payload=payload(items, segment=segment),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1000,
        max_uncovered_unit_fraction=0.99,
        order_verdicts=None,
    )


def codes(text: str, items: list[Item], *, segment: int = 0) -> list[str]:
    return [
        found.code
        for found in resolve_planner_payload(
            env(text), payload(items, segment=segment), max_atomic_excerpt_units=4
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
def test_pre_mortem_9_a_translated_or_invented_text_item_is_counted_as_unbound(
    prompt: str, excerpt: str
) -> None:
    items = [entry("shop", "entity"), entry(excerpt, "identity", TEXT)]
    value = ledger(prompt, [entry(prompt.split()[0], "entity"), entry(excerpt, "identity", TEXT)])
    assert value.unbound_text_items == 1
    assert "text_unbound" in codes(prompt, [entry(excerpt, "identity", TEXT)])
    assert "excerpt_not_found" in codes(prompt, [entry(excerpt, "identity", TEXT)])
    assert all(found.change_kind is not ChangeKind.TEXT for found in value.requirements)
    assert items  # the entity of the control below


def test_pre_mortem_1_an_nfd_prompt_with_an_nfc_excerpt_is_unbound_not_dropped_silently() -> None:
    prompt = unicodedata.normalize("NFD", 'Quán ghi "PHỞ BÒ"')
    excerpt = unicodedata.normalize("NFC", "PHỞ BÒ")
    assert prompt != unicodedata.normalize("NFC", prompt)
    value = ledger(prompt, [entry("Quán", "entity"), entry(excerpt, "identity", TEXT)])
    assert value.unbound_text_items == 1


def test_a_flagged_negative_text_item_that_cannot_be_bound_is_counted_too() -> None:
    value = ledger(
        'Đổi chữ "MỞ CỬA" thành "ĐÓNG CỬA"',
        [
            entry("MỞ CỬA", "negative", TEXT, requested_edit=True),
            entry("OPEN DOOR", "identity", TEXT),
            entry("ĐÓNG CỬA", "identity", TEXT),
        ],
    )
    assert value.unbound_text_items == 1


def test_an_unbound_item_that_is_not_text_is_not_counted() -> None:
    value = ledger(
        "A red cup", [entry("cup", "entity", "attribute"), entry("mug", "entity", "style")]
    )
    assert value.unbound_text_items == 0
    plain = ledger("A red cup", [entry("cup", "entity"), entry("mug", "identity")])
    assert plain.unbound_text_items == 0


def test_pre_mortem_15_a_plain_negative_never_carries_a_text_tag() -> None:
    prompt = "Một quán trà cổ điển, không có chữ viết."
    value = ledger(
        prompt, [entry("quán trà", "entity"), entry("không có chữ viết", "negative", TEXT)]
    )
    negative = next(found for found in value.requirements if found.kind is RequirementKind.NEGATIVE)
    assert negative.change_kind is None and not negative.requested_edit
    assert value.unbound_text_items == 0
    unfound = ledger(prompt, [entry("quán trà", "entity"), entry("no text", "negative", TEXT)])
    assert unfound.unbound_text_items == 0


def test_the_ledger_dump_is_unchanged_while_nothing_is_unbound() -> None:
    clean = ledger("A red cup", [entry("cup", "entity")])
    assert "unbound_text_items" not in clean.model_dump(mode="json")
    bad = ledger("A red cup", [entry("cup", "entity"), entry("COFFEE", "identity", TEXT)])
    assert bad.model_dump(mode="json")["unbound_text_items"] == 1
    assert bad.sha256 != clean.sha256


def test_pre_mortem_12_an_excerpt_is_looked_for_only_in_its_own_segment() -> None:
    prompt = 'Front of the store.\nOn the door, write "WELCOME".'
    segments = segment_prompt(env(prompt))
    assert len(segments) >= 2
    holder = next(found.index for found in segments if "WELCOME" in found.text)
    other = next(found.index for found in segments if found.index != holder)
    wrong = ledger(prompt, [entry("WELCOME", "identity", TEXT)], segment=other)
    assert wrong.unbound_text_items == 1
    assert "segment_invalid" not in codes(
        prompt, [entry("WELCOME", "identity", TEXT)], segment=holder
    )
    right = ledger(prompt, [entry("WELCOME", "identity", TEXT)], segment=holder)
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
        entry(old, "negative", TEXT, requested_edit=True),
        entry(new, "identity", TEXT),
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
            entry("OPEN", "negative", TEXT, requested_edit=True),
            entry("CLOSED", "identity", TEXT),
        ],
    )
    assert trusted(value) and value.unbound_text_items == 0
    by_text = {found.text: found for found in value.requirements}
    assert by_text["OPEN"].kind is RequirementKind.NEGATIVE and by_text["OPEN"].requested_edit
    assert (
        by_text["CLOSED"].kind is RequirementKind.IDENTITY and not by_text["CLOSED"].requested_edit
    )


def test_a_text_tag_on_another_kind_stays_bound_as_r259_binds_it() -> None:
    value = ledger("A blue sign", [entry("A blue sign", "entity", TEXT)])
    assert value.unbound_text_items == 0
    assert value.requirements[0].change_kind is ChangeKind.TEXT


# --- the carriers of a readable first reply (pre-mortems 23-26) --------------------------------

SIGN = 'The sign says "OPEN NOW" above the door.'
HEAD = [entry("The sign", "entity"), entry("says", "event"), entry("above", "relation")]
DOOR = entry("the door", "entity")
OPEN_NOW = entry("OPEN NOW", "identity", TEXT)
# Two tags for one excerpt are a blocking conflict: the first reply is readable but untrusted,
# so every provider repairs it (an uncovered word alone would not make a Qwen primary repair).
DOOR_CONFLICT = [entry("the door", "entity", "attribute"), entry("the door", "entity", "style")]


def carriers(items: list[Item]) -> frozenset[Any] | None:
    return text_carrier_spans(env(SIGN), payload(items), max_atomic_excerpt_units=4)


def test_the_carrier_spans_of_a_reply_are_its_joined_text_spans() -> None:
    spans = carriers([*HEAD, OPEN_NOW])
    assert spans is not None and len(spans) == 1
    ((segment, start, end, polarity),) = spans
    assert SIGN[start:end] == "OPEN NOW" and polarity == "present" and segment
    split = carriers([*HEAD, entry("OPEN", "identity", TEXT), entry("NOW", "identity", TEXT)])
    assert split == spans
    assert carriers(HEAD) == frozenset()
    assert text_carrier_spans(env(SIGN), None, max_atomic_excerpt_units=4) is None


def reply_json(items: list[Item]) -> dict[str, Any]:
    return {**body(items), "non_visual": []}


def planned(provider: str, first: list[Item], second: list[Item]) -> Any:
    scripted = PROVIDERS[provider]([json.dumps(reply_json(first)), json.dumps(reply_json(second))])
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
    result = planned(provider, [*HEAD, OPEN_NOW, *DOOR_CONFLICT], [*HEAD, OPEN_NOW, DOOR])
    assert trusted(result.ledger)
    assert REPAIR_CHANGED_TEXT_CODE not in diagnostic_codes(result)


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_pre_mortem_23_a_repair_cannot_add_a_text_carrier(provider: str) -> None:
    added = entry("the door", "identity", TEXT)
    result = planned(provider, [*HEAD, OPEN_NOW, *DOOR_CONFLICT], [*HEAD, OPEN_NOW, added])
    assert not trusted(result.ledger)
    assert REPAIR_CHANGED_TEXT_CODE in diagnostic_codes(result)


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_pre_mortem_23_a_repair_cannot_add_a_carrier_to_a_first_reply_without_any(
    provider: str,
) -> None:
    result = planned(provider, [*HEAD, *DOOR_CONFLICT], [*HEAD, OPEN_NOW, DOOR])
    assert not trusted(result.ledger)
    assert REPAIR_CHANGED_TEXT_CODE in diagnostic_codes(result)


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_pre_mortem_24_a_repair_cannot_move_or_widen_a_carrier(provider: str) -> None:
    narrowed = [*HEAD, entry("OPEN", "identity", TEXT), entry("NOW", "entity"), DOOR]
    moved = [
        entry("The sign", "identity", TEXT),
        *HEAD[1:],
        entry("OPEN NOW", "entity"),
        DOOR,
    ]
    for repaired in (narrowed, moved):
        result = planned(provider, [*HEAD, OPEN_NOW, *DOOR_CONFLICT], repaired)
        assert not trusted(result.ledger)
        assert diagnostic_codes(result) & {
            REPAIR_CHANGED_TEXT_CODE,
            "planner_repair_dropped_requirement",
        }


@pytest.mark.parametrize("provider", ["claude", "qwen"])
def test_pre_mortem_25_a_repair_cannot_drop_a_carrier(provider: str) -> None:
    for dropped in (entry("OPEN NOW", "identity"), entry("OPEN NOW", "identity", "style")):
        result = planned(provider, [*HEAD, OPEN_NOW, *DOOR_CONFLICT], [*HEAD, dropped, DOOR])
        assert not trusted(result.ledger)
        assert diagnostic_codes(result) & {
            REPAIR_CHANGED_TEXT_CODE,
            "planner_repair_dropped_requirement",
        }


def test_pre_mortem_26_a_repair_after_an_unreadable_first_reply_has_no_baseline() -> None:
    """Recorded residual (shared with R-259): nothing to hold the repair to, so it stands alone."""

    scripted = PROVIDERS["claude"](
        ["not json at all", json.dumps(reply_json([*HEAD, OPEN_NOW, DOOR]))]
    )
    work = invocation(raw=SIGN, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    result = asyncio.run(planner_service(scripted, repair=1).plan(work))
    assert trusted(result.ledger)
    assert any(found.text == "OPEN NOW" for found in result.ledger.requirements)


def test_the_new_repair_code_is_attributed_to_the_model() -> None:
    assert LEDGER_CAUSE_TABLE["planner_repair_changed_text"] == "model"
    assert REPAIR_CHANGED_TEXT_CODE == "planner_repair_changed_text"


# --- the same hold on the merged-VLM strict repair (both Claude arms) ---------------------------

MERGED_PROMPT = "hat OPEN"


def text_item(excerpt: str) -> dict[str, Any]:
    return item(excerpt, "identity", change_kind=TEXT)


def merged_first() -> Any:
    # A conflict on "hat" makes the first plan untrusted (so it is repaired) while "OPEN" binds.
    return reply(text_item("OPEN"), *CONFLICT)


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
        [item("OPEN", "identity"), item("hat", "entity")],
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
def test_a_merged_repair_after_an_unreadable_first_reply_stands_alone(runner: Runner) -> None:
    route = route_for(runner, "not json at all", reply(text_item("OPEN"), item("hat", "entity")))
    outcome = run(runner(route, MERGED_PROMPT))
    assert outcome.failure is None and outcome.ledger_trusted
