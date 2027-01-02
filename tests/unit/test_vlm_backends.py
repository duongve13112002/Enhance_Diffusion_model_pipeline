"""Decision 1011 (T2): named VLM backends and one backend per role.

Pure rule tests (``validate_role_bindings`` on closed models), settings-level tests on the
committed ``configs/dev.yaml`` and a Hypothesis property of the role -> backend binding invariant.
No model, network or paid call: every double is a plain value object.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import vlm_backends as vb
from image_correction.config import ConfigurationError, RuntimeSettings, load_runtime_settings
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.verifier_attestation import verifier_may_attest
from image_correction.vlm_backends import (
    CODE_ATTEST,
    CODE_BINDING,
    CODE_BUDGET,
    CODE_CAPABILITY,
    CODE_DUPLICATE,
    CODE_FALLBACK,
    CODE_FAMILY,
    CODE_OVERDECLARED,
    CODE_PAIRING,
    CODE_ROLE_MISSING,
    CODE_TOPOLOGY,
    CODE_UNKNOWN,
    CODE_UNKNOWN_ROLE,
    RETIRED_ROLE_KEYS,
    VLM_ROLES,
    FamilyFacts,
    LegacyMember,
    RoleReading,
    VlmBackendDefinition,
    VlmBackendError,
    VlmRoleBackendsSettings,
    validate_role_bindings,
)
from image_correction.vlm_provider_ids import DESCRIBE_ROLE
from tests.support.vlm_backend_profiles import backend_blocks, with_gemini_planner

ROOT = Path(__file__).resolve().parents[2]


# --- closed-model helpers -------------------------------------------------------------------


def backend(
    provider: str = "local",
    model: str = "qwen35-2b",
    connection: str | None = "vision",
    *,
    images: int = 4,
    structured: str = "json_schema",
) -> VlmBackendDefinition:
    return VlmBackendDefinition.model_validate(
        {
            "provider": provider,
            "model_id": model,
            "connection": connection if provider == "local" else None,
            "capabilities": {
                "image_input": images >= 1,
                "structured_output": structured,
                "max_images": images,
            },
        }
    )


def facts(**changes: Any) -> FamilyFacts:
    grants = frozenset(
        {
            "planner",
            "audit",
            "verification",
            "reader",
            "reference_verify_primary",
            "count",
            "merged_vlm_primary",
            "prompt_enhancement_primary",
            "concept_select_primary",
            "model_memory_confirm",
            "sam_concept",
            "mark_inventory",
        }
    )
    base: dict[str, Any] = {
        "claude_enabled": True,
        "claude_model": "claude-haiku-5-5",
        "claude_max_images": 8,
        "claude_structured": "json_schema",
        "claude_grants": grants,
        "gemini_enabled": True,
        "gemini_model": "gemini-3-flash",
        "gemini_max_images": 8,
        "gemini_stages": frozenset(vb.GEMINI_ROLE_STAGES[role] for role in VLM_ROLES) - {None},
        "local_pairs": frozenset({("vision", "qwen35-2b"), ("side", "other-model")}),
        "local_structured": {"vision": "json_schema", "side": "json_object"},
        "local_managed": frozenset(),
        "attesting_providers": ("local", "claude", "gemini"),
        "fallbacks_on": (),
    }
    base.update(changes)
    return FamilyFacts(**base)


STANDARD_BACKENDS = {
    "qwen": backend(),
    "haiku": backend("claude", "claude-haiku-5-5", images=8),
    "gem": backend("gemini", "gemini-3-flash", images=8),
}


def reading(role: str, provider: str = "local", *, images: int = 1) -> RoleReading:
    return RoleReading(role, (LegacyMember(provider, None),), images)


def check(
    bindings: dict[str, Any],
    readings: dict[str, RoleReading],
    *,
    backends: dict[str, VlmBackendDefinition] | None = None,
    **fact_changes: Any,
) -> None:
    validate_role_bindings(
        backends if backends is not None else STANDARD_BACKENDS,
        VlmRoleBackendsSettings.model_validate(bindings),
        readings,
        facts(**fact_changes),
    )


def refusal_code(call: Any) -> str:
    with pytest.raises(VlmBackendError) as raised:
        call()
    return raised.value.code


# The roles that need no model-specific legacy member in the closed model below.
SINGLE_ROLES = [role for role in VLM_ROLES if role not in vb.LIST_ROLES]


# --- the role vocabulary and the fail-closed allowlist ----------------------------------------


def test_role_block_keys_are_exactly_the_role_vocabulary() -> None:
    assert set(VlmRoleBackendsSettings.model_fields) == set(VLM_ROLES)
    assert len(set(VLM_ROLES)) == len(VLM_ROLES) == 21
    assert vb.CLAUDE_ROLE_GRANTS.keys() == vb.GEMINI_ROLE_STAGES.keys() == set(VLM_ROLES)
    assert vb.GEMINI_ROLE_STAGES[DESCRIBE_ROLE] is None


@given(st.text(min_size=1, max_size=40))
def test_property_any_other_role_key_is_refused(key: str) -> None:
    if key in VLM_ROLES:
        return
    code = CODE_FALLBACK if key in RETIRED_ROLE_KEYS else CODE_UNKNOWN_ROLE
    with pytest.raises(ValidationError) as raised:
        VlmRoleBackendsSettings.model_validate({key: "qwen"})
    message = str(raised.value)
    assert code in message


@pytest.mark.parametrize("key", sorted(RETIRED_ROLE_KEYS))
def test_every_retired_fallback_key_is_refused_by_name(key: str) -> None:
    with pytest.raises(ValidationError) as raised:
        VlmRoleBackendsSettings.model_validate({key: "qwen"})
    assert CODE_FALLBACK in str(raised.value)


@pytest.mark.parametrize("role", SINGLE_ROLES)
def test_a_list_or_mapping_on_a_single_backend_role_is_a_chain_and_refused(role: str) -> None:
    for shape in (["qwen", "haiku"], ["qwen"], {"primary": "qwen"}):
        with pytest.raises(ValidationError) as raised:
            VlmRoleBackendsSettings.model_validate({role: shape})
        assert CODE_FALLBACK in str(raised.value)


@pytest.mark.parametrize(
    "name",
    [
        "Qwen ",
        " qwen",
        "qwen\n",
        "qw\u00e9n",
        "\uff51\uff57\uff45\uff4e",
        "",
        "-qwen",
        "a" * 65,
        "q/w",
    ],
)
def test_backend_names_are_exact_ascii_with_no_folding(name: str) -> None:
    with pytest.raises(ValidationError):
        VlmRoleBackendsSettings.model_validate({"audit": name})


def test_case_is_significant_in_backend_names() -> None:
    code = refusal_code(lambda: check({"audit": "Qwen"}, {"audit": reading("audit")}))
    assert code == CODE_UNKNOWN


# --- role binding rules (table driven over every role) ----------------------------------------


@pytest.mark.parametrize("role", VLM_ROLES)
def test_a_used_role_without_an_entry_is_refused(role: str) -> None:
    others = {item: "qwen" for item in SINGLE_ROLES if item != role}
    assert refusal_code(lambda: check(others, {role: reading(role)})) == CODE_ROLE_MISSING


@pytest.mark.parametrize("role", SINGLE_ROLES)
def test_an_unknown_backend_name_is_refused(role: str) -> None:
    assert refusal_code(lambda: check({role: "ghost"}, {role: reading(role)})) == CODE_UNKNOWN


@pytest.mark.parametrize("role", SINGLE_ROLES)
def test_an_unused_role_needs_no_entry_and_may_be_absent(role: str) -> None:
    check({}, {})
    check({role: "qwen"}, {})
    assert refusal_code(lambda: check({role: "ghost"}, {})) == CODE_UNKNOWN


@pytest.mark.parametrize("role", SINGLE_ROLES)
def test_an_image_role_refuses_a_text_only_backend_and_a_text_role_accepts_it(role: str) -> None:
    text_only = {"text": backend("local", "qwen35-2b", "vision", images=0)}
    image_need = {role: reading(role, images=1)}
    assert (
        refusal_code(lambda: check({role: "text"}, image_need, backends=text_only))
        == CODE_CAPABILITY
    )
    check({role: "text"}, {role: reading(role, images=0)}, backends=text_only)


def test_images_per_call_override_changes_the_verdict() -> None:
    one = {"b": backend(images=1)}
    two = {"b": backend(images=2)}
    need = {"edit_verifier": reading("edit_verifier", images=2)}
    assert (
        refusal_code(lambda: check({"edit_verifier": "b"}, need, backends=one)) == CODE_CAPABILITY
    )
    check({"edit_verifier": "b"}, need, backends=two)


def test_structured_output_need_is_ordered_json_schema_over_prompt_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    weak = {"b": backend("claude", "claude-haiku-5-5", images=8, structured="prompt_only")}
    need = {"audit": RoleReading("audit", (LegacyMember("claude", None),), 1)}
    check({"audit": "b"}, need, backends=weak, claude_structured="prompt_only")
    monkeypatch.setitem(vb.ROLE_MIN_STRUCTURED, "audit", "json_schema")
    assert (
        refusal_code(
            lambda: check({"audit": "b"}, need, backends=weak, claude_structured="prompt_only")
        )
        == CODE_CAPABILITY
    )
    strong = {"b": backend("claude", "claude-haiku-5-5", images=8, structured="json_schema")}
    check({"audit": "b"}, need, backends=strong)


def test_a_backend_may_declare_less_than_the_adapter_never_more() -> None:
    less = {"b": backend("claude", "claude-haiku-5-5", images=2, structured="prompt_only")}
    check({"audit": "b"}, {"audit": reading("audit", "claude")}, backends=less)
    more_images = {"b": backend("claude", "claude-haiku-5-5", images=9)}
    assert (
        refusal_code(
            lambda: check(
                {"audit": "b"}, {"audit": reading("audit", "claude")}, backends=more_images
            )
        )
        == CODE_OVERDECLARED
    )
    stricter = {"b": backend("claude", "claude-haiku-5-5", images=8, structured="json_schema")}
    assert (
        refusal_code(
            lambda: check(
                {"audit": "b"},
                {"audit": reading("audit", "claude")},
                backends=stricter,
                claude_structured="prompt_only",
            )
        )
        == CODE_OVERDECLARED
    )
    local_more = {"b": backend("local", "other-model", "side", structured="json_schema")}
    assert (
        refusal_code(
            lambda: check({"audit": "b"}, {"audit": reading("audit")}, backends=local_more)
        )
        == CODE_OVERDECLARED
    )


def test_claude_structured_level_follows_the_per_role_resolver() -> None:
    def claude_with(base: str, overrides: dict[str, str]) -> Any:
        return SimpleNamespace(
            effective_response_format_mode=lambda role: overrides.get(role, base),
        )

    assert vb.claude_structured_level(None) == "prompt_only"
    assert vb.claude_structured_level(claude_with("json_schema", {})) == "json_schema"
    assert vb.claude_structured_level(claude_with("prompt_only", {})) == "prompt_only"
    weak_role = claude_with("json_schema", {"verification": "prompt_only"})
    assert vb.claude_structured_level(weak_role) == "prompt_only"


def test_family_identity_is_checked_per_family() -> None:
    wrong_claude = {"b": backend("claude", "claude-other-9", images=8)}
    wrong_gemini = {"b": backend("gemini", "gemini-other", images=8)}
    wrong_local = {"b": backend("local", "nope-model", "vision")}
    wrong_connection = {"b": backend("local", "qwen35-2b", "side")}
    for provider, backends in (
        ("claude", wrong_claude),
        ("gemini", wrong_gemini),
        ("local", wrong_local),
        ("local", wrong_connection),
    ):
        assert (
            refusal_code(
                lambda provider=provider, backends=backends: check(
                    {"audit": "b"}, {"audit": reading("audit", provider)}, backends=backends
                )
            )
            == CODE_FAMILY
        )
    no_claude = refusal_code(
        lambda: check({"audit": "haiku"}, {"audit": reading("audit", "claude")}, claude_model=None)
    )
    assert no_claude == CODE_FAMILY


@pytest.mark.parametrize("role", SINGLE_ROLES)
def test_a_cloud_backend_needs_the_family_grant_of_the_role(role: str) -> None:
    need = {role: reading(role, "claude")}
    gem_need = {role: reading(role, "gemini")}
    granted = vb.CLAUDE_ROLE_GRANTS[role]
    if granted is None:
        assert refusal_code(lambda: check({role: "haiku"}, need)) == CODE_BUDGET
    else:
        check(
            {role: "haiku"},
            need,
            claude_grants=frozenset({granted}),
            attesting_providers=("claude",),
        )
        assert (
            refusal_code(
                lambda: check(
                    {role: "haiku"},
                    need,
                    claude_grants=frozenset(),
                    attesting_providers=("claude",),
                )
            )
            == CODE_BUDGET
        )
        assert (
            refusal_code(
                lambda: check(
                    {role: "haiku"}, need, claude_enabled=False, attesting_providers=("claude",)
                )
            )
            == CODE_BUDGET
        )
    stage = vb.GEMINI_ROLE_STAGES[role]
    if role == "edit_planner":
        # The Gemini planner is granted by its own ``gemini_planner`` block, not a vlm stage.
        assert (
            refusal_code(
                lambda: check(
                    {role: "gem"},
                    gem_need,
                    gemini_planner_model=None,
                    attesting_providers=("gemini",),
                )
            )
            == CODE_BUDGET
        )
        check(
            {role: "gem"},
            gem_need,
            backends={"gem": backend("gemini", "gemini-3-flash", images=1)},
            gemini_planner_model="gemini-3-flash",
            gemini_planner_structured="json_schema",
            attesting_providers=("gemini",),
        )
    elif stage is None:
        assert refusal_code(lambda: check({role: "gem"}, gem_need)) == CODE_BUDGET
    else:
        assert (
            refusal_code(
                lambda: check(
                    {role: "gem"},
                    gem_need,
                    gemini_stages=frozenset(),
                    attesting_providers=("gemini",),
                )
            )
            == CODE_BUDGET
        )
        check(
            {role: "gem"},
            gem_need,
            gemini_stages=frozenset({stage}),
            attesting_providers=("gemini",),
        )


@pytest.mark.parametrize("role", sorted(vb.VERIFIER_ROLES))
@pytest.mark.parametrize(
    "provider,name", [("local", "qwen"), ("claude", "haiku"), ("gemini", "gem")]
)
def test_a_verifier_backend_family_must_be_listed_as_an_attester(
    role: str, provider: str, name: str
) -> None:
    if role == "generation_verifier" and provider == "gemini":
        return  # no Gemini generation verifier exists in this build (budget code, own test)
    need = {role: reading(role, provider, images=1)}
    others = tuple(item for item in ("local", "claude", "gemini") if item != provider)
    assert (
        refusal_code(lambda: check({role: name}, need, attesting_providers=others)) == CODE_ATTEST
    )
    check({role: name}, need, attesting_providers=(provider,))


@pytest.mark.parametrize("role", sorted(vb.OTHER_ATTESTING_ROLES))
def test_a_cloud_attesting_role_needs_a_listing_and_a_local_one_does_not(role: str) -> None:
    if vb.CLAUDE_ROLE_GRANTS[role] is None:
        return
    need = {role: reading(role, "claude")}

    def bound(name: str) -> dict[str, Any]:
        return {role: [name] if role in vb.LIST_ROLES else name}

    assert (
        refusal_code(lambda: check(bound("haiku"), need, attesting_providers=("local",)))
        == CODE_ATTEST
    )
    check(bound("haiku"), need, attesting_providers=("claude",))
    check(bound("qwen"), {role: reading(role)}, attesting_providers=())
    # A use that can only lower a result needs no listing.
    check(
        bound("haiku"), {role: replace(need[role], attests=False)}, attesting_providers=("local",)
    )


def test_attestation_never_depends_on_the_backend_name() -> None:
    need = {"edit_verifier": reading("edit_verifier", "claude", images=1)}
    for name in ("qwen", "haiku", "gem", "verification", "claude"):
        backends = {name: backend("claude", "claude-haiku-5-5", images=8)}
        assert (
            refusal_code(
                lambda name=name, backends=backends: check(
                    {"edit_verifier": name}, need, backends=backends, attesting_providers=("local",)
                )
            )
            == CODE_ATTEST
        )
        check({"edit_verifier": name}, need, backends=backends, attesting_providers=("claude",))


def test_role_and_legacy_fields_must_agree_on_provider_and_model() -> None:
    need = {
        "edit_verifier": RoleReading("edit_verifier", (LegacyMember("local", "other-model"),), 1)
    }
    assert refusal_code(lambda: check({"edit_verifier": "qwen"}, need)) == CODE_BINDING
    wrong_provider = {"edit_verifier": reading("edit_verifier", "claude")}
    assert refusal_code(lambda: check({"edit_verifier": "qwen"}, wrong_provider)) == CODE_BINDING
    agree = {
        "edit_verifier": RoleReading("edit_verifier", (LegacyMember("local", "qwen35-2b"),), 1)
    }
    check({"edit_verifier": "qwen"}, agree)


@pytest.mark.parametrize("role", sorted(vb.LIST_ROLES))
def test_a_duplicate_backend_inside_an_agreement_list_is_refused(role: str) -> None:
    members = (LegacyMember("local", None), LegacyMember("claude", None))
    two = RoleReading(role, members, 1, shared=False)
    check({role: ["qwen", "haiku"]}, {role: two})
    assert refusal_code(lambda: check({role: ["qwen", "qwen"]}, {role: two})) == CODE_DUPLICATE
    assert refusal_code(lambda: check({role: ["qwen"]}, {role: two})) in {
        CODE_FALLBACK,
        CODE_BINDING,
    }


def test_two_managed_local_connections_are_refused_at_load_time() -> None:
    backends = {
        "a": backend("local", "qwen35-2b", "vision"),
        "b": backend("local", "other-model", "side", structured="json_object"),
    }
    readings = {"audit": reading("audit"), "edit_verifier": reading("edit_verifier", images=1)}
    bindings = {"audit": "a", "edit_verifier": "b"}
    check(bindings, readings, backends=backends, local_managed=frozenset({"vision"}))
    assert (
        refusal_code(
            lambda: check(
                bindings, readings, backends=backends, local_managed=frozenset({"vision", "side"})
            )
        )
        == CODE_TOPOLOGY
    )


@pytest.mark.parametrize(
    "switch",
    [
        "requirement_planner.chain",
        "requirement_planner.gemini_fallback.enabled",
        "claude.roles.planner_fallback",
        "claude.escalation.triggers.per_request",
        "claude.escalation.triggers.failure_rate_window",
        "claude.escalation.roles.planner",
        "claude.escalation.roles.verification",
    ],
)
def test_a_retired_fallback_switch_that_is_on_refuses_the_profile(switch: str) -> None:
    assert refusal_code(lambda: check({}, {}, fallbacks_on=(switch,))) == CODE_FALLBACK


# --- settings level: compile, pairing, sharing, digests ---------------------------------------


def dev_raw() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))


def dev_settings() -> RuntimeSettings:
    return RuntimeSettings.model_validate(dev_raw())


@pytest.mark.parametrize("role", ["reviewed_second_reader", "image_reader", "model_text_reader"])
def test_active_language_reader_accepts_a_text_only_backend(role: str) -> None:
    raw = dev_raw()
    fields = raw["requirement_planner"]["language_fields"]
    fields.update(
        mode="required",
        mixed_span_repair_max_calls=0,
        mixed_span_repair_timeout_seconds=30.0,
        mixed_span_repair_max_split_items=64,
    )
    fields[role]["mode"] = "judge"
    if role == "reviewed_second_reader":
        fields[role]["max_calls_per_job"] = 2
    if role == "model_text_reader":
        raw["knowledge"]["index"]["transfer_reader"]["mode"] = "judge"
    raw["vlm_backends"]["reader"] = copy.deepcopy(raw["vlm_backends"]["local_vlm"])
    raw["vlm_role_backends"][role] = "reader"
    RuntimeSettings.model_validate(raw)
    raw["vlm_backends"]["reader"]["capabilities"].update(image_input=False, max_images=0)
    selected = RuntimeSettings.model_validate(raw)
    assert vb.role_readings(selected)[role].min_images == 0
    bound = vb.bound_backend(selected, role)
    assert bound is not None and bound.capabilities.max_images == 0
    raw["vlm_role_backends"]["audit"] = "reader"
    with pytest.raises(ValidationError, match=CODE_CAPABILITY):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("mode", "structured"),
    [("prompt_only", "prompt_only"), ("provider_json_schema", "json_schema")],
)
def test_direct_gemini_planner_declaration_matches_request_format(
    mode: str, structured: str
) -> None:
    raw = with_gemini_planner(dev_raw(), response_format_mode=mode)
    settings = RuntimeSettings.model_validate(raw)
    bound = vb.bound_backend(settings, "edit_planner")
    assert bound is not None and bound.capabilities.structured_output == structured

    name = raw["vlm_role_backends"]["edit_planner"]
    caps = raw["vlm_backends"][name]["capabilities"]
    caps["structured_output"] = "prompt_only"
    RuntimeSettings.model_validate(raw)
    if mode == "prompt_only":
        for overdeclared in ("json_object", "json_schema"):
            caps["structured_output"] = overdeclared
            with pytest.raises(ValidationError, match=CODE_OVERDECLARED):
                RuntimeSettings.model_validate(raw)
    caps["structured_output"] = structured
    caps["max_images"] = 2
    with pytest.raises(ValidationError, match=CODE_OVERDECLARED):
        RuntimeSettings.model_validate(raw)


def test_same_gemini_model_different_adapters_keep_their_own_capabilities() -> None:
    need = {role: reading(role, "gemini") for role in ("edit_planner", "audit")}
    direct = backend("gemini", "gemini-3-flash", images=1, structured="prompt_only")
    metered = backend("gemini", "gemini-3-flash", images=8, structured="json_schema")
    facts_ = {"gemini_planner_model": "gemini-3-flash", "gemini_planner_structured": "prompt_only"}
    check(
        {"edit_planner": "direct", "audit": "metered"},
        need,
        backends={"direct": direct, "metered": metered},
        **facts_,
    )
    check(
        {"edit_planner": "direct", "audit": "direct"}, need, backends={"direct": direct}, **facts_
    )
    for overdeclared in (
        backend("gemini", "gemini-3-flash", images=1, structured="json_schema"),
        backend("gemini", "gemini-3-flash", images=8, structured="prompt_only"),
    ):
        assert (
            refusal_code(
                lambda candidate=overdeclared: check(
                    {"edit_planner": "shared", "audit": "shared"},
                    need,
                    backends={"shared": candidate},
                    **facts_,
                )
            )
            == CODE_OVERDECLARED
        )


def without_blocks(raw: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(raw)
    result.pop("vlm_backends")
    result.pop("vlm_role_backends")
    return result


def test_a_profile_with_a_planner_and_no_blocks_is_refused() -> None:
    # T3: the planner is one bound backend, so the legacy shape without blocks no longer loads.
    with pytest.raises(ValidationError) as raised:
        RuntimeSettings.model_validate(without_blocks(dev_raw()))
    assert CODE_ROLE_MISSING in str(raised.value)


def test_the_committed_blocks_bind_every_used_role() -> None:
    settings = dev_settings()
    _, bindings = backend_blocks(settings)
    assert settings.vlm_role_backends is not None and settings.vlm_backends is not None
    assert set(bindings) == set(vb.role_readings(settings))
    assert set(settings.vlm_backends) == {"local_vlm"}
    assert settings.requirement_planner is not None
    assert settings.requirement_planner.planner_provider_id == "local"
    assert runtime_config_sha256(SimpleNamespace(settings=settings))


def strip_filled_leaves(raw: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(raw)
    result["verification"].pop("provider_id")
    result["verification"].pop("model_id")
    result["requirement_planner"].pop("audit_provider_id")
    result["requirement_planner"].pop("planner_provider_id", None)
    return result


def test_compile_fills_the_legacy_leaves_a_binding_determines() -> None:
    raw = dev_raw()
    settings = RuntimeSettings.model_validate(raw)
    compiled = RuntimeSettings.model_validate(strip_filled_leaves(raw))
    assert compiled.model_dump(mode="json") == settings.model_dump(mode="json")
    assert compiled.verification.provider_id == settings.verification.provider_id
    assert compiled.verification.model_id == settings.verification.model_id
    assert compiled.requirement_planner.audit_provider_id == "local"  # type: ignore[union-attr]
    assert compiled.requirement_planner.planner_provider_id == "local"  # type: ignore[union-attr]


def test_compile_never_overrides_a_leaf_the_profile_wrote() -> None:
    full = dev_raw()
    full["verification"]["model_id"] = "someother-model"
    with pytest.raises(ValidationError) as raised:
        RuntimeSettings.model_validate(full)
    assert "model_id" in str(raised.value)
    full = dev_raw()
    full["requirement_planner"]["planner_provider_id"] = "claude"
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(full)


def test_a_binding_that_disagrees_with_the_written_provider_is_refused() -> None:
    full = dev_raw()
    full["vlm_backends"]["local_vlm"]["provider"] = "claude"
    full["vlm_backends"]["local_vlm"]["connection"] = None
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(full)


def test_the_two_blocks_are_declared_together() -> None:
    full = dev_raw()
    for drop in ("vlm_backends", "vlm_role_backends"):
        partial = copy.deepcopy(full)
        partial.pop(drop)
        with pytest.raises(ValidationError) as raised:
            RuntimeSettings.model_validate(partial)
        assert CODE_PAIRING in str(raised.value)


def test_a_missing_role_entry_in_a_real_profile_names_the_role() -> None:
    full = dev_raw()
    full["vlm_role_backends"].pop("audit")
    with pytest.raises(ValidationError) as raised:
        RuntimeSettings.model_validate(full)
    assert CODE_ROLE_MISSING in str(raised.value) and "audit" in str(raised.value)


def test_a_backend_with_a_missing_field_is_refused() -> None:
    full = dev_raw()
    for field in ("provider", "model_id", "connection", "capabilities"):
        broken = copy.deepcopy(full)
        broken["vlm_backends"]["local_vlm"].pop(field)
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(broken)
    for field in ("image_input", "structured_output", "max_images"):
        broken = copy.deepcopy(full)
        broken["vlm_backends"]["local_vlm"]["capabilities"].pop(field)
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(broken)


def test_a_local_backend_may_not_declare_more_images_than_its_connection_serves() -> None:
    # P3-3: a connection that declares a limit serves at most that many images per call.
    need = {"audit": reading("audit")}
    assert (
        refusal_code(lambda: check({"audit": "qwen"}, need, local_max_images={"vision": 3}))
        == CODE_OVERDECLARED
    )
    check({"audit": "qwen"}, need, local_max_images={"vision": 4})
    check({"audit": "qwen"}, need, local_max_images={"side": 1})
    check({"audit": "qwen"}, need)


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "claude-api"},
        {"provider": "Local"},
        {"provider": "codex"},
        {"model_id": ""},
        {"model_id": "bad model"},
        {"connection": None},
        {"extra_key": 1},
    ],
)
def test_an_invalid_backend_definition_is_refused(change: dict[str, Any]) -> None:
    good = {
        "provider": "local",
        "model_id": "qwen35-2b",
        "connection": "vision",
        "capabilities": {"image_input": True, "structured_output": "json_schema", "max_images": 4},
    }
    VlmBackendDefinition.model_validate(good)
    with pytest.raises(ValidationError):
        VlmBackendDefinition.model_validate({**good, **change})


@pytest.mark.parametrize(
    "caps",
    [
        {"image_input": True, "structured_output": "json_schema", "max_images": 0},
        {"image_input": False, "structured_output": "json_schema", "max_images": 2},
        {"image_input": True, "structured_output": "grammar", "max_images": 1},
        {"image_input": 1, "structured_output": "json_schema", "max_images": 1},
        {"image_input": True, "structured_output": "json_schema", "max_images": -1},
    ],
)
def test_invalid_capabilities_are_refused(caps: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        VlmBackendDefinition.model_validate(
            {
                "provider": "local",
                "model_id": "qwen35-2b",
                "connection": "vision",
                "capabilities": caps,
            }
        )


def derived_profile_bytes(*, drop: str | None = None) -> bytes:
    full = dev_raw()
    if drop is not None:
        full.pop(drop)
    return yaml.safe_dump(full).encode("utf-8")


def test_the_load_path_refuses_a_profile_with_one_block_only() -> None:
    with pytest.raises(ConfigurationError):
        load_runtime_settings(
            "configs/dev.yaml", ROOT, encoded=derived_profile_bytes(drop="vlm_role_backends")
        )


# --- sharing: the warning, once per process, and the run-record list --------------------------


@pytest.fixture
def fresh_warning_memory() -> None:
    vb.reset_shared_warning_memory()


def test_the_profile_load_logs_the_sharing_warning_once_per_process(
    caplog: pytest.LogCaptureFixture, fresh_warning_memory: None
) -> None:
    encoded = derived_profile_bytes()
    with caplog.at_level(logging.WARNING, logger=vb.VLM_BACKENDS_LOGGER):
        load_runtime_settings("configs/dev.yaml", ROOT, encoded=encoded)
        load_runtime_settings("configs/dev.yaml", ROOT, encoded=encoded)
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 1
    assert messages[0].startswith(
        'vlm_backend_shared: backend "local_vlm" (local/qwen35-2b) serves roles '
    )


def records_for(bindings: dict[str, Any], roles: list[str], backends: Any = None) -> Any:
    return vb.sharing_records(
        backends if backends is not None else STANDARD_BACKENDS,
        VlmRoleBackendsSettings.model_validate(bindings),
        {role: reading(role) for role in roles},
    )


def test_two_roles_on_one_backend_warn_once_with_the_exact_text(
    caplog: pytest.LogCaptureFixture, fresh_warning_memory: None
) -> None:
    records = records_for({"audit": "qwen", "edit_verifier": "qwen"}, ["audit", "edit_verifier"])
    with caplog.at_level(logging.WARNING, logger=vb.VLM_BACKENDS_LOGGER):
        first = vb.warn_shared_backends(records)
        again = vb.warn_shared_backends(records)
    assert len(first) == 1 and again == ()
    assert [record.getMessage() for record in caplog.records] == [
        'vlm_backend_shared: backend "qwen" (local/qwen35-2b) serves roles audit, edit_verifier; '
        "sharing is allowed, so one failure or one call budget affects every one of these roles"
    ]
    assert all(record.levelno == logging.WARNING for record in caplog.records)
    assert first[0].as_json() == {
        "backend": "qwen",
        "provider": "local",
        "model_id": "qwen35-2b",
        "roles": ["audit", "edit_verifier"],
    }


def test_one_role_per_backend_warns_nothing(
    caplog: pytest.LogCaptureFixture, fresh_warning_memory: None
) -> None:
    records = records_for({"audit": "qwen", "edit_verifier": "haiku"}, ["audit", "edit_verifier"])
    with caplog.at_level(logging.WARNING, logger=vb.VLM_BACKENDS_LOGGER):
        assert vb.warn_shared_backends(records) == ()
    assert records == () and not caplog.records


def test_a_disabled_role_does_not_count_as_sharing() -> None:
    bound = {"audit": "qwen", "edit_verifier": "qwen"}
    assert records_for(bound, ["audit"]) == ()


def test_each_shared_backend_gets_its_own_line_once(fresh_warning_memory: None) -> None:
    bindings = {"audit": "qwen", "edit_verifier": "qwen", "count": "haiku", "sam_concept": "haiku"}
    records = records_for(bindings, list(bindings))
    assert [record.backend for record in records] == ["haiku", "qwen"]
    assert len(vb.warn_shared_backends(records)) == 2
    assert vb.warn_shared_backends(records) == ()


def test_two_names_of_one_identity_are_one_backend_for_the_warning() -> None:
    backends = {"one": backend(), "two": backend()}
    records = records_for(
        {"audit": "one", "edit_verifier": "two"}, ["audit", "edit_verifier"], backends
    )
    assert len(records) == 1 and records[0].backend == "one, two"


def test_the_sharing_list_is_on_the_settings_for_the_run_record() -> None:
    settings = dev_settings()
    listed = settings.vlm_backend_sharing()
    assert listed and listed[0]["backend"] == "local_vlm" and "audit" in listed[0]["roles"]
    assert set(listed[0]["roles"]) == set(vb.role_readings(settings))


# --- property: the role -> backend binding invariant ------------------------------------------

PROPERTY_ROLES = ("edit_verifier", "audit", "count", "reference_judge")
PROPERTY_BACKENDS = {
    "local_img": backend(),
    "local_text": backend("local", "qwen35-2b", "vision", images=0),
    "claude": backend("claude", "claude-haiku-5-5", images=8),
    "gemini": backend("gemini", "gemini-3-flash", images=8),
}
PROPERTY_LEGACY = {
    "edit_verifier": "local",
    "audit": "claude",
    "count": "gemini",
    "reference_judge": "local",
}


def oracle(assignment: dict[str, str], listed: tuple[str, ...], with_grants: bool) -> bool:
    """An independent statement of the rules for this closed model (True: the profile loads)."""

    for role, name in assignment.items():
        if name not in PROPERTY_BACKENDS:
            return False
        item = PROPERTY_BACKENDS[name]
        needs_images = 2 if role == "edit_verifier" else 1
        if item.capabilities.max_images < needs_images:
            return False
        if item.provider != PROPERTY_LEGACY[role]:
            return False
        if item.provider != "local" and not with_grants:
            return False
        if role == "reference_judge" and item.provider == "claude":
            return False
        if role == "edit_verifier" and item.provider not in listed:
            return False
    return True


@given(
    assignment=st.fixed_dictionaries(
        {role: st.sampled_from([*PROPERTY_BACKENDS, "ghost"]) for role in PROPERTY_ROLES}
    ),
    listed=st.lists(st.sampled_from(["local", "claude", "gemini"]), unique=True, max_size=3).map(
        tuple
    ),
    with_grants=st.booleans(),
)
def test_property_the_binding_verdict_follows_the_rules_and_not_the_names(
    assignment: dict[str, str], listed: tuple[str, ...], with_grants: bool
) -> None:
    readings = {
        role: RoleReading(
            role,
            (LegacyMember(PROPERTY_LEGACY[role], None),),
            2 if role == "edit_verifier" else 1,
        )
        for role in PROPERTY_ROLES
    }
    grants = vb.CLAUDE_ROLE_GRANTS
    stages = vb.GEMINI_ROLE_STAGES
    facts_value = facts(
        claude_grants=frozenset(g for g in grants.values() if g and with_grants),
        gemini_stages=frozenset(s for s in stages.values() if s and with_grants),
        attesting_providers=listed,
    )

    def verdict(backends: dict[str, VlmBackendDefinition], bound: dict[str, str]) -> bool:
        try:
            validate_role_bindings(
                backends, VlmRoleBackendsSettings.model_validate(bound), readings, facts_value
            )
        except VlmBackendError:
            return False
        return True

    expected = oracle(assignment, listed, with_grants)
    assert verdict(PROPERTY_BACKENDS, assignment) == expected
    # Renaming every backend (a bijection) never changes a verdict.
    renamed = {f"x{index}": value for index, value in enumerate(PROPERTY_BACKENDS.values())}
    mapping = {old: f"x{index}" for index, old in enumerate(PROPERTY_BACKENDS)}
    mapped = {role: mapping.get(name, name) for role, name in assignment.items()}
    assert verdict(renamed, mapped) == expected
    # Attestation of a verifier equals the family listing, whatever the name is.
    if expected and assignment["edit_verifier"] in PROPERTY_BACKENDS:
        provider = PROPERTY_BACKENDS[assignment["edit_verifier"]].provider
        assert verifier_may_attest(provider, listed)


@given(st.lists(st.sampled_from(["a", "b", "c"]), min_size=2, max_size=4))
def test_property_a_list_role_accepts_only_distinct_backends(names: list[str]) -> None:
    backends = {
        "a": backend(),
        "b": backend("claude", "claude-haiku-5-5", images=8),
        "c": backend("gemini", "gemini-3-flash", images=8),
    }
    members = tuple(LegacyMember(backends[name].provider, None) for name in names)
    reading_value = RoleReading("model_memory", members, 1, shared=False)
    bindings = VlmRoleBackendsSettings.model_validate({"model_memory": names})
    if len(set(names)) == len(names):
        validate_role_bindings(backends, bindings, {"model_memory": reading_value}, facts())
    else:
        with pytest.raises(VlmBackendError) as raised:
            validate_role_bindings(backends, bindings, {"model_memory": reading_value}, facts())
        assert raised.value.code == CODE_DUPLICATE


def test_two_names_of_one_backend_cannot_satisfy_model_memory_independence() -> None:
    backends = {name: backend() for name in ("first", "second")}
    reading_value = RoleReading(
        "model_memory", (LegacyMember("local"), LegacyMember("local")), 1, shared=False
    )
    assert (
        refusal_code(
            lambda: check(
                {"model_memory": ["first", "second"]},
                {"model_memory": reading_value},
                backends=backends,
            )
        )
        == CODE_DUPLICATE
    )
