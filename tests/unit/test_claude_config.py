"""Explicit configuration overrides/refusals and capability coverage (CPU only)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_capabilities import (
    ClaudeSetupError,
    load_capabilities,
    resolve_claude_storage,
)
from image_correction.claude_settings import (
    CLAUDE_CALL_ROLES,
    CLAUDE_EDIT_PLANNING_ROLES,
    CLAUDE_MARK_INVENTORY_ROLE,
    ClaudeSettings,
)
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.model_artifacts import APPROVED_VLM_GGUF_IDENTITIES
from image_correction.paths import ProjectPaths
from tests.config_factories import declared_vlm_identity, verification_settings
from tests.support.tracked_configs import tracked_configs
from tests.support.vlm_backend_profiles import with_claude_planner
from tests.unit.claude_fixtures import (
    ROOT,
    client,
    every_role_row,
    paths,
    priced_settings,
    profile,
    settings,
    with_price_row,
)
from tests.unit.test_claude_escalation import ESCALATION_LEAVES

# Every leaf setting is inventoried. Protocol fixed values have refusal-only
# overrides: accepting a non-default retry/attempt value would be a defect.
OVERRIDES: dict[str, tuple[Any, Any]] = {
    "model_id": ("claude-sonnet-5-5", "other-provider"),
    "api_key_file": ("./.secrets/test-owned-claude-key", "outside/key"),
    "base_url": ("https://example.invalid:8443", "http://example.invalid"),
    "request_timeout_seconds": (77.0, 0.0),
    "max_response_bytes": (4096, 0),
    "max_prompt_bytes": (2048, 0),
    "max_output_tokens": (1234, 0),
    "sampling_temperature": (1.0, -1.0),
    "response_format_mode": ("prompt_only", "invented"),
    "max_optional_parameters_per_object": (13, 0),
    "max_images": (5, 0),
    "max_total_image_bytes": (12345, 0),
    "image_transfer.max_transfer_bytes": (3_000_000, 0),
    "image_transfer.max_edge_px": (4000, 0),
    "image_transfer.min_edge_px": (256, 0),
    "image_transfer.max_aspect_error": (0.02, 0.0),
    "inference_geo": ("us", "invented"),
    "prompt_cache": ("system", "invented"),
    "prompt_cache_ttl": ("1h", "invented"),
    "capability_snapshot_path": ("./configs/providers/custom.json", "../outside.json"),
    "capability_snapshot_sha256": ("b" * 64, "bad"),
    "evidence_directory": ("./runs/claude-test-evidence", "./.tmp/evidence"),
    "ledger.path": ("./runs/other/ledger.sqlite3", "./.tmp/ledger.sqlite3"),
    "ledger.sqlite_driver": ("stdlib", "unselected"),
    "ledger.sqlite_minimum_version": ("3.50.7", "3.51"),
    "ledger.sqlite_accepted_risk": ("CPU test accepts old SQLite", " "),
    "ledger.busy_timeout_ms": (1200, 0),
    # Decision 314(1): no source ceiling, so the overrides sit above the former 60/20 clamps.
    "ledger.max_successful_calls": (90, 0),
    "ledger.max_api_errors": (35, 0),
    "ledger.escalation_window_seconds": (3600, 0),
    "ledger.role_limits.planner": (10, 0),
    "ledger.role_limits.audit": (11, 0),
    "ledger.role_limits.verification": (12, -1),
    # Decision 589: the reader window; any value but 0 needs the reader role on (set below).
    "ledger.role_limits.reader": (13, -1),
    "thinking_evidence.max_bytes_per_call": (1234, 0),
}
# Decision 540: effort and thinking are one row per call role; every row has its own override
# and refusal (the budget leaf has its own test, the enabled switch is in the boolean test).
ROLE_INFERENCE_ROWS: dict[str, tuple[Any, Any]] = {
    "thinking_mode": ("disabled", "invented"),
    "thinking_display": ("summarized", "invented"),
    "effort": ("low", "invented"),
}
for _role in CLAUDE_CALL_ROLES:
    for _field, _pair in ROLE_INFERENCE_ROWS.items():
        OVERRIDES[f"role_inference.{_role}.{_field}"] = _pair


def with_role(role: str, **fields: Any) -> dict[str, Any]:
    """A ``role_inference`` update: the profile's table with ``fields`` changed on one row."""

    table = profile()["role_inference"]
    table[role] = {**table[role], **fields}
    return {"role_inference": table}


def set_leaf(value: dict[str, Any], key: str, item: Any) -> None:
    target = value
    parts = key.split(".")
    for part in parts[:-1]:
        target = target[part]
    target[parts[-1]] = item


@pytest.mark.parametrize("key", OVERRIDES)
def test_every_config_leaf_has_override_and_refusal(key: str) -> None:
    override, invalid = OVERRIDES[key]
    raw = profile() | {"role_inference": every_role_row()}
    if key in {"prompt_cache", "prompt_cache_ttl"}:
        raw["prompt_cache"] = "system"
        raw["prompt_cache_ttl"] = "5m"
    if key.endswith(".thinking_mode"):
        set_leaf(raw, key.replace("thinking_mode", "thinking_display"), None)
    if key.endswith(".thinking_display"):
        # A row asking for summarized thinking needs the store (and the store needs such a row).
        raw["thinking_evidence"]["enabled"] = True
    if key == "ledger.max_successful_calls":
        raw["ledger"]["role_limits"] = {
            "planner": 90,
            "audit": 90,
            "verification": 90,
            "reader": 0,
        }
    if key == "ledger.role_limits.reader":
        raw["roles"]["reader"]["enabled"] = True
    if key == "model_id":
        # A priced model, so the refusal below is the id pattern, not the price row.
        with_price_row(raw, override)
    set_leaf(raw, key, override)
    configured = ClaudeSettings.model_validate(raw)
    target = configured.model_dump()
    for part in key.split("."):
        target = target[part]
    assert target == override
    set_leaf(raw, key, invalid)
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "key,value",
    [
        ("sdk_max_retries", -1),
        ("sdk_max_retries", False),
        ("sdk_max_retries", "1"),
        # Removed: the attempt count is 1 + sdk_max_retries, so a profile cannot restate it.
        ("max_attempts_per_call", 1),
    ],
)
def test_one_attempt_and_an_invalid_retry_count_are_refused(key: str, value: Any) -> None:
    raw = profile()
    raw[key] = value
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("retries", [1, 3])
def test_sdk_retries_are_a_profile_value_reserved_per_call(retries: int) -> None:
    # Decision 321(2): a non-default retry count loads and every call reserves its worst case.
    raw = profile()
    raw["sdk_max_retries"] = retries
    settings = ClaudeSettings.model_validate(raw)
    assert (settings.sdk_max_retries, settings.attempts_per_call) == (retries, 1 + retries)
    raw.pop("sdk_max_retries")
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "key",
    [
        "enabled",
        "roles.planner_primary.enabled",
        "roles.audit.enabled",
        "roles.verification.enabled",
        "roles.reader.enabled",
        "thinking_evidence.enabled",
    ],
)
def test_boolean_switch_override_and_refusal(key: str) -> None:
    raw = profile()
    if key == "roles.reader.enabled":
        # Decision 589: the switch follows its window; the strict-bool refusal is the same.
        raw["ledger"]["role_limits"]["reader"] = 5
        set_leaf(raw, key, True)
        assert ClaudeSettings.model_validate(raw).roles.reader.enabled is True
        set_leaf(raw, key, "true")
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)
        return
    if key == "thinking_evidence.enabled":
        # On exactly when a row asks for summarized thinking.
        raw["role_inference"]["planner"]["thinking_display"] = "summarized"
        set_leaf(raw, key, True)
        ClaudeSettings.model_validate(raw)
        set_leaf(raw, key, False)
        with pytest.raises(ValidationError, match=r"thinking_evidence\.enabled must be on"):
            ClaudeSettings.model_validate(raw)
        set_leaf(raw, key, "true")
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)
        return
    if key == "enabled":
        for role in raw["roles"].values():
            role["enabled"] = False
        raw["enabled"] = False
    else:
        set_leaf(raw, key, False)
    ClaudeSettings.model_validate(raw)
    set_leaf(raw, key, "true")
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_the_reader_switch_and_its_window_are_on_together_or_off_together() -> None:
    # Decision 589: ``role_limits.reader`` 0 is the only value of a role that is off.
    raw = profile()
    raw["roles"]["reader"]["enabled"] = True
    with pytest.raises(ValidationError, match=r"roles\.reader\.enabled exactly when"):
        ClaudeSettings.model_validate(raw)
    raw["ledger"]["role_limits"]["reader"] = 5
    configured = ClaudeSettings.model_validate(raw)
    assert configured.roles.allows("reader") and configured.ledger.role_limits.reader == 5
    raw["roles"]["reader"]["enabled"] = False
    with pytest.raises(ValidationError, match=r"roles\.reader\.enabled exactly when"):
        ClaudeSettings.model_validate(raw)
    # An unlimited reader window is a window, never read as "off": it needs the switch on, and
    # under a finite global ceiling it does not fit, like every other role window.
    raw["roles"]["reader"]["enabled"] = True
    raw["ledger"]["role_limits"]["reader"] = None
    with pytest.raises(ValidationError, match="role limits must fit"):
        ClaudeSettings.model_validate(raw)
    raw["ledger"]["role_limits"]["reader"] = raw["ledger"]["max_successful_calls"] + 1
    with pytest.raises(ValidationError, match="role limits must fit"):
        ClaudeSettings.model_validate(raw)


def test_the_reader_role_has_its_own_inference_row_and_switch() -> None:
    raw = profile()
    del raw["role_inference"]["reader"]
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)
    raw = profile()
    del raw["roles"]["reader"]
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_planner_primary_repair_attempts_override_and_refusals() -> None:
    raw = profile()
    assert raw["roles"]["planner_primary"]["repair_attempts"] == 0
    assert ClaudeSettings.model_validate(raw).roles.planner_primary.repair_attempts == 0
    raw["roles"]["planner_primary"]["repair_attempts"] = 1
    assert ClaudeSettings.model_validate(raw).roles.planner_primary.repair_attempts == 1
    for bad in (2, -1, "1", True, 1.0, None):
        raw["roles"]["planner_primary"]["repair_attempts"] = bad
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)
    del raw["roles"]["planner_primary"]["repair_attempts"]
    with pytest.raises(ValidationError, match="declare every setting"):
        ClaudeSettings.model_validate(raw)


FRESH_KEYS = (
    "max_fresh_attempts_after_unusable_reply",
    "max_fresh_attempts_after_safety_block",
)


@pytest.mark.parametrize("key", FRESH_KEYS)
def test_planner_primary_fresh_attempts_override_and_refusals(key: str) -> None:
    raw = profile()
    assert raw["roles"]["planner_primary"][key] == 0
    assert ClaudeSettings.model_validate(raw).roles.planner_primary.calls_per_job == 1
    raw["roles"]["planner_primary"].update(enabled=True, repair_attempts=1, **{key: 2})
    primary = ClaudeSettings.model_validate(raw).roles.planner_primary
    assert getattr(primary, key) == 2
    assert primary.calls_per_job == 4
    # The upper bound is the profile-level chain check (see test_planner_fresh_attempts).
    for bad in (-1, "1", True, 1.0, None):
        raw["roles"]["planner_primary"][key] = bad
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)
    del raw["roles"]["planner_primary"][key]
    with pytest.raises(ValidationError, match="declare every setting"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("key", FRESH_KEYS)
def test_planner_fresh_attempts_require_the_primary_role_to_be_enabled(key: str) -> None:
    raw = profile()
    raw["roles"]["planner_primary"].update(enabled=False, repair_attempts=0, **{key: 1})
    with pytest.raises(ValidationError, match="fresh attempts need the primary planner role"):
        ClaudeSettings.model_validate(raw)


def test_planner_repair_requires_the_primary_role_to_be_enabled() -> None:
    raw = profile()
    raw["roles"]["planner_primary"].update(enabled=False, repair_attempts=1)
    with pytest.raises(ValidationError, match="repair needs the primary planner role"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("role", CLAUDE_CALL_ROLES)
def test_enabled_thinking_budget_is_validated_and_not_ignored(role: str) -> None:
    raw = profile() | {"role_inference": every_role_row()}
    row = raw["role_inference"][role]
    row.update(thinking_mode="enabled", thinking_budget_tokens=2048)
    configured = ClaudeSettings.model_validate(raw)
    row_after = configured.role_inference.for_role(role)  # type: ignore[arg-type]
    assert row_after.thinking_budget_tokens == 2048
    # The budget must stay below max_output_tokens, which thinking counts toward.
    for budget in (0, raw["max_output_tokens"], None):
        row["thinking_budget_tokens"] = budget
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)
    # A budget on any mode but enabled is an ignored setting, refused.
    row.update(thinking_mode="adaptive", thinking_budget_tokens=2048)
    with pytest.raises(ValidationError, match="applies only to enabled"):
        ClaudeSettings.model_validate(raw)


def test_every_declared_leaf_has_a_tracked_override_row() -> None:
    def leaves(value: dict[str, Any], prefix: str = "") -> set[str]:
        result: set[str] = set()
        for key, item in value.items():
            name = f"{prefix}.{key}" if prefix else key
            result.update(leaves(item, name) if isinstance(item, dict) else {name})
        return result

    covered = (
        set(OVERRIDES)
        | {"enabled", "sdk_max_retries", "thinking_evidence.enabled"}
        | {"role_response_format_modes.reader"}
        | {f"role_inference.{role}.thinking_budget_tokens" for role in CLAUDE_CALL_ROLES}
        | {"approved_model_ids"}
        | {"roles.planner_primary.repair_attempts"}
        | {f"roles.planner_primary.{key}" for key in FRESH_KEYS}
        | {
            f"roles.{role}.enabled"
            for role in ("planner_primary", "audit", "verification", "reader")
        }
        # Decision 236 leaves have their rows in test_claude_escalation.
        | {f"escalation.{leaf}" for leaf in ESCALATION_LEAVES}
    )
    # The USD guard leaves (decision 297c) are tracked in test_claude_usd_budget.py.
    declared = leaves(profile() | {"role_inference": every_role_row()})
    assert {item for item in declared if ".budget.usd." not in f".{item}"} == covered


def test_approved_model_ids_override_and_refusals() -> None:
    # Decision 316(3): the approved list replaces the former Haiku-only Literal; a non-default
    # list admits another approved, priced model and every malformed list is refused.
    raw = with_price_row(profile(), "claude-sonnet-5-5")
    raw["model_id"] = "claude-sonnet-5-5"
    configured = ClaudeSettings.model_validate(raw)
    assert configured.approved_model_ids == ("claude-haiku-5-5", "claude-sonnet-5-5")
    assert configured.model_id == "claude-sonnet-5-5"
    for bad, message in (
        ([], "at least 1"),
        (["claude-haiku-5-5"], "claude.model_id is not in claude.approved_model_ids"),
        (["claude-sonnet-5-5", "claude-sonnet-5-5"], "must not repeat a model"),
        (["claude-sonnet-5-5", "gpt-5"], "must be Claude model ids"),
        (["claude-sonnet-5-5", "Claude-Haiku-5-5"], "must be Claude model ids"),
        ("claude-sonnet-5-5", "tuple"),
    ):
        raw["approved_model_ids"] = bad
        with pytest.raises(ValidationError, match=message):
            ClaudeSettings.model_validate(raw)
    del raw["approved_model_ids"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("key", ["sqlite_driver", "sqlite_minimum_version", "sqlite_accepted_risk"])
def test_claude_ledger_missing_driver_policy_refuses(key: str) -> None:
    raw = profile()
    del raw["ledger"][key]
    with pytest.raises(ValidationError, match="declare every setting"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"])
def test_committed_snapshot_model_coverage(tmp_path: Path, model: str) -> None:
    model_info = load_capabilities(paths(tmp_path), priced_settings(model_id=model))
    assert model_info.max_input_tokens == 1_000_000 and model_info.max_output_tokens == 128_000
    assert (
        model_info.checked_on == "2026-10-08" and model_info.qualification == "not_live_qualified"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"model_id": "claude-uncovered-5-5"},
        {"capability_snapshot_sha256": "0" * 64},
        {"max_output_tokens": 128001},
        {"max_images": 601},
        {"max_total_image_bytes": 32000001},
        {"image_transfer": {**profile()["image_transfer"], "max_transfer_bytes": 8_000_000}},
        # One byte over the base64 bound: 4 * ceil(7_500_001 / 3) = 10_000_004 > 10_000_000.
        {"image_transfer": {**profile()["image_transfer"], "max_transfer_bytes": 7_500_001}},
        {"image_transfer": {**profile()["image_transfer"], "max_edge_px": 8001}},
        # Decision 540: any one row outside the snapshot is refused, whichever role it is.
        *(
            with_role(role, thinking_mode="enabled", thinking_budget_tokens=1024)
            for role in ("planner", "model_memory_confirm")
        ),
        *(with_role(role, effort="xhigh") for role in ("planner", "count", "concept_card")),
        {"sampling_temperature": 0.5},
        with_role("verification", thinking_mode="disabled", thinking_display=None, effort="max"),
    ],
)
def test_capability_mismatch_refuses_before_client_creation(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    with pytest.raises(ClaudeSetupError):
        client(tmp_path, configured=priced_settings(**change))


def test_the_base64_bound_accepts_exactly_7_500_000_transfer_bytes(tmp_path: Path) -> None:
    # 4 * ceil(7_500_000 / 3) = 10_000_000 is the documented base64 maximum (inclusive).
    bounded = {**profile()["image_transfer"], "max_transfer_bytes": 7_500_000}
    stage, _, _ = client(tmp_path, configured=priced_settings(image_transfer=bounded))
    assert stage.settings.image_transfer.max_transfer_bytes == 7_500_000


@pytest.mark.parametrize(
    "change",
    [
        {"lifecycle": "retired"},
        {"vision": False},
        {"structured_output": False},
        {"thinking_types": []},
        {"effort_levels": []},
    ],
)
def test_snapshot_capabilities_are_enforced(tmp_path: Path, change: dict[str, Any]) -> None:
    project_paths = paths(tmp_path)
    snapshot = tmp_path / "configs/providers/claude-capabilities-20261008.json"
    data = json.loads(snapshot.read_text(encoding="utf-8"))
    data["models"][0].update(change)
    snapshot.write_text(json.dumps(data), encoding="utf-8")
    configured = settings(
        capability_snapshot_sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        **with_role("planner", effort="low"),
    )
    with pytest.raises(ClaudeSetupError):
        load_capabilities(project_paths, configured)


def test_snapshot_mutation_and_path_overrides_are_bound(tmp_path: Path) -> None:
    project_paths = paths(tmp_path)
    snapshot = tmp_path / "configs/providers/claude-capabilities-20261008.json"
    raw = snapshot.read_bytes()
    custom = snapshot.with_name("custom.json")
    custom.write_bytes(raw)
    configured = settings(
        capability_snapshot_path="./configs/providers/custom.json",
        ledger={**profile()["ledger"], "path": "./runs/other/ledger.sqlite3"},
        evidence_directory="./runs/custom",
    )
    assert load_capabilities(project_paths, configured).model_id == configured.model_id
    storage = resolve_claude_storage(project_paths, configured)
    assert storage["claude_call_ledger"] == tmp_path / "runs/other/ledger.sqlite3"
    assert storage["claude_evidence"] == tmp_path / "runs/custom"
    custom.write_bytes(raw + b" ")
    with pytest.raises(ClaudeSetupError):
        load_capabilities(project_paths, configured)


def test_platform_neutral_path_normalization_and_traversal(tmp_path: Path) -> None:
    project_paths = paths(tmp_path)
    raw = profile()
    raw["ledger"]["path"] = r".\runs\claude\ledger.sqlite3"
    raw["evidence_directory"] = r".\runs\claude\evidence"
    raw["capability_snapshot_path"] = r".\configs\providers\claude-capabilities-20261008.json"
    configured = ClaudeSettings.model_validate(raw)
    assert (
        resolve_claude_storage(project_paths, configured)["claude_call_ledger"]
        == tmp_path / "runs/claude/ledger.sqlite3"
    )
    for path in ("../runs/ledger.sqlite3", "C:/outside/ledger.sqlite3", "./runs/../ledger.sqlite3"):
        raw["ledger"]["path"] = path
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)


def test_all_settings_must_be_explicit() -> None:
    for key in profile():
        raw = profile()
        del raw[key]
        with pytest.raises(ValidationError):
            ClaudeSettings.model_validate(raw)


def test_cloud_role_security_and_one_backend_planner() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["claude"] = profile()
    raw["claude"]["roles"]["audit"]["enabled"] = False
    raw["claude"]["roles"]["verification"]["enabled"] = False
    # The planner is bound to the Claude backend alone (decision 1011).
    raw = with_claude_planner(raw)
    raw["policy"]["allow_cloud"] = False
    with pytest.raises(ValidationError, match="allow_cloud"):
        RuntimeSettings.model_validate(raw)
    raw["policy"]["allow_cloud"] = True
    RuntimeSettings.model_validate(raw)
    # A Claude planner whose grant is off is refused: no other provider answers in its place.
    raw["claude"]["roles"]["planner_primary"]["enabled"] = False
    with pytest.raises(ValidationError, match="planner"):
        RuntimeSettings.model_validate(raw)
    raw["claude"]["roles"]["planner_primary"]["enabled"] = True
    # The retired keys are refused, never read (decision 1011).
    raw["requirement_planner"]["gemini_fallback"] = {"enabled": True}
    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        RuntimeSettings.model_validate(raw)


def test_credential_role_reuse_refuses_without_reading_files() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["claude"]["api_key_file"] = raw["editor"]["gemini"]["api_key_file"]
    with pytest.raises(ValidationError, match="credential roles"):
        RuntimeSettings.model_validate(raw)


def test_tracked_profiles_default_off_and_old_hash_shapes_preserved() -> None:
    for name in ("dev", "linux-h200", "claude-vlm.example"):
        resolved = load_runtime_settings(f"configs/{name}.yaml", ROOT)
        assert resolved.settings.claude is not None and not resolved.settings.claude.enabled
        assert resolved.settings.claude.model_id == "claude-haiku-5-5"
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    del raw["claude"]
    assert "claude" not in RuntimeSettings.model_validate(raw).model_dump(mode="json")


@pytest.mark.parametrize("scope", ["trust_all", "model", "provider"])
def test_verification_scope_override_is_explicit(scope: str) -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["verification"]["independence_scope"] = scope
    assert RuntimeSettings.model_validate(raw).verification.independence_scope == scope


@pytest.mark.parametrize("value", [None, "unknown", "Model", 1, True, "", "model\u200b"])
def test_verification_scope_refuses_invalid_value(value: object) -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["verification"]["independence_scope"] = value
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_verification_scope_has_no_source_default() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    del raw["verification"]
    with pytest.raises(ValidationError, match="verification"):
        RuntimeSettings.model_validate(raw)
    raw["verification"] = {}
    with pytest.raises(ValidationError, match="independence_scope"):
        RuntimeSettings.model_validate(raw)


def test_every_committed_runtime_profile_declares_verifier_trust() -> None:
    for path in tracked_configs(ROOT, "*.yaml"):
        # Local copies (``*.local.yaml``) are untracked, per-machine files that are ignored only
        # through ``.git/info/exclude``; the test covers the tracked profiles.
        if path.name.endswith(".local.yaml"):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("schema_version") == "0.5" and "profile" in raw:
            # The trust block is the same everywhere; the model is the profile's own VLM (the
            # admin's choice, decisions 454/457), never one id pinned across every profile.
            declared = declared_vlm_identity(raw)
            if declared is None:
                # No VLM declared: the loader's own rule, an approved VLM id.
                assert raw["verification"]["model_id"] in APPROVED_VLM_GGUF_IDENTITIES, path
                declared = raw["verification"]["model_id"]
            # Decision 483 (supersedes the batch A scope model): the H200 profile's one 27B model
            # plans and verifies (same_model, labelled in every report) under trust_all, like
            # every other profile.
            assert raw["verification"] == verification_settings("trust_all", model_id=declared), (
                path
            )


def test_fable_documented_fact_is_bound_but_incomplete_model_refuses(tmp_path: Path) -> None:
    raw = json.loads(
        (ROOT / "configs/providers/claude-capabilities-20261008.json").read_text(encoding="utf-8")
    )
    fact = raw["documented_exclusions"][0]
    assert fact["model_id"] == "claude-fable-5-1" and fact["thinking_always_on"] is True
    assert fact["checked_on"] == "2026-10-08"
    with pytest.raises(ClaudeSetupError, match="not covered"):
        load_capabilities(paths(tmp_path), priced_settings(model_id="claude-fable-5-1"))


@pytest.mark.parametrize("mode,ttl", [("off", "5m"), ("system", None)])
def test_cache_ttl_cannot_be_hidden_or_ignored(mode: str, ttl: str | None) -> None:
    with pytest.raises(ValidationError, match="cache TTL"):
        settings(prompt_cache=mode, prompt_cache_ttl=ttl)


def test_snapshot_identity_uses_committed_lf_bytes() -> None:
    data = (ROOT / "configs/providers/claude-capabilities-20261008.json").read_bytes()
    assert b"\r" not in data
    assert hashlib.sha256(data).hexdigest() == profile()["capability_snapshot_sha256"]


@pytest.mark.parametrize(
    "value",
    [{}, {"reader": "json_schema"}, {"planner": "prompt_only", "reader": "json_schema"}],
)
def test_role_response_format_modes_accepts_explicit_role_overrides(
    value: dict[str, str],
) -> None:
    configured = settings(response_format_mode="prompt_only", role_response_format_modes=value)
    assert configured.role_response_format_modes == value
    assert configured.effective_response_format_mode("reader") == value.get("reader", "prompt_only")
    assert configured.effective_response_format_mode("planner") == value.get(
        "planner", "prompt_only"
    )


def test_role_response_format_modes_has_no_source_default_and_refuses_unknown_role() -> None:
    raw = profile()
    del raw["role_response_format_modes"]
    with pytest.raises(ValidationError, match="declare every setting"):
        ClaudeSettings.model_validate(raw)
    with pytest.raises(ValueError, match="unknown Claude role"):
        settings().effective_response_format_mode("invented")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        "json_schema",
        [("reader", "json_schema")],
        {"invented": "json_schema"},
        {1: "json_schema"},
        {"reader": "invented"},
        {"reader": None},
        {"reader": True},
    ],
)
def test_role_response_format_modes_refuses_invalid_values(bad: object) -> None:
    raw = profile()
    raw["role_response_format_modes"] = bad
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_capability_check_covers_effective_role_response_format_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_paths = paths(tmp_path)
    snapshot = tmp_path / "configs/providers/claude-capabilities-20261008.json"
    data = json.loads(snapshot.read_text(encoding="utf-8"))
    data["models"][0]["structured_output"] = False
    snapshot.write_text(json.dumps(data), encoding="utf-8")
    digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()

    # Global prompt_only is not enough when any role overrides back to json_schema.
    mixed = settings(
        capability_snapshot_sha256=digest,
        response_format_mode="prompt_only",
        role_response_format_modes={"reader": "json_schema"},
    )
    with pytest.raises(ClaudeSetupError, match="structured output"):
        load_capabilities(project_paths, mixed)

    # The check resolves through the one helper: a helper answering json_schema is refused even
    # though the raw fields say prompt_only everywhere.
    monkeypatch.setattr(
        ClaudeSettings, "effective_response_format_mode", lambda _self, _role: "json_schema"
    )
    with pytest.raises(ClaudeSetupError, match="structured output"):
        load_capabilities(
            project_paths,
            settings(
                capability_snapshot_sha256=digest,
                response_format_mode="prompt_only",
                role_response_format_modes={},
            ),
        )
    monkeypatch.undo()

    all_prompt_only = settings(
        capability_snapshot_sha256=digest,
        response_format_mode="prompt_only",
        role_response_format_modes={},
    )
    assert load_capabilities(project_paths, all_prompt_only).structured_output is False


OPT_IN_ROLES = (*CLAUDE_EDIT_PLANNING_ROLES, CLAUDE_MARK_INVENTORY_ROLE)


def rows_without_opt_in() -> dict[str, Any]:
    """The profile's ``role_inference`` with the keys of the three opt-in rows removed."""

    return {role: row for role, row in every_role_row().items() if role not in OPT_IN_ROLES}


def unstructured_snapshot(root: Path) -> tuple[ProjectPaths, str]:
    """A test-local snapshot whose first model lacks structured output, with its digest."""

    project_paths = paths(root)
    snapshot = root / "configs/providers/claude-capabilities-20261008.json"
    data = json.loads(snapshot.read_text(encoding="utf-8"))
    data["models"][0]["structured_output"] = False
    snapshot.write_text(json.dumps(data), encoding="utf-8")
    return project_paths, hashlib.sha256(snapshot.read_bytes()).hexdigest()


def test_a_profile_without_the_opt_in_rows_and_grants_loads(tmp_path: Path) -> None:
    configured = settings(role_inference=rows_without_opt_in())
    assert not set(OPT_IN_ROLES) & set(configured.role_inference.declared_roles)
    assert not any(configured.escalation.allows(role) for role in OPT_IN_ROLES)
    assert load_capabilities(paths(tmp_path), configured).structured_output is True


@pytest.mark.parametrize("role", CLAUDE_EDIT_PLANNING_ROLES)
@pytest.mark.parametrize("row", ["absent", "null", "declared"])
def test_a_format_override_for_an_edit_planning_role_needs_structured_output(
    tmp_path: Path, role: str, row: str
) -> None:
    project_paths, digest = unstructured_snapshot(tmp_path)
    table = rows_without_opt_in()
    if row != "absent":
        table[role] = every_role_row()[role] if row == "declared" else None
    base = {
        "capability_snapshot_sha256": digest,
        "response_format_mode": "prompt_only",
        "role_inference": table,
    }
    load_capabilities(project_paths, settings(**base, role_response_format_modes={}))
    with pytest.raises(ClaudeSetupError, match="structured output"):
        load_capabilities(
            project_paths, settings(**base, role_response_format_modes={role: "json_schema"})
        )


@pytest.mark.parametrize("role", CLAUDE_EDIT_PLANNING_ROLES)
def test_an_edit_planning_role_without_a_row_is_checked_for_the_inherited_format(
    tmp_path: Path, role: str
) -> None:
    project_paths, digest = unstructured_snapshot(tmp_path)
    others = {name: "prompt_only" for name in CLAUDE_CALL_ROLES if name != role}
    base = {
        "capability_snapshot_sha256": digest,
        "response_format_mode": "json_schema",
        "role_inference": rows_without_opt_in(),
    }
    with pytest.raises(ClaudeSetupError, match="structured output"):
        load_capabilities(project_paths, settings(**base, role_response_format_modes=others))
    load_capabilities(
        project_paths,
        settings(**base, role_response_format_modes={**others, role: "prompt_only"}),
    )


def test_the_mark_inventory_format_is_checked_once_its_row_is_declared(tmp_path: Path) -> None:
    # Without its row the role cannot be granted (``test_cloud_mark_inventory``), so no call
    # uses the override.
    project_paths, digest = unstructured_snapshot(tmp_path)
    role = CLAUDE_MARK_INVENTORY_ROLE
    base = {
        "capability_snapshot_sha256": digest,
        "response_format_mode": "prompt_only",
        "role_response_format_modes": {role: "json_schema"},
    }
    table = rows_without_opt_in()
    load_capabilities(project_paths, settings(**base, role_inference=table))
    table[role] = every_role_row()[role]
    with pytest.raises(ClaudeSetupError, match="structured output"):
        load_capabilities(project_paths, settings(**base, role_inference=table))


@pytest.mark.parametrize("role", OPT_IN_ROLES)
@pytest.mark.parametrize(
    ("fields", "match"),
    [
        ({"thinking_mode": "enabled", "thinking_budget_tokens": 1024}, "thinking type"),
        ({"effort": "xhigh"}, "effort level"),
    ],
)
def test_a_declared_opt_in_row_outside_the_snapshot_is_refused(
    tmp_path: Path, role: str, fields: dict[str, Any], match: str
) -> None:
    table = rows_without_opt_in()
    table[role] = {**every_role_row()[role], **fields}
    with pytest.raises(ClaudeSetupError, match=f"{role} {match}"):
        load_capabilities(paths(tmp_path), settings(role_inference=table))
