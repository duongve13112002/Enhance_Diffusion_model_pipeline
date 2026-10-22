"""Configuration of the primary Haiku VLM arm (decision 412, R3-HAIKU-ARM).

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), class 6
(configuration) and class 2 (window identity). The arm switch ``claude.escalation.roles.
merged_vlm_primary`` and the ``primary_vlm_arm`` window are required profile values: every
committed profile carries the arm off, only the labelled example overlay turns it on, and each
cross-field rule has a refusal test. Composition builds the runtime with labelled doubles; no key
is read and no socket is opened (``no_network``).
Invariant under test: the arm cannot be on, half-declared, wider than the user's decision or
beside a local fallback, and a changed ``arm_id`` alone never grants calls.
"""

from __future__ import annotations

import copy
import hashlib
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_arm_manifest import load_arm_job_manifest
from image_correction.claude_call_ledger import (
    ClaudeArmAdmission,
    ClaudeArmWindowExhaustedError,
    ClaudeLedgerError,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_merged_primary import ClaudeMergedPrimary
from image_correction.claude_settings import AUTHORIZED_ARM_CEILINGS, ClaudeSettings
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from image_correction.vlm_arm import ARM_DEFAULT_ROUTE, ARM_HAIKU_PRIMARY, vlm_arm_from_settings
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT, DummySecretLoader, FakeClient, FakeFactory, paths
from tests.unit.merged_vlm_service_doubles import (
    TARGET,
    ConceptSourceDouble,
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
    )
)


def overlaid(name: str = "dev") -> dict[str, Any]:
    base = yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))
    base = merged(base, yaml.safe_load(CONCEPTS_OVERLAY.read_text(encoding="utf-8")))
    if name == "linux-h200":
        # The concepts overlay carries the 8 GB retrieval deadline; the H200 profile's planning
        # deadline is tighter, so its operator applies the H200 value (as for the M4 overlay).
        base["merged_vlm"]["concepts"]["retrieval_seconds"] = 20.0
    return merged(base, yaml.safe_load(OVERLAY.read_text(encoding="utf-8")))


def escalation(raw: dict[str, Any]) -> dict[str, Any]:
    return raw["claude"]["escalation"]


def arm_block(raw: dict[str, Any]) -> dict[str, Any]:
    return escalation(raw)["primary_vlm_arm"]


def arm_raw(**arm: Any) -> dict[str, Any]:
    """A Claude-only profile with the arm on (the settings layer; no runtime cross-checks)."""

    raw = escalation_raw(roles=(ARM_ROLE,), per_request=False, window=False)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 0
    raw["escalation"]["primary_vlm_arm"] = {
        "authorizing_decision": "412",
        "arm_id": "haiku-test-arm",
        "max_window_calls": 60,
        "repair_attempts": 1,
        "job_manifest_path": "./configs/evaluation/haiku-arm-jobs.example.json",
        "job_manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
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
    assert merged_vlm.local_calls == 0 and merged_vlm.candidate_check == "structured_only"


def test_the_overlay_is_a_fragment_not_a_profile_and_names_its_decision() -> None:
    raw = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))

    assert "schema_version" not in raw and "profile" not in raw
    assert set(raw) == {"policy", "merged_vlm", "claude"}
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
    assert providers["merged_vlm"] == "claude-api" and providers["verification"] != "claude-api"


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
    # Under the arm the candidate check is structured only: it makes no VLM call.
    assert {role: provider for role, provider, _ in on.roles}["candidate_check"] == "none"
    assert on.as_record()["roles"] and len(on.as_record()["roles"]) == len(VLM_ROLES) + 1


def test_the_role_table_reads_each_role_from_the_settings_that_serve_it() -> None:
    served = {role: provider for role, provider, _ in vlm_arm_from_settings(_settings()).roles}
    assert served == {
        "merged_vlm": "profile_vlm",
        "verification": "qwen",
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
        verification=SimpleNamespace(provider_id="qwen", model_id="qwen35-2b"),
        count_verification=None,
        merged_vlm=SimpleNamespace(mode="on", candidate_check=check),
        vlm_diagnostic=SimpleNamespace(
            enabled=diagnostic, provider="gemini_developer_api", model="gemini-x"
        ),
        placement_planning=SimpleNamespace(enabled=placement),
    )


# ----------------------------------------------------------------------------- the arm switch


def test_every_tracked_profile_but_the_labelled_overlay_keeps_the_arm_off() -> None:
    seen = 0
    for path in sorted((ROOT / "configs").rglob("*.yaml")):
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
        assert block["escalation"]["roles"][ARM_ROLE] == {"enabled": False}, path.name
        assert block["escalation"]["primary_vlm_arm"] == NULL_ARM, path.name
    assert seen >= 7


def test_no_tracked_non_example_profile_enables_the_arm() -> None:
    # Any YAML anywhere in the repository that sets the arm role on must be a labelled example.
    for path in sorted(ROOT.rglob("*.yaml")):
        if any(
            part in {".venv", ".tmp", "runs", "models", ".git", "node_modules"}
            for part in path.parts
        ):
            continue
        text = path.read_text(encoding="utf-8")
        if ARM_ROLE not in text:
            continue
        raw = yaml.safe_load(text)
        if not isinstance(raw, dict) or "claude" not in raw:
            continue
        roles = raw["claude"]["escalation"]["roles"]
        if roles[ARM_ROLE] == {"enabled": True}:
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


# ----------------------------------------------------------------------------- the ledger pin
# F1: the window is counted in one ledger file, so a profile that declares the arm must name
# exactly the ledger the registry granted it in (override: the spellings of that one file;
# refusal: any other file, case, alias or stream).

PINNED_SPELLINGS = (
    "runs/claude-provider/call-ledger.sqlite3",
    "./runs/claude-provider/call-ledger.sqlite3",
    "runs//claude-provider/./call-ledger.sqlite3",
    "runs\\claude-provider\\call-ledger.sqlite3",
)
OTHER_LEDGERS = (
    "runs/claude-provider/other-ledger.sqlite3",
    "./runs/claude-provider/call-ledger-2.sqlite3",
    "runs/other-provider/call-ledger.sqlite3",
    "runs/call-ledger.sqlite3",
    "runs/claude-provider/Call-Ledger.sqlite3",
    "runs/claude-provider/call-ledger.sqlite3.",
    "runs/claude-provider/call-ledger.sqlite3 ",
    "runs/claude-provider/call-ledger.sqlite3:stream",
    ".tmp/call-ledger.sqlite3",
    "/runs/claude-provider/call-ledger.sqlite3",
    "runs/claude-provider/../claude-provider/call-ledger.sqlite3",
)


@pytest.mark.parametrize("path", PINNED_SPELLINGS)
def test_the_arm_accepts_the_registered_ledger_in_any_plain_spelling(path: str) -> None:
    raw = arm_raw()
    raw["ledger"]["path"] = path

    assert ClaudeSettings.model_validate(raw).escalation.allows(ARM_ROLE)


@pytest.mark.parametrize("path", OTHER_LEDGERS)
def test_the_arm_refuses_any_other_ledger(path: str) -> None:
    raw = arm_raw()
    raw["ledger"]["path"] = path

    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_a_profile_without_the_arm_keeps_its_free_choice_of_ledger() -> None:
    raw = escalation_raw()
    raw["ledger"]["path"] = "./runs/claude-provider/other-ledger.sqlite3"

    assert ClaudeSettings.model_validate(raw).ledger.path.endswith("other-ledger.sqlite3")


def test_the_arm_refuses_the_pin_message_by_name() -> None:
    raw = arm_raw()
    raw["ledger"]["path"] = "./runs/claude-provider/other-ledger.sqlite3"

    with pytest.raises(ValidationError, match=r"claude\.ledger\.path"):
        ClaudeSettings.model_validate(raw)


def test_the_overlay_composes_only_with_the_committed_ledger() -> None:
    raw = overlaid()
    assert RuntimeSettings.model_validate(raw).claude is not None
    raw["claude"]["ledger"]["path"] = "./runs/claude-provider/second.sqlite3"

    with pytest.raises(ValidationError, match=r"claude\.ledger\.path"):
        RuntimeSettings.model_validate(raw)


# ----------------------------------------------------------------------------- the leaf rows

# key -> (a valid override, the values that must be refused)
ARM_VALUE_ROWS: dict[str, tuple[Any, tuple[Any, ...]]] = {
    "arm_id": (
        "haiku-other-arm",
        ("", "ab", "Haiku_Arm", "arm id", "../arm", "arm\x00id", "a" * 65, "arm/id", 7, None),
    ),
    "max_window_calls": (7, (0, -1, 61, 1000, True, 1.5, "60", None)),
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
    "authorizing_decision": ("412", ("411", "413", "", "0412", "decision-412", "٤١٢", 412, None)),
}


def test_every_arm_leaf_has_an_override_and_refusal_row() -> None:
    assert {f"primary_vlm_arm.{key}" for key in ARM_VALUE_ROWS} == set(ARM_ROWS)


@pytest.mark.parametrize("key", sorted(ARM_VALUE_ROWS))
def test_arm_value_override_and_refusal(key: str) -> None:
    override, invalid = ARM_VALUE_ROWS[key]

    configured = ClaudeSettings.model_validate(arm_raw(**{key: override}))
    assert getattr(configured.escalation.primary_vlm_arm, key) == override
    for value in invalid:
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(arm_raw(**{key: value}))


def test_the_window_may_be_smaller_than_the_decision_but_never_larger() -> None:
    ceiling = AUTHORIZED_ARM_CEILINGS["412"]

    for calls in (1, ceiling):
        assert ClaudeSettings.model_validate(arm_raw(max_window_calls=calls))
    with pytest.raises(ValidationError, match="ceiling"):
        ClaudeSettings.model_validate(arm_raw(max_window_calls=ceiling + 1))


def test_the_overlay_day_caps_follow_decision_423_and_are_profile_values() -> None:
    # No source ceiling caps the day shares: the overlay carries 30 and a profile may set others.
    budget = escalation(overlaid())["budget"]
    assert (budget["max_calls_per_day"], budget["max_calls_per_key_per_day"]) == (30, 30)

    raw = arm_raw()
    raw["escalation"]["budget"].update(max_calls_per_day=12, max_calls_per_key_per_day=20)
    configured = ClaudeSettings.model_validate(raw).escalation.budget
    assert (configured.max_calls_per_day, configured.max_calls_per_key_per_day) == (12, 20)

    for day, key in ((0, 30), (30, 0), (31, 30)):
        refused = arm_raw()
        refused["escalation"]["budget"].update(max_calls_per_day=day, max_calls_per_key_per_day=key)
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(refused)
    missing = arm_raw()
    del missing["escalation"]["budget"]["max_calls_per_day"]
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(missing)


@pytest.mark.parametrize("missing", sorted(NULL_ARM))
def test_a_half_declared_window_is_refused(missing: str) -> None:
    with pytest.raises(ValidationError, match="every field or none"):
        ClaudeSettings.model_validate(arm_raw(**{missing: None}))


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
    raw["merged_vlm"]["concepts"] = None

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
        return ClaudeArmAdmission(arm.authorizing_decision, arm.arm_id, arm.max_window_calls)

    for index in range(60):
        reserve(store, index, admission(first))
    with pytest.raises(ClaudeArmWindowExhaustedError):
        reserve(store, 60, admission(first))
    with pytest.raises(ClaudeLedgerError):
        reserve(store, 61, admission(second))

    status = store.arm_window_status("412")
    assert status is not None and (status.arm_id, status.used) == ("haiku-arm-one", 60)


# ----------------------------------------------------------------------------- composition


def compose(root: Path, raw: dict[str, Any], *, manifest: bytes | None = None) -> Any:
    paths(root)
    shutil.copytree(ROOT / "prompts", root / "prompts")
    target = root / "configs/evaluation"
    target.mkdir(parents=True, exist_ok=True)
    (target / MANIFEST.name).write_bytes(MANIFEST.read_bytes() if manifest is None else manifest)
    raw["correction"] = None
    loader, factory = DummySecretLoader(), FakeFactory(FakeClient())
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)
    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        merged_concept_source=ConceptSourceDouble(),
        merged_target=TARGET,
        merged_transport=TransportDouble(default=oracle({})),
        claude_client_factory=factory,
        secret_loader=loader,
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

    assert load_arm_job_manifest(root, arm).authorizing_decision == "412"
    outside = copy.deepcopy(arm_raw())
    outside["escalation"]["primary_vlm_arm"]["job_manifest_path"] = "./runs/jobs.json"
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(outside)
