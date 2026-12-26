"""R3-VERIFIER-SELECT: explicit verifier selection, load-time cross-checks, switch report.

CPU only. Claude and Qwen transports are labelled test doubles; nothing opens a socket,
reads a credential or spends a call.
"""

from __future__ import annotations

import copy
import importlib.metadata
import inspect
import math
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.verifier_switch as switch_module
import image_correction.visual_composition as composition_module
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_runtime import verified_claude_runtime_revision
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    VerificationSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.model_artifacts import APPROVED_QWEN_MODEL_ID
from image_correction.qwen_client import qwen_client_config_from_settings
from image_correction.r1_cli_manifests import _replay_verifier
from image_correction.verifier_switch import (
    DECISION_198,
    SwitchCriterion,
    VerifierMeasurementRecord,
    clopper_pearson_upper,
    switch_report,
)
from image_correction.visual_composition import (
    visual_pipeline_verifier_from_settings,
    visual_verifier_settings_from_runtime,
)
from image_correction.visual_verifier import VisualVerifierSettings
from tests.config_factories import (
    declared_vlm_identity,
    verification_identity_problem,
    verification_settings,
)
from tests.support.cloud_verifier_stack import relative_unverified
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import tracked_configs
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.claude_fixtures import ROOT, profile
from tests.unit.test_visual_composition import _editor_inputs, _review_bundle

Mutation = Callable[[dict[str, Any]], None]


def dev_raw() -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    # These tests move the verifier to a cloud provider, so method B runs off (G2k).
    return relative_unverified(raw)


def agree_planner_chain(raw: dict[str, Any]) -> None:
    """Decision 1011: an enabled Claude planner role binds the planner to the Claude backend alone.

    The planner role names exactly one backend; the other used roles follow the verifier switch
    (``bind_used_roles`` rebinds a role whose fields say Claude).
    """

    if raw["claude"]["roles"]["planner_primary"]["enabled"]:
        planner = raw["requirement_planner"]
        planner["planner_provider_id"] = "claude"
        planner["local_attempts"] = None
        planner["gemini_planner"] = None
        raw["vlm_backends"]["claude_haiku"] = {
            "provider": "claude",
            "model_id": raw["claude"]["model_id"],
            "connection": None,
            "capabilities": {
                "image_input": True,
                "structured_output": "json_schema",
                "max_images": 20,
            },
        }
        raw["vlm_role_backends"]["edit_planner"] = "claude_haiku"


def claude_api_raw() -> dict[str, Any]:
    """A fully agreeing claude-api selection (the committed switch edit, test-owned)."""

    raw = dev_raw()
    raw["claude"] = profile()
    raw["claude"]["roles"]["audit"]["enabled"] = False
    agree_planner_chain(raw)
    raw["policy"]["allow_cloud"] = True
    raw["verification"] = verification_settings(
        "trust_all",
        provider_id="claude",
        model_id=raw["claude"]["model_id"],
        timeout_seconds=raw["claude"]["request_timeout_seconds"],
    )
    raw["verification"]["attesting_providers"] = ["local", "claude"]
    return bind_used_roles(raw)


def claude_timeout() -> float:
    value = profile()["request_timeout_seconds"]
    assert isinstance(value, float)
    return value


# --- Premortem attack table (decision 130): every row must be refused at load. ----------


def _drop(key: str) -> Mutation:
    def apply(raw: dict[str, Any]) -> None:
        del raw["verification"][key]

    return apply


def _set(key: str, value: object) -> Mutation:
    def apply(raw: dict[str, Any]) -> None:
        raw["verification"][key] = value

    return apply


def _drop_block(raw: dict[str, Any]) -> None:
    del raw["verification"]


def _replace_block(value: object) -> Mutation:
    def apply(raw: dict[str, Any]) -> None:
        raw["verification"] = value

    return apply


def _drop_claude(raw: dict[str, Any]) -> None:
    raw["claude"] = None


def _disable_claude(raw: dict[str, Any]) -> None:
    raw["claude"]["enabled"] = False
    for role in raw["claude"]["roles"].values():
        role["enabled"] = False


def _qwen_with_claude_role(raw: dict[str, Any]) -> None:
    raw["policy"]["allow_cloud"] = True
    raw["claude"] = profile()
    raw["claude"]["roles"]["audit"]["enabled"] = False


def _claude_api_without(path: tuple[str, ...], value: object) -> Mutation:
    def apply(raw: dict[str, Any]) -> None:
        target = raw
        for part in path[:-1]:
            target = target[part]
        target[path[-1]] = value

    return apply


def _legacy_protocol(raw: dict[str, Any]) -> None:
    raw["vision"]["verification_protocol"] = "observation_first_v1"


ATTACKS: list[tuple[str, str, Mutation, str]] = [
    # (attack id, base profile, mutation, expected message fragment)
    # Identity and binding: no silent inheritance from vision.* or claude.*.
    # Decision 1011: ``verification.provider_id`` and ``model_id`` are compiled from the
    # ``edit_verifier`` binding when omitted (see the compile test below), so no row omits them.
    ("omit_protocol", "qwen", _drop("protocol"), "protocol"),
    ("omit_timeout", "qwen", _drop("timeout_seconds"), "timeout_seconds"),
    ("omit_scope", "qwen", _drop("independence_scope"), "independence_scope"),
    ("omit_block", "qwen", _drop_block, "verification"),
    ("empty_block", "qwen", _replace_block({}), "provider_id"),
    ("null_block", "qwen", _replace_block(None), "verification"),
    # Provider and model mismatch (premortem names are corrected to the canonical id).
    (
        "claude_with_qwen_model",
        "claude",
        _set("model_id", APPROVED_QWEN_MODEL_ID),
        "claude.model_id",
    ),
    ("qwen_with_claude_model", "qwen", _set("model_id", "claude-haiku-5-5"), "qwen35-2b"),
    ("qwen_with_stale_spelling", "qwen", _set("model_id", "qwen3.5-2b"), "qwen35-2b"),
    ("qwen_with_upper_case", "qwen", _set("model_id", "Qwen35-2B"), "model_id"),
    ("qwen_with_zero_width", "qwen", _set("model_id", "qwen35-2b​"), "model_id"),
    (
        "claude_with_other_claude_model",
        "claude",
        _set("model_id", "claude-sonnet-5-5"),
        "claude.model_id",
    ),
    ("empty_model_id", "qwen", _set("model_id", ""), "model_id"),
    ("non_string_model_id", "qwen", _set("model_id", 35), "model_id"),
    # Unallowlisted or spoofed provider spellings.
    # Decision 526: ``gemini`` verifies inside its own window, which the dev profile lacks.
    ("provider_gemini", "qwen", _set("provider_id", "gemini"), "gemini requires"),
    # ``claude`` is a current id, but the dev profile keeps Claude off: the selection disagrees.
    ("provider_claude_with_claude_off", "qwen", _set("provider_id", "claude"), "allow_cloud"),
    # Decision 456: the retired spellings are refused in a new profile, never mapped.
    ("provider_retired_qwen", "qwen", _set("provider_id", "qwen"), "vlm_provider_legacy_id"),
    (
        "provider_retired_claude_api",
        "claude",
        _set("provider_id", "claude-api"),
        "vlm_provider_legacy_id",
    ),
    (
        "provider_retired_vlm_role",
        "qwen",
        _set("provider_id", "vlm-role"),
        "vlm_provider_legacy_id",
    ),
    ("attesting_omitted", "qwen", _drop("attesting_providers"), "attesting_providers"),
    ("attesting_null", "qwen", _set("attesting_providers", None), "attesting_providers"),
    ("attesting_string", "qwen", _set("attesting_providers", "local"), "attesting_providers"),
    ("attesting_retired", "qwen", _set("attesting_providers", ["qwen"]), "vlm_provider_legacy_id"),
    ("attesting_unknown", "qwen", _set("attesting_providers", ["codex"]), "vlm_provider_unknown"),
    (
        "attesting_twice",
        "qwen",
        _set("attesting_providers", ["local", "local"]),
        "lists a provider",
    ),
    ("provider_anthropic", "qwen", _set("provider_id", "anthropic"), "provider_id"),
    ("provider_upper_case", "qwen", _set("provider_id", "Qwen"), "provider_id"),
    ("provider_padded", "qwen", _set("provider_id", "qwen "), "provider_id"),
    ("provider_zero_width", "qwen", _set("provider_id", "claude-api​"), "provider_id"),
    (
        "provider_planner_alias",
        "qwen",
        _set("provider_id", "qwen-requirement-planner"),
        "provider_id",
    ),
    ("provider_null", "qwen", _set("provider_id", None), "provider_id"),
    ("provider_list", "qwen", _set("provider_id", ["qwen", "claude-api"]), "provider_id"),
    # Cloud policy and role (configuration class).
    (
        "claude_api_cloud_disallowed",
        "claude",
        _claude_api_without(("policy", "allow_cloud"), False),
        "allow_cloud",
    ),
    ("claude_api_without_claude_section", "claude", _drop_claude, "claude.enabled"),
    (
        "claude_api_role_disabled",
        "claude",
        _claude_api_without(("claude", "roles", "verification", "enabled"), False),
        "claude.roles.verification.enabled",
    ),
    (
        "claude_api_claude_disabled",
        "claude",
        _disable_claude,
        "claude.enabled",
    ),
    (
        "qwen_refuses_enabled_claude_role",
        "qwen",
        _qwen_with_claude_role,
        "refuses claude.roles.verification",
    ),
    # Deadline: the outer verifier deadline may not cut the Claude client's own short.
    (
        "claude_api_timeout_below_client",
        "claude",
        _set("timeout_seconds", claude_timeout() - 1.0),
        "request_timeout_seconds",
    ),
    # Protocol and timeout literals.
    ("protocol_unknown", "qwen", _set("protocol", "full_payload_v07"), "protocol"),
    ("protocol_upper_case", "qwen", _set("protocol", "OBSERVATION_FIRST_V1"), "protocol"),
    ("protocol_null", "qwen", _set("protocol", None), "protocol"),
    ("timeout_zero", "qwen", _set("timeout_seconds", 0.0), "timeout_seconds"),
    ("timeout_negative", "qwen", _set("timeout_seconds", -1.0), "timeout_seconds"),
    ("timeout_nan", "qwen", _set("timeout_seconds", math.nan), "timeout_seconds"),
    ("timeout_inf", "qwen", _set("timeout_seconds", math.inf), "timeout_seconds"),
    ("timeout_above_bound", "qwen", _set("timeout_seconds", 3_600.5), "timeout_seconds"),
    ("timeout_string", "qwen", _set("timeout_seconds", "120"), "timeout_seconds"),
    ("timeout_bool", "qwen", _set("timeout_seconds", True), "timeout_seconds"),
    # Extra keys cannot smuggle a fallback or a second provider (extra=forbid).
    ("extra_fallback_provider", "qwen", _set("fallback_provider_id", "claude-api"), "fallback"),
    ("extra_vision_alias", "qwen", _set("model_alias", "qwen35-2b"), "model_alias"),
    # The retired vision-level protocol key would be an ignored setting.
    ("legacy_vision_protocol", "qwen", _legacy_protocol, "verification.protocol"),
]


@pytest.mark.parametrize(
    ("base", "mutate", "message"),
    [pytest.param(base, mutate, message, id=name) for name, base, mutate, message in ATTACKS],
)
def test_premortem_attack_is_refused_at_load(base: str, mutate: Mutation, message: str) -> None:
    raw = dev_raw() if base == "qwen" else claude_api_raw()
    # Both bases are accepted before the attack, so the refusal is caused by the mutation.
    RuntimeSettings.model_validate(copy.deepcopy(raw))
    mutate(raw)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("key", ["provider_id", "model_id"])
def test_an_omitted_verifier_identity_is_compiled_from_the_edit_verifier_binding(key: str) -> None:
    raw = dev_raw()
    expected = raw["verification"][key]
    del raw["verification"][key]
    loaded = RuntimeSettings.model_validate(raw).verification
    assert getattr(loaded, key) == expected
    # A written value that disagrees with the binding is still refused, never replaced.
    raw["verification"][key] = "claude" if key == "provider_id" else "claude-haiku-5-5"
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)


def test_model_id_padding_is_normalized_and_never_a_distinct_identity() -> None:
    raw = dev_raw()
    raw["verification"]["model_id"] = " qwen35-2b "
    assert RuntimeSettings.model_validate(raw).verification.model_id == APPROVED_QWEN_MODEL_ID


def test_attack_ids_are_unique() -> None:
    ids = [name for name, *_ in ATTACKS]
    assert len(ids) == len(set(ids))


def test_selection_has_no_source_default_in_any_key() -> None:
    assert RuntimeSettings.model_fields["verification"].is_required()
    assert all(field.is_required() for field in VerificationSettings.model_fields.values())


# --- Overrides: each key accepts a non-default value (configuration audit). -----------------


@pytest.mark.parametrize("protocol", ["observation_first_v1", "full_payload_v06"])
@pytest.mark.parametrize("scope", ["trust_all", "model", "provider"])
def test_protocol_and_scope_overrides_are_read_from_verification(protocol: str, scope: str) -> None:
    raw = dev_raw()
    raw["verification"]["protocol"] = protocol
    raw["verification"]["independence_scope"] = scope
    selection = RuntimeSettings.model_validate(raw).verification
    assert (selection.protocol, selection.independence_scope) == (protocol, scope)


@pytest.mark.parametrize("timeout", [0.5, 45.5, 120.0])
def test_timeout_override_reaches_the_verifier_settings(timeout: float) -> None:
    raw = dev_raw()
    raw["verification"]["timeout_seconds"] = timeout
    settings = RuntimeSettings.model_validate(raw)
    assert settings.verification.timeout_seconds == timeout
    assert visual_verifier_settings_from_runtime(settings).timeout_seconds == timeout


def test_claude_api_selection_loads_when_everything_agrees() -> None:
    settings = RuntimeSettings.model_validate(claude_api_raw())
    assert settings.verification.provider_id == "claude"
    assert settings.verification.model_id == settings.claude.model_id  # type: ignore[union-attr]


def test_claude_api_timeout_equal_to_client_deadline_is_accepted() -> None:
    raw = claude_api_raw()
    raw["verification"]["timeout_seconds"] = claude_timeout()
    RuntimeSettings.model_validate(raw)


def _qwen_vision_timeout(raw: dict[str, Any]) -> float:
    value = raw["vision"]["request_timeout_seconds"]
    assert isinstance(value, float)
    return value


def test_qwen_timeout_equal_to_the_vision_deadline_is_accepted() -> None:
    raw = dev_raw()
    raw["verification"]["timeout_seconds"] = _qwen_vision_timeout(raw)
    RuntimeSettings.model_validate(raw)


def test_qwen_timeout_above_the_vision_deadline_is_refused() -> None:
    raw = dev_raw()
    raw["verification"]["timeout_seconds"] = _qwen_vision_timeout(raw) + 0.5
    with pytest.raises(ValueError, match=r"vision\.request_timeout_seconds"):
        RuntimeSettings.model_validate(raw)


def test_qwen_timeout_rule_follows_a_non_default_vision_deadline() -> None:
    raw = dev_raw()
    raw["vision"]["request_timeout_seconds"] = 300.0
    raw["verification"]["timeout_seconds"] = 300.0
    RuntimeSettings.model_validate(raw)
    raw["vision"]["request_timeout_seconds"] = 60.0
    with pytest.raises(ValueError, match=r"vision\.request_timeout_seconds"):
        RuntimeSettings.model_validate(raw)


def test_qwen_timeout_has_no_vision_bound_when_the_profile_has_no_vision() -> None:
    raw = yaml.safe_load((ROOT / "configs/services/sam3.example.yaml").read_text(encoding="utf-8"))
    assert raw.get("vision") is None
    raw["verification"]["timeout_seconds"] = 3_600.0
    assert RuntimeSettings.model_validate(raw).verification.timeout_seconds == 3_600.0


def test_claude_api_timeout_is_not_bounded_by_the_vision_deadline() -> None:
    raw = claude_api_raw()
    raw["verification"]["timeout_seconds"] = _qwen_vision_timeout(raw) + 30.0
    RuntimeSettings.model_validate(raw)


# Wire alias versus verification identity (R-191): the verifier identity is always
# ``verification.model_id``; ``vision.model_alias`` only names the model the endpoint serves.


def _without_vlm(raw: dict[str, Any]) -> None:
    raw["vlm"] = None
    raw["placement_planning"] = None


def test_alias_equal_to_the_canonical_id_still_needs_the_descriptor_match() -> None:
    # The descriptor check no longer depends on the alias (VAST-VERIFIER-ID).
    raw = dev_raw()
    assert raw["vision"]["model_alias"] == raw["verification"]["model_id"]
    RuntimeSettings.model_validate(copy.deepcopy(raw))
    raw["vlm"]["providers"]["qwen-requirement-planner"]["model_id"] = "other-model"
    with pytest.raises(ValueError, match=r"verification\.model_id differs"):
        RuntimeSettings.model_validate(raw)


def test_alias_differing_from_the_verifier_id_is_refused_without_a_resolving_descriptor() -> None:
    raw = dev_raw()
    raw["vision"]["model_alias"] = "transport-a"
    RuntimeSettings.model_validate(copy.deepcopy(raw))
    raw["vlm"]["providers"]["qwen-requirement-planner"]["model_id"] = "other-model"
    with pytest.raises(ValueError, match=r"verification\.model_id differs"):
        RuntimeSettings.model_validate(copy.deepcopy(raw))
    raw["vlm"]["providers"]["qwen-requirement-planner"]["model_id"] = APPROVED_QWEN_MODEL_ID
    raw["vlm"]["providers"]["qwen-requirement-planner"]["connection"] = "side"
    raw["vlm"]["connections"] = {"side": copy.deepcopy(raw["vision"])}
    with pytest.raises(ValueError, match=r"vision\.model_alias differs"):
        RuntimeSettings.model_validate(copy.deepcopy(raw))


def test_alias_differing_from_the_verifier_id_is_refused_without_the_vlm_section() -> None:
    raw = dev_raw()
    raw["vision"]["model_alias"] = "transport-a"
    _without_vlm(raw)
    with pytest.raises(ValueError, match=r"vision\.model_alias differs"):
        RuntimeSettings.model_validate(raw)


def test_claude_api_selection_ignores_the_qwen_wire_alias() -> None:
    raw = claude_api_raw()
    raw["vision"]["model_alias"] = "transport-a"
    raw["vlm"]["providers"]["qwen-requirement-planner"]["model_id"] = "other-model"
    # The local backend names the same served model as its descriptor (decision 1011).
    raw["vlm_backends"]["local_vlm"]["model_id"] = "other-model"
    RuntimeSettings.model_validate(raw)


def test_a_resolving_alias_keeps_identity_on_verification_and_the_wire_name_on_transport() -> None:
    raw = yaml.safe_load((ROOT / "configs/external-qwen.example.yaml").read_text(encoding="utf-8"))
    raw["vision"]["model_alias"] = "transport-a"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    assert resolved.settings.verification.model_id == APPROVED_QWEN_MODEL_ID
    # Wire: the endpoint serves and answers with the transport alias.
    assert (
        qwen_client_config_from_settings(resolved, stage="verification").expected_model
        == "transport-a"
    )
    # Identity: recorded provenance and the transport identity check use verification.model_id.
    assert visual_verifier_settings_from_runtime(resolved.settings).verifier_model_id == (
        APPROVED_QWEN_MODEL_ID
    )
    context, _request, _result, _technical, reviewed_plan = _editor_inputs()
    adapter = visual_pipeline_verifier_from_settings(
        resolved,
        context=context,
        reviewed_plan=reviewed_plan,
        authority=_review_bundle(reviewed_plan),
    )
    try:
        transport_model_id = adapter._transport._expected_model_id  # type: ignore[attr-defined]
        assert transport_model_id == APPROVED_QWEN_MODEL_ID
        verifier_settings = adapter._verifier._settings  # type: ignore[attr-defined]
        assert verifier_settings.verifier_model_id == APPROVED_QWEN_MODEL_ID
    finally:
        adapter.close()


# --- Property: the load-time cross-check is exactly the allowlist. --------------------------


def _accepts(raw: dict[str, Any]) -> bool:
    try:
        RuntimeSettings.model_validate(raw)
    except ValidationError:
        return False
    return True


def _oracle(
    provider: str,
    model: str,
    allow_cloud: bool,
    claude_present: bool,
    role: bool,
    timeout_delta: float,
    vision_timeout: float,
) -> bool:
    """Independent statement of the invariant (not derived from the validator code)."""

    claude_role = claude_present and role
    # validate_claude_boundary: an enabled Claude section needs cloud policy.
    if claude_present and not allow_cloud:
        return False
    if provider == "local":
        return (
            model == "qwen35-2b"
            and not claude_role
            and claude_timeout() + timeout_delta <= vision_timeout
        )
    return (
        allow_cloud
        and claude_present
        and role
        and model == "claude-haiku-5-5"
        and timeout_delta >= 0.0
    )


@given(
    provider=st.sampled_from(["local", "claude"]),
    model=st.sampled_from(["qwen35-2b", "claude-haiku-5-5", "claude-sonnet-5-5"]),
    allow_cloud=st.booleans(),
    claude_present=st.booleans(),
    role=st.booleans(),
    timeout_delta=st.sampled_from([-1.0, 0.0, 1.0]),
)
def test_property_no_accepted_profile_selects_a_disagreeing_provider(
    provider: str,
    model: str,
    allow_cloud: bool,
    claude_present: bool,
    role: bool,
    timeout_delta: float,
) -> None:
    raw = dev_raw()
    raw["policy"]["allow_cloud"] = allow_cloud
    if claude_present:
        raw["claude"] = profile()
        raw["claude"]["roles"]["audit"]["enabled"] = False
        raw["claude"]["roles"]["verification"]["enabled"] = role
        agree_planner_chain(raw)
    else:
        raw["claude"] = None
    raw["verification"] = verification_settings(
        "trust_all",
        provider_id=provider,
        model_id=model,
        timeout_seconds=claude_timeout() + timeout_delta,
    )
    if claude_present and provider == "claude":
        # Decision 1011: the verifier role binds the backend of the provider the selection names,
        # and a cloud backend on an attesting role must be listed as an attesting provider.
        raw["verification"]["attesting_providers"] = ["local", "claude"]
        bind_used_roles(raw)
    accepted = _accepts(raw)
    assert accepted == _oracle(
        provider,
        model,
        allow_cloud,
        claude_present,
        role,
        timeout_delta,
        _qwen_vision_timeout(raw),
    )
    if accepted:
        # Safety consequence stated directly: an accepted claude profile can use cloud.
        selection = RuntimeSettings.model_validate(raw)
        if provider == "claude":
            assert selection.policy.allow_cloud and selection.claude is not None
            assert selection.claude.roles.verification.enabled
            assert selection.verification.model_id == selection.claude.model_id
        else:
            assert selection.verification.model_id == APPROVED_QWEN_MODEL_ID


# --- Committed profiles. --------------------------------------------------------------------


def _committed_runtime_profiles() -> list[Path]:
    found: list[Path] = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("schema_version") == "0.5" and "profile" in raw:
            found.append(path)
    return found


def test_all_committed_profiles_declare_selection_and_budget_keys_without_legacy_keys() -> None:
    paths = _committed_runtime_profiles()
    assert len(paths) >= 39
    for path in paths:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw["verification"]
        assert set(block) == {
            "provider_id",
            "attesting_providers",
            "model_id",
            "protocol",
            "timeout_seconds",
            "independence_scope",
            "max_response_bytes",
            "max_prompt_bytes",
            "max_images",
            "transport_error_retries",
            "output_failure_capture",
        }, path
        # b1fix B: the raw verifier reply capture is a required block and committed off.
        assert block["output_failure_capture"]["enabled"] is False, path
        # Decision 456: the committed profiles name the local provider and let only it attest.
        assert block["provider_id"] == "local", path
        assert block["attesting_providers"] == ["local"], path
        # The model is the profile's own VLM (the admin's choice, decisions 454/457).
        assert verification_identity_problem(raw) is None, path
        assert "verification_protocol" not in (raw.get("vision") or {}), path


def test_a_profile_whose_verification_identity_differs_from_its_vlm_is_refused() -> None:
    served = ROOT / "configs" / "vlm-vllm-served-model.example.yaml"
    raw = yaml.safe_load(served.read_text(encoding="utf-8"))
    assert verification_identity_problem(raw) is None
    # The served-model id is the declared identity; the wire alias does not replace it.
    raw["vision"]["model_alias"] = "some-other-alias"
    assert verification_identity_problem(raw) is None
    raw["verification"]["model_id"] = APPROVED_QWEN_MODEL_ID
    problem = verification_identity_problem(raw)
    assert problem is not None and APPROVED_QWEN_MODEL_ID in problem


def test_a_profile_without_a_vision_block_must_name_an_approved_vlm_id() -> None:
    # P3-4: it declares no VLM, so the loader's own rule applies (an approved identity).
    raw = yaml.safe_load((ROOT / "configs" / "claude-vlm.example.yaml").read_text(encoding="utf-8"))
    assert not raw.get("vision") and declared_vlm_identity(raw) is None
    assert verification_identity_problem(raw) is None
    raw["verification"]["model_id"] = "not-an-approved-vlm"
    problem = verification_identity_problem(raw)
    assert problem is not None and "not an approved VLM id" in problem


def test_the_declared_identity_is_the_descriptor_bound_to_the_vision_connection() -> None:
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    bound = [
        item["model_id"]
        for item in raw["vlm"]["providers"].values()
        if item.get("connection") == "vision"
    ]
    assert declared_vlm_identity(raw) == bound[0]
    # The wire alias only names the transport; changing it never changes the identity.
    raw["vision"]["model_alias"] = "some-other-alias"
    assert declared_vlm_identity(raw) == bound[0]


def test_the_declared_identity_is_the_served_model_id_before_any_descriptor() -> None:
    # A2 review A finding 4: the loader checks ``vision.served_model`` first (and only then
    # the bound descriptors), so the helper reads it first too.
    raw = yaml.safe_load(
        (ROOT / "configs" / "vlm-vllm-served-model.example.yaml").read_text(encoding="utf-8")
    )
    served = raw["vision"]["served_model"]["served_model_id"]
    for descriptor in raw["vlm"]["providers"].values():
        if descriptor.get("connection") == "vision":
            descriptor["model_id"] = "a-descriptor-id-the-loader-checks-separately"
    assert declared_vlm_identity(raw) == served


def test_a_vision_block_with_no_bound_descriptor_declares_its_model_alias() -> None:
    # A2 review A finding 4: with no descriptor bound to the vision connection the loader
    # (``bound == []``) falls back to the wire alias, which must equal verification.model_id.
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    raw["vlm"]["providers"] = {
        name: item
        for name, item in raw["vlm"]["providers"].items()
        if item.get("connection") != "vision"
    }
    assert declared_vlm_identity(raw) == raw["vision"]["model_alias"]
    del raw["vlm"]
    assert declared_vlm_identity(raw) == raw["vision"]["model_alias"]
    assert verification_identity_problem(raw) is None


def test_descriptors_that_disagree_on_the_vision_identity_are_a_test_error() -> None:
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    bound = [i for i in raw["vlm"]["providers"].values() if i.get("connection") == "vision"]
    bound[0]["model_id"] = "first-id"
    if len(bound) == 1:
        extra = dict(bound[0], model_id="second-id")
        raw["vlm"]["providers"]["extra-for-this-test"] = extra
    else:
        bound[1]["model_id"] = "second-id"
    with pytest.raises(AssertionError, match="expected one"):
        declared_vlm_identity(raw)


@pytest.mark.parametrize(
    "name", ["dev", "linux-h200", "claude-vlm.example", "external-qwen.example"]
)
def test_tracked_profiles_load_and_select_the_qwen_self_check(name: str) -> None:
    resolved = load_runtime_settings(f"configs/{name}.yaml", ROOT)
    selection = resolved.settings.verification
    # Decision 218: the H200 profile selects the registered Qwen3.8-27B; the others the 2B.
    expected = "qwen38-27b" if name == "linux-h200" else APPROVED_QWEN_MODEL_ID
    assert (selection.provider_id, selection.model_id) == ("local", expected)


# --- Factory: dispatch on verification.provider_id only. ------------------------------------


class _PoisonedVision:
    """Allows only the budget fields the Qwen branch may read; any other read fails."""

    max_response_bytes = 1_048_576
    max_image_bytes = 8 * 1024 * 1024
    max_total_image_bytes = 64 * 1024 * 1024

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"verification path read vision.{name}")


def _selection_only(selection: Any, **sections: object) -> Any:
    return SimpleNamespace(verification=selection, named_edit_verification=None, **sections)


def test_qwen_builder_reads_explicit_verification_budgets() -> None:
    selection = RuntimeSettings.model_validate(dev_raw()).verification.model_copy(
        update={
            "timeout_seconds": 33.5,
            "protocol": "full_payload_v06",
            "max_response_bytes": 65_536,
            "max_prompt_bytes": 131_072,
            "max_images": 3,
        }
    )
    vision = _PoisonedVision()
    settings = _selection_only(selection, require_vision=lambda: vision)
    built = visual_verifier_settings_from_runtime(settings)
    assert built.verifier_provider_id == "local"
    assert built.verifier_model_id == APPROVED_QWEN_MODEL_ID
    assert built.verifier_runtime_revision is None
    assert (built.timeout_seconds, built.protocol) == (33.5, "full_payload_v06")
    assert built.max_response_bytes == selection.max_response_bytes == 65_536
    assert built.max_response_bytes != vision.max_response_bytes
    assert built.max_prompt_bytes == selection.max_prompt_bytes == 131_072
    assert built.max_images == selection.max_images == 3
    assert built.watermark_check == "off"


def test_claude_builder_never_touches_vision_and_binds_the_verified_revision() -> None:
    raw = claude_api_raw()
    raw["verification"]["timeout_seconds"] = claude_timeout() + 30.0
    settings = RuntimeSettings.model_validate(raw)
    seen: list[str] = []

    class NoVision:
        def __getattr__(self, name: str) -> object:
            seen.append(name)
            raise AssertionError(f"Claude verification read settings.{name}")

    proxy = SimpleNamespace(
        verification=settings.verification,
        claude=settings.claude,
        vision=NoVision(),
        require_vision=lambda: NoVision().max_image_bytes,
    )
    built = visual_verifier_settings_from_runtime(proxy)  # type: ignore[arg-type]
    claude = settings.claude
    assert claude is not None
    assert built.verifier_provider_id == "claude"
    assert built.verifier_model_id == settings.verification.model_id
    assert built.verifier_runtime_revision == CLAUDE_RUNTIME_REVISION
    assert built.timeout_seconds == settings.verification.timeout_seconds
    assert built.timeout_seconds != claude.request_timeout_seconds
    assert built.max_prompt_bytes == settings.verification.max_prompt_bytes
    assert built.max_images == settings.verification.max_images
    assert built.watermark_check == "off"
    assert seen == []


def test_verification_max_response_bytes_override_reaches_the_claude_verifier() -> None:
    raw = claude_api_raw()
    default = raw["verification"]["max_response_bytes"]
    assert default != 65_536
    raw["verification"]["max_response_bytes"] = 65_536
    built = visual_verifier_settings_from_runtime(RuntimeSettings.model_validate(raw))
    assert built.max_response_bytes == 65_536


def test_claude_builder_refuses_when_the_installed_sdk_is_not_the_pinned_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = RuntimeSettings.model_validate(claude_api_raw())
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "0.0.1")
    with pytest.raises(ClaudeSetupError, match="pinned version"):
        visual_verifier_settings_from_runtime(settings)


def test_qwen_stage_config_takes_only_the_verifier_deadline_from_verification() -> None:
    resolved = load_runtime_settings("configs/external-qwen.example.yaml", ROOT)
    vision = resolved.settings.require_vision()
    changed = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "verification": resolved.settings.verification.model_copy(
                    update={"timeout_seconds": 41.5}
                )
            }
        ),
    )
    assert qwen_client_config_from_settings(changed, stage="verification").timeout_seconds == 41.5
    # Other stages keep the shared vision deadline.
    assert (
        qwen_client_config_from_settings(changed, stage="planner").timeout_seconds
        == vision.request_timeout_seconds
    )
    assert vision.request_timeout_seconds != 41.5


def test_reviewed_replay_verifier_uses_verification_selection_and_the_v06_protocol() -> None:
    resolved = load_runtime_settings("configs/external-qwen.example.yaml", ROOT)
    changed = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "verification": resolved.settings.verification.model_copy(
                    update={"timeout_seconds": 33.5, "independence_scope": "provider"}
                )
            }
        ),
    )
    replay_settings = _replay_verifier(changed)._settings
    assert replay_settings.protocol == "full_payload_v06"
    assert resolved.settings.verification.protocol == "observation_first_v1"
    assert (replay_settings.timeout_seconds, replay_settings.independence_scope) == (
        33.5,
        "provider",
    )
    assert replay_settings.verifier_model_id == APPROVED_QWEN_MODEL_ID


def test_claude_builder_runs_for_a_profile_without_vision() -> None:
    raw = claude_api_raw()
    raw["vision"] = None
    raw["vlm"] = None
    raw["correction"] = None
    without_partial_results(raw)
    raw["requirement_planner"] = None
    raw["placement_planning"] = None
    raw["claude"]["roles"]["planner_primary"]["enabled"] = False
    # Decision 1011: no local model is served here, so the one used role binds the Claude backend.
    raw["vlm_backends"] = {
        "claude_haiku": {
            "provider": "claude",
            "model_id": raw["claude"]["model_id"],
            "connection": None,
            "capabilities": {
                "image_input": True,
                "structured_output": "json_schema",
                "max_images": 20,
            },
        }
    }
    raw["vlm_role_backends"] = {"edit_verifier": "claude_haiku"}
    # R-256: without vision there is no vlm count reader, so this profile counts with none.
    raw["count_verification"] = {
        "route": "none",
        "enforcement": {"generation": "qualified_route", "editor_placed_add": "qualified_route"},
        "relative_count": {"method": "unverified"},
        "generation": None,
    }
    settings = RuntimeSettings.model_validate(raw)
    assert settings.vision is None
    built = visual_verifier_settings_from_runtime(settings)
    assert built.verifier_provider_id == "claude"


def test_claude_builder_refuses_a_disabled_verification_role() -> None:
    settings = RuntimeSettings.model_validate(claude_api_raw())
    assert settings.claude is not None
    disabled = settings.claude.model_copy(
        update={
            "roles": settings.claude.roles.model_copy(
                update={
                    "verification": settings.claude.roles.verification.model_copy(
                        update={"enabled": False}
                    )
                }
            )
        }
    )
    with pytest.raises(ValueError, match="not enabled"):
        visual_verifier_settings_from_runtime(
            _selection_only(settings.verification, claude=disabled)
        )


def test_builder_protocol_argument_binds_replay_without_changing_provider() -> None:
    settings = RuntimeSettings.model_validate(dev_raw())
    built = visual_verifier_settings_from_runtime(settings, protocol="full_payload_v06")
    assert settings.verification.protocol == "observation_first_v1"
    assert built.protocol == "full_payload_v06"
    assert built.verifier_provider_id == settings.verification.provider_id


@pytest.mark.parametrize(
    "provider",
    ["Gemini", "gemini_vlm", "Claude", "QWEN", "qwen", "claude-api", "vlm-role", "", None],
)
def test_builder_and_factory_refuse_an_unallowlisted_provider(provider: object) -> None:
    selection = SimpleNamespace(
        provider_id=provider,
        model_id="x-model",
        protocol="observation_first_v1",
        timeout_seconds=10.0,
        independence_scope="trust_all",
        # b1fix B: the required ``verification.output_failure_capture`` block, committed off
        # (an off capture is read for ``enabled`` only).
        output_failure_capture=SimpleNamespace(enabled=False),
    )
    with pytest.raises(ValueError, match="not allowlisted"):
        visual_verifier_settings_from_runtime(_selection_only(selection))
    resolved = SimpleNamespace(settings=_selection_only(selection), project_paths=None)
    with pytest.raises(ValueError, match="not allowlisted"):
        visual_pipeline_verifier_from_settings(
            resolved,  # type: ignore[arg-type]
            context=None,  # type: ignore[arg-type]
            reviewed_plan=None,  # type: ignore[arg-type]
            authority=None,  # type: ignore[arg-type]
        )


class _ClaudeDouble:
    """Labelled test double of the Claude stage client; every call fails (no cloud)."""

    def __init__(self, model_id: str) -> None:
        self.settings = SimpleNamespace(model_id=model_id)
        self.completed = 0

    async def complete(self, request: object, kind: object, **_kwargs: object) -> object:
        self.completed += 1
        raise RuntimeError("claude unavailable (test double)")


def _resolved(raw: dict[str, Any]) -> ResolvedRuntimeSettings:
    return resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)


def test_claude_selection_composes_claude_and_never_starts_or_falls_back_to_qwen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved(claude_api_raw())
    double = _ClaudeDouble(resolved.settings.verification.model_id)
    qwen_calls: list[str] = []

    def forbid_qwen(*args: object, **kwargs: object) -> object:
        qwen_calls.append("qwen")
        raise AssertionError("Qwen opened while claude-api is selected")

    monkeypatch.setattr(composition_module, "qwen_client_from_settings", forbid_qwen)
    monkeypatch.setattr(composition_module, "managed_qwen_client_pool_from_settings", forbid_qwen)
    monkeypatch.setattr(
        "image_correction.claude_runtime.claude_stage_client_from_settings",
        lambda actual: double,
    )
    context, request, result, technical, reviewed_plan = _editor_inputs()
    adapter = visual_pipeline_verifier_from_settings(
        resolved,
        context=context,
        reviewed_plan=reviewed_plan,
        authority=_review_bundle(reviewed_plan),
        allow_cloud=True,
    )
    try:
        with pytest.raises(Exception):  # noqa: B017 - the failure type is not under test
            adapter(request, result, technical)
    finally:
        adapter.close()
    assert double.completed >= 1
    assert qwen_calls == []


def test_claude_selection_refuses_without_request_cloud_policy_and_opens_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved(claude_api_raw())
    opened: list[str] = []
    monkeypatch.setattr(
        "image_correction.claude_runtime.claude_stage_client_from_settings",
        lambda actual: opened.append("claude"),
    )
    monkeypatch.setattr(
        composition_module, "qwen_client_from_settings", lambda *a, **k: opened.append("qwen")
    )
    context, _request, _result, _technical, reviewed_plan = _editor_inputs()
    with pytest.raises(ValueError, match="forbids cloud"):
        visual_pipeline_verifier_from_settings(
            resolved,
            context=context,
            reviewed_plan=reviewed_plan,
            authority=_review_bundle(reviewed_plan),
        )
    assert opened == []


def test_qwen_selection_never_opens_the_claude_client(monkeypatch: pytest.MonkeyPatch) -> None:
    resolved = load_runtime_settings("configs/external-qwen.example.yaml", ROOT)
    opened: list[str] = []

    def forbid_claude(*args: object, **kwargs: object) -> object:
        opened.append("claude")
        raise AssertionError("Claude opened while qwen is selected")

    monkeypatch.setattr(
        "image_correction.claude_runtime.claude_stage_client_from_settings", forbid_claude
    )
    context, _request, _result, _technical, reviewed_plan = _editor_inputs()
    adapter = visual_pipeline_verifier_from_settings(
        resolved,
        context=context,
        reviewed_plan=reviewed_plan,
        authority=_review_bundle(reviewed_plan),
        allow_cloud=True,
    )
    adapter.close()
    assert opened == []


# --- Provenance and runtime revision. -------------------------------------------------------


def _settings_kwargs(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "independence_scope": "trust_all",
        "verifier_provider_id": "local",
        "verifier_model_id": "qwen35-2b",
        "protocol": "observation_first_v1",
        "timeout_seconds": 90.0,
        "max_response_bytes": 1_048_576,
        "max_prompt_bytes": 1_048_576,
        "max_images": 8,
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize("missing", ["verifier_provider_id", "protocol", "timeout_seconds"])
def test_verifier_settings_have_no_source_default_for_selection(missing: str) -> None:
    kwargs = _settings_kwargs()
    del kwargs[missing]
    with pytest.raises(ValidationError, match=missing):
        VisualVerifierSettings(**kwargs)


@pytest.mark.parametrize(
    ("provider", "revision", "accepted"),
    [
        ("local", None, True),
        ("local", CLAUDE_RUNTIME_REVISION, False),
        ("claude", None, False),
        ("claude", "anthropic-9.9.9", False),
        ("claude", CLAUDE_RUNTIME_REVISION, True),
    ],
)
def test_runtime_revision_is_bound_to_claude_api_only(
    provider: str, revision: str | None, accepted: bool
) -> None:
    kwargs = _settings_kwargs(verifier_provider_id=provider, verifier_runtime_revision=revision)
    if accepted:
        assert VisualVerifierSettings(**kwargs).verifier_runtime_revision == revision
    else:
        with pytest.raises(ValidationError, match="runtime revision"):
            VisualVerifierSettings(**kwargs)


def test_verified_revision_returns_the_pin_for_the_installed_sdk() -> None:
    assert verified_claude_runtime_revision() == CLAUDE_RUNTIME_REVISION


def test_verified_revision_refuses_a_missing_or_mismatched_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    with pytest.raises(ClaudeSetupError, match="not installed"):
        verified_claude_runtime_revision()
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "0.0.1")
    with pytest.raises(ClaudeSetupError, match="pinned version"):
        verified_claude_runtime_revision()


# --- Switch report (decision 198). ----------------------------------------------------------


def _records(
    passed_usable: int, passed_unusable: int = 0, unverifiable: int = 0, held: int = 0
) -> list[VerifierMeasurementRecord]:
    items = [VerifierMeasurementRecord(True, "usable", False) for _ in range(passed_usable)]
    items += [VerifierMeasurementRecord(True, "unusable", False) for _ in range(passed_unusable)]
    items += [VerifierMeasurementRecord(False, None, True) for _ in range(unverifiable)]
    items += [VerifierMeasurementRecord(False, "unusable", False) for _ in range(held)]
    return items


def test_decision_198_criterion_is_the_confirmed_one() -> None:
    assert (DECISION_198.confidence, DECISION_198.max_upper_bound) == (0.95, 0.05)


@pytest.mark.parametrize(
    ("passes", "verdict"),
    [(50, "switch_to_haiku"), (58, "switch_to_haiku"), (59, "retain_qwen"), (200, "retain_qwen")],
)
def test_zero_false_passes_need_at_least_59_scored_passes(passes: int, verdict: str) -> None:
    report = switch_report(_records(passes), criterion=DECISION_198)
    assert report.verdict == verdict
    assert report.false_passes == 0 and report.point_estimate == 0.0
    assert report.upper_bound == pytest.approx(1.0 - 0.05 ** (1.0 / passes), abs=1e-9)


def test_n50_k0_bound_is_5_8_percent_and_switches() -> None:
    report = switch_report(_records(50), criterion=DECISION_198)
    assert round(report.upper_bound, 3) == 0.058
    assert report.verdict == "switch_to_haiku"
    assert "exceeds" in report.reason


def test_false_passes_move_the_bound_across_the_limit() -> None:
    within = switch_report(_records(199, 1), criterion=DECISION_198)
    assert within.false_passes == 1 and within.auto_passed == 200
    assert within.upper_bound < 0.05 and within.verdict == "retain_qwen"
    over = switch_report(_records(97, 3), criterion=DECISION_198)
    assert over.false_passes == 3 and over.upper_bound > 0.05
    assert over.verdict == "switch_to_haiku"


def test_point_estimate_is_the_false_pass_fraction_of_automatic_passes() -> None:
    report = switch_report(_records(197, 3), criterion=DECISION_198)
    assert report.false_passes == 3 and report.auto_passed == 200
    assert report.point_estimate == pytest.approx(3 / 200)
    assert report.upper_bound > report.point_estimate


def test_false_pass_denominator_is_automatic_passes_only() -> None:
    report = switch_report(_records(60, 0, unverifiable=20, held=20), criterion=DECISION_198)
    assert (report.total_records, report.auto_passed) == (100, 60)
    assert report.upper_bound == pytest.approx(1.0 - 0.05 ** (1.0 / 60), abs=1e-9)


def test_report_carries_both_denominators_and_the_verdict_stays_per_automatic_pass() -> None:
    # 60 prompts, 40 automatic passes, none false (the PM decision Q-A example).
    report = switch_report(_records(40, 0, unverifiable=10, held=10), criterion=DECISION_198)
    assert (report.total_records, report.auto_passed, report.prompts_scored) == (60, 40, 60)
    assert report.upper_bound == pytest.approx(1.0 - 0.05 ** (1.0 / 40), abs=1e-9)
    assert round(report.upper_bound, 3) == 0.072
    assert report.per_prompt_point_estimate == 0.0
    assert report.per_prompt_upper_bound == pytest.approx(1.0 - 0.05 ** (1.0 / 60), abs=1e-9)
    assert round(report.per_prompt_upper_bound, 4) == 0.0487
    assert report.verdict == "switch_to_haiku"


def test_per_prompt_rate_counts_false_passes_over_all_judged_prompts() -> None:
    report = switch_report(_records(59, 1, held=40), criterion=DECISION_198)
    assert report.false_passes == 1 and report.prompts_scored == 100
    assert report.per_prompt_point_estimate == pytest.approx(0.01)
    assert report.point_estimate == pytest.approx(1 / 60)
    assert report.per_prompt_upper_bound < report.upper_bound


def test_empty_report_has_no_per_prompt_estimate() -> None:
    report = switch_report([], criterion=DECISION_198)
    assert report.prompts_scored == 0 and report.per_prompt_point_estimate is None
    assert report.per_prompt_upper_bound == 1.0


def test_cannot_judge_is_excluded_from_false_pass_counts_and_every_denominator() -> None:
    base = _records(59, held=1)
    extra = [VerifierMeasurementRecord(True, "cannot_judge", False) for _ in range(7)]
    extra += [VerifierMeasurementRecord(False, "cannot_judge", True) for _ in range(3)]
    plain = switch_report(base, criterion=DECISION_198)
    report = switch_report(base + extra, criterion=DECISION_198)
    assert report.cannot_judge_count == 10 and report.total_records == len(base) + 10
    assert report.auto_passed == plain.auto_passed == 59
    assert report.prompts_scored == plain.prompts_scored == 60
    assert report.false_passes == plain.false_passes == 0
    assert report.upper_bound == plain.upper_bound
    assert report.per_prompt_upper_bound == plain.per_prompt_upper_bound
    assert report.verdict == plain.verdict == "retain_qwen"


def test_cannot_judge_passes_alone_are_no_evidence() -> None:
    records = [VerifierMeasurementRecord(True, "cannot_judge", False) for _ in range(80)]
    report = switch_report(records, criterion=DECISION_198)
    assert (report.auto_passed, report.cannot_judge_count) == (0, 80)
    assert report.verdict == "switch_to_haiku" and "no scored" in report.reason


def test_an_unlabelled_automatic_pass_still_refuses() -> None:
    with pytest.raises(ValueError, match="human label"):
        VerifierMeasurementRecord(True, None, False)


def test_unverifiable_candidates_are_counted_apart_and_never_as_passes() -> None:
    report = switch_report(_records(59, 0, unverifiable=41), criterion=DECISION_198)
    assert report.unverifiable_count == 41
    assert report.unverifiable_rate == pytest.approx(0.41)
    assert report.auto_passed == 59
    with pytest.raises(ValueError, match="unverifiable"):
        VerifierMeasurementRecord(True, "usable", True)


def test_no_scored_pass_is_no_evidence_and_switches() -> None:
    report = switch_report(_records(0, 0, unverifiable=10), criterion=DECISION_198)
    assert report.verdict == "switch_to_haiku" and report.point_estimate is None
    assert report.upper_bound == 1.0 and "no scored" in report.reason
    empty = switch_report([], criterion=DECISION_198)
    assert empty.verdict == "switch_to_haiku" and empty.unverifiable_rate is None


def test_non_default_criterion_changes_the_threshold() -> None:
    loose = SwitchCriterion(confidence=0.9, max_upper_bound=0.10)
    assert switch_report(_records(22), criterion=loose).verdict == "retain_qwen"
    assert switch_report(_records(21), criterion=loose).verdict == "switch_to_haiku"
    assert switch_report(_records(21), criterion=loose).confidence == 0.9
    for count in (21, 22):
        reason = switch_report(_records(count), criterion=loose).reason
        assert "limit 0.1 at confidence 0.9" in reason and "decision-198" not in reason
    assert (
        "limit 0.05 at confidence 0.95"
        in switch_report(_records(59), criterion=DECISION_198).reason
    )


@pytest.mark.parametrize("value", [0.0, 1.0, -0.1, 1.5, math.nan, math.inf, 1, True, "0.95", None])
def test_criterion_refuses_invalid_values(value: object) -> None:
    with pytest.raises(ValueError, match="criterion"):
        SwitchCriterion(confidence=value, max_upper_bound=0.05)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="criterion"):
        SwitchCriterion(confidence=0.95, max_upper_bound=value)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("passed", "label", "unverifiable"),
    [
        (True, None, False),
        (True, "great", False),
        (False, "Usable", False),
        (1, "usable", False),
        (True, "usable", 0),
    ],
)
def test_record_refuses_inconsistent_or_untyped_input(
    passed: object, label: object, unverifiable: object
) -> None:
    with pytest.raises(ValueError):
        VerifierMeasurementRecord(passed, label, unverifiable)  # type: ignore[arg-type]


def test_report_refuses_foreign_inputs() -> None:
    with pytest.raises(TypeError):
        switch_report([object()], criterion=DECISION_198)  # type: ignore[list-item]
    with pytest.raises(TypeError):
        switch_report([], criterion=(0.95, 0.05))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("successes", "trials", "confidence"),
    [
        (-1, 5, 0.95),
        (6, 5, 0.95),
        (1, -1, 0.95),
        (1.0, 5, 0.95),
        (1, 5.0, 0.95),
        (1, 5, 0.0),
        (1, 5, math.nan),
    ],
)
def test_bound_refuses_invalid_arguments(successes: Any, trials: Any, confidence: float) -> None:
    with pytest.raises(ValueError):
        clopper_pearson_upper(successes, trials, confidence)


def test_bound_edge_cases() -> None:
    assert clopper_pearson_upper(0, 0, 0.95) == 1.0
    assert clopper_pearson_upper(5, 5, 0.95) == 1.0


@given(
    trials=st.integers(min_value=1, max_value=400),
    fraction=st.floats(min_value=0.0, max_value=0.9),
    confidence=st.sampled_from([0.9, 0.95, 0.99]),
)
def test_property_bound_solves_the_exact_binomial_tail(
    trials: int, fraction: float, confidence: float
) -> None:
    successes = int(trials * fraction)
    upper = clopper_pearson_upper(successes, trials, confidence)
    assert successes / trials <= upper <= 1.0
    # The defining equation: P(X <= k | n, upper) equals the significance level.
    assert switch_module._binomial_cdf(successes, trials, upper) == pytest.approx(
        1.0 - confidence, abs=1e-6
    )
    if successes < trials - 1:
        assert clopper_pearson_upper(successes + 1, trials, confidence) >= upper


def test_helper_is_pure_and_never_reads_or_changes_configuration() -> None:
    source = inspect.getsource(switch_module)
    for forbidden in ("load_runtime_settings", "yaml", "open(", "write_text", "os.environ"):
        assert forbidden not in source, forbidden
    before = copy.deepcopy(dev_raw()["verification"])
    switch_report(_records(59), criterion=DECISION_198)
    assert dev_raw()["verification"] == before
