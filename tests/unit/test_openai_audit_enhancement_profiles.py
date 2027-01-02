"""Offline profile boundaries for the OpenAI vision roles and combined window."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction import config
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.paths import ProjectPaths
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_openai_audit_enhancement import digest, profile, same_intent_profile
from tests.unit.test_openai_reader_provider import MODEL_TEXT, REVIEWED, reader_profile
from tests.unit.test_openai_requirement_provider import _runtime

pytestmark = pytest.mark.usefixtures("no_network")


def test_the_vision_example_loads_the_photo_budgets_and_pins_its_manifest() -> None:
    block = RuntimeSettings.model_validate(profile()).openai_vlm
    assert block is not None and block.capability.vision is not None
    vision = block.capability.vision
    assert vision.mime_types == ("image/png", "image/jpeg")
    assert vision.max_image_bytes == vision.image_transfer.max_transfer_bytes == 4_000_000
    assert vision.max_total_bytes == vision.max_images * vision.max_image_bytes == 8_000_000
    assert block.max_request_bytes == 11_000_000
    assert {mode for mode, _ in block.registered(ProjectPaths(Path(__file__).parents[2]))} == {
        "generate",
        "edit",
    }


def test_the_photo_request_budget_must_cover_base64_and_text() -> None:
    raw = profile()
    block = raw["openai_vlm"]
    vision = block["capability"]["vision"]
    required = vision["max_text_bytes"] + 4 * ((vision["max_total_bytes"] + 2) // 3)
    block["max_request_bytes"] = required
    configured = RuntimeSettings.model_validate(raw).openai_vlm
    assert configured is not None and configured.max_request_bytes == required
    block["max_request_bytes"] = required - 1
    with pytest.raises(ValidationError, match="invalid OpenAI image request budget"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("disabled", ["audit", "prompt_enhancement"])
def test_each_vision_role_can_be_selected_independently(disabled: str) -> None:
    raw = profile()
    bindings = raw["vlm_role_backends"]
    if disabled == "audit":
        raw["requirement_planner"]["audit_provider_id"] = "local"
    else:
        raw["vlm"]["enhancement"]["provider_id"] = "local"
    bindings[disabled] = next(
        name for name, backend in raw["vlm_backends"].items() if backend["provider"] == "local"
    )

    limits = raw["openai_vlm"]["window"]["role_limits"]
    with pytest.raises(ValidationError, match="limits must match the bound roles"):
        RuntimeSettings.model_validate(raw)

    del limits[disabled]
    configured = RuntimeSettings.model_validate(raw)
    assert configured.openai_vlm is not None
    assert configured.openai_vlm.window.role_limits == limits
    del bindings[disabled]
    with pytest.raises(ValidationError, match="vlm_role_backend_missing"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("rewrite_max_output_tokens", "at most vlm.enhancement.max_output_tokens"),
        ("max_output_tokens", "requires its named direct rewrite window"),
    ],
)
def test_enhancement_output_limits_fit_the_transport(field: str, reason: str) -> None:
    raw = profile()
    transport_limit = 2048
    raw["openai_vlm"]["max_output_tokens"] = transport_limit
    enhancer = raw["vlm"]["enhancement"]
    enhancer.update(max_output_tokens=transport_limit, rewrite_max_output_tokens=transport_limit)
    RuntimeSettings.model_validate(raw)
    enhancer[field] = transport_limit + 1
    with pytest.raises(ValidationError, match=reason):
        RuntimeSettings.model_validate(raw)


def test_openai_audit_binding_must_match_provider() -> None:
    raw = profile()
    RuntimeSettings.model_validate(raw)
    raw["requirement_planner"]["audit_provider_id"] = "local"
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("role", ["edit_verifier", "count", "generation_verifier"])
def test_listing_openai_never_binds_an_unselected_or_unregistered_role(role: str) -> None:
    # The verification provider stays local here, and count has no OpenAI adapter.
    raw = profile()
    raw["verification"]["attesting_providers"] = ["local", "openai"]
    RuntimeSettings.model_validate(raw)
    raw["vlm_role_backends"][role] = "luna_vision"
    raw["openai_vlm"]["window"]["role_limits"][role] = 1
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def _place(raw: dict[str, Any], mode: str) -> None:
    """Set how the profile places an added object. The example asks the audit for boxes."""
    automatic = raw["correction"]["review"]["automatic_add"]
    if mode == "editor_placed":
        primary = raw["correction"]["candidate_policy"]["ordered_service_ids"][0]
        automatic["placement_mode_by_route"][primary] = mode
    elif mode != "boxes":
        automatic["enabled"] = False
        if mode == "off":
            raw["placement_planning"]["enabled"] = False
        else:
            raw["placement_semantic_guard"] = None


@pytest.mark.parametrize(
    ("mode", "calls"), [("boxes", 3), ("off", 2), ("no_guard", 2), ("editor_placed", 2)]
)
def test_the_audit_allowance_must_fund_the_placement_the_profile_enables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, calls: int
) -> None:
    raw = profile()
    _place(raw, mode)
    limits = raw["openai_vlm"]["window"]["role_limits"]
    limits["audit"] = calls
    configured = RuntimeSettings.model_validate(raw)
    # The service gets placement limits exactly when the load asked for the third call.
    resolved = ResolvedRuntimeSettings(configured, ProjectPaths(tmp_path), {}, {}, {})
    with _runtime(resolved, monkeypatch) as runtime:
        assert (runtime.auditor._placement is not None) == configured.audit_places_boxes
    assert configured.audit_places_boxes == (calls == 3)

    limits["audit"] = calls - 1
    with pytest.raises(ValidationError, match=rf"role_limits.audit cannot hold .*\({calls} calls"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(("mode", "calls"), [("boxes", 3), ("off", 2)])
@pytest.mark.parametrize("edits", [1, 2])
def test_the_load_funds_every_linked_audit_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, calls: int, edits: int
) -> None:
    """Linked edits share the role allowance of their parent, so each needs a whole audit."""

    # The enhanced prompt of a generator needs its own live evidence, which is not tested here.
    monkeypatch.setattr(config, "_require_enhancement_generation_support", lambda *_: None)

    def load(allowance: int) -> None:
        raw = profile()
        _place(raw, mode)
        window = raw["openai_vlm"]["window"]
        window["role_limits"]["audit"] = allowance
        window["max_calls_per_job"] = 60
        block = RuntimeSettings.model_validate(raw).openai_vlm
        assert block is not None
        parent = {"mode": "generate", "original_sha256": digest("Generate a canvas.")}
        linked = [
            {"mode": "edit", "original_sha256": digest(f"Add bowl {index}.")}
            for index in range(edits)
        ]
        audit = {"role": "audit", "receipts": ["f" * 64]}
        roles = ["concept_select", "edit_planner", "prompt_enhancement"]
        grants = [
            dict[str, Any](parent, roles=roles, parent=None, transfers=[]),
            *(dict[str, Any](e, roles=["audit"], parent=parent, transfers=[audit]) for e in linked),
        ]
        manifest = json.dumps(
            {
                "schema": "openai-vlm-jobs-v2",
                "authorizing_decision": block.window.authorizing_decision,
                "limits": {"variants": [block.grant_sha256], "grants": grants},
                "jobs": [parent, *linked],
            }
        )
        target = tmp_path / block.window.job_manifest_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(manifest.encode())
        window["job_manifest_sha256"] = digest(manifest)
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)

    load(edits * calls)
    with pytest.raises(ValueError, match=r"role allowance cannot|role_limits\.audit cannot"):
        load(edits * calls - 1)


def combined_profile(max_attempts: int, *, retries: int) -> dict[str, Any]:
    raw = profile()
    reader = reader_profile()
    reader_fields = reader["requirement_planner"]["language_fields"]
    fields = raw["requirement_planner"]["language_fields"]
    window = raw["openai_vlm"]["window"]
    for role in (REVIEWED, MODEL_TEXT):
        fields[role] = reader_fields[role]
        raw["vlm_role_backends"][role] = reader["vlm_role_backends"][role]
        window["role_limits"][role] = reader["openai_vlm"]["window"]["role_limits"][role]
    raw["openai_vlm"]["max_retries"] = retries
    window["max_calls_per_job"] = max_attempts
    return raw


@pytest.mark.parametrize(("retries", "required_attempts"), [(1, 42), (2, 62)])
def test_combined_job_cap_counts_single_shot_rereads_once(
    retries: int, required_attempts: int
) -> None:
    raw = combined_profile(required_attempts, retries=retries)
    window = raw["openai_vlm"]["window"]
    assert set(window["role_limits"]) == {
        "concept_select",
        "edit_planner",
        "reviewed_second_reader",
        "model_text_reader",
        "audit",
        "prompt_enhancement",
    }
    configured = RuntimeSettings.model_validate(raw)
    assert configured.openai_vlm is not None
    assert configured.openai_vlm.window.max_calls_per_job == required_attempts

    window["max_calls_per_job"] -= 1
    with pytest.raises(ValidationError, match="combined role allowances"):
        RuntimeSettings.model_validate(raw)


def test_combined_window_requires_a_manifest_grant_for_every_role(tmp_path: Path) -> None:
    settings = RuntimeSettings.model_validate(combined_profile(42, retries=1))
    block = settings.openai_vlm
    assert block is not None
    paths = ProjectPaths(tmp_path)
    target = tmp_path / block.window.job_manifest_path
    target.parent.mkdir(parents=True)
    parent = {"mode": "generate", "original_sha256": digest("Generate a canvas.")}
    edit = {"mode": "edit", "original_sha256": digest("Paint the sky.")}
    generate_roles = ["concept_select", "edit_planner", REVIEWED, MODEL_TEXT, "prompt_enhancement"]
    edit_roles = ["edit_planner", "audit", "prompt_enhancement"]

    def registered_roles(omitted: str | None) -> set[str]:
        transfers = [] if omitted == "audit" else [{"role": "audit", "receipts": ["f" * 64]}]
        grants = [
            dict(
                parent,
                roles=[role for role in generate_roles if role != omitted],
                parent=None,
                transfers=[],
            ),
            dict(
                edit,
                roles=[role for role in edit_roles if role != omitted],
                parent=parent,
                transfers=transfers,
            ),
        ]
        manifest = json.dumps(
            {
                "schema": "openai-vlm-jobs-v2",
                "authorizing_decision": block.window.authorizing_decision,
                "limits": {"variants": [block.grant_sha256], "grants": grants},
                "jobs": [parent, edit],
            }
        )
        target.write_bytes(manifest.encode())
        pinned = block.model_copy(
            update={
                "window": block.window.model_copy(update={"job_manifest_sha256": digest(manifest)})
            }
        )
        return {role for grant in pinned.registered(paths).values() for role in grant.roles}

    roles = set(block.window.role_limits)
    assert registered_roles(None) == roles
    for role in roles:
        with pytest.raises(ValueError, match=f"OpenAI {role} requires a registered job grant"):
            registered_roles(role)


def test_the_same_intent_block_of_the_example_loads_on_openai() -> None:
    settings = RuntimeSettings.model_validate(same_intent_profile(profile()))
    assert settings.vlm is not None and settings.openai_vlm is not None
    check = settings.vlm.enhancement.same_intent
    assert (check.enabled, check.max_calls_per_job, check.max_output_tokens) == (True, 1, 1024)
    assert settings.vlm.enhancement.provider_id == "openai"
    # The check is a second call of the same role, so the reviewed manifest stays valid.
    settings.openai_vlm.resolve_grant(ProjectPaths(Path(__file__).parents[2]))


@pytest.mark.parametrize(
    ("path", "value", "reason"),
    [
        (("verification", "attesting_providers"), ["local"], "attesting_providers"),
        (("verification", "attesting_providers"), [], "attesting_providers"),
        (("openai_vlm", "require_metadata"), False, "openai_vlm.require_metadata=true"),
        (
            ("vlm", "enhancement", "same_intent", "max_calls_per_job"),
            2,
            "max_calls_per_job on openai must be 1",
        ),
        (("vlm", "enhancement", "same_intent", "max_calls_per_job"), 0, "max_calls_per_job"),
        (
            ("openai_vlm", "window", "role_limits", "prompt_enhancement"),
            1,
            "named direct rewrite window",
        ),
        (("policy", "allow_cloud"), False, "allow_cloud"),
        (("merged_vlm", "mode"), "on", "same_intent needs the direct enhancer route"),
        (
            ("generation_pipeline", "enhancement", "verify_caller_supplied"),
            True,
            "verify_caller_supplied",
        ),
    ],
)
def test_the_openai_check_is_refused_without_its_authority(
    path: tuple[str, ...], value: object, reason: str
) -> None:
    raw = same_intent_profile(profile())
    parent = raw
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(ValidationError, match=reason):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "key",
    [
        "enabled",
        "max_calls_per_job",
        "timeout_seconds",
        "max_output_tokens",
        "max_reason_characters",
        "max_rejected_candidate_characters",
    ],
)
def test_the_openai_check_requires_every_value(key: str) -> None:
    raw = same_intent_profile(profile())
    del raw["vlm"]["enhancement"]["same_intent"][key]
    with pytest.raises(ValidationError, match=r"same_intent|explicitly"):
        RuntimeSettings.model_validate(raw)


def test_the_role_allowance_holds_exactly_one_rewrite_and_one_check() -> None:
    raw = same_intent_profile(profile())
    raw["openai_vlm"]["window"]["role_limits"]["prompt_enhancement"] = 2
    settings = RuntimeSettings.model_validate(raw)
    assert settings.openai_vlm is not None
    assert settings.openai_vlm.window.role_limits["prompt_enhancement"] == 2


def test_an_untrusted_plan_may_be_rewritten_on_openai_only_with_the_check() -> None:
    raw = same_intent_profile(profile())
    raw["generation_pipeline"]["enhancement"]["untrusted_ledger"] = "same_intent_check"
    settings = RuntimeSettings.model_validate(raw)
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.enhancement.untrusted_ledger == "same_intent_check"
    raw["vlm"]["enhancement"]["same_intent"]["enabled"] = False
    with pytest.raises(ValidationError, match="untrusted_ledger same_intent_check needs"):
        RuntimeSettings.model_validate(raw)
