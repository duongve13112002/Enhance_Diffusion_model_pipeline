"""T-LANG-MODEL-FIRST part 3: every ledger minted from a ``required`` reply carries the record.

The planner's own ledger (``test_language_fields_runtime``), the merged-on ``plan`` ledger and the
prompt-enhancement and merged-edit candidate ledgers all attach the record through
``language_fields.attach_language_record``. Replies are scripted wire text; nothing here is live
evidence of any model.
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.language_fields import attach_language_record
from image_correction.merged_vlm_service import MergedPlanningLimits
from image_correction.prompt_enhancement import (
    LedgerExtractionLimits,
    candidate_ledger_from_reply,
)
from image_correction.requirement_ledger import ExtractionMethod, LedgerStatus
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.merged_vlm_service_doubles import FAST, fast_planning, service_for, step_for
from tests.unit.merged_vlm_service_doubles import TransportDouble as Transport
from tests.unit.test_language_fields_runtime import plan as planner_plan
from tests.unit.test_language_fields_runtime import reply, settings_with
from tests.unit.test_requirement_planner import invocation

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = invocation().original_prompt


def covered_reply(**overrides: Any) -> str:
    """``reply()`` with excerpts that cover every word, so the merged binding trusts the plan."""

    body = json.loads(reply(**overrides))
    body["requirements"][0]["excerpt"] = "A red fox with"
    body["requirements"][2]["excerpt"] = "exactly two tails and"
    body["non_visual"] = []
    return json.dumps(body)


def merged_plan(**overrides: Any) -> dict[str, Any]:
    """The planner reply of ``covered_reply()`` as the ``plan`` object of a merged reply."""

    body = json.loads(covered_reply(**overrides))
    return {
        "coverage_complete": body["coverage_complete"],
        "requirements": body["requirements"],
        "non_visual": body["non_visual"],
        "source_selectors": body["source_selectors"],
    }


def run_merged(plan: dict[str, Any], *, bound: int | None, required: bool = True) -> Any:
    planning = (
        fast_planning(language_fields=True, language_fields_max_quote_characters=bound)
        if required
        else fast_planning()
    )
    transport = Transport(default=MergedVlmDouble(gold={}, plan=plan))
    service = service_for(transport, planning=planning, **FAST)
    return asyncio.run(service.run(step_for(ORIGINAL.raw_content, mode="generate", concepts=())))


def candidate(content: str, bound: int | None) -> Any:
    return candidate_ledger_from_reply(
        ORIGINAL,
        content,
        response_sha256="0" * 64,
        max_response_bytes=65_536,
        provider_id="local",
        model_id="m",
        runtime_revision=None,
        method=ExtractionMethod.LOCAL,
        language_fields_max_quote_characters=bound,
    )


# ---- the merged-on plan ledger -----------------------------------------------------------------


def test_the_merged_plan_ledger_carries_the_record_the_planner_ledger_carries() -> None:
    outcome = run_merged(merged_plan(), bound=64)
    assert outcome.ledger_trusted and outcome.ledger.status is LedgerStatus.COMPLETE
    record = outcome.ledger.language_fields
    assert record is not None and record.max_quote_characters == 64
    assert record == planner_plan(covered_reply())[0].language_fields
    assert {item.status for item in record.items} >= {"ok"}


def test_the_merged_bound_is_the_profile_value_not_a_constant() -> None:
    record = run_merged(merged_plan(), bound=2).ledger.language_fields
    assert record is not None and record.max_quote_characters == 2
    wide = run_merged(merged_plan(), bound=64).ledger.language_fields
    assert wide is not None and record != wide
    # The count quote "two" and the typed exclusion carrier's "hat" each have 3 characters.
    assert [item.item for item in record.items if item.status == "refused"] == [2, 4]
    assert not [item for item in wide.items if item.status == "refused"]


def test_a_merged_ledger_without_the_profile_flag_carries_no_record() -> None:
    # Plain v7 items (no field) under ``off`` bind as before and carry nothing.
    stripped = {
        "requirements": [
            {
                k: v
                for k, v in item.items()
                if k
                not in {
                    "polarity",
                    "negation_quote",
                    "count_basis",
                    "count_value",
                    "count_value_high",
                    "count_unit",
                    "count_quote",
                    "count_noun_quote",
                    "image_index",
                    "image_index_quote",
                    "plain_noun_phrase",
                }
            }
            for item in merged_plan()["requirements"]
        ],
        "non_visual": merged_plan()["non_visual"],
        "source_selectors": [],
        "coverage_complete": True,
    }
    off = run_merged(stripped, bound=None, required=False)
    assert off.ledger is not None and off.ledger.language_fields is None
    assert off.ledger_trusted


def test_a_merged_ledger_record_changes_the_ledger_digest_and_off_keeps_its_bytes() -> None:
    on = run_merged(merged_plan(), bound=64).ledger
    assert on.sha256 != on.model_copy(update={"language_fields": None}).sha256
    assert "language_fields" not in json.loads(
        on.model_copy(update={"language_fields": None}).model_dump_json()
    )


@pytest.mark.parametrize("bound", [0, -1, True, 1.5, "64"])
def test_merged_planning_limits_refuse_a_bad_quote_bound(bound: Any) -> None:
    with pytest.raises(ValueError, match="quote bound"):
        fast_planning(language_fields=True, language_fields_max_quote_characters=bound)


def test_merged_planning_limits_tie_the_bound_to_required() -> None:
    with pytest.raises(ValueError, match="belongs to language_fields required"):
        fast_planning(language_fields=True)
    with pytest.raises(ValueError, match="belongs to language_fields required"):
        fast_planning(language_fields_max_quote_characters=64)
    assert fast_planning().language_fields_max_quote_characters is None
    assert (
        fast_planning(
            language_fields=True, language_fields_max_quote_characters=7
        ).language_fields_max_quote_characters
        == 7
    )


def test_merged_planning_limits_read_the_profile_value() -> None:
    on = MergedPlanningLimits.from_settings(settings_with(mode="required", max_quote_characters=9))
    assert (on.language_fields, on.language_fields_max_quote_characters) == (True, 9)
    off = MergedPlanningLimits.from_settings(settings_with(mode="off"))
    assert (off.language_fields, off.language_fields_max_quote_characters) == (False, None)


# ---- the candidate ledgers (enhancer and merged edit) ------------------------------------------


def test_a_candidate_ledger_carries_the_same_record_under_required() -> None:
    ledger, reason = candidate(covered_reply(), 64)
    assert reason == "" and ledger is not None
    assert ledger.language_fields == planner_plan(covered_reply())[0].language_fields


def test_the_candidate_bound_is_the_profile_value() -> None:
    narrow, _ = candidate(covered_reply(), 2)
    wide, _ = candidate(covered_reply(), 64)
    assert narrow.language_fields.max_quote_characters == 2
    assert narrow.language_fields != wide.language_fields


def _without_language_fields(content: str) -> str:
    body = json.loads(content)
    wire_keys = {"segment", "kind", "excerpt", "atomic", "depends_on", "negative_target"}
    body["requirements"] = [
        {key: value for key, value in item.items() if key in wire_keys}
        for item in body["requirements"]
    ]
    return json.dumps(body)


def test_a_candidate_under_off_keeps_the_v14_protocol_and_refuses_a_field() -> None:
    ledger, reason = candidate(reply(), None)
    assert ledger is None and reason == "candidate_verification_invalid_json"
    ledger, reason = candidate(_without_language_fields(reply()), None)
    assert reason == "" and ledger is not None and ledger.language_fields is None


def test_a_candidate_reply_without_fields_under_required_keeps_absent_items() -> None:
    ledger, reason = candidate(_without_language_fields(reply()), 64)
    assert reason == "" and ledger is not None and ledger.language_fields is not None
    assert {item.status for item in ledger.language_fields.items} == {"absent"}


@pytest.mark.parametrize("bound", [0, -3, True, 2.5, "64"])
def test_the_candidate_limits_refuse_a_bad_quote_bound(bound: Any) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        LedgerExtractionLimits(
            max_response_bytes=65_536,
            image_reference_max_quote_characters=64,
            wire_revision="v15",
            language_fields_max_quote_characters=bound,
        )


def test_the_candidate_limits_default_to_off() -> None:
    limits = LedgerExtractionLimits(
        max_response_bytes=65_536,
        image_reference_max_quote_characters=64,
        wire_revision="v15",
    )
    assert limits.language_fields_max_quote_characters is None


def keyword_names(path: str, callee: str) -> list[set[str | None]]:
    tree = ast.parse((ROOT / path).read_text("utf-8"))
    return [
        {key.arg for key in node.keywords}
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (getattr(node.func, "id", None) == callee or getattr(node.func, "attr", None) == callee)
    ]


def test_the_enhancer_passes_the_profile_bound_and_asks_for_the_fields() -> None:
    path = "src/image_correction/prompt_enhancement.py"
    for callee in ("candidate_ledger_from_reply", "LedgerExtractionLimits"):
        calls = keyword_names(path, callee)
        assert calls and all("language_fields_max_quote_characters" in keys for keys in calls)
    source = (ROOT / path).read_text("utf-8")
    assert "language_fields=limits.language_fields_max_quote_characters is not None" in source
    assert "language_fields=False" not in source


def test_the_merged_edit_check_passes_the_profile_bound_and_asks_for_the_fields() -> None:
    path = "src/image_correction/merged_vlm_edit.py"
    calls = keyword_names(path, "candidate_ledger_from_reply")
    assert calls and all("language_fields_max_quote_characters" in keys for keys in calls)
    source = (ROOT / path).read_text("utf-8")
    assert "language_fields=limits.language_fields" in source
    assert "language_fields=False" not in source


def test_the_merged_service_attaches_through_the_shared_path() -> None:
    source = (ROOT / "src/image_correction/merged_vlm_service.py").read_text("utf-8")
    assert "attach_language_record(" in source


# ---- the shared helper -------------------------------------------------------------------------


@given(st.integers(min_value=1, max_value=200))
def test_attach_language_record_records_exactly_the_bound_it_was_given(bound: int) -> None:
    ledger = planner_plan(reply(), bound=64)[0]
    payload = ledger_payload()
    carried = attach_language_record(
        ledger.model_copy(update={"language_fields": None}),
        payload,
        ORIGINAL,
        max_quote_characters=bound,
    )
    assert carried.language_fields is not None
    assert carried.language_fields.max_quote_characters == bound


def ledger_payload() -> Any:
    from image_correction.requirement_ledger import RequirementPlannerPayload

    return RequirementPlannerPayload.model_validate(json.loads(reply()))
