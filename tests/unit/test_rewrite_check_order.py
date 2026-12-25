"""``vlm.enhancement.rewrite_check_order``: which model check of a rewrite runs first.

Fail-closed invariant under test: a rewrite is accepted if and only if every applicable check
passed, in either order; a refusal always leaves the plain prompt. The order may change only which
check names the refusal and how many calls it took. That ``reader_first`` keeps every record byte of
the earlier code is pinned by ``test_untrusted_ledger_enhancement`` (its ``TODAY`` digests).
Labelled doubles for the rewrite, the judge and the reader; nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
from collections import Counter
from dataclasses import replace
from typing import Any, NamedTuple

import pytest
import yaml
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, runtime_settings_identity_payload
from image_correction.prompt_enhancement import REWRITE_STAGE, SAME_INTENT_STAGE
from tests.support.model_text import clear_reader
from tests.support.tracked_configs import tracked_configs
from tests.support.untrusted_ledger_rewrite import (
    CHECK,
    REWRITE,
    harness,
    judge_reply,
    prepared,
    untrusted_ledger,
)
from tests.unit.test_generation_enhancement import ROOT, enabled_payload
from tests.unit.test_generation_pipeline_runtime import PROMPT_TAGS, tags_plan
from tests.unit.test_prompt_enhancement_modes import enhancement_settings

ORDERS = ("reader_first", "same_intent_first")
ON = {"untrusted_ledger": "same_intent_check"}
# With no reference image, a stated image can only be one outside the roster.
READER_REFUSED = "model_text_reader_unbound"


def judge_answer(name: str) -> Any:
    """The scripted same-intent answer: a verdict, a broken reply or an outage."""

    if name == "invalid":
        return judge_reply(content="not json")
    if name == "other-binding":
        return judge_reply(binding="0" * 64)
    if name == "timeout":
        return TimeoutError()
    if name == "outage":
        return RuntimeError("labelled judge outage")
    return judge_reply(name)


def judge_reasons(name: str) -> set[str]:
    """The refusal reasons a failed same-intent check may give."""

    if name == "timeout":
        return {"same_intent_timeout", "timeout"}
    if name == "outage":
        return {"same_intent_call_failed", "enhancer_failed"}
    if name == "other-binding":
        return {"same_intent_binding_mismatch"}
    if name == "invalid":
        return {"same_intent_reply_invalid"}
    return {"same_intent_different"} if name == "different" else set()


class Cell(NamedTuple):
    """One run: the enhancer outcome and the model calls in the order they were made."""

    outcome: Any
    calls: list[str]
    enhancer: Any


async def run(
    order: str,
    *,
    trusted: bool,
    candidate: str = REWRITE,
    judge: str = "same",
    reader: str = "absent",
    check: dict[str, Any] | None = CHECK,
) -> Cell:
    built = harness(
        judge_answer(judge),
        candidate=candidate,
        enhancement=ON,
        same_intent=check,
        rewrite_check_order=order,
    )
    calls: list[str] = []
    # The reader names its only field F1. One call each: no transport retry and no re-read.
    scripted = clear_reader(unsafe_field_ids=("F1",) if reader == "present" else ())
    once = scripted.settings.model_copy(update={"max_calls": 1, "max_unbound_rereads": 0})

    def recorded(**kwargs: Any) -> Any:
        calls.append("reader")
        if reader == "outage":
            raise RuntimeError("labelled reader outage")
        assert scripted.judge is not None
        return scripted.judge(**kwargs)

    built.enhancer._model_text_reader = replace(scripted, settings=once, judge=recorded)

    class Recording(list):  # type: ignore[type-arg]
        def append(self, call: Any) -> None:
            calls.append(call["stage"])
            super().append(call)

    built.calls = Recording()
    ledger = tags_plan().ledger if trusted else untrusted_ledger()
    return Cell(await prepared(built, ledger), calls, built.enhancer)


def without_times(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: without_times(item)
            for key, item in value.items()
            if key != "timing" and not key.endswith("_seconds")
        }
    return [without_times(item) for item in value] if isinstance(value, list) else value


def read_back(cell: Cell, **changes: Any) -> bool:
    """The generator's consumer check: recompute the stored receipts, with no call."""

    lineage = cell.outcome.lineage | changes
    return bool(
        cell.enhancer.verify_model_text_reading(
            candidate=cell.outcome.enhanced_prompt,
            lineage=lineage,
            roster=tuple(lineage["model_text_roster"]),
            request_sha256=hashlib.sha256(PROMPT_TAGS.encode()).hexdigest(),
            allow_cloud=False,
            merged_writer=None,
            original=PROMPT_TAGS,
        )
    )


# --- both orders accept the same rewrites -------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("trusted", [True, False])
async def test_an_accepted_rewrite_is_the_same_record_in_both_orders(trusted: bool) -> None:
    cells = [await run(order, trusted=trusted) for order in ORDERS]
    first, second = cells
    assert first.calls == [REWRITE_STAGE, "reader", SAME_INTENT_STAGE]
    assert second.calls == [REWRITE_STAGE, SAME_INTENT_STAGE, "reader"]
    assert first.outcome.enhanced_prompt == second.outcome.enhanced_prompt == REWRITE
    assert first.outcome.generator_prompt == second.outcome.generator_prompt
    assert without_times(first.outcome.lineage) == without_times(second.outcome.lineage)
    for cell in cells:
        assert cell.outcome.lineage["verified"] is trusted
        assert read_back(cell)
        # Neither receipt may be missing or belong to something else.
        assert not read_back(cell, model_text_reading=None)
        assert not read_back(cell, same_intent=None)
        other = cell.outcome.lineage["same_intent"] | {"model_id": "another-model"}
        assert not read_back(cell, same_intent=other)


@pytest.mark.asyncio
@pytest.mark.parametrize("trusted", [True, False])
@pytest.mark.parametrize(
    ("judge", "reader", "calls"),
    [
        ("different", "absent", (2, 1)),
        ("same", "present", (1, 2)),
        ("same", "outage", (1, 2)),
        ("different", "present", (1, 1)),
        ("invalid", "outage", (1, 1)),
    ],
)
async def test_the_order_decides_how_many_checks_a_refusal_costs(
    trusted: bool, judge: str, reader: str, calls: tuple[int, int]
) -> None:
    for order, expected in zip(ORDERS, calls, strict=True):
        cell = await run(order, trusted=trusted, judge=judge, reader=reader)
        assert cell.outcome.enhanced_prompt is None
        assert cell.outcome.lineage["verified"] is False
        assert len(cell.calls) - 1 == expected, (order, cell.calls)
        # A check that was not reached left no record of a verdict.
        assert ("same_intent" in cell.outcome.lineage) is (
            SAME_INTENT_STAGE in cell.calls and judge in {"same", "different"}
        )


@pytest.mark.asyncio
async def test_an_unchanged_rewrite_keeps_the_reader_first_on_a_trusted_ledger() -> None:
    """Its consumer needs the reader's receipt, and no same-intent check runs for it."""

    for order in ORDERS:
        cell = await run(order, trusted=True, candidate=PROMPT_TAGS)
        assert cell.calls == [REWRITE_STAGE, "reader"]
        assert cell.outcome.enhanced_prompt == PROMPT_TAGS
        assert read_back(cell)
        refused = await run(order, trusted=True, candidate=PROMPT_TAGS, reader="present")
        assert refused.outcome.enhanced_prompt is None
        assert refused.outcome.lineage["reason"] == READER_REFUSED


@pytest.mark.asyncio
async def test_an_unchanged_rewrite_on_an_untrusted_ledger_is_refused_without_a_check() -> None:
    first, second = [
        await run(order, trusted=False, candidate=PROMPT_TAGS, reader="present") for order in ORDERS
    ]
    assert first.calls == [REWRITE_STAGE, "reader"] and second.calls == [REWRITE_STAGE]
    assert first.outcome.enhanced_prompt is None and second.outcome.enhanced_prompt is None
    assert second.outcome.lineage["reason"] == "untrusted_ledger_rewrite_unchanged"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "candidate", [PROMPT_TAGS.replace(",", " ,", 1), PROMPT_TAGS.upper(), f"{PROMPT_TAGS}\u0301"]
)
async def test_a_rewrite_that_differs_by_one_character_is_not_unchanged(candidate: str) -> None:
    cell = await run("same_intent_first", trusted=True, candidate=candidate, judge="different")
    assert cell.calls == [REWRITE_STAGE, SAME_INTENT_STAGE]
    assert cell.outcome.enhanced_prompt is None


@pytest.mark.asyncio
async def test_the_order_changes_nothing_where_no_same_intent_check_applies() -> None:
    """The candidate-ledger branch stays reader first; here its reply is unreadable."""

    records = []
    for order in ORDERS:
        built = harness(enhancement=ON, same_intent=None, rewrite_check_order=order)
        built.script["prompt_enhancement_ledger"] = ['{"not": "a ledger"}']
        outcome = await prepared(built, tags_plan().ledger)
        stages = [call["stage"] for call in built.calls]
        records.append((stages, without_times(outcome.lineage), outcome.enhanced_prompt))
    assert records[0] == records[1]
    assert records[0][0] == [REWRITE_STAGE, "prompt_enhancement_ledger"]
    assert records[0][2] is None


@given(
    order=st.sampled_from(ORDERS),
    trusted=st.booleans(),
    judge=st.sampled_from(["same", "different", "invalid", "other-binding", "timeout", "outage"]),
    reader=st.sampled_from(["absent", "present", "outage"]),
)
@example(order="same_intent_first", trusted=False, judge="same", reader="outage")
@example(order="same_intent_first", trusted=True, judge="outage", reader="absent")
def test_property_a_rewrite_is_accepted_only_when_every_check_passed(
    order: str, trusted: bool, judge: str, reader: str
) -> None:
    cell = asyncio.run(run(order, trusted=trusted, judge=judge, reader=reader))
    passed = judge == "same" and reader == "absent"
    assert cell.outcome.enhanced_prompt == (REWRITE if passed else None)
    counted = Counter(cell.calls)
    assert counted[REWRITE_STAGE] == 1 and max(counted.values()) == 1
    if passed:
        assert read_back(cell)
        return
    assert cell.outcome.lineage["verified"] is False
    # The reason is the one of a check that ran and failed.
    reason = cell.outcome.lineage["reason"]
    if reason in judge_reasons(judge):
        assert SAME_INTENT_STAGE in counted
    else:
        assert reader != "absent" and "reader" in counted
        if reader == "present":
            assert reason == READER_REFUSED


@pytest.mark.asyncio
async def test_two_jobs_at_once_keep_their_own_records() -> None:
    accepted, refused = await asyncio.gather(
        run("same_intent_first", trusted=True),
        run("same_intent_first", trusted=True, judge="different"),
    )
    assert accepted.outcome.enhanced_prompt == REWRITE and refused.outcome.enhanced_prompt is None
    assert accepted.outcome.lineage["verification_calls"] == 1
    assert refused.outcome.lineage["verification_calls"] == 1
    assert "model_text_reading" not in refused.outcome.lineage


@pytest.mark.asyncio
async def test_a_missing_reader_refuses_before_any_check() -> None:
    for order in ORDERS:
        built = harness(enhancement=ON, rewrite_check_order=order)
        built.enhancer._model_text_reader = None
        outcome = await prepared(built, untrusted_ledger())
        assert outcome.enhanced_prompt is None
        assert outcome.lineage["reason"] == "model_text_reader_unavailable"
        assert SAME_INTENT_STAGE not in [call["stage"] for call in built.calls]


# --- configuration ------------------------------------------------------------------------------


def full_profiles() -> list[str]:
    """Every committed file with a whole ``vlm.enhancement`` block (an overlay inherits the key)."""

    found = []
    for path in tracked_configs(ROOT):
        if ".local." in path.name:
            continue
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        vlm = document.get("vlm") if isinstance(document, dict) else None
        block = vlm.get("enhancement") if isinstance(vlm, dict) else None
        if isinstance(block, dict) and "calls_per_request" in block and "same_intent" in block:
            found.append(path.relative_to(ROOT).as_posix())
    return found


def test_every_committed_profile_declares_the_earlier_order() -> None:
    names = full_profiles()
    assert {"configs/dev.yaml", "configs/linux-h200.yaml"} < set(names)
    for name in names:
        block = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))["vlm"]["enhancement"]
        assert block["rewrite_check_order"] == "reader_first", name


def loaded(order: Any) -> RuntimeSettings:
    raw = copy.deepcopy(enabled_payload())
    raw["vlm"]["enhancement"]["rewrite_check_order"] = order
    return RuntimeSettings.model_validate(raw)


def test_the_other_order_loads_and_moves_the_identity() -> None:
    today = runtime_settings_identity_payload(loaded("reader_first"))
    changed = runtime_settings_identity_payload(loaded("same_intent_first"))
    assert "rewrite_check_order" not in today["vlm"]["enhancement"]
    assert changed["vlm"]["enhancement"].pop("rewrite_check_order") == "same_intent_first"
    assert changed == today


@pytest.mark.parametrize("bad", ["", "READER_FIRST", "same_intent", "reader_first ", True, None, 1])
def test_any_other_order_is_refused(bad: Any) -> None:
    with pytest.raises(ValidationError, match="rewrite_check_order"):
        loaded(bad)


def test_a_profile_without_the_order_is_refused() -> None:
    raw = copy.deepcopy(enabled_payload())
    del raw["vlm"]["enhancement"]["rewrite_check_order"]
    with pytest.raises(ValidationError, match=r"rewrite_check_order|declare every setting"):
        RuntimeSettings.model_validate(raw)
    block = enhancement_settings().model_dump(mode="python")
    del block["rewrite_check_order"]
    with pytest.raises(ValidationError, match=r"rewrite_check_order|declare every setting"):
        type(enhancement_settings()).model_validate(block)
