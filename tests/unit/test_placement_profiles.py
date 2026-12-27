"""C2 configuration: each profile's ``placement_planning`` block and what reaches the limits."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import (
    ConfigurationError,
    PlacementPlanningSettings,
    RuntimeSettings,
    load_runtime_settings,
    placement_host_contact_base_fraction,
    placement_host_contact_fraction,
    runtime_settings_identity_payload,
    runtime_settings_profile_payload,
)
from image_correction.observation_audit import placement_groups
from image_correction.requirement_runtime import placement_limits_from_settings
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_non_runtime
from tests.unit.test_missing_object_placement import (
    CORRECTION_PROFILE,
    EXAMPLE_PROFILE,
    LIMITS,
    MISSING,
    ROOT,
    SAT,
    _example_payload,
    _raw,
    _write_profile,
    add,
    approved,
    make_ledger,
    verdicts,
)

SETTING_OVERRIDES = (
    ("enabled", False),
    ("min_box_area_fraction", 0.01),
    ("max_box_area_fraction", 0.4),
    ("max_occlusion_fraction", 0.1),
    ("min_host_contact_fraction", 0.5),
    ("host_match_min_iou", 0.75),
    ("host_contact_base_fraction", 0.25),
    ("max_adjacency_gap_fraction", 0.1),
    ("max_instance_scale_ratio", 2.0),
    ("max_schema_repairs", 0),
    ("request_timeout_seconds", 45.0),
    ("max_placement_context_bytes", 8192),
)


def test_profiles_declare_placement_and_dev_enables_it_conservatively() -> None:
    # Schema/profile validation is independent of machine-specific interpreter paths.
    # Managed-runtime environment resolution remains a canonical-checkout check.
    profiles = ("configs/dev.yaml", EXAMPLE_PROFILE, CORRECTION_PROFILE, "configs/linux-h200.yaml")
    loaded = {}
    for path in profiles:
        raw = _raw(path)
        assert raw["policy"]["placement_approval"] == "review_required"
        settings = RuntimeSettings.model_validate(raw)
        loaded[path] = settings
        assert settings.placement_planning is not None and settings.placement_planning.enabled
        # Placement edits still need trusted approval; the examples keep review.
        assert settings.policy.placement_approval == "review_required"
        serialized = runtime_settings_profile_payload(settings)
        assert serialized["placement_planning"] == raw["placement_planning"]
        assert (
            RuntimeSettings.model_validate(serialized).placement_planning
            == settings.placement_planning
        )
    dev = loaded["configs/dev.yaml"]
    assert dev.placement_planning is not None
    assert dev.placement_planning.model_dump() == {
        "enabled": True,
        "max_placements_per_audit": 1,
        "max_placement_context_bytes": 4096,
        "min_box_area_fraction": 0.002,
        "max_box_area_fraction": 0.25,
        "max_occlusion_fraction": 0.2,
        "min_host_contact_fraction": 0.2,
        "host_contact_base_fraction": 1.0,
        "host_match_min_iou": 0.9,
        "max_adjacency_gap_fraction": 0.05,
        "max_instance_scale_ratio": 3.0,
        "max_schema_repairs": 1,
        "request_timeout_seconds": 90.0,
    }
    # approved_scope is enabled only after the PM's live grounding check (decision 124b).
    assert dev.policy.placement_approval == "review_required"
    production = loaded["configs/linux-h200.yaml"]
    assert production.placement_planning == loaded[CORRECTION_PROFILE].placement_planning
    assert production.placement_planning is not None
    assert production.placement_planning.request_timeout_seconds == 60.0
    assert production.correction is not None and production.vision is not None
    assert 2 * production.placement_planning.request_timeout_seconds <= (
        production.correction.service.planning_timeout_seconds
    )
    assert production.placement_planning.request_timeout_seconds <= (
        production.vision.request_timeout_seconds
    )
    too_slow = _raw("configs/linux-h200.yaml")
    too_slow["placement_planning"]["request_timeout_seconds"] = 121.0
    with pytest.raises(ValueError, match="vision request timeout"):
        RuntimeSettings.model_validate(too_slow)
    for field, value in SETTING_OVERRIDES:
        override = _raw("configs/linux-h200.yaml")
        assert override["placement_planning"][field] != value
        # These overrides are independent of automatic ADD, whose cross-checks have
        # their own tests (test_automatic_add_config).
        override["correction"]["review"].pop("automatic_add")
        override["placement_planning"][field] = value
        settings = RuntimeSettings.model_validate(override)
        assert settings.placement_planning is not None
        assert getattr(settings.placement_planning, field) == value
        limits = placement_limits_from_settings(settings.placement_planning)
        if field == "enabled":
            assert limits is None
        else:
            assert limits is not None and getattr(limits, field) == value
    multiple_groups = _raw("configs/linux-h200.yaml")
    # Decision 282b: the setting stays one kind; the automatic planner has no kind count
    # (test_fix282_multi_kind).
    multiple_groups["placement_planning"]["max_placements_per_audit"] = 2
    with pytest.raises(ValueError, match="is not implemented"):
        RuntimeSettings.model_validate(multiple_groups)


def test_the_placement_worst_case_must_stay_strictly_below_the_planning_stage() -> None:
    # R3-CI-FIX11: the runtime admits a placement call only while ``elapsed + worst case`` stays
    # within the stage budget (audit_service ``_place_missing_objects``), so a worst case equal
    # to the stage deadline can never be admitted after any time has passed. Validation refuses
    # that edge instead of accepting a profile whose placement calls always end as
    # ``placement_deadline_exceeded``.
    # The dev profile is used: linux-h200 reaches the planner-deadline floor of the planning
    # stage before this edge.
    raw = _raw("configs/dev.yaml")
    placement = raw["placement_planning"]
    worst_case = (
        placement["max_placements_per_audit"]
        * (1 + placement["max_schema_repairs"])
        * placement["request_timeout_seconds"]
    )
    assert raw["correction"]["service"]["planning_timeout_seconds"] > worst_case  # the profile
    raw["correction"]["service"]["planning_timeout_seconds"] = worst_case + 1.0
    below = RuntimeSettings.model_validate(raw)  # one step below the edge: accepted
    assert below.correction is not None
    assert below.correction.service.planning_timeout_seconds == worst_case + 1.0

    raw["correction"]["service"]["planning_timeout_seconds"] = worst_case
    with pytest.raises(ValueError, match="must stay below the correction planning stage deadline"):
        RuntimeSettings.model_validate(raw)  # exactly at the edge: refused

    raw["correction"]["service"]["planning_timeout_seconds"] = worst_case - 1.0
    with pytest.raises(ValueError, match="must stay below the correction planning stage deadline"):
        RuntimeSettings.model_validate(raw)  # beyond the edge: still refused


# Tool documents name their own schema (a runtime profile declares none): the live-run
# preflight profiles (R3-GPU-PREFLIGHT, ``extra=forbid``) are not runtime profiles.
TOOL_SCHEMAS = frozenset({"gpu-preflight-profile/1"})


def test_every_correction_profile_declares_the_placement_key() -> None:
    profiles = [
        path
        for path in sorted(tracked_configs(ROOT, "*.yaml"))
        # configs/overlays/ holds key fragments to apply to a profile, not profiles.
        if path.parent.name not in {"evaluation", "hosts", "overlays"}
        and not path.name.endswith(".local.yaml")
        and not is_non_runtime(path.as_posix())
    ]
    checked = 0
    for path in profiles:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw.get("schema") in TOOL_SCHEMAS:
            continue
        if raw.get("service_profile") in {None, "correction"}:
            assert "placement_planning" in raw, path.name
            checked += 1
        # No tracked profile approves placement edits before the live grounding check.
        assert (raw.get("policy") or {}).get("placement_approval") != "approved_scope", path.name
    assert checked >= 20


@pytest.mark.parametrize("profile", ["configs/dev.yaml", CORRECTION_PROFILE])
def test_omitting_the_placement_key_fails_at_load(tmp_path: Path, profile: str) -> None:
    payload = _raw(profile)
    del payload["placement_planning"]
    relative = _write_profile(tmp_path, "configs/placement-copy.yaml", payload)
    with pytest.raises(ConfigurationError, match="placement_planning explicitly"):
        load_runtime_settings(relative, tmp_path)


def test_placement_worst_case_must_fit_the_planning_stage_deadline() -> None:
    payload = _example_payload(CORRECTION_PROFILE)
    service = payload["correction"]["service"]
    placement = payload["placement_planning"]
    assert service["planning_timeout_seconds"] == 240.0
    # 1 object x (1 call + 1 repair) x 60 s = 120 s of the 240 s stage budget.
    assert (placement["max_placements_per_audit"], placement["request_timeout_seconds"]) == (
        1,
        60.0,
    )
    assert RuntimeSettings.model_validate(payload).placement_planning is not None
    # The widest call the vision timeout allows (120 s) needs 1 x 2 x 120 = 240 s. R3-CI-FIX11:
    # the bound is strict (the runtime never admits a worst case equal to the remaining budget),
    # so the 240 s stage is refused and one second more is accepted.
    widest = copy.deepcopy(payload)
    widest["placement_planning"]["request_timeout_seconds"] = 120.0
    with pytest.raises(ValueError, match="must stay below the correction planning stage deadline"):
        RuntimeSettings.model_validate(widest)
    widest["correction"]["service"]["planning_timeout_seconds"] = 241.0
    assert RuntimeSettings.model_validate(widest).placement_planning is not None
    tighter = copy.deepcopy(widest)
    tighter["correction"]["service"]["planning_timeout_seconds"] = 239.0
    with pytest.raises(ValueError, match="planning stage deadline"):
        RuntimeSettings.model_validate(tighter)
    # Without a repair the same call needs only 120 s: the bound counts repairs, and the
    # stage still honours the planner deadline (180 s) that is its own lower bound.
    no_repair = copy.deepcopy(tighter)
    no_repair["placement_planning"]["max_schema_repairs"] = 0
    assert RuntimeSettings.model_validate(no_repair).placement_planning is not None


@pytest.mark.parametrize("value", [2, 3, 8, 9, 100])
@pytest.mark.parametrize("profile", [EXAMPLE_PROFILE, CORRECTION_PROFILE])
def test_one_object_kind_per_human_attestation_is_a_load_rule(profile: str, value: int) -> None:
    """One human F4 reply attests one total, so a larger value fails at load, by name.

    The field accepts any integer of at least 1; the profile rule states the capability gap
    (decision 315: not hidden behind a schema clamp, so 9 and 100 are refused by the same
    rule). The automatic planner places every kind without this setting (decision 282b).
    """
    payload = _example_payload(profile)
    assert payload["placement_planning"]["max_placements_per_audit"] == 1
    payload["placement_planning"]["max_placements_per_audit"] = value
    with pytest.raises(ValueError, match=rf"max_placements_per_audit {value} is not implemented"):
        RuntimeSettings.model_validate(payload)
    payload["placement_planning"]["max_placements_per_audit"] = 0
    with pytest.raises(ValueError, match="greater than or equal to 1"):
        RuntimeSettings.model_validate(payload)
    payload["placement_planning"]["max_placements_per_audit"] = 1
    settings = RuntimeSettings.model_validate(payload)
    assert settings.placement_planning is not None
    limits = placement_limits_from_settings(settings.placement_planning)
    assert limits is not None and limits.max_placements_per_audit == 1


def test_every_tracked_profile_declares_one_placement_object_kind() -> None:
    checked = 0
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if path.name.endswith(".local.yaml"):
            continue
        block = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("placement_planning")
        if isinstance(block, dict):
            assert block["max_placements_per_audit"] == 1, path.name
            checked += 1
    assert checked >= 3


@pytest.mark.parametrize("field,value", SETTING_OVERRIDES)
def test_each_placement_setting_is_overridable_and_reaches_the_limits(
    field: str, value: object
) -> None:
    payload = _example_payload()
    assert payload["placement_planning"][field] != value
    payload["placement_planning"][field] = value
    settings = RuntimeSettings.model_validate(payload)
    assert settings.placement_planning is not None
    assert getattr(settings.placement_planning, field) == value
    limits = placement_limits_from_settings(settings.placement_planning)
    if field == "enabled":
        assert limits is None
    else:
        assert limits is not None and getattr(limits, field) == value


@pytest.mark.parametrize(
    "change,message",
    [
        ({"min_box_area_fraction": 0.3}, "minimum box area"),
        ({"max_schema_repairs": 2}, "less than or equal"),
        ({"max_placements_per_audit": 2}, "is not implemented"),
        ({"max_placements_per_audit": 9}, "is not implemented"),
        ({"max_placements_per_audit": 0}, "greater than or equal to 1"),
        ({"max_placement_context_bytes": 255}, "greater than or equal to 256"),
        ({"request_timeout_seconds": 121.0}, "vision request timeout"),
        ({"max_occlusion_fraction": "0.3"}, "valid number"),
        ({"host_match_min_iou": 0.0}, "greater than 0"),
        ({"host_match_min_iou": 1.5}, "less than or equal to 1"),
        ({"host_contact_base_fraction": 0.0}, "greater than 0"),
        ({"host_contact_base_fraction": 1.5}, "less than or equal to 1"),
        ({"host_contact_base_fraction": True}, "valid number"),
        ({"host_contact_base_fraction": "0.25"}, "valid number"),
    ],
)
def test_invalid_placement_settings_fail_validation(
    change: dict[str, object], message: str
) -> None:
    payload = _example_payload()
    payload["placement_planning"].update(change)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


def test_placement_profile_must_be_explicit_and_needs_the_observation_audit() -> None:
    payload = _example_payload()
    missing = copy.deepcopy(payload)
    del missing["placement_planning"]["max_occlusion_fraction"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(missing)
    no_iou = copy.deepcopy(payload)
    del no_iou["placement_planning"]["host_match_min_iou"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(no_iou)
    no_base = copy.deepcopy(payload)
    del no_base["placement_planning"]["host_contact_base_fraction"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(no_base)
    legacy = copy.deepcopy(payload)
    legacy["requirement_planner"]["audit_protocol"] = "full_audit_plan_v06"
    with pytest.raises(ValueError, match="observation-first"):
        RuntimeSettings.model_validate(legacy)


def test_null_placement_block_keeps_older_profile_dumps_unchanged() -> None:
    payload = _example_payload()
    payload["placement_planning"] = None
    settings = RuntimeSettings.model_validate(payload)
    assert settings.placement_planning is None
    assert "placement_planning" not in settings.model_dump(mode="python")
    assert placement_limits_from_settings(settings.placement_planning) is None
    # The profile serializer, unlike the hash dump, keeps the declaration.
    assert runtime_settings_profile_payload(settings)["placement_planning"] is None


def _round_trip_profiles() -> list[str]:
    profiles = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        # configs/overlays/ holds key fragments to apply to a profile, not profiles.
        if (
            path.parent.name in {"evaluation", "hosts", "overlays"}
            or path.name.endswith(".local.yaml")
            or is_non_runtime(path.as_posix())
        ):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw.get("schema") in TOOL_SCHEMAS:
            continue
        # The registered non-composable SGLang example does not load at all.
        if raw.get("service_profile") in {None, "correction"} and "sglang-qwen-image" not in (
            path.name
        ):
            profiles.append(path.relative_to(ROOT).as_posix())
    return profiles


@pytest.mark.parametrize("profile", _round_trip_profiles())
def test_profile_payload_round_trips_through_the_loader(tmp_path: Path, profile: str) -> None:
    # Sol S3: a dumped disabled profile omitted the required key and could not reload.
    from image_correction.r1_cli_manifests import runtime_settings_sha256

    original = load_runtime_settings(profile, ROOT)
    payload = runtime_settings_profile_payload(original.settings)
    assert "placement_planning" in payload
    relative = _write_profile(tmp_path, "configs/round-trip.yaml", payload)
    reloaded = load_runtime_settings(relative, tmp_path)
    assert reloaded.settings == original.settings
    # The settings hash, and so every evidence binding, is unchanged by the round trip.
    assert runtime_settings_sha256(reloaded) == runtime_settings_sha256(original)


def test_round_trip_covers_a_disabled_profile_and_dev() -> None:
    profiles = _round_trip_profiles()
    # F4 enables reviewed proposals on linux-h200, so a single-host example keeps the null case.
    disabled_profile = "configs/r1-white-mug-e2e.example.yaml"
    assert {"configs/dev.yaml", disabled_profile} <= set(profiles)
    disabled = load_runtime_settings(disabled_profile, ROOT).settings
    assert disabled.placement_planning is None
    # The hash dump still omits the null block; only the profile serializer keeps it.
    assert "placement_planning" not in disabled.model_dump(mode="json")
    assert runtime_settings_profile_payload(disabled)["placement_planning"] is None
    dev = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert (
        runtime_settings_profile_payload(dev)["placement_planning"]
        == (dev.model_dump(mode="json")["placement_planning"])
    )


def test_missing_placement_key_error_names_the_key_and_how_to_disable_it(
    tmp_path: Path,
) -> None:
    payload = _raw("configs/linux-h200.yaml")
    del payload["placement_planning"]
    relative = _write_profile(tmp_path, "configs/no-placement.yaml", payload)
    with pytest.raises(ConfigurationError, match="placement_planning") as caught:
        load_runtime_settings(relative, tmp_path)
    assert "null" in str(caught.value)


def test_host_contact_has_no_source_quality_floor() -> None:
    payload = _example_payload()
    payload["placement_planning"]["min_host_contact_fraction"] = 0.05
    settings = RuntimeSettings.model_validate(payload)
    assert placement_host_contact_fraction(settings) == 0.05
    for invalid in (0.0, -0.1, 1.1, float("nan"), float("inf"), True):
        payload["placement_planning"]["min_host_contact_fraction"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)
    base_payload = _example_payload()
    base_payload["placement_planning"]["host_contact_base_fraction"] = 0.05
    base_settings = RuntimeSettings.model_validate(base_payload)
    assert placement_host_contact_base_fraction(base_settings) == 0.05
    for invalid in (0.0, -0.1, 1.01, 1.1, float("nan"), float("inf"), True, "0.25"):
        base_payload["placement_planning"]["host_contact_base_fraction"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(base_payload)


def test_host_contact_reaches_support_assembly_only_when_placement_is_enabled() -> None:
    payload = _example_payload()
    payload["placement_planning"]["min_host_contact_fraction"] = 0.45
    payload["placement_planning"]["host_contact_base_fraction"] = 0.25
    validated = RuntimeSettings.model_validate(payload)
    assert placement_host_contact_fraction(validated) == 0.45
    assert placement_host_contact_base_fraction(validated) == 0.25
    payload["placement_planning"]["enabled"] = False
    disabled = RuntimeSettings.model_validate(payload)
    assert placement_host_contact_fraction(disabled) is None
    assert placement_host_contact_base_fraction(disabled) is None
    payload["placement_planning"] = None
    absent = RuntimeSettings.model_validate(payload)
    assert placement_host_contact_fraction(absent) is None
    assert placement_host_contact_base_fraction(absent) is None


def test_host_contact_base_fraction_identity_omits_legacy_full_box_only() -> None:
    from types import SimpleNamespace

    from image_correction.r1_cli_manifests import runtime_settings_sha256
    from image_correction.reviewed_authorizations import runtime_config_sha256

    base = _example_payload()
    assert base["placement_planning"]["host_contact_base_fraction"] == 1.0
    legacy = RuntimeSettings.model_validate(base)
    legacy_identity = runtime_settings_identity_payload(legacy)
    assert "host_contact_base_fraction" not in legacy_identity["placement_planning"]
    assert (
        runtime_settings_profile_payload(legacy)["placement_planning"]["host_contact_base_fraction"]
        == 1.0
    )

    overridden_raw = copy.deepcopy(base)
    overridden_raw["placement_planning"]["host_contact_base_fraction"] = 0.25
    overridden = RuntimeSettings.model_validate(overridden_raw)
    overridden_identity = runtime_settings_identity_payload(overridden)
    assert overridden_identity["placement_planning"]["host_contact_base_fraction"] == 0.25
    assert runtime_config_sha256(SimpleNamespace(settings=overridden)) != runtime_config_sha256(
        SimpleNamespace(settings=legacy)
    )
    assert runtime_settings_sha256(SimpleNamespace(settings=overridden)) != runtime_settings_sha256(
        SimpleNamespace(settings=legacy)
    )


def test_configuration_bounds_match_the_protocol_limits() -> None:
    fields = PlacementPlanningSettings.model_fields

    # No source ceiling on the kind count (decision 315): the schema keeps only ``ge=1`` and the
    # one-kind rule is the load validator above.
    metadata = fields["max_placements_per_audit"].metadata
    assert any(getattr(item, "ge", None) == 1 for item in metadata)
    assert not any(hasattr(item, "le") for item in metadata)
    assert "max_added_instances" not in fields


def test_standalone_correction_profile_may_declare_placement_but_others_may_not() -> None:
    correction = _example_payload(CORRECTION_PROFILE)
    block = copy.deepcopy(correction["placement_planning"])
    assert RuntimeSettings.model_validate(correction).placement_planning is not None
    for profile in ("configs/services/vlm.example.yaml", "configs/services/sam3.example.yaml"):
        other = _example_payload(profile)
        assert RuntimeSettings.model_validate(other).placement_planning is None
        other["placement_planning"] = copy.deepcopy(block)
        with pytest.raises(ValueError, match="unrelated sections"):
            RuntimeSettings.model_validate(other)


def test_runtime_passes_the_configured_limits_to_the_auditor(project_tmp: Path) -> None:
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from tests.unit.test_requirement_runtime import (
        _resolved,
        _unused_async_qwen_context,
        _unused_qwen_context,
    )

    resolved = _resolved(project_tmp)
    configured = resolved.settings.placement_planning
    assert configured is not None and configured.enabled
    changed = configured.model_copy(
        update={"max_occlusion_fraction": 0.05, "host_contact_base_fraction": 0.25}
    )
    resolved = replace(
        resolved, settings=resolved.settings.model_copy(update={"placement_planning": changed})
    )
    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )
    try:
        guard = resolved.settings.placement_semantic_guard
        assert guard is not None
        # The dev profile enables automatic ADD with ordinal requests, which only the planner
        # reads.
        correction = resolved.settings.correction
        assert correction is not None
        assert runtime.auditor._placement == placement_limits_from_settings(
            changed,
            guard,
            ordinal_requests=True,
            automatic=True,
            planning_budget_seconds=correction.service.planning_timeout_seconds,
        )
        # D6: the configured context bound reaches the auditor (decision 282b); Q4: the
        # planning stage deadline bounds the placement calls.
        placed = runtime.auditor._placement
        assert placed is not None and placed.max_placement_context_bytes == 4096
        assert placed.planning_budget_seconds == 720.0
        assert placed.ordinal_requests is True
        assert placed.automatic is True
        assert placed.max_occlusion_fraction == 0.05
        assert placed.host_contact_base_fraction == 0.25
        from image_correction.automatic_placement import (
            placement_limits as automatic_placement_limits,
        )

        assert automatic_placement_limits(changed, guard).host_contact_base_fraction == 0.25
        # Automatic/ordinal configuration reaches the auditor; lexical veto tables are retired.
        assert placed != placement_limits_from_settings(changed)
        assert not hasattr(placed, "semantic_vetoes")
    finally:
        runtime.close()


def test_a_non_default_context_bound_refuses_a_call_the_default_admits() -> None:
    ledger = make_ledger(
        "a bench, a cat", [("entity", "a bench"), ("entity", "a cat")], max_excerpt_units=8
    )
    arguments: dict[str, Any] = {
        "ledger": ledger,
        "verdicts": verdicts(SAT, MISSING),
        "proposals": {1: add("cat")},
        "policy": approved(),
    }
    assert placement_groups(**arguments, limits=LIMITS).groups
    tight = replace(LIMITS, max_placement_context_bytes=1)
    plan = placement_groups(**arguments, limits=tight)
    assert not plan.groups
    assert [code.value for code in plan.failures.values()] == ["placement_context_limit_exceeded"]
