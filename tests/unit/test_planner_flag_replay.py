"""Decisions 554, 561 and 789: replay the saved edit8 reply beside typed variants.

Haiku put ``requested_edit`` on the event item ``Đổi`` of "Thay bát mì trên bàn bằng một bát phở
bò." (registered case ``edit-vn-02``). The fixture is that reply verbatim (model output about a
committed prompt, no credentials). V21 refused the flag on an event; V22 (decision 561) makes it
the edit-command flag of an event item. The live v4 validator needs typed scope declarations.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.planner_failure_replay import load_saved_reply, replay_saved_reply
from image_correction.requirement_planner import _PLANNER_SYSTEM_TEXT

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "planner_flag" / "edit8_reply.json"
# Protocol-bound test bound: the saved reply is 1530 bytes, far below this.
MAX_RESPONSE_BYTES = 262_144
FLAGGED_EVENT_INDEX = 3


def _saved() -> Any:
    return load_saved_reply(FIXTURE.read_bytes())


def _with_text(reply: dict[str, Any]) -> Any:
    text = json.dumps(reply, ensure_ascii=False, separators=(",", ":"))
    return dataclasses.replace(
        _saved(), response_text=text, response_sha256=hashlib.sha256(text.encode()).hexdigest()
    )


def _typed_reply() -> dict[str, Any]:
    reply: dict[str, Any] = json.loads(_saved().response_text)
    plan = reply["plan"]
    plan["coverage_complete"] = True
    for row in plan["requirements"]:
        row["atomic"] = True
        if row["kind"] not in {"entity", "global"}:
            row["negative_target"] = "none"
    plan["requirements"][FLAGGED_EVENT_INDEX]["covered_by"] = [0, 5]
    return reply


def test_the_saved_edit8_reply_requires_current_scope_declarations() -> None:
    saved = _saved()
    report = replay_saved_reply(saved, max_response_bytes=MAX_RESPONSE_BYTES)
    assert report.category == "payload_validation"
    assert report.classification is not None
    assert report.classification.codes == ("negative_target_binding",)
    item = json.loads(saved.response_text)["plan"]["requirements"][FLAGGED_EVENT_INDEX]
    assert item["kind"] == "event" and item["requested_edit"] is True
    typed = replay_saved_reply(_with_text(_typed_reply()), max_response_bytes=MAX_RESPONSE_BYTES)
    assert (typed.category, typed.classification, typed.details) == ("valid", None, ())


def test_the_flag_on_a_negative_item_for_the_swapped_out_thing_validates() -> None:
    reply = _typed_reply()
    items = reply["plan"]["requirements"]
    items[FLAGGED_EVENT_INDEX] = {
        "segment": 0,
        "excerpt": "bát mì",
        "kind": "negative",
        "change_kind": "object_replace",
        "requested_edit": True,
        "atomic": True,
        "negative_target": 0,
        "depends_on": [0],
    }
    report = replay_saved_reply(_with_text(reply), max_response_bytes=MAX_RESPONSE_BYTES)
    assert (report.category, report.classification, report.details) == ("valid", None, ())


def test_the_flag_moved_to_the_new_object_or_relation_item_is_still_refused() -> None:
    for index in (4, 5):
        reply = _typed_reply()
        items = reply["plan"]["requirements"]
        del items[FLAGGED_EVENT_INDEX]["requested_edit"]
        del items[FLAGGED_EVENT_INDEX]["covered_by"]
        items[index]["requested_edit"] = True
        report = replay_saved_reply(_with_text(reply), max_response_bytes=MAX_RESPONSE_BYTES)
        assert report.classification is not None, index
        assert report.classification.codes == ("requested_edit_not_negative",), index


def test_the_planner_text_puts_the_flag_on_the_negative_and_the_command_event() -> None:
    instructions = (
        "Flag requested_edit only on a removal/swap negative and its command event, with "
        "object_remove, object_replace or text.",
        "Omit or use false per schema for depicted actions, relations, new items, absence, "
        "preservation, exceptions and double negation.",
        "Only flagged command events give covered_by: distinct retained non-command indexes "
        "covering the command.",
        "Missing or unbound coverage means review.",
    )
    offsets = [_PLANNER_SYSTEM_TEXT.index(instruction) for instruction in instructions]
    assert offsets == sorted(offsets)


@pytest.mark.parametrize("flag", [True, False])
def test_an_unflagged_event_item_is_accepted(flag: bool) -> None:
    # Omitted or false means no order; only a true flag on a non-negative item is refused.
    reply = _typed_reply()
    event = reply["plan"]["requirements"][FLAGGED_EVENT_INDEX]
    del event["covered_by"]
    if flag:
        del event["requested_edit"]
    else:
        event["requested_edit"] = False
    report = replay_saved_reply(_with_text(reply), max_response_bytes=MAX_RESPONSE_BYTES)
    assert report.category == "valid"
