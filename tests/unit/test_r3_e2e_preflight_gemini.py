"""R3-VLMN-R3 A3: the ``route_a`` preflight check against a Gemini record (decisions 454, 456).

Every block comes from ``ConceptSelectionJobRecord.as_record()`` and is parsed by ``parse_record``
(record version 4). The profile side is the real ``GenerationConceptSelectionSettings`` of a Gemini
route A plus the ``ArmView`` of the profile's ``gemini_vlm`` window.

Invariant under test: a Gemini record passes only against the Gemini window of the profile (arm id,
window decision and window key all equal); it never rides on a Claude arm window, and a Claude or
local record never passes a Gemini profile.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.concept_selection_schema import RECORD_VERSION_4, parse_record
from image_correction.gemini_vlm_settings import GeminiVlmError
from scripts.r3_e2e import preflight_check as pf
from scripts.r3_e2e.tool_config import ToolError
from tests.unit.gemini_vlm_fixtures import MODEL
from tests.unit.route_a_doubles import selection_settings
from tests.unit.test_r3_e2e_preflight import ARM, PROFILE_SHA
from tests.unit.test_r3_e2e_preflight_route_a import (
    ABSENT,
    direct,
    good_block,
    real_record,
    route_profile,
)

GEMINI_SELECTION = selection_settings(
    label="experimental_gemini_route_a",
    provider_id="gemini",
    model_id=MODEL,
    arm_role="concept_select",
    window_key="475",
    vlm_stage=None,
)
GEMINI_ROUTE = route_profile(GEMINI_SELECTION)
WINDOW = pf.ArmView("gemini-vlm-475", "475", ARM.jobs)
PROFILE = pf.ProfileView(
    PROFILE_SHA, "local", "qwen35-2b", None, GEMINI_ROUTE, gemini_window=WINDOW
)


def gemini_block(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "label": GEMINI_SELECTION.label,
        "provider_id": "gemini",
        "model_id": MODEL,
        "arm_id": WINDOW.arm_id,
        "window_decision": WINDOW.authorizing_decision,
        "arm_role": "concept_select",
    }
    return real_record(**(values | changes)).as_record()


def test_the_real_gemini_block_is_version_4_parses_and_passes() -> None:
    block = gemini_block()

    assert block["record_version"] == RECORD_VERSION_4
    assert block["evidence_class"] == "experimental_gemini_route_a"
    assert block["route"] == "gemini_cloud" and block["qwen_2b_evidence"] is False
    assert parse_record(block) is not None
    assert direct(block, profile=PROFILE) == "pass"


@pytest.mark.parametrize(
    "changes",
    [
        {"arm_id": "other-arm"},
        {"window_decision": "999"},
        {"window_decision": "439"},
    ],
)
def test_a_record_outside_the_gemini_window_fails(changes: dict[str, Any]) -> None:
    assert direct(gemini_block(**changes), profile=PROFILE) == "window_mismatch"


def test_a_profile_without_a_gemini_window_or_with_another_one_fails() -> None:
    absent = dataclasses.replace(PROFILE, gemini_window=None)
    assert direct(gemini_block(), profile=absent) == "window_mismatch"
    other = dataclasses.replace(
        PROFILE, gemini_window=pf.ArmView("gemini-vlm-475", "476", ARM.jobs)
    )
    assert direct(gemini_block(), profile=other) == "window_mismatch"
    keyed = dataclasses.replace(
        PROFILE, route_a=dataclasses.replace(GEMINI_ROUTE, window_key="476")
    )
    assert direct(gemini_block(), profile=keyed) == "window_mismatch"


def test_a_claude_arm_window_never_stands_in_for_the_gemini_window() -> None:
    # The profile declares the Claude arm only: the Gemini record has no window to be proven in.
    arm_only = dataclasses.replace(PROFILE, arm=ARM, gemini_window=None)
    assert direct(gemini_block(), profile=arm_only) == "window_mismatch"


def test_a_claude_block_never_passes_a_gemini_profile_and_the_reverse() -> None:
    assert direct(good_block(), profile=PROFILE) != "pass"
    claude_profile = pf.ProfileView(
        PROFILE_SHA, "local", "qwen35-2b", ARM, route_profile(selection_settings())
    )
    assert direct(gemini_block(), profile=claude_profile) != "pass"
    assert direct(ABSENT, profile=PROFILE) == "route_a_block_missing"


def test_a_gemini_record_under_an_older_version_is_refused() -> None:
    block = gemini_block()
    block["record_version"] = "3"

    assert direct(block, profile=PROFILE) == "route_a_record_invalid"


# --- the window view of the profile --------------------------------------------------------------


def resolved(block: Any) -> Any:
    return SimpleNamespace(settings=SimpleNamespace(gemini_vlm=block), project_paths=object())


@pytest.mark.parametrize("block", [None, SimpleNamespace(enabled=False)])
def test_an_absent_or_disabled_block_has_no_window(block: Any) -> None:
    assert pf.gemini_window_view(resolved(block)) is None


def test_an_enabled_block_gives_its_window_and_the_pinned_manifest_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    block = SimpleNamespace(
        enabled=True, window=SimpleNamespace(arm_id="gemini-vlm-475", authorizing_decision="475")
    )
    monkeypatch.setattr(
        pf, "load_gemini_job_manifest", lambda paths, found: SimpleNamespace(jobs=ARM.jobs)
    )

    assert pf.gemini_window_view(resolved(block)) == WINDOW


def test_an_unreadable_manifest_makes_the_gate_unusable_never_a_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    block = SimpleNamespace(
        enabled=True, window=SimpleNamespace(arm_id="gemini-vlm-475", authorizing_decision="475")
    )

    def refuse(paths: Any, found: Any) -> Any:
        raise GeminiVlmError("manifest does not match its digest")

    monkeypatch.setattr(pf, "load_gemini_job_manifest", refuse)

    with pytest.raises(ToolError, match="arm_manifest_unreadable"):
        pf.gemini_window_view(resolved(block))
