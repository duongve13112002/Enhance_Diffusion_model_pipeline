"""Decision 554: the saved demo-2 edit8 reply, replayed through the live validator.

Haiku put ``requested_edit`` on the event item ``Đổi`` of "Thay bát mì trên bàn bằng một bát phở
bò." (registered case ``edit-vn-02``). The fixture is that reply verbatim (model output about a
committed prompt, no credentials). The V21 prompt states where the flag goes; the validator is
unchanged, so the reply must still be refused and the corrected shape must pass.
"""

from __future__ import annotations

import copy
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


def test_the_saved_edit8_reply_is_refused_with_the_flag_code_at_the_event_item() -> None:
    saved = _saved()
    report = replay_saved_reply(saved, max_response_bytes=MAX_RESPONSE_BYTES)
    assert report.category == "payload_validation"
    assert report.classification is not None
    assert report.classification.codes == ("requested_edit_not_negative",)
    assert [(d.error_type, d.location, d.code) for d in report.details] == [
        (
            "planner_item_flag",
            f"requirements.{FLAGGED_EVENT_INDEX}",
            "requested_edit_not_negative",
        )
    ]
    item = json.loads(saved.response_text)["plan"]["requirements"][FLAGGED_EVENT_INDEX]
    assert item["kind"] == "event" and item["requested_edit"] is True


def test_the_flag_on_a_negative_item_for_the_swapped_out_thing_validates() -> None:
    reply = json.loads(_saved().response_text)
    items = reply["plan"]["requirements"]
    items[FLAGGED_EVENT_INDEX] = {
        "segment": 0,
        "excerpt": "bát mì",
        "kind": "negative",
        "change_kind": "object_replace",
        "requested_edit": True,
        "depends_on": [0],
    }
    report = replay_saved_reply(_with_text(reply), max_response_bytes=MAX_RESPONSE_BYTES)
    assert (report.category, report.classification, report.details) == ("valid", None, ())


def test_the_flag_moved_to_the_new_object_or_relation_item_is_still_refused() -> None:
    for index in (4, 5):
        reply = copy.deepcopy(json.loads(_saved().response_text))
        items = reply["plan"]["requirements"]
        del items[FLAGGED_EVENT_INDEX]["requested_edit"]
        items[index]["requested_edit"] = True
        report = replay_saved_reply(_with_text(reply), max_response_bytes=MAX_RESPONSE_BYTES)
        assert report.classification is not None, index
        assert report.classification.codes == ("requested_edit_not_negative",), index


def test_the_planner_text_puts_the_flag_on_the_negative_item_only() -> None:
    # The wording V21 added for this failure; the live effect on a model is not_run.
    for fragment in (
        "on its negative item only, never on an event, relation or new item",
        "('change X into Y' = flagged negative X, normal Y)",
    ):
        assert fragment in _PLANNER_SYSTEM_TEXT


@pytest.mark.parametrize("flag", [True, False])
def test_an_unflagged_event_item_is_accepted(flag: bool) -> None:
    # Omitted or false means no order; only a true flag on a non-negative item is refused.
    reply = json.loads(_saved().response_text)
    event = reply["plan"]["requirements"][FLAGGED_EVENT_INDEX]
    if flag:
        del event["requested_edit"]
    else:
        event["requested_edit"] = False
    report = replay_saved_reply(_with_text(reply), max_response_bytes=MAX_RESPONSE_BYTES)
    assert report.category == "valid"
