"""T-VLM-GAPS-1A part C (decision 555): the profile key of the auto-reference planning judges.

Fail-closed allowlist invariant under test: ``correction.references.judge_provider_id`` is spelled
exactly ``local`` or ``gemini`` (``claude`` is refused until a later batch); the Gemini
``reference_judge`` stage is listed exactly when it is ``gemini``; a Gemini judge needs references
mode ``auto``, an enabled window with images, the cloud policy, no generation retrieval and limits
that hold one audit call. Every ``references`` block names the key.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.call_limits import CALL_LIMIT_STORAGE_BOUND, admits, valid_limit
from image_correction.config import CorrectionReferenceSettings
from image_correction.gemini_vlm_settings import GEMINI_REFERENCE_JUDGE_STAGE
from image_correction.vlm_provider_ids import PROVIDER_IDS, ProviderIdError, profile_provider_id
from tests.support.generation_polarity import (
    EDIT_LEDGER_AUTHORITY_CAUSE,
    with_renderer_reuse_stand_in,
    with_test_authority,
)
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay
from tests.support.vlm_backend_profiles import bind_role_to_cloud
from tests.unit.test_auto_reference_config import _references
from tests.unit.test_gemini_edit_profiles import edit_raw, load, refused

ROOT = Path(__file__).resolve().parents[2]


class StrSubclass(str):
    """A ``str`` that is not exactly ``str``: the vocabulary compares exact types."""


def judge_raw(**updates: Any) -> dict[str, Any]:
    """The edit-overlay profile with the Gemini reference judge named and granted."""

    raw = edit_raw()
    window = raw["gemini_vlm"]
    window["stages"] = [*window["stages"], GEMINI_REFERENCE_JUDGE_STAGE]
    window["stage_limits"] = {**window["stage_limits"], GEMINI_REFERENCE_JUDGE_STAGE: 50}
    window["max_calls_per_job"] = 8
    raw["correction"]["references"] = _references(judge_provider_id="gemini")
    bind_role_to_cloud(raw, "reference_judge", "gemini")
    # C11 e1: an ``auto`` block that can never admit a keyword is refused at load; the judge
    # rules below are about the judge. Decision 706: under ``ledger`` the stand-in lists no
    # authority, and this profile's Gemini edit planner refuses ``vlm``, so the judge rules load
    # through the labelled renderer reuse stand-in (it bypasses C11 for this coverage only;
    # ``test_the_judge_profile_with_its_ledger_judgement_is_refused_by_name`` pins the refusals).
    with_renderer_reuse_stand_in(with_test_authority(raw))
    for path, value in updates.items():
        node = raw
        *parents, leaf = path.split("__")
        for part in parents:
            node = node[part]
        node[leaf] = value
    return raw


def test_a_gemini_judge_loads_from_the_profile() -> None:
    settings = load(judge_raw())
    assert settings.correction is not None and settings.correction.references is not None
    assert settings.correction.references.judge_provider_id == "gemini"


SPELLINGS: tuple[object, ...] = (
    "Gemini",
    "GEMINI",
    "gemini ",
    " gemini",
    "gemini\n",
    "claude-api",
    "qwen",
    "vlm-role",
    "gemini_flash_lite",
    "openai",
    "",
    None,
    1,
    True,
    ["gemini"],
)


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_judge_provider_id_refusals(spelling: object) -> None:
    block = _references(judge_provider_id=spelling)
    with pytest.raises(ValidationError, match=r"judge_provider_id|vlm_provider"):
        CorrectionReferenceSettings.model_validate(block)


def test_a_retired_spelling_is_named_and_claude_is_not_available_yet() -> None:
    with pytest.raises(ValidationError, match="vlm_provider_legacy_id"):
        CorrectionReferenceSettings.model_validate(_references(judge_provider_id="claude-api"))
    raw = judge_raw()
    raw["correction"]["references"]["judge_provider_id"] = "claude"
    raw["gemini_vlm"]["stages"].remove(GEMINI_REFERENCE_JUDGE_STAGE)
    del raw["gemini_vlm"]["stage_limits"][GEMINI_REFERENCE_JUDGE_STAGE]
    refused(raw, "judge_provider_id claude is not available yet")


def test_a_missing_judge_provider_id_is_refused() -> None:
    block = _references()
    del block["judge_provider_id"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        CorrectionReferenceSettings.model_validate(block)


def test_every_references_block_names_its_judge_provider() -> None:
    checked = 0
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if is_partial_overlay(path.relative_to(ROOT).as_posix()):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        correction = raw.get("correction") if isinstance(raw, dict) else None
        references = None if not isinstance(correction, dict) else correction.get("references")
        if not isinstance(references, dict) or "mode" not in references:
            continue
        checked += 1
        assert references.get("judge_provider_id") in {"local", "gemini"}, path
    assert checked >= 10


def test_the_off_mode_block_accepts_only_the_local_judge() -> None:
    off = _references(mode="off", knowledge=None, judge_provider_id="local")
    assert CorrectionReferenceSettings.model_validate(off).judge_provider_id == "local"
    with pytest.raises(ValidationError, match="needs references mode auto"):
        CorrectionReferenceSettings.model_validate({**off, "judge_provider_id": "gemini"})


def test_the_stage_is_listed_exactly_when_the_provider_is_gemini() -> None:
    local = judge_raw()
    local["correction"]["references"]["judge_provider_id"] = "local"
    local["vlm_role_backends"]["reference_judge"] = "local_vlm"
    refused(local, "lists reference_judge exactly when")
    unlisted = judge_raw()
    unlisted["gemini_vlm"]["stages"].remove(GEMINI_REFERENCE_JUDGE_STAGE)
    del unlisted["gemini_vlm"]["stage_limits"][GEMINI_REFERENCE_JUDGE_STAGE]
    refused(unlisted, "lists reference_judge exactly when")
    no_references = judge_raw()
    del no_references["correction"]["references"]
    refused(no_references, "requires correction.references")


@pytest.mark.parametrize(
    ("path", "value", "text"),
    [
        ("gemini_vlm__enabled", False, "enabled gemini_vlm"),
        ("policy__allow_cloud", False, "policy.allow_cloud"),
    ],
)
def test_the_gemini_judge_refuses_each_inconsistent_choice(
    path: str, value: Any, text: str
) -> None:
    refused(judge_raw(**{path: value}), text)


def test_the_gemini_judge_needs_image_transport() -> None:
    raw = judge_raw()
    raw["gemini_vlm"]["send_images"] = False
    raw["gemini_vlm"]["images"] = None
    with pytest.raises(ValidationError):
        load(raw)


@pytest.mark.parametrize(("images", "accepted"), [(1, False), (2, True), (3, True), (0, False)])
def test_the_gemini_judge_needs_room_for_the_source_and_one_reference(
    images: int, accepted: bool
) -> None:
    # A-F2: the audit call sends the source and at least one reference image in one call.
    raw = judge_raw()
    raw["gemini_vlm"]["images"]["max_images_per_call"] = images
    if images > 0:
        raw["vlm_backends"]["gemini_vlm"]["capabilities"]["max_images"] = images
    if accepted:
        assert load(raw).gemini_vlm is not None
    else:
        with pytest.raises(ValidationError, match=r"max_images_per_call|room for the source"):
            load(raw)


def test_a_one_image_window_is_named_for_the_judge_not_only_by_the_edit_stage() -> None:
    raw = judge_raw()
    raw["gemini_vlm"]["images"]["max_images_per_call"] = 1
    raw["vlm_backends"]["gemini_vlm"]["capabilities"]["max_images"] = 1
    with pytest.raises(ValidationError, match=r"max_images_per_call|room for the source"):
        load(raw)


def test_every_references_block_names_its_judge_call_limit() -> None:
    # A-F5 / decision 457: an explicit null (unlimited; the window ledger still caps) in every
    # committed block, and a missing key is refused.
    checked = 0
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if is_partial_overlay(path.relative_to(ROOT).as_posix()):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        correction = raw.get("correction") if isinstance(raw, dict) else None
        references = None if not isinstance(correction, dict) else correction.get("references")
        if not isinstance(references, dict) or "mode" not in references:
            continue
        checked += 1
        assert "judge_max_calls_per_job" in references, path
        assert references["judge_max_calls_per_job"] is None, path
    assert checked >= 10
    block = _references()
    del block["judge_max_calls_per_job"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        CorrectionReferenceSettings.model_validate(block)


@pytest.mark.parametrize("value", [0, -1, True, False, 1.5, "2", [], CALL_LIMIT_STORAGE_BOUND + 1])
def test_the_judge_call_limit_refuses_an_invalid_value(value: object) -> None:
    with pytest.raises(ValidationError, match="judge_max_calls_per_job"):
        CorrectionReferenceSettings.model_validate(_references(judge_max_calls_per_job=value))


@pytest.mark.parametrize(
    ("negation_mode", "limit", "accepted"),
    [
        ("ledger", None, True),
        ("ledger", 1, True),
        ("vlm", 2, True),
        ("vlm", None, True),
        ("vlm", 1, False),
    ],
)
def test_the_judge_call_limit_must_hold_the_calls_the_mode_needs(
    negation_mode: str, limit: int | None, accepted: bool
) -> None:
    # A non-default override: a finite per-job limit of the stage, checked against the audit call
    # and (in negation mode vlm) the negation call.
    raw = judge_only_raw(negation_mode, 20)
    raw["correction"]["references"]["judge_max_calls_per_job"] = limit
    if accepted:
        loaded = load(raw)
        assert loaded.correction is not None and loaded.correction.references is not None
        assert loaded.correction.references.judge_max_calls_per_job == limit
    else:
        with pytest.raises(ValidationError, match="judge_max_calls_per_job"):
            load(raw)


def test_a_local_judge_does_not_read_the_call_limit() -> None:
    block = _references(judge_provider_id="local", judge_max_calls_per_job=1)
    built = CorrectionReferenceSettings.model_validate(block)
    assert built.judge_max_calls_per_job == 1


@pytest.mark.parametrize(("limit", "accepted"), [(1, True), (2, True), (0, False), (None, False)])
def test_the_stage_limit_holds_one_audit_call(limit: int | None, accepted: bool) -> None:
    raw = judge_raw()
    raw["gemini_vlm"]["stage_limits"][GEMINI_REFERENCE_JUDGE_STAGE] = limit
    if accepted:
        assert load(raw).gemini_vlm is not None
    else:
        with pytest.raises(ValidationError):
            load(raw)


def test_the_per_job_cap_and_the_window_must_hold_one_audit_call() -> None:
    capped = judge_raw()
    capped["gemini_vlm"]["max_calls_per_job"] = 0
    with pytest.raises(ValidationError):
        load(capped)
    window = judge_raw()
    window["gemini_vlm"]["window"]["max_window_calls"] = 0
    with pytest.raises(ValidationError):
        load(window)


def judge_only_raw(negation_mode: str, stage_limit: int) -> dict[str, Any]:
    """dev + a Gemini window granting only ``reference_judge`` (no merged edit planner).

    The merged edit planner refuses ``negation_judgement.mode: vlm``, so this is the one shape in
    which the Gemini negation call is reachable and the stage limit must hold it as well.
    """

    base = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(base, dict)
    overlay = yaml.safe_load(
        (ROOT / "configs/overlays/gemini-edit-vlm.example.yaml").read_text(encoding="utf-8")
    )
    window = overlay["gemini_vlm"]
    window["enabled"] = True
    window["stages"] = [GEMINI_REFERENCE_JUDGE_STAGE]
    window["stage_limits"] = {GEMINI_REFERENCE_JUDGE_STAGE: stage_limit}
    window["max_calls_per_job"] = 8
    del window["edit_planner"]
    base["policy"]["allow_cloud"] = True
    base["gemini"]["approved_models"] = sorted(
        {*base["gemini"]["approved_models"], window["model"]}
    )
    base["gemini_vlm"] = window
    bind_role_to_cloud(base, "reference_judge", "gemini")
    negation = {
        "mode": negation_mode,
        "timeout_seconds": 120 if negation_mode == "vlm" else None,
    }
    base["correction"]["references"] = _references(
        judge_provider_id="gemini", negation_judgement=negation
    )
    # C11 e1: the labelled test-only authority stand-in, as in ``judge_raw``. In ``vlm`` mode the
    # composition admits for real; in ``ledger`` mode (subject: the ledger mode needs only the
    # audit call) no authority may be listed (706), so the renderer reuse stand-in loads it.
    with_test_authority(base)
    if negation_mode == "ledger":
        with_renderer_reuse_stand_in(base)
    return base


def test_the_judge_profile_with_its_ledger_judgement_is_refused_by_name() -> None:
    # Without the reuse stand-in: no listing (the shared stand-in under ``ledger``) is refused by
    # e1, and the actual merged writer identity by decision 706.
    raw = edit_raw()
    raw["correction"]["references"] = _references(judge_provider_id="gemini")
    bind_role_to_cloud(raw, "reference_judge", "gemini")
    unlisted = with_test_authority(copy.deepcopy(raw))
    assert unlisted["requirement_planner"]["language_fields"]["authority"] == []
    refused(unlisted, "can never admit a keyword")
    listed = copy.deepcopy(unlisted)
    writer = listed["vlm_backends"][listed["vlm_role_backends"]["merged_vlm"]]
    assert writer["provider"] == "gemini"
    listed["requirement_planner"]["language_fields"]["authority"] = [
        {
            "provider_id": writer["provider"],
            "model": writer["model_id"],
            "report_path": "runs/double.json",
            "report_sha256": "0" * 64,
        }
    ]
    refused(listed, EDIT_LEDGER_AUTHORITY_CAUSE)


@pytest.mark.parametrize(
    ("negation_mode", "stage_limit", "accepted"),
    [
        ("ledger", 1, True),
        ("vlm", 2, True),
        ("vlm", 1, False),
    ],
)
def test_the_stage_limit_also_holds_the_negation_call_in_mode_vlm(
    negation_mode: str, stage_limit: int, accepted: bool
) -> None:
    raw = judge_only_raw(negation_mode, stage_limit)
    if accepted:
        assert load(raw).gemini_vlm is not None
    else:
        refused(raw, "cannot hold one reference judgement|stage_limits")


# H1: the provider vocabulary of a profile value is a closed allowlist.
@given(value=st.one_of(st.text(max_size=12), st.sampled_from(PROVIDER_IDS)))
def test_property_a_profile_provider_id_is_exactly_one_of_the_registered_ids(value: str) -> None:
    if value in PROVIDER_IDS:
        assert profile_provider_id(value, field="k") == value
    else:
        with pytest.raises(ProviderIdError):
            profile_provider_id(value, field="k")


@pytest.mark.parametrize("value", [None, 1, True, b"gemini", ["gemini"], StrSubclass("gemini")])
def test_a_non_string_or_str_subclass_provider_id_is_refused(value: object) -> None:
    with pytest.raises(ProviderIdError):
        profile_provider_id(value, field="k")


# H5: a call limit is None or an int in 1..storage bound, and `admits` is monotone in the count.
@given(value=st.one_of(st.none(), st.integers(), st.booleans(), st.floats(), st.text(max_size=4)))
def test_property_valid_limit_accepts_only_none_or_a_bounded_int(value: object) -> None:
    expected = value is None or (type(value) is int and 1 <= value <= CALL_LIMIT_STORAGE_BOUND)
    assert valid_limit(value) is expected


@given(
    limit=st.one_of(st.none(), st.integers(min_value=1, max_value=50)),
    used=st.integers(min_value=0, max_value=60),
)
def test_property_admits_is_monotone_in_the_used_count(limit: int | None, used: int) -> None:
    if admits(used + 1, limit):
        assert admits(used, limit)
    if limit is None:
        assert admits(used, limit)
