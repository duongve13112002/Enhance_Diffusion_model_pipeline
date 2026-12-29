"""The audit stage's provider and capture keys (decision 555; R-261, decisions 315, 551).

Every new key has a committed value in every shipped profile, a non-default override that
reaches the settings, and a refusal test (missing or invalid). The provider ties and the finite
call limit that must hold one audit are load-time refusals, never a runtime surprise.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    AuditFailureCaptureSettings,
    ConfigurationError,
    RequirementPlannerSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.vlm_provider_ids import PROVIDER_IDS, PROVIDER_LOCAL, PROVIDER_OPENAI
from tests.support.tracked_configs import tracked_configs
from tests.support.vlm_backend_profiles import bind_role_to_cloud
from tests.unit.test_gemini_edit_profiles import composed, edit_raw

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = "./runs/audit-failure-capture"


def dev() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def planner_raw() -> dict[str, Any]:
    raw = copy.deepcopy(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))["requirement_planner"]
    )
    # Decision 1011: the planner provider is compiled from vlm_role_backends.edit_planner.
    raw["planner_provider_id"] = "local"
    return raw


def refused(payload: dict[str, Any], match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(payload)


def claude_audit(payload: dict[str, Any], *, limit: int | None = 6) -> dict[str, Any]:
    payload["policy"]["allow_cloud"] = True
    payload["claude"]["enabled"] = True
    payload["claude"]["roles"]["audit"]["enabled"] = True
    payload["claude"]["ledger"]["role_limits"]["audit"] = limit
    payload["requirement_planner"]["audit_provider_id"] = "claude"
    # The audit now places with Haiku's actual identity. Its independent placement
    # verifier fixture must use another model.
    payload["correction"]["review"]["automatic_add"]["post_edit_verification"]["verifiers"] = [
        {"provider_id": "local", "model_id": payload["verification"]["model_id"]}
    ]
    return bind_role_to_cloud(payload, "audit", "claude")


def gemini_audit(limit: int | None = 6, **block: Any) -> dict[str, Any]:
    raw = edit_raw()
    raw["requirement_planner"]["audit_provider_id"] = "gemini"
    gemini = raw["gemini_vlm"]
    gemini["stages"] = [*gemini["stages"], "audit"]
    gemini["stage_limits"]["audit"] = limit
    gemini["max_calls_per_job"] = 8
    gemini.update(block)
    return bind_role_to_cloud(raw, "audit", "gemini")


def gemini_audit_only() -> dict[str, Any]:
    raw = gemini_audit()
    base = dev()
    raw["merged_vlm"] = base["merged_vlm"]
    raw["verification"] = base["verification"]
    # The other roles use dev's local verification and merged settings; only the audit is Gemini.
    raw["vlm_role_backends"] = base["vlm_role_backends"] | {"audit": "gemini_vlm"}
    gemini = raw["gemini_vlm"]
    gemini.update(stages=["audit"], stage_limits={"audit": 6}, edit_planner=None)
    return raw


# --- committed values and overrides ---------------------------------------------------------


def test_every_shipped_profile_carries_the_local_default_and_the_capture_off() -> None:
    seen = 0
    for path in tracked_configs(ROOT):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw.get("requirement_planner") if isinstance(raw, dict) else None
        if not isinstance(block, dict) or "sqlite_driver" not in block:
            continue
        seen += 1
        assert block["audit_provider_id"] == "local", path
        assert block["audit_failure_capture"] == {
            "enabled": False,
            "directory": DIRECTORY,
            "max_bytes": 262144,
        }, path
    assert seen >= 21


def test_a_non_default_value_of_each_key_reaches_the_settings() -> None:
    raw = planner_raw()
    raw["audit_failure_capture"] = {
        "enabled": True,
        "directory": "runs/elsewhere/audit",
        "max_bytes": 5_000_000,
    }
    parsed = RequirementPlannerSettings.model_validate(raw)
    assert parsed.audit_failure_capture.enabled is True
    assert parsed.audit_failure_capture.directory == "runs/elsewhere/audit"
    assert parsed.audit_failure_capture.max_bytes == 5_000_000
    for provider in PROVIDER_IDS:
        if provider == PROVIDER_LOCAL:
            continue
        raw = planner_raw()
        raw["audit_provider_id"] = provider
        assert RequirementPlannerSettings.model_validate(raw).audit_provider_id == provider


@pytest.mark.parametrize("key", ["audit_provider_id", "audit_failure_capture"])
def test_a_missing_planner_key_is_refused_not_defaulted(key: str) -> None:
    raw = planner_raw()
    del raw[key]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        RequirementPlannerSettings.model_validate(raw)


@pytest.mark.parametrize("key", ["enabled", "directory", "max_bytes"])
def test_a_missing_capture_key_is_refused_not_defaulted(key: str) -> None:
    block = {"enabled": False, "directory": DIRECTORY, "max_bytes": 1000}
    del block[key]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        AuditFailureCaptureSettings.model_validate(block)
    raw = planner_raw()
    raw["audit_failure_capture"] = block
    with pytest.raises(ValidationError):
        RequirementPlannerSettings.model_validate(raw)


@pytest.mark.parametrize(
    "provider",
    [
        "Claude",
        "CLAUDE",
        "".join(map(chr, (0xFF43, 0xFF4C, 0xFF41, 0xFF55, 0xFF44, 0xFF45))),  # full-width
        "claude\u200b",
        "claude\x00",
        "cl" + chr(0x430) + "ude",  # Cyrillic a
        "local ",
        " local",
        "anthropic",
        "qwen",
        "google",
        "",
        None,
        1,
        ["claude"],
    ],
)
def test_the_audit_provider_spelling_is_exact(provider: Any) -> None:
    raw = planner_raw()
    raw["audit_provider_id"] = provider
    with pytest.raises(ValidationError):
        RequirementPlannerSettings.model_validate(raw)


@settings(max_examples=150)
@given(st.text(max_size=12))
@example(PROVIDER_OPENAI)
def test_property_only_current_audit_provider_ids_are_accepted_verbatim(text: str) -> None:
    raw = planner_raw()
    raw["audit_provider_id"] = text
    if text in PROVIDER_IDS:
        assert RequirementPlannerSettings.model_validate(raw).audit_provider_id == text
    else:
        with pytest.raises(ValidationError):
            RequirementPlannerSettings.model_validate(raw)


@pytest.mark.parametrize("bad", [0, -1, True, False, 1.5, "10", None, float("nan")])
def test_the_capture_size_must_be_a_positive_integer(bad: Any) -> None:
    with pytest.raises(ValidationError):
        AuditFailureCaptureSettings.model_validate(
            {"enabled": False, "directory": DIRECTORY, "max_bytes": bad}
        )


def test_the_capture_size_has_no_source_ceiling() -> None:
    parsed = AuditFailureCaptureSettings.model_validate(
        {"enabled": False, "directory": DIRECTORY, "max_bytes": 10**12}
    )
    assert parsed.max_bytes == 10**12


@pytest.mark.parametrize("bad", ["yes", 1, None, "false", 0])
def test_the_capture_switch_must_be_a_boolean(bad: Any) -> None:
    with pytest.raises(ValidationError):
        AuditFailureCaptureSettings.model_validate(
            {"enabled": bad, "directory": DIRECTORY, "max_bytes": 1000}
        )


@pytest.mark.parametrize(
    "directory",
    [
        "../outside",
        "runs/../outside",
        "/abs/runs/x",
        "C:/runs/x",
        "configs/x",
        "runs",
        ".tmp/x",
        "",
    ],
)
def test_the_capture_directory_must_be_a_runs_subdirectory(directory: str) -> None:
    with pytest.raises(ValidationError):
        AuditFailureCaptureSettings.model_validate(
            {"enabled": True, "directory": directory, "max_bytes": 1000}
        )


@pytest.mark.parametrize(
    "audit_directory",
    [
        "./runs/planner-schema-failures",
        "runs/planner-schema-failures/audit",
        "runs/Planner-Schema-Failures",
        "runs\\planner-schema-failures",
    ],
)
def test_the_audit_capture_may_not_share_the_planner_capture_directory(
    audit_directory: str,
) -> None:
    raw = planner_raw()
    assert raw["schema_failure_capture"]["directory"].endswith("planner-schema-failures")
    raw["audit_failure_capture"]["directory"] = audit_directory
    with pytest.raises(ValidationError, match="equal or nested"):
        RequirementPlannerSettings.model_validate(raw)
    # Nested the other way round is refused too.
    raw = planner_raw()
    raw["schema_failure_capture"]["directory"] = "runs/audit-failure-capture/planner"
    with pytest.raises(ValidationError, match="equal or nested"):
        RequirementPlannerSettings.model_validate(raw)


# --- the provider ties ----------------------------------------------------------------------


def test_the_claude_audit_loads_and_the_local_default_loads() -> None:
    local = RuntimeSettings.model_validate(dev()).requirement_planner
    assert local is not None and local.audit_provider_id == "local"
    parsed = RuntimeSettings.model_validate(claude_audit(dev()))
    assert parsed.requirement_planner is not None
    assert parsed.requirement_planner.audit_provider_id == "claude"


def test_the_gemini_audit_loads_on_the_gemini_example_profile() -> None:
    parsed = RuntimeSettings.model_validate(gemini_audit())
    assert parsed.requirement_planner is not None
    assert parsed.requirement_planner.audit_provider_id == "gemini"
    assert parsed.gemini_vlm is not None and "audit" in parsed.gemini_vlm.stages


def test_a_claude_role_without_the_provider_and_the_provider_without_the_role_are_refused() -> None:
    payload = claude_audit(dev())
    payload["requirement_planner"]["audit_provider_id"] = "local"
    refused(payload, "claude.roles.audit.enabled")
    payload = claude_audit(dev())
    payload["claude"]["roles"]["audit"]["enabled"] = False
    refused(payload, "claude")


def test_a_gemini_stage_and_the_gemini_provider_are_listed_together_or_refused() -> None:
    raw = gemini_audit()
    raw["requirement_planner"]["audit_provider_id"] = "local"
    refused(raw, "audit")
    raw = gemini_audit()
    raw["gemini_vlm"]["stages"] = [s for s in raw["gemini_vlm"]["stages"] if s != "audit"]
    del raw["gemini_vlm"]["stage_limits"]["audit"]
    refused(raw, "audit")


def test_two_cloud_audit_providers_cannot_be_granted_at_once() -> None:
    raw = gemini_audit()
    raw["claude"]["enabled"] = True
    raw["claude"]["roles"]["audit"]["enabled"] = True
    refused(raw, "claude.roles.audit.enabled")


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_cloud_audit_needs_the_cloud_policy(provider: str) -> None:
    payload = claude_audit(dev()) if provider == "claude" else gemini_audit()
    payload["policy"]["allow_cloud"] = False
    refused(payload, "allow_cloud")


def test_a_cloud_audit_needs_its_block_enabled() -> None:
    payload = claude_audit(dev())
    payload["claude"]["enabled"] = False
    refused(payload, "claude")
    raw = gemini_audit()
    raw["gemini_vlm"]["enabled"] = False
    refused(raw, "gemini")


# --- the finite call limit must hold one audit -----------------------------------------------


def use_full_plan(payload: dict[str, Any]) -> dict[str, Any]:
    payload["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
    payload["placement_planning"]["enabled"] = False
    payload["correction"]["review"]["automatic_count_removal"]["enabled"] = False
    payload["correction"]["review"]["automatic_add"]["enabled"] = False
    return payload


def set_placement_mode(raw: dict[str, Any], mode: str) -> None:
    automatic = raw["correction"]["review"]["automatic_add"]
    if mode == "editor_placed":
        primary = raw["correction"]["candidate_policy"]["ordered_service_ids"][0]
        automatic["placement_mode_by_route"][primary] = mode
    else:
        automatic["enabled"] = False
        if mode == "off":
            raw["placement_planning"]["enabled"] = False
        elif mode == "no_guard":
            raw["placement_semantic_guard"] = None


@pytest.mark.parametrize("provider", ["claude", "gemini"])
@pytest.mark.parametrize(
    ("mode", "calls"),
    [("boxes", 3), ("off", 2), ("no_guard", 2), ("editor_placed", 2), ("full", 1)],
)
def test_cloud_audit_role_capacity_tracks_the_configured_schedule(
    provider: str, mode: str, calls: int
) -> None:
    if provider == "claude":
        raw = claude_audit(dev())
        limits = raw["claude"]["ledger"]["role_limits"]
    else:
        raw = gemini_audit_only()
        limits = raw["gemini_vlm"]["stage_limits"]
    if mode == "full":
        use_full_plan(raw)
    elif mode != "boxes":
        set_placement_mode(raw, mode)
    limits["audit"] = calls
    RuntimeSettings.model_validate(raw)

    if mode != "full":
        limits["audit"] = calls - 1
        refused(raw, "cannot hold one audit")


@given(
    retries=st.integers(min_value=0, max_value=3), headroom=st.integers(min_value=0, max_value=4)
)
@example(retries=1, headroom=0)
@settings(max_examples=8)
def test_claude_audit_role_reserves_attempts_for_each_audit_call(
    retries: int, headroom: int
) -> None:
    raw = claude_audit(dev())
    raw["claude"]["sdk_max_retries"] = retries
    limits = raw["claude"]["ledger"]["role_limits"]
    needed = 3 * (1 + retries)
    limits["audit"] = needed + headroom
    RuntimeSettings.model_validate(raw)
    limits["audit"] = needed - 1
    refused(raw, rf"cannot hold one audit.*\({needed} attempts required\)")


def test_the_gemini_job_cap_must_hold_the_audit_beside_the_other_edit_stages() -> None:
    # Three audit calls, one planning call without repair, one verification call.
    raw = gemini_audit(max_calls_per_job=4)
    raw["merged_vlm"]["candidate_check"] = "structured_only"
    refused(raw, "cannot hold one audit")
    raw["gemini_vlm"]["max_calls_per_job"] = 5
    RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(("calls", "fits"), [(2, False), (3, True), (None, True)])
def test_the_gemini_window_limit_must_hold_an_observation_first_audit(
    calls: int | None, fits: bool
) -> None:
    raw = gemini_audit_only()
    raw["gemini_vlm"]["window"]["max_window_calls"] = calls
    if fits:
        RuntimeSettings.model_validate(raw)
    else:
        refused(raw, "window.max_window_calls cannot hold one audit")


def test_the_gemini_window_limit_holds_one_full_plan_call() -> None:
    raw = use_full_plan(gemini_audit_only())
    raw["gemini_vlm"]["window"]["max_window_calls"] = 1
    RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("limit", ["job", "window"])
@pytest.mark.parametrize(
    ("full_plan", "repair", "required"),
    [(False, 0, 7), (False, 1, 8), (True, 0, 5), (True, 1, 6)],
)
def test_gemini_audit_and_rewrite_share_load_capacity(
    limit: str, full_plan: bool, repair: int, required: int
) -> None:
    raw = gemini_audit(limit=1 if full_plan else 3, max_calls_per_job=required)
    if full_plan:
        use_full_plan(raw)
    block = raw["gemini_vlm"]
    block["window"]["max_window_calls"] = required
    block["edit_planner"]["repair_attempts"] = repair
    loaded = RuntimeSettings.model_validate(raw)
    assert loaded.gemini_vlm is not None
    assert loaded.gemini_vlm.max_calls_per_job == required
    assert loaded.gemini_vlm.window.max_window_calls == required
    if limit == "job":
        block["max_calls_per_job"] = required - 1
        field = r"max_calls_per_job"
    else:
        block["window"]["max_window_calls"] = required - 1
        field = r"window\.max_window_calls"
    refused(raw, rf"gemini_vlm\.{field} .*needs {required}, allows {required - 1}")


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("max_calls_per_day", "per-job cap cannot exceed the per-day cap"),
        ("max_calls_per_key_per_day", "per-day share cannot exceed the per-key day ceiling"),
    ],
)
def test_gemini_audit_rewrite_daily_caps_cover_the_job(field: str, message: str) -> None:
    raw = gemini_audit(max_calls_per_job=7, max_calls_per_day=7, max_calls_per_key_per_day=7)
    raw["gemini_vlm"]["stage_limits"].update(edit_planner=3, edit_verifier=1)
    RuntimeSettings.model_validate(raw)
    raw["gemini_vlm"][field] = 6
    refused(raw, message)


@pytest.mark.parametrize(("placement", "calls"), [("boxes", 14), ("off", 12)])
def test_the_gemini_audit_and_rewrite_manifest_uses_combined_demand(
    project_tmp: Path, placement: str, calls: int
) -> None:
    raw = gemini_audit(max_calls_per_job=8)
    if placement == "off":
        set_placement_mode(raw, placement)
    window = raw["gemini_vlm"]["window"]
    jobs = ("edit", "edit")
    exact = composed(
        project_tmp / "exact",
        0,
        raw=raw,
        job_modes=jobs,
        window={**window, "max_window_calls": calls},
    )
    assert exact.settings.gemini_vlm.window.max_window_calls == calls
    with pytest.raises(
        ConfigurationError, match=f"manifest needs {calls} calls, window allows {calls - 1}"
    ):
        composed(
            project_tmp / "short",
            0,
            raw=raw,
            job_modes=jobs,
            window={**window, "max_window_calls": calls - 1},
        )


def test_the_gemini_audit_needs_the_images_block() -> None:
    raw = gemini_audit()
    raw["gemini_vlm"]["send_images"] = False
    raw["gemini_vlm"]["images"] = None
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_the_cloud_audit_factories_refuse_a_profile_that_does_not_grant_the_role() -> None:
    from types import SimpleNamespace

    from image_correction.audit_provider_clients import (
        claude_audit_client_context,
        gemini_audit_context_factory,
    )
    from image_correction.claude_audit import claude_audit_context_factory

    no_block = SimpleNamespace(settings=SimpleNamespace(gemini_vlm=None, claude=None))
    with pytest.raises(ValueError, match="Gemini audit stage"):
        gemini_audit_context_factory(no_block)
    stage_missing = SimpleNamespace(
        settings=SimpleNamespace(
            gemini_vlm=SimpleNamespace(enabled=True, stages=("edit_planner",)), claude=None
        )
    )
    with pytest.raises(ValueError, match="Gemini audit stage"):
        gemini_audit_context_factory(stage_missing)
    assert claude_audit_client_context is not None
    with pytest.raises((ValueError, AttributeError, TypeError)):
        claude_audit_context_factory(  # type: ignore[call-arg]
            no_block, ledger=None, client_factory=None, secret_loader=None
        )


def test_a_planner_less_profile_cannot_name_an_audit_role() -> None:
    payload = claude_audit(dev())
    payload["requirement_planner"] = None
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)
