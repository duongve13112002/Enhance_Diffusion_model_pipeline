"""Configuration of the primary Haiku VLM arm (decision 412, R3-HAIKU-ARM).

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), class 6
(configuration) and class 2 (window identity). The arm switch ``claude.escalation.roles.
merged_vlm_primary`` and the ``primary_vlm_arm`` window are required profile values: every
committed profile carries the arm off, only the labelled example overlay turns it on, and each
cross-field rule has a refusal test. Composition builds the runtime with labelled doubles; no key
is read and no socket is opened (``no_network``).
Invariant under test: the arm cannot be on, half-declared or beside a local fallback, and a
changed ``arm_id`` alone never grants calls. The window limit is a profile value (decisions 315,
457): an integer of at least one or an explicit ``null`` (no limit); an absent key, ``0`` or a
non-integer is refused, and no source table caps it.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from pydantic import ValidationError

from image_correction import vlm_arm as vlm_arm_module
from image_correction.claude_arm_manifest import ARM_MANIFEST_SCHEMA, load_arm_job_manifest
from image_correction.claude_call_ledger import (
    ClaudeArmAdmission,
    ClaudeArmWindowExhaustedError,
    ClaudeLedgerError,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_merged_primary import ClaudeMergedPrimary
from image_correction.claude_settings import LEGACY_ARM_GRANTS, ArmLimits, ClaudeSettings
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.requirement_runtime import (
    _merged_claude_route,
    requirement_audit_runtime_from_settings,
)
from image_correction.secrets import SecretLoader
from image_correction.vlm_arm import ARM_DEFAULT_ROUTE, ARM_HAIKU_PRIMARY, vlm_arm_from_settings
from tests.support.generation_polarity import with_generation_admission
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import C11_THIRD_WINDOW_OVERLAY, DEMO_STORE_READER_OVERLAY
from tests.unit.claude_fixtures import (
    ROOT,
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    client,
    paths,
    unrestricted_usd,
)
from tests.unit.merged_vlm_service_doubles import (
    TARGET,
    TransportDouble,
    oracle,
)
from tests.unit.test_claude_arm_ledger import reserve
from tests.unit.test_claude_escalation import ARM_ROWS, escalation_raw, ledger_at, merged
from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context

pytestmark = pytest.mark.usefixtures("no_network")

OVERLAY = ROOT / "configs/overlays/claude-haiku-primary-arm.example.yaml"
VERIFIER_OVERLAY = ROOT / "configs/overlays/claude-haiku-primary-verifier.example.yaml"
ROUTE_A_OVERLAY = ROOT / "configs/overlays/route-a-generation.example.yaml"
MEASUREMENT_OVERLAY = ROOT / "configs/overlays/route-a-measurement.example.yaml"
PLANNER_AB_OVERLAY = ROOT / "configs/overlays/planner-effort-ab.example.yaml"
FOLD_CHECK_OVERLAY = ROOT / "configs/overlays/haiku-planner-fold-check.example.yaml"
LMF_OVERLAYS = (
    ROOT / "configs/overlays/haiku-planner-lmf1.example.yaml",
    ROOT / "configs/overlays/haiku-planner-lmf2.example.yaml",
    ROOT / "configs/overlays/haiku-planner-lmf3.example.yaml",
)
# Decision 693 harness overlays (merged from r3-lmf691): they switch the whole escalation block off
# and name only the planner role, so the arm role is neither on nor inherited as on from them.
LMF691_OVERLAYS = (
    ROOT / "configs/overlays/haiku-lmf691.example.yaml",
    ROOT / "configs/overlays/local-2b-lmf691.example.yaml",
)
C11_LAPTOP_OVERLAY = ROOT / "configs/overlays/c11-haiku-laptop-gen.example.yaml"
C11_EDIT_OVERLAY = ROOT / "configs/overlays/c11-haiku-laptop-edit.example.yaml"
C11_LAPTOP2_OVERLAY = ROOT / "configs/overlays/c11-haiku-laptop-2-gen.example.yaml"
CONCEPTS_OVERLAY = ROOT / "configs/overlays/merged-concepts.example.yaml"
MANIFEST = ROOT / "configs/evaluation/haiku-arm-jobs.example.json"
ARM_ROLE = "merged_vlm_primary"
NULL_ARM = dict.fromkeys(
    (
        "authorizing_decision",
        "arm_id",
        "max_window_calls",
        "repair_attempts",
        "job_manifest_path",
        "job_manifest_sha256",
        "granted_roles",
    )
)


def overlaid(name: str = "dev") -> dict[str, Any]:
    base = yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))
    base = merged(base, yaml.safe_load(CONCEPTS_OVERLAY.read_text(encoding="utf-8")))
    return merged(base, yaml.safe_load(OVERLAY.read_text(encoding="utf-8")))


def escalation(raw: dict[str, Any]) -> dict[str, Any]:
    return cast("dict[str, Any]", raw["claude"]["escalation"])


def arm_block(raw: dict[str, Any]) -> dict[str, Any]:
    return cast("dict[str, Any]", escalation(raw)["primary_vlm_arm"])


def arm_raw(**arm: Any) -> dict[str, Any]:
    """A Claude-only profile with the arm on (the settings layer; no runtime cross-checks)."""

    raw = escalation_raw(roles=(ARM_ROLE,), per_request=False, window=False)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 0
    decision = arm.get("authorizing_decision", "412")
    # A legacy decision has fixed grants and refuses an explicit list that differs (fix round 2).
    roles = (
        list(LEGACY_ARM_GRANTS[decision])
        if decision in LEGACY_ARM_GRANTS
        else ["merged_vlm_primary", "verification_primary", "concept_select_primary"]
    )
    raw["escalation"]["primary_vlm_arm"] = {
        "authorizing_decision": "412",
        "arm_id": "haiku-test-arm",
        "max_window_calls": 60,
        "repair_attempts": 1,
        "job_manifest_path": "./configs/evaluation/haiku-arm-jobs.example.json",
        "job_manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "granted_roles": roles,
        **arm,
    }
    return raw


# ----------------------------------------------------------------------------- the overlay


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_the_overlay_applies_to_each_committed_profile(name: str) -> None:
    settings = RuntimeSettings.model_validate(overlaid(name))

    claude = settings.claude
    assert claude is not None and claude.enabled and settings.policy.allow_cloud
    esc = claude.escalation
    assert esc.allows(ARM_ROLE) and not esc.allows("merged_vlm")
    assert not any(esc.allows(role) for role in ("planner", "prompt_enhancement", "verification"))
    assert not esc.triggers.per_request.enabled and not esc.triggers.failure_rate_window.enabled
    arm = esc.primary_vlm_arm
    assert (arm.authorizing_decision, arm.max_window_calls, arm.repair_attempts) == ("412", 60, 1)
    merged_vlm = settings.merged_vlm
    assert merged_vlm is not None and merged_vlm.mode == "on"
    assert merged_vlm.local_attempts is None and merged_vlm.local_timeout_seconds is None
    assert merged_vlm.local_calls == 0 and merged_vlm.candidate_check == "structured_then_vlm"


def test_the_overlay_is_a_fragment_not_a_profile_and_names_its_decision() -> None:
    raw = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))

    assert "schema_version" not in raw and "profile" not in raw
    assert set(raw) == {"policy", "verification", "merged_vlm", "claude"}
    assert raw["claude"]["escalation"]["primary_vlm_arm"]["authorizing_decision"] == "412"
    assert "decision 412" in OVERLAY.read_text(encoding="utf-8")


def test_the_example_manifest_matches_the_overlay_digest() -> None:
    raw = overlaid()

    digest = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
    assert arm_block(raw)["job_manifest_sha256"] == digest
    assert arm_block(raw)["job_manifest_path"] == "./configs/evaluation/haiku-arm-jobs.example.json"


def test_the_arm_is_labelled_by_its_profile() -> None:
    on = vlm_arm_from_settings(RuntimeSettings.model_validate(overlaid()))
    off = vlm_arm_from_settings(
        RuntimeSettings.model_validate(
            yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
        )
    )

    assert (on.arm, off.arm) == (ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE)
    assert on.authorizing_decision == "412" and on.window_ceiling == 60
    assert off.authorizing_decision is None and off.window_ceiling is None
    providers = {role: provider for role, provider, _ in on.roles}
    assert providers["merged_vlm"] == "claude" and providers["verification"] != "claude"


# Every VLM role of the pipeline a profile can serve; the table must name each (F6c), so "only the
# merged call moved" is read off the report and not assumed.
VLM_ROLES = ("verification", "count", "placement", "candidate_check", "diagnostic")


def test_the_role_table_names_every_vlm_role_of_the_profile() -> None:
    on = vlm_arm_from_settings(RuntimeSettings.model_validate(overlaid()))
    off = vlm_arm_from_settings(
        RuntimeSettings.model_validate(
            yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
        )
    )

    assert [role for role, _, _ in on.roles] == ["merged_vlm", *VLM_ROLES]
    assert [role for role, _, _ in off.roles][1:] == list(VLM_ROLES)
    assert next(role for role, _, _ in off.roles) in {"merged_vlm", "planner"}
    assert {role: (provider, model) for role, provider, model in on.roles}["candidate_check"] == (
        "claude",
        "claude-haiku-5-5",
    )
    assert on.as_record()["roles"] and len(on.as_record()["roles"]) == len(VLM_ROLES) + 1


def test_the_role_table_reads_each_role_from_the_settings_that_serve_it() -> None:
    served = {role: provider for role, provider, _ in vlm_arm_from_settings(_settings()).roles}
    assert served == {
        "merged_vlm": "profile_vlm",
        "verification": "local",
        "count": "none",
        "placement": "none",
        "candidate_check": "profile_vlm",
        "diagnostic": "gemini_developer_api",
    }
    quiet = _settings(placement=True, check="structured_only", diagnostic=False)
    served = {role: provider for role, provider, _ in vlm_arm_from_settings(quiet).roles}
    assert (served["placement"], served["candidate_check"], served["diagnostic"]) == (
        "profile_vlm",
        "none",
        "none",
    )


def _settings(
    *, placement: bool = False, check: str = "structured_then_vlm", diagnostic: bool = True
) -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(
        claude=None,
        verification=SimpleNamespace(provider_id="local", model_id="qwen35-2b"),
        count_verification=None,
        merged_vlm=SimpleNamespace(mode="on", candidate_check=check),
        vlm_diagnostic=SimpleNamespace(
            enabled=diagnostic, provider="gemini_developer_api", model="gemini-x"
        ),
        placement_planning=SimpleNamespace(enabled=placement),
        generation_pipeline=None,
    )


@pytest.mark.parametrize(
    ("provider_id", "extra"),
    [("gemini", [("concept_select", "gemini", "gemini-x")]), ("claude", []), ("local", [])],
)
def test_only_a_gemini_route_a_adds_a_role_row(provider_id: str, extra: list[Any]) -> None:
    from types import SimpleNamespace

    settings = _settings()
    selection = SimpleNamespace(provider_id=provider_id, model_id="gemini-x")
    settings.generation_pipeline = SimpleNamespace(
        retrieval=SimpleNamespace(concept_selection=selection)
    )

    roles = vlm_arm_from_settings(settings).roles

    assert [row for row in roles if row[0] == "concept_select"] == extra
    # The merged-call arm label and the other rows do not move.
    assert vlm_arm_from_settings(_settings()).arm == vlm_arm_from_settings(settings).arm
    assert [row for row in roles if row[0] != "concept_select"] == list(
        vlm_arm_from_settings(_settings()).roles
    )


# ----------------------------------------------------------------------------- the arm switch


def test_every_tracked_profile_but_the_labelled_overlay_keeps_the_arm_off() -> None:
    seen = 0
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw.get("claude") if isinstance(raw, dict) else None
        if not isinstance(block, dict) or "escalation" not in block:
            continue
        seen += 1
        if path == OVERLAY:
            assert block["escalation"]["roles"][ARM_ROLE] == {"enabled": True}
            continue
        if path == VERIFIER_OVERLAY:
            # A fragment applied after OVERLAY (R3-GEN-VERIFIER-SELECT): it names decision 439's
            # window and never touches the arm switch.
            assert ARM_ROLE not in block["escalation"]["roles"]
            assert block["escalation"]["primary_vlm_arm"]["authorizing_decision"] == "439"
            continue
        if path == ROUTE_A_OVERLAY:
            # A fragment applied after the verifier overlay (R3-ROUTE-A-W2): only the per-job
            # budget; it neither switches a role nor declares a window.
            assert set(block["escalation"]) == {"budget"}
            continue
        if path == MEASUREMENT_OVERLAY:
            # A fragment applied last (R3-PCR2-MEASURE): it opens decision 451's own window and
            # never touches a role switch; its budget is the two day caps of decision 453 only.
            assert set(block["escalation"]) == {"budget", "primary_vlm_arm"}
            assert set(block["escalation"]["budget"]) == {
                "max_calls_per_day",
                "max_calls_per_key_per_day",
            }
            assert block["escalation"]["primary_vlm_arm"]["authorizing_decision"] == "451"
            continue
        if path.name == DEMO_STORE_READER_OVERLAY and path.parent.name == "overlays":
            # The laptop demo fragment (decisions 655, 658; added by 1e137c43): it turns the
            # escalation off and names only the planner role, so the arm role is neither on nor
            # inherited as on from it.
            assert block["escalation"]["enabled"] is False
            assert block["escalation"]["roles"] == {"planner": {"enabled": False}}
            continue
        if path in {PLANNER_AB_OVERLAY, FOLD_CHECK_OVERLAY, *LMF_OVERLAYS}:
            # The planner effort A/B overlay (decision 540), the fold-check Haiku-planner overlay
            # (decision 570) and the LMF experiment overlays (decision 563) keep the whole
            # escalation block off and name no role or window.
            assert block["escalation"] == {"enabled": False}
            continue
        if path in LMF691_OVERLAYS:
            # The 691 measurement overlays (decision 693) switch the escalation off and name only
            # the planner role: no arm role (on or off) and no arm window.
            assert block["escalation"]["enabled"] is False
            assert set(block["escalation"]["roles"]) == {"planner"}
            assert block["escalation"]["roles"]["planner"] == {"enabled": False}
            assert "primary_vlm_arm" not in block["escalation"]
            continue
        if path in {C11_LAPTOP_OVERLAY, C11_EDIT_OVERLAY}:
            # Decision 706 (97bf3787) and its edit twin, decision 712: the C11 Haiku laptop
            # fragments keep the whole escalation off: no arm role (on or off), no arm window; the
            # exact block is the row.
            assert block["escalation"] == {
                "enabled": False,
                "roles": {"planner": {"enabled": False}},
                "triggers": {"per_request": {"enabled": False, "repair_attempts": 0}},
            }
            continue
        if path == C11_LAPTOP2_OVERLAY:
            # Decision 755 (6a3907dc): the named primary window of the C11 laptop run. It names
            # its own roles through ``named_primary_roles``; the Haiku primary arm role is
            # neither switched on nor named, and no arm window is declared.
            roles = block["escalation"]["roles"]
            assert roles.get(ARM_ROLE, {"enabled": False}) == {"enabled": False}
            assert "primary_vlm_arm" not in block["escalation"]
            assert block["escalation"]["named_primary_roles"]["authorizing_decision"] == "755"
            continue
        if path == OVERLAY.with_name(C11_THIRD_WINDOW_OVERLAY):
            escalation = block["escalation"]
            assert escalation["roles"].get(ARM_ROLE, {"enabled": False}) == {"enabled": False}
            assert "primary_vlm_arm" not in escalation
            assert escalation["named_primary_roles"]["authorizing_decision"] == "798"
            continue
        assert block["escalation"]["roles"][ARM_ROLE] == {"enabled": False}, path.name
        assert block["escalation"]["primary_vlm_arm"] == NULL_ARM, path.name
    assert seen >= 7


def test_no_tracked_non_example_profile_enables_the_arm() -> None:
    # Any YAML anywhere in the repository that sets the arm role on must be a labelled example.
    for path in tracked_configs(ROOT, "*.yaml", subdir="."):
        text = path.read_text(encoding="utf-8")
        if ARM_ROLE not in text:
            continue
        raw = yaml.safe_load(text)
        if not isinstance(raw, dict) or "claude" not in raw:
            continue
        roles = raw["claude"].get("escalation", {}).get("roles", {})
        if roles.get(ARM_ROLE) == {"enabled": True}:
            assert path.name.endswith(".example.yaml") and "overlays" in path.parts, path


def test_a_profile_without_the_arm_keys_is_refused() -> None:
    # No hidden default: the role switch and the window block are declared in every profile.
    raw = escalation_raw()
    del raw["escalation"]["roles"][ARM_ROLE]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)
    raw = escalation_raw()
    del raw["escalation"]["primary_vlm_arm"]
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_the_example_values_validate_at_the_settings_layer() -> None:
    configured = ClaudeSettings.model_validate(arm_raw())

    assert configured.escalation.allows(ARM_ROLE)
    assert configured.escalation.primary_vlm_arm.max_window_calls == 60


# ----------------------------------------------------------------------------- the ledger path
# The window is counted in the ledger file of ``claude.ledger.path`` (a profile value, decisions
# 315, 457); no source registry pins it. The path must still be a project-contained child of
# ``runs/`` (override: any such spelling; refusal: a path outside it).

LEDGER_SPELLINGS = (
    "runs/claude-provider/call-ledger.sqlite3",
    "./runs/claude-provider/call-ledger.sqlite3",
    "runs//claude-provider/./call-ledger.sqlite3",
    "runs\\claude-provider\\call-ledger.sqlite3",
    "./runs/claude-provider/other-ledger.sqlite3",
    "runs/other-provider/call-ledger.sqlite3",
)
OUTSIDE_LEDGERS = (
    ".tmp/call-ledger.sqlite3",
    "/runs/claude-provider/call-ledger.sqlite3",
    "runs/claude-provider/../../call-ledger.sqlite3",
    "C:/runs/call-ledger.sqlite3",
    "ledger.sqlite3",
    "",
)


@pytest.mark.parametrize("path", LEDGER_SPELLINGS)
def test_the_arm_accepts_any_project_contained_ledger_path(path: str) -> None:
    raw = arm_raw()
    raw["ledger"]["path"] = path

    assert ClaudeSettings.model_validate(raw).escalation.allows(ARM_ROLE)


@pytest.mark.parametrize("path", OUTSIDE_LEDGERS)
def test_the_arm_refuses_a_ledger_path_outside_runs(path: str) -> None:
    raw = arm_raw()
    raw["ledger"]["path"] = path

    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_the_overlay_composes_with_another_contained_ledger_path() -> None:
    raw = overlaid()
    raw["claude"]["ledger"]["path"] = "./runs/claude-provider/second.sqlite3"

    assert RuntimeSettings.model_validate(raw).claude is not None


def test_the_limit_table_carries_the_profiles_own_normalized_ledger_file() -> None:
    # Fix round 1, item 1: the file is part of the table the manifest binds, so a profile that
    # names another file (a fresh window) has another table and another digest.
    first = ClaudeSettings.model_validate(arm_raw())
    other = arm_raw()
    other["ledger"]["path"] = ".\\runs\\claude-provider\\second.sqlite3"
    second = ClaudeSettings.model_validate(other)

    assert ArmLimits.of(first).ledger_path == "runs/claude-provider/call-ledger.sqlite3"
    assert ArmLimits.of(second).ledger_path == "runs/claude-provider/second.sqlite3"
    assert ArmLimits.of(first).sha256() != ArmLimits.of(second).sha256()


# ----------------------------------------------------------------------------- the leaf rows

# key -> (a valid override, the values that must be refused)
ARM_VALUE_ROWS: dict[str, tuple[Any, tuple[Any, ...]]] = {
    "arm_id": (
        "haiku-other-arm",
        ("", "ab", "Haiku_Arm", "arm id", "../arm", "arm\x00id", "a" * 65, "arm/id", 7, None),
    ),
    "max_window_calls": (
        7,
        (0, -1, True, False, 1.5, "60", "unlimited", "none", "null", [60], float("nan")),
    ),
    "repair_attempts": (0, (2, -1, 1.0, True, "1", None)),
    "job_manifest_path": (
        "./configs/evaluation/other-jobs.json",
        (
            "",
            "/etc/jobs.json",
            "../jobs.json",
            "configs/../../jobs.json",
            "C:/jobs.json",
            "runs/jobs.json",
            "jobs.json",
            7,
            None,
        ),
    ),
    "job_manifest_sha256": ("0" * 64, ("", "0" * 63, "0" * 65, "G" * 64, "A" * 64, 7, None)),
    "authorizing_decision": (
        "413",
        ("", "decision-412", "٤١٢", "1234567", "4 12", 412, None),
    ),
    # Decision 461 item 4: the roles the window grants. ``null`` is refused for a new window; the
    # four pinned windows resolve it to their legacy grants (test_call_limit_null).
    "granted_roles": (
        ("merged_vlm_primary", "concept_select_primary"),
        (
            (),
            ("merged_vlm_primary", "merged_vlm_primary"),
            ("verification_primary",),
            ("planner",),
            "merged_vlm_primary",
            7,
        ),
    ),
}


def test_every_arm_leaf_has_an_override_and_refusal_row() -> None:
    assert {f"primary_vlm_arm.{key}" for key in ARM_VALUE_ROWS} == set(ARM_ROWS)


@pytest.mark.parametrize("key", sorted(ARM_VALUE_ROWS))
def test_arm_value_override_and_refusal(key: str) -> None:
    override, invalid = ARM_VALUE_ROWS[key]
    # The four legacy decisions have fixed grants, so the grant row runs in a new window.
    base: dict[str, Any] = {"authorizing_decision": "413"} if key == "granted_roles" else {}

    configured = ClaudeSettings.model_validate(arm_raw(**{**base, key: override}))
    assert getattr(configured.escalation.primary_vlm_arm, key) == override
    for value in invalid:
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(arm_raw(**{**base, key: value}))


@pytest.mark.parametrize("calls", [1, 60, 61, 300, 1000, 10**9])
def test_the_window_limit_is_a_profile_value_with_no_source_ceiling(calls: int) -> None:
    configured = ClaudeSettings.model_validate(arm_raw(max_window_calls=calls))

    assert configured.escalation.primary_vlm_arm.max_window_calls == calls
    assert ArmLimits.of(configured).window_calls == calls


def test_a_null_window_limit_is_an_unlimited_declared_window() -> None:
    configured = ClaudeSettings.model_validate(arm_raw(max_window_calls=None))

    arm = configured.escalation.primary_vlm_arm
    assert arm.declared and arm.max_window_calls is None
    assert configured.escalation.allows(ARM_ROLE)
    assert ArmLimits.of(configured).window_calls is None


def test_an_absent_window_limit_is_refused_not_read_as_unlimited() -> None:
    raw = arm_raw()
    del raw["escalation"]["primary_vlm_arm"]["max_window_calls"]

    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)


def test_an_undeclared_arm_with_a_window_limit_is_a_half_declared_arm() -> None:
    raw = arm_raw()
    raw["escalation"]["roles"][ARM_ROLE]["enabled"] = False
    raw["escalation"]["roles"]["verification"]["enabled"] = True
    raw["escalation"]["primary_vlm_arm"] = {**NULL_ARM, "max_window_calls": 5}

    with pytest.raises(ValidationError, match="every field or none"):
        ClaudeSettings.model_validate(raw)


def test_the_arm_limits_table_reads_the_profile_and_refuses_an_undeclared_arm() -> None:
    raw = arm_raw(max_window_calls=None, authorizing_decision="413")
    raw["escalation"]["budget"].update(
        max_calls_per_job=None, max_calls_per_day=None, max_calls_per_key_per_day=7
    )
    # A null per-day share needs a null key ceiling (null is the largest limit).
    with pytest.raises(ValidationError, match="per-day share"):
        ClaudeSettings.model_validate(raw)
    raw["escalation"]["budget"]["max_calls_per_key_per_day"] = None

    limits = ArmLimits.of(ClaudeSettings.model_validate(raw))

    assert limits.as_record() == {
        "calls_per_day": None,
        "calls_per_job": None,
        "calls_per_key_per_day": None,
        "granted_roles": ["concept_select_primary", "merged_vlm_primary", "verification_primary"],
        "ledger_path": "runs/claude-provider/call-ledger.sqlite3",
        "window_calls": None,
    }
    undeclared = escalation_raw()
    with pytest.raises(ValueError, match="not declared"):
        ArmLimits.of(ClaudeSettings.model_validate(undeclared))


def test_the_overlay_day_caps_follow_decision_423_and_are_profile_values() -> None:
    # No source ceiling caps the day shares: the overlay carries 30 and a profile may set others.
    budget = escalation(overlaid())["budget"]
    assert (budget["max_calls_per_day"], budget["max_calls_per_key_per_day"]) == (30, 30)

    raw = arm_raw()
    raw["escalation"]["budget"].update(max_calls_per_day=12, max_calls_per_key_per_day=20)
    configured = ClaudeSettings.model_validate(raw).escalation.budget
    assert (configured.max_calls_per_day, configured.max_calls_per_key_per_day) == (12, 20)

    for day, key in ((0, 30), (30, 0), (31, 30), (None, 30), (None, 0), ("none", 30)):
        refused = arm_raw()
        refused["escalation"]["budget"].update(max_calls_per_day=day, max_calls_per_key_per_day=key)
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(refused)
    # An explicit null is no limit: it fits only under a null ceiling.
    for job, day_limit, key_limit in ((5, 30, None), (5, None, None), (None, None, None)):
        open_ended = arm_raw()
        open_ended["escalation"]["budget"].update(
            max_calls_per_job=job, max_calls_per_day=day_limit, max_calls_per_key_per_day=key_limit
        )
        assert ClaudeSettings.model_validate(open_ended).escalation.allows(ARM_ROLE)
    refused = arm_raw()
    refused["escalation"]["budget"].update(
        max_calls_per_job=None, max_calls_per_day=30, max_calls_per_key_per_day=30
    )
    with pytest.raises(ValidationError, match="per-job cap"):
        ClaudeSettings.model_validate(refused)
    missing = arm_raw()
    del missing["escalation"]["budget"]["max_calls_per_day"]
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(missing)


@pytest.mark.parametrize("missing", sorted(set(NULL_ARM) - {"max_window_calls"}))
def test_a_half_declared_window_is_refused(missing: str) -> None:
    # Decision 413 has no legacy grants: a null ``granted_roles`` is not filled for it.
    with pytest.raises(ValidationError, match="every field or none"):
        ClaudeSettings.model_validate(arm_raw(**{"authorizing_decision": "413", missing: None}))


def test_the_window_block_without_the_role_and_the_role_without_the_block_are_refused() -> None:
    raw = arm_raw()
    raw["escalation"]["roles"][ARM_ROLE]["enabled"] = False
    raw["escalation"]["roles"]["verification"]["enabled"] = True
    with pytest.raises(ValidationError, match="exactly when"):
        ClaudeSettings.model_validate(raw)
    raw = arm_raw()
    raw["escalation"]["primary_vlm_arm"] = dict(NULL_ARM)
    with pytest.raises(ValidationError, match="exactly when"):
        ClaudeSettings.model_validate(raw)


def test_the_arm_needs_enabled_escalation() -> None:
    raw = arm_raw()
    raw["escalation"]["enabled"] = False

    with pytest.raises(ValidationError, match="silently ignored"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("role", ["merged_vlm", "planner", "prompt_enhancement"])
def test_the_arm_refuses_a_local_fallback_role_beside_it(role: str) -> None:
    raw = arm_raw()
    raw["escalation"]["roles"][role]["enabled"] = True
    raw["escalation"]["triggers"]["per_request"]["enabled"] = True

    with pytest.raises(ValidationError, match="no local fallback"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("repair", "retries", "per_job", "ok"),
    [
        (1, 0, 2, True),
        (1, 0, 1, False),
        (0, 0, 1, True),
        (1, 1, 4, True),
        (1, 1, 3, False),
        (0, 2, 3, True),
        (0, 2, 2, False),
    ],
)
def test_the_job_cap_must_hold_the_call_its_repair_and_their_sdk_attempts(
    repair: int, retries: int, per_job: int, ok: bool
) -> None:
    raw = arm_raw(repair_attempts=repair)
    raw["escalation"]["budget"]["max_calls_per_job"] = per_job
    raw["sdk_max_retries"] = retries

    if ok:
        assert ClaudeSettings.model_validate(raw).escalation.allows(ARM_ROLE)
    else:
        with pytest.raises(ValidationError, match="cannot hold"):
            ClaudeSettings.model_validate(raw)


# ----------------------------------------------------------------------------- runtime rules


def test_the_arm_needs_the_cloud_policy() -> None:
    raw = overlaid()
    raw["policy"]["allow_cloud"] = False

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_the_arm_needs_the_merged_step_on() -> None:
    raw = overlaid()
    raw["merged_vlm"]["mode"] = "off"

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("attempts", "timeout"),
    [(1, None), (None, 6.0), (1, 6.0)],
)
def test_the_arm_refuses_local_attempt_settings(attempts: Any, timeout: Any) -> None:
    # A setting that cannot take effect is a gate failure, not a silently ignored value.
    raw = overlaid()
    raw["merged_vlm"]["local_attempts"] = attempts
    raw["merged_vlm"]["local_timeout_seconds"] = timeout

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("attempts", "timeout"),
    [(None, None), (None, 6.0), (1, None)],
)
def test_a_profile_without_the_arm_refuses_null_local_attempt_settings(
    attempts: Any, timeout: Any
) -> None:
    raw = overlaid()
    escalation(raw)["roles"][ARM_ROLE]["enabled"] = False
    escalation(raw)["primary_vlm_arm"] = dict(NULL_ARM)
    escalation(raw)["roles"]["merged_vlm"]["enabled"] = True
    escalation(raw)["triggers"]["per_request"]["enabled"] = True
    raw["merged_vlm"]["local_attempts"] = attempts
    raw["merged_vlm"]["local_timeout_seconds"] = timeout

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("check", ["off", "local", "claude", "full"])
def test_the_arm_refuses_a_candidate_check_that_would_call_the_local_vlm(check: str) -> None:
    raw = overlaid()
    raw["merged_vlm"]["candidate_check"] = check

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("cap", [3, 4, 5])
def test_primary_arm_job_cap_includes_the_two_edit_check_calls(cap: int) -> None:
    raw = overlaid()
    raw["claude"]["escalation"]["budget"]["max_calls_per_job"] = cap
    if cap < 4:
        with pytest.raises(ValidationError, match="rewrite check"):
            RuntimeSettings.model_validate(raw)
    else:
        runtime = RuntimeSettings.model_validate(raw)
        assert runtime.claude is not None
        assert runtime.claude.escalation.budget.max_calls_per_job == cap


def primary_check_profile(role: str, cap: int = 2) -> dict[str, Any]:
    """Synthetic profile composed from the shipped arm and enabled follow-up settings."""
    generation = role in ("reference", "concept")
    raw = overlaid()
    arm_block(raw).update(
        authorizing_decision="672",
        granted_roles=[
            ARM_ROLE,
            "verification_primary",
            "reference_verify_primary",
            "concept_select_primary",
        ],
        max_window_calls=10,
    )
    budget = escalation(raw)["budget"]
    budget.update(max_calls_per_job=10, usd=unrestricted_usd(budget["usd"]))
    raw["verification"].update(attesting_providers=["local", "claude"])
    raw["correction"]["review"]["automatic_add"] = None
    if role == "edit-verifier":
        raw["verification"].update(
            provider_id="claude", model_id=raw["claude"]["model_id"], timeout_seconds=120.0
        )
    elif generation:
        raw = merged(raw, yaml.safe_load(ROUTE_A_OVERLAY.read_text(encoding="utf-8")))
        raw["correction"] = None
        without_partial_results(raw)
        escalation(raw)["budget"]["max_calls_per_job"] = 10
        pipeline = raw["generation_pipeline"]
        pipeline["enabled"] = True
        generator = pipeline["generators"][pipeline["default_generator"]]
        generator["client"]["request"]["mode"] = "qualification"
        # C11 e1: the byte-frozen route-A overlay selects ``auto`` retrieval and carries no
        # admission settings; this labelled test-only stand-in lets the stack load.
        with_generation_admission(raw)
        retrieval = pipeline["retrieval"]
        if role == "concept":
            retrieval["concept_selection"].update(
                provider_id="claude", window_key="672", max_calls_per_job=cap
            )
        else:
            retrieval["concept_selection"] = None
            retrieval["reference_verification"].update(
                mode="on", provider_id="claude", max_calls_per_job=cap
            )
    elif role == "count":
        escalation(raw)["roles"]["count"]["enabled"] = True
        count = raw["count_verification"]
        count.update(
            route="claude",
            use="attest",
            qualification={
                "set_sha256": "1" * 64,
                "min_cases": 1,
                "max_false_attestations": 0,
                "min_attested_positive_rate": 0.1,
                "confidence": 0.95,
                "report_path": "runs/dummy-count-report.json",
                "report_sha256": "2" * 64,
            },
            relative_count={"method": "unverified"},
            claude={
                "model_id": raw["claude"]["model_id"],
                "max_calls_per_job": cap,
                "timeout_seconds": 60.0,
            },
        )
        count.pop("sam", None)
        count.pop("local_vlm", None)
    return raw


@pytest.mark.parametrize(
    ("role", "followup_cap", "exact_job_cap"),
    [
        ("reference", 2, 5),
        ("concept", 2, 5),
        ("count", 2, 6),
        ("reference", 3, 6),
        ("concept", 3, 6),
        ("count", 3, 7),
    ],
)
def test_primary_arm_load_budget_includes_enabled_followup(
    role: str, followup_cap: int, exact_job_cap: int
) -> None:
    raw = primary_check_profile(role, followup_cap)
    budget = escalation(raw)["budget"]
    budget["max_calls_per_job"] = exact_job_cap - 1
    with pytest.raises(ValidationError, match="rewrite check and configured follow-up"):
        RuntimeSettings.model_validate(raw)
    budget["max_calls_per_job"] = exact_job_cap
    RuntimeSettings.model_validate(raw)
    if role == "count":
        role_block = raw["count_verification"]["claude"]
    else:
        retrieval = raw["generation_pipeline"]["retrieval"]
        key = "reference_verification" if role == "reference" else "concept_selection"
        role_block = retrieval[key]
    del role_block["max_calls_per_job"]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("ceiling", [9, 10])
def test_primary_arm_manifest_includes_reference_followups(project_tmp: Path, ceiling: int) -> None:
    raw = primary_check_profile("reference")
    arm_block(raw)["max_window_calls"] = ceiling
    limits = ArmLimits.of(ClaudeSettings.model_validate(raw["claude"]))
    manifest = json.dumps(
        {
            "schema": ARM_MANIFEST_SCHEMA,
            "authorizing_decision": "672",
            "limits": limits.as_record(),
            "jobs": [{"mode": "generate", "original_sha256": digit * 64} for digit in ("1", "2")],
        }
    ).encode()
    arm_block(raw)["job_manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
    profile = RuntimeSettings.model_validate(raw)
    assert profile.claude is not None
    transport, store, factory = client(project_tmp, configured=profile.claude)
    target = project_tmp / "configs/evaluation" / MANIFEST.name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(manifest)
    resolved: Any = SimpleNamespace(settings=profile, project_paths=ProjectPaths(project_tmp))
    if ceiling == 9:
        with pytest.raises(ValueError, match="job manifest exceeds the rewrite-check window"):
            _merged_claude_route(resolved, claude_client=transport, claude_ledger=store)
    else:
        assert isinstance(
            _merged_claude_route(resolved, claude_client=transport, claude_ledger=store),
            ClaudeMergedPrimary,
        )
    assert factory.calls == []


def test_uncapped_reference_followups_use_the_roster_and_refill_bounds() -> None:
    raw = primary_check_profile("reference")
    retrieval = raw["generation_pipeline"]["retrieval"]
    retrieval.update(total_reference_limit=4, max_keywords=4)
    reference = retrieval["reference_verification"]
    reference.update(max_calls_per_job=None, max_references_per_call=1, max_refills_per_concept=0)
    profile = RuntimeSettings.model_validate(raw)
    assert profile.merged_claude_check_followups("generate") == (4, 0)

    reference["max_refills_per_concept"] = 1
    with pytest.raises(ValidationError, match="rewrite check and configured follow-up"):
        RuntimeSettings.model_validate(raw)
    arm_block(raw)["max_window_calls"] = 11
    escalation(raw)["budget"]["max_calls_per_job"] = 11
    profile = RuntimeSettings.model_validate(raw)
    assert profile.merged_claude_check_followups("generate") == (8, 0)


def test_the_arm_refuses_a_cloud_planner_beside_it() -> None:
    raw = overlaid()
    raw["claude"]["roles"]["planner_primary"]["enabled"] = True

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_the_stage_budget_has_no_local_share_under_the_arm() -> None:
    settings = RuntimeSettings.model_validate(overlaid())

    assert settings.merged_vlm is not None
    stage = settings.merged_vlm.stage_seconds(0.0)
    assert stage == pytest.approx(settings.merged_vlm.escalation_timeout_seconds)


# ----------------------------------------------------------------------------- window identity


def test_changing_the_arm_id_alone_grants_no_calls(project_tmp: Path) -> None:
    # Decision 412 (widened to 60 by 423): the user granted the calls once; a profile that
    # renames the window gets none.
    first = ClaudeSettings.model_validate(arm_raw(arm_id="haiku-arm-one"))
    second = ClaudeSettings.model_validate(arm_raw(arm_id="haiku-arm-two"))
    store = ledger_at(project_tmp)

    def admission(configured: ClaudeSettings) -> Any:
        arm = configured.escalation.primary_vlm_arm
        assert arm.authorizing_decision and arm.arm_id and arm.max_window_calls
        return ClaudeArmAdmission(
            arm.authorizing_decision,
            arm.arm_id,
            arm.max_window_calls,
            ArmLimits.of(configured).sha256(),
            arm.job_manifest_sha256 or "",
            ArmLimits.of(configured).ledger_path,
            ArmLimits.of(configured).granted_roles,
        )

    for index in range(60):
        reserve(store, index, admission(first))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 60, admission(first))
    with pytest.raises(ClaudeLedgerError):
        reserve(store, 61, admission(second))

    status = store.arm_window_status("412")
    assert status is not None and (status.arm_id, status.used) == ("haiku-arm-one", 60)


# ----------------------------------------------------------------------------- composition


def compose(
    root: Path,
    raw: dict[str, Any],
    *,
    manifest: bytes | None = None,
    fake: FakeClient | None = None,
) -> Any:
    paths(root)
    shutil.copytree(ROOT / "prompts", root / "prompts")
    target = root / "configs/evaluation"
    target.mkdir(parents=True, exist_ok=True)
    (target / MANIFEST.name).write_bytes(MANIFEST.read_bytes() if manifest is None else manifest)
    raw["correction"] = None
    without_partial_results(raw)
    loader = DummySecretLoader()
    factory = FakeFactory(FakeClient() if fake is None else fake)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)
    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        merged_target=TARGET,
        merged_transport=TransportDouble(default=oracle({})),
        claude_client_factory=factory,
        secret_loader=cast("SecretLoader", loader),
    )
    assert loader.calls == 0 and factory.calls == []  # composition is inert
    return runtime


def test_the_arm_composes_a_primary_route_over_the_pinned_manifest(project_tmp: Path) -> None:
    runtime = compose(project_tmp / "on", overlaid())
    try:
        route = runtime.merged_service.escalation
        assert isinstance(route, ClaudeMergedPrimary) and route.primary
        assert route.per_request is False and route.repair_attempts == 1
        example = hashlib.sha256(
            b"example job: replace this manifest with the PM's registered jobs"
        ).hexdigest()
        assert route.admits(mode="generate", original_sha256=example)
        assert not route.admits(mode="edit", original_sha256=example)
        assert not route.admits(mode="generate", original_sha256="0" * 64)
    finally:
        runtime.close()


def test_a_tampered_manifest_refuses_composition(project_tmp: Path) -> None:
    # One byte more than the pinned digest: the arm never starts on an unregistered job list.
    with pytest.raises(ClaudeSetupError, match="pinned digest"):
        compose(project_tmp / "tampered", overlaid(), manifest=MANIFEST.read_bytes() + b" ")


def test_a_missing_manifest_refuses_composition(project_tmp: Path) -> None:
    raw = overlaid()
    arm_block(raw)["job_manifest_path"] = "./configs/evaluation/not-there.json"

    with pytest.raises(ProjectPathError):
        compose(project_tmp / "missing", raw)


def test_the_loader_reads_only_below_configs(project_tmp: Path) -> None:
    configured = ClaudeSettings.model_validate(arm_raw())
    arm = configured.escalation.primary_vlm_arm
    root = ProjectPaths(project_tmp)
    (project_tmp / "configs/evaluation").mkdir(parents=True)
    (project_tmp / "configs/evaluation" / MANIFEST.name).write_bytes(MANIFEST.read_bytes())

    limits = ArmLimits.of(configured)
    manifest = load_arm_job_manifest(root, arm, limits)
    assert manifest.authorizing_decision == "412" and not manifest.limits_bound
    outside = copy.deepcopy(arm_raw())
    outside["escalation"]["primary_vlm_arm"]["job_manifest_path"] = "./runs/jobs.json"
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(outside)


def settings_attributes_read_by_the_arm_table() -> set[str]:
    source = Path(vlm_arm_module.__file__).read_text(encoding="utf-8")
    function = next(
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.FunctionDef) and node.name == "vlm_arm_from_settings"
    )
    return {
        node.attr
        for node in ast.walk(function)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "settings"
    }


def test_the_arm_table_reads_only_declared_settings_fields() -> None:
    """A3 regression class (the wp13 runner double lacked ``generation_pipeline``): production may
    read any ``RuntimeSettings`` field, because a loaded profile always carries it (``None`` when
    the block is off); a test double standing in for the settings must then carry every one."""

    read = settings_attributes_read_by_the_arm_table()

    assert "generation_pipeline" in read
    derived = read - set(RuntimeSettings.model_fields)
    assert derived == {"generation_verification"}
    assert isinstance(RuntimeSettings.generation_verification, property)


def test_a_namespace_with_every_attribute_the_table_reads_gives_the_same_arm() -> None:
    real = RuntimeSettings.model_validate(overlaid())
    double = SimpleNamespace(
        **{name: getattr(real, name) for name in settings_attributes_read_by_the_arm_table()}
    )

    expected = vlm_arm_from_settings(real).as_record()
    assert vlm_arm_from_settings(double).as_record() == expected  # type: ignore[arg-type]
