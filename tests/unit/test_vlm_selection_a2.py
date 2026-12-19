"""R3-VLM-SELECT a2: identity source, verifier removal, key ownership, deadlines, load-time gates.

CPU contract tests; every transport and runtime is a labelled double or absent.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    _loopback_outbound_destinations,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.model_artifacts import APPROVED_QWEN_MODEL_ID, approved_qwen_manifest
from image_correction.qwen_client import (
    QwenClientError,
    _normalize_completion_response,
    qwen_client_config_from_settings,
)
from image_correction.requirement_ledger import (
    LOCAL_PLANNER_PROVIDER_ID,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_runtime import _qwen_descriptor
from image_correction.reviewed_ledger import ReviewedLedgerError, require_qwen_failure_proof
from image_correction.vlm_prompts import VlmPromptRenderer
from image_correction.vlm_selection import (
    LEGACY_VERIFIER_ROLE_MESSAGE,
    PromptEnhancementSettings,
    UnsupportedVlmSetupError,
    VlmRoleSelection,
    configured_planner_identity,
    is_configured_planner_model,
    role_call_identity,
    role_settings,
)
from tests.config_factories import generator_client
from tests.support.vlm_backend_profiles import bind_used_roles

ROOT = Path(__file__).resolve().parents[2]
EXTERNAL = "configs/external-qwen.example.yaml"
SERVICE_VLM = "configs/services/vlm.example.yaml"


def profile_payload(profile: str = "configs/dev.yaml") -> dict[str, Any]:
    text = (ROOT / profile).read_text(encoding="utf-8")
    return yaml.safe_load(text)  # type: ignore[no-any-return]


def loaded_payload(profile: str) -> dict[str, Any]:
    return load_runtime_settings(profile, ROOT).settings.model_dump(mode="python")


def enhancement(**updates: Any) -> PromptEnhancementSettings:
    raw = profile_payload()["vlm"]["enhancement"] | {"mode": "vlm"} | updates
    return PromptEnhancementSettings.model_validate(raw)


# F1 / D-V1: one model-identity source, derived from the artifact manifest.


def test_canonical_model_id_is_the_artifact_manifest_identity() -> None:
    assert APPROVED_QWEN_MODEL_ID == "qwen35-2b"
    assert approved_qwen_manifest().destination == f"models/{APPROVED_QWEN_MODEL_ID}"
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    descriptor = resolved.settings.vlm.descriptor("planner")  # type: ignore[union-attr]
    assert descriptor.model_id == resolved.settings.require_vision().model_alias
    assert descriptor.model_id == APPROVED_QWEN_MODEL_ID


@pytest.mark.parametrize("alias", ["qwen35-2b", "transport-a"])
def test_every_planner_consumer_reads_the_same_identity(alias: str) -> None:
    raw = profile_payload()
    raw["vision"]["model_alias"] = alias
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    provider, model = configured_planner_identity(resolved)
    assert (provider, model) == (LOCAL_PLANNER_PROVIDER_ID, APPROVED_QWEN_MODEL_ID)
    assert _qwen_descriptor(resolved).model_id == model
    assert _qwen_descriptor(resolved).provider_id == provider
    assert is_configured_planner_model(resolved, model)
    assert is_configured_planner_model(resolved, alias)
    assert not is_configured_planner_model(resolved, "qwen3.5-2b")
    config = qwen_client_config_from_settings(resolved, stage="planner")
    assert config.expected_model == alias  # The wire alias is transport only.
    assert config.call_identity_json is not None
    assert json.loads(config.call_identity_json)["descriptor"]["model_id"] == model


def test_qwen_descriptor_records_the_runtime_revision_of_both_deployments() -> None:
    managed = load_runtime_settings("configs/dev.yaml", ROOT)
    external = load_runtime_settings(EXTERNAL, ROOT)
    for resolved in (managed, external):
        planner = resolved.settings.vlm.descriptor("planner")  # type: ignore[union-attr]
        expected = planner.runtime_revision
        assert _qwen_descriptor(resolved).runtime_revision == expected
        assert expected is not None


def test_placement_proposal_binds_the_descriptor_id_not_the_wire_alias(
    project_root: Path,
) -> None:
    from image_correction.reviewed_authorizations import runtime_config_sha256
    from image_correction.reviewed_placement import (
        _configured_sam_provenance,
        validate_proposal_configuration,
    )
    from tests.unit.reviewed_placement_fixtures import placement_fixture
    from tests.unit.test_correction_review_operator import _resolved

    fixture = placement_fixture("C02")
    data = _resolved(project_root).settings.model_dump(mode="python")
    data["placement_planning"] = fixture.proposal.placement_settings.model_dump()
    guard = fixture.proposal.semantic_guard
    data["placement_semantic_guard"] = None if guard is None else guard.model_dump()
    data["correction"]["review"]["placement_editor_seed"] = None
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(data), project_root)
    assert resolved.settings.require_vision().model_alias != APPROVED_QWEN_MODEL_ID
    correction = resolved.settings.correction
    assert correction is not None
    proposal = fixture.proposal.model_copy(
        update={
            "config_sha256": runtime_config_sha256(resolved),
            "service_id": correction.candidate_policy.ordered_service_ids[0],
            "expected_sam_provenance": _configured_sam_provenance(resolved.settings.segmentation),
            "max_image_bytes": correction.service.max_image_bytes,
            "max_metadata_bytes": correction.service.max_metadata_bytes,
            "max_image_pixels": correction.service.max_image_pixels,
            "planner_provider_id": LOCAL_PLANNER_PROVIDER_ID,
            "planner_model_id": APPROVED_QWEN_MODEL_ID,
            "editor_seed": None,
        }
    )
    chain = correction.candidate_policy.route_chain
    validate_proposal_configuration(proposal, resolved, route_chain=chain)
    for foreign in ("qwen3.5-2b", resolved.settings.require_vision().model_alias):
        with pytest.raises(ValueError, match="placement configuration or implementation changed"):
            validate_proposal_configuration(
                proposal.model_copy(update={"planner_model_id": foreign}),
                resolved,
                route_chain=chain,
            )


def test_stored_canonical_id_evidence_is_accepted_and_the_dotted_id_is_refused() -> None:
    def attempts(model: str) -> tuple[PlannerAttemptEvidence, ...]:
        return tuple(
            PlannerAttemptEvidence(
                provider_id=LOCAL_PLANNER_PROVIDER_ID,
                model_id=model,
                attempt=kind,
                outcome=PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
                response_sha256="a" * 64,
            )
            for kind in (PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR)
        )

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    _, model = configured_planner_identity(resolved)
    kwargs: dict[str, Any] = {
        "reason_codes": ("planner_incomplete",),
        "ledger": None,
        "qwen_provider": "configured_vision",
        "qwen_model": model,
    }
    require_qwen_failure_proof(attempts=attempts("qwen35-2b"), **kwargs)
    with pytest.raises(ReviewedLedgerError):
        require_qwen_failure_proof(attempts=attempts("qwen3.5-2b"), **kwargs)


# Verifier role removal (the verifier keeps its integration-head wiring).


def test_verification_stage_passes_through_the_primary_connection() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    selected = role_settings(resolved, "verification")
    assert selected.settings.vision == resolved.settings.vision
    config = qwen_client_config_from_settings(resolved, stage="verification")
    assert config.call_identity_json is None
    assert config.expected_model == resolved.settings.require_vision().model_alias
    with pytest.raises(UnsupportedVlmSetupError, match="verifier_identity_not_owned"):
        role_call_identity(resolved, "verification")


def test_verification_pool_stage_selects_the_primary_connection() -> None:
    from image_correction.qwen_client import managed_qwen_client_pool_from_settings

    class SupervisorPoolDouble:
        stopped = False

        def stop(self) -> None:
            self.stopped = True

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    double = SupervisorPoolDouble()
    pool = managed_qwen_client_pool_from_settings(
        resolved,
        stage="verification",
        pool=double,  # type: ignore[arg-type]
    )
    assert pool._resolved.settings.vision == resolved.settings.vision
    pool.stop()
    assert double.stopped


def test_role_selection_refuses_a_verifier_with_the_migration_message() -> None:
    roles = profile_payload()["vlm"]["roles"]
    with pytest.raises(ValueError, match=r"legacy vlm\.roles\.verifier is refused"):
        VlmRoleSelection.model_validate(roles | {"verifier": roles["planner"]})
    assert "R3-VERIFIER-SELECT" in LEGACY_VERIFIER_ROLE_MESSAGE


def write_profile(root: Path, name: str, mutate: Any) -> str:
    raw = profile_payload()
    mutate(raw)
    target = root / "configs" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8", newline="\n")
    return f"configs/{name}"


def test_load_refuses_legacy_verifier_role_and_enabled_flag(tmp_path: Path) -> None:
    def verifier(raw: dict[str, Any]) -> None:
        raw["vlm"]["roles"]["verifier"] = raw["vlm"]["roles"]["planner"]

    def enabled(raw: dict[str, Any]) -> None:
        raw["vlm"]["enhancement"].pop("mode")
        raw["vlm"]["enhancement"]["enabled"] = False

    with pytest.raises(ConfigurationError, match=r"legacy vlm\.roles\.verifier is refused"):
        load_runtime_settings(write_profile(tmp_path, "verifier.yaml", verifier), tmp_path)
    with pytest.raises(ConfigurationError, match=r"legacy vlm\.enhancement\.enabled is refused"):
        load_runtime_settings(write_profile(tmp_path, "enabled.yaml", enabled), tmp_path)


# R-188: modes are strings; an unquoted YAML 1.1 off is a boolean and is refused clearly.


@pytest.mark.parametrize("value", [False, True, None, 0])
def test_non_string_mode_is_refused_with_a_quoting_hint(value: object) -> None:
    with pytest.raises(ValueError, match="quote off in YAML"):
        enhancement(mode=value)


def test_unquoted_off_in_yaml_loads_as_a_boolean_and_is_refused() -> None:
    parsed = yaml.safe_load("mode: off\n")
    assert parsed["mode"] is False
    with pytest.raises(ValueError, match="quote off in YAML"):
        enhancement(**parsed)


# F4: the enhancement deadline relation and cleanup cross-validation.


def test_enhancement_deadline_must_cover_every_call() -> None:
    assert enhancement(call_timeout_seconds=30.0, timeout_seconds=60.0).timeout_seconds == 60.0
    with pytest.raises(ValueError, match="timeout_seconds"):
        enhancement(call_timeout_seconds=30.0, timeout_seconds=59.9)
    # A non-default override: a cheaper verification budget shortens the required window.
    assert enhancement(call_timeout_seconds=5.0, timeout_seconds=10.0).call_timeout_seconds == 5.0
    for field in ("timeout_seconds", "call_timeout_seconds"):
        with pytest.raises(ValueError):
            enhancement(**{field: 0.0})
        with pytest.raises(ValueError):
            enhancement(**{field: float("nan")})
    # No source ceiling: a deadline far above the former 1800 s limit is a valid choice.
    wide = enhancement(call_timeout_seconds=100000.0, timeout_seconds=1e18)
    assert (wide.call_timeout_seconds, wide.timeout_seconds) == (100000.0, 1e18)


def test_verify_caller_supplied_requires_caller_supplied_mode() -> None:
    assert enhancement(mode="caller_supplied", verify_caller_supplied=True).verify_caller_supplied
    for mode in ("off", "vlm"):
        with pytest.raises(ValueError, match="verify_caller_supplied"):
            enhancement(mode=mode, verify_caller_supplied=True)


def test_verification_needs_the_planner_profile_at_load() -> None:
    raw = profile_payload()
    raw["vlm"]["enhancement"]["mode"] = "vlm"
    raw["requirement_planner"] = None
    raw["placement_planning"] = None
    raw["placement_semantic_guard"] = None
    raw["correction"]["review"]["automatic_add"]["enabled"] = False
    # Count removal also needs the planner's audit; off, so the enhancement refusal is reached.
    raw["correction"]["review"]["automatic_count_removal"]["enabled"] = False
    with pytest.raises(ValidationError, match="requires the requirement_planner profile"):
        RuntimeSettings.model_validate(raw)
    raw["vlm"]["enhancement"] = raw["vlm"]["enhancement"] | {
        "mode": "caller_supplied",
        "verify_caller_supplied": True,
    }
    with pytest.raises(ValidationError, match="requires the requirement_planner profile"):
        RuntimeSettings.model_validate(raw)
    raw["vlm"]["enhancement"] = raw["vlm"]["enhancement"] | {
        "mode": "caller_supplied",
        "verify_caller_supplied": False,
    }
    # Unverified caller-supplied mode needs no planner; other validators may still apply.
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(raw)
    assert "ledger verification" not in str(caught.value)


class ManagedPoolDouble:
    """Labelled double for the shared managed pool; it never starts a server."""

    def __init__(self, maximum_stop_seconds: float) -> None:
        self.maximum_stop_seconds = maximum_stop_seconds


class ManagedClientsDouble:
    def __init__(self, resolved: Any, pool: Any) -> None:
        from image_correction.vlm_selection import connection_payload, identity_digest

        selected = role_settings(resolved, "prompt_enhancer")
        self.connection_digest = identity_digest(
            connection_payload(selected.settings.require_vision())
        )
        self.pool = pool


@pytest.mark.parametrize(
    ("planner_cleanup", "stop_allowance", "expected_reason"),
    [
        (25.0, 5.0, "enhancer_instance_ready"),
        (25.0, 25.0, "enhancer_cleanup_budget_insufficient"),
        (25.0, 40.0, "enhancer_cleanup_budget_insufficient"),
    ],
)
def test_enhancer_cleanup_reserve_must_fit_the_planner_cleanup_budget(
    planner_cleanup: float, stop_allowance: float, expected_reason: str
) -> None:
    from image_correction.prompt_enhancement import PromptEnhancer

    raw = profile_payload()
    raw["vlm"]["enhancement"]["mode"] = "vlm"
    raw["requirement_planner"]["cleanup_timeout_seconds"] = planner_cleanup
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(bind_used_roles(raw)), ROOT)
    managed = ManagedClientsDouble(resolved, ManagedPoolDouble(stop_allowance))
    enhancer = PromptEnhancer.from_resolved(resolved, managed_clients=managed)
    ready = enhancer._context is not None
    assert ready == (expected_reason == "enhancer_instance_ready")
    if not ready:
        assert enhancer._setup_reason == expected_reason
    assert enhancer._cleanup_seconds == planner_cleanup


@pytest.mark.parametrize(
    ("error", "expected_reason"),
    [
        (
            ConfigurationError("service credential context is invalid"),
            "enhancer_credential_context_refused",
        ),
        (UnsupportedVlmSetupError("role_selection_not_configured"), "enhancer_setup_unsupported"),
    ],
)
def test_enhancer_separates_a_credential_context_refusal_from_unsupported_setup(
    monkeypatch: pytest.MonkeyPatch, error: ValueError, expected_reason: str
) -> None:
    """Labelled double: role_settings raises; the reason code must tell the two apart."""
    from image_correction.prompt_enhancement import PromptEnhancer

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    raw = profile_payload()
    raw["vlm"]["enhancement"]["mode"] = "vlm"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(bind_used_roles(raw)), ROOT)
    monkeypatch.setattr("image_correction.vlm_selection.role_settings", refuse)
    enhancer = PromptEnhancer.from_resolved(resolved)
    assert enhancer._context is None
    assert enhancer._setup_reason == expected_reason


# F5: the requirement planner must use vlm.roles.planner.


def test_requirement_planner_provider_must_match_the_planner_role() -> None:
    raw = profile_payload()
    other = copy.deepcopy(raw["vlm"]["providers"]["qwen-requirement-planner"])
    other["provider_id"] = "other-provider"
    raw["vlm"]["providers"]["other-provider"] = other
    raw["requirement_planner"]["provider"] = "other-provider"
    with pytest.raises(ValidationError, match=r"must match vlm\.roles\.planner"):
        RuntimeSettings.model_validate(raw)
    raw["vlm"]["roles"]["planner"] = "other-provider"
    planner = RuntimeSettings.model_validate(raw).requirement_planner  # type: ignore[union-attr]
    assert planner.provider == "other-provider"


# F3: every vlm.connections entry joins the key-ownership and loopback inventories.


def external_with_connection(**updates: Any) -> dict[str, Any]:
    raw = loaded_payload(EXTERNAL)
    connection = copy.deepcopy(raw["vision"]) | updates
    raw["vlm"]["connections"]["remote"] = connection
    return raw


def test_connection_cannot_share_a_key_with_another_listener() -> None:
    other = external_with_connection(endpoints=[{"url": "https://qwen-b.internal.example:8443/v1"}])
    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(other)
    distinct = external_with_connection(
        endpoints=[{"url": "https://qwen-b.internal.example:8443/v1"}],
        service_api_key_file="./.secrets/qwen-service-b.api-key",
    )
    assert RuntimeSettings.model_validate(distinct).vlm is not None
    # Bindings to the same listener may share the key by design.
    same = external_with_connection()
    assert RuntimeSettings.model_validate(same).vlm is not None


def test_connection_inbound_key_is_owned_per_connection() -> None:
    raw = profile_payload(SERVICE_VLM)
    managed = copy.deepcopy(raw["vision"])
    managed["endpoints"] = [{"url": "http://127.0.0.1:8090/v1"}]
    raw["vlm"]["connections"]["second"] = managed
    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(raw)
    managed["service"] = managed["service"] | {
        "inbound_api_key_file": "./.secrets/vlm-second-inbound.api-key"
    }
    assert RuntimeSettings.model_validate(raw).vlm is not None


def test_external_connections_join_the_loopback_destination_inventory() -> None:
    raw = loaded_payload("configs/dev.yaml")
    remote = loaded_payload(EXTERNAL)["vision"]
    remote["endpoints"] = [{"url": "https://qwen-c.internal.example:8443/v1"}]
    remote["service_api_key_file"] = "./.secrets/qwen-service-c.api-key"
    raw["vlm"]["connections"]["remote"] = remote
    settings = RuntimeSettings.model_validate(raw)
    urls = {getattr(item, "base_url", None) for item in _loopback_outbound_destinations(settings)}
    assert "https://qwen-c.internal.example:8443/v1" in urls
    # A managed connection is not an outbound destination.
    managed = loaded_payload("configs/dev.yaml")["vision"]
    managed["endpoints"] = [{"url": "http://127.0.0.1:8091/v1"}]
    raw["vlm"]["connections"] = {"managed": managed}
    only = RuntimeSettings.model_validate(raw)
    assert "http://127.0.0.1:8091/v1" not in {
        getattr(item, "base_url", None) for item in _loopback_outbound_destinations(only)
    }


# Gemini P3: a mode that sends enhanced_prompt needs qualification evidence listing it.


def generation_root(tmp_path: Path, fields: list[str]) -> tuple[Path, dict[str, Any]]:
    raw = loaded_payload("configs/qwen-image-2-1.example.yaml")
    raw["vlm"]["enhancement"]["rewrite_max_output_tokens"] = 1024
    evidence = json.dumps({"supported_fields": fields}).encode()
    target = tmp_path / "runs" / "generation-evidence.json"
    target.parent.mkdir(parents=True)
    target.write_bytes(evidence)
    generator_client(raw)["request"] |= {
        "mode": "qualified",
        "evidence_path": "runs/generation-evidence.json",
        "evidence_sha256": hashlib.sha256(evidence).hexdigest(),
    }
    return tmp_path, raw


@pytest.mark.parametrize("mode", ["vlm", "caller_supplied"])
def test_enhancement_mode_requires_enhanced_prompt_in_the_qualification(
    tmp_path: Path, mode: str
) -> None:
    root, raw = generation_root(tmp_path, ["prompt", "seed"])
    raw["vlm"]["enhancement"]["mode"] = mode
    settings = RuntimeSettings.model_validate(bind_used_roles(raw))
    with pytest.raises(ConfigurationError, match="enhanced_prompt"):
        resolve_runtime_settings(settings, root)
    raw["vlm"]["enhancement"]["mode"] = "off"
    resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)


@pytest.mark.parametrize("mode", ["vlm", "caller_supplied"])
def test_enhancement_mode_is_accepted_when_the_qualification_lists_it(
    tmp_path: Path, mode: str
) -> None:
    root, raw = generation_root(tmp_path, ["prompt", "enhanced_prompt"])
    raw["vlm"]["enhancement"]["mode"] = mode
    resolve_runtime_settings(RuntimeSettings.model_validate(bind_used_roles(raw)), root)


def test_generation_gate_refuses_changed_unreadable_or_unqualified_evidence(
    tmp_path: Path,
) -> None:
    root, raw = generation_root(tmp_path, ["enhanced_prompt"])
    raw["vlm"]["enhancement"]["mode"] = "vlm"
    bind_used_roles(raw)
    changed = copy.deepcopy(raw)
    generator_client(changed)["request"]["evidence_sha256"] = "0" * 64
    with pytest.raises(ConfigurationError, match="enhanced_prompt"):
        resolve_runtime_settings(RuntimeSettings.model_validate(changed), root)
    (root / "runs" / "generation-evidence.json").write_bytes(b"not json")
    with pytest.raises(ConfigurationError, match="enhanced_prompt"):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)
    # A committed profile keeps generation disabled, so an enabled mode has no listener to gate.
    disabled = loaded_payload("configs/qwen-image-2-1.example.yaml")
    disabled["vlm"]["enhancement"].update(mode="vlm", rewrite_max_output_tokens=1024)
    resolve_runtime_settings(RuntimeSettings.model_validate(bind_used_roles(disabled)), ROOT)


# Mutant B: a response from another model never carries the configured model identity.


def test_model_mismatch_response_carries_no_model_identity() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    config = qwen_client_config_from_settings(resolved, stage="planner")

    def completion(model: str) -> dict[str, Any]:
        return {
            "id": "double",
            "model": model,
            "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        }

    matched = _normalize_completion_response(
        response=completion(config.expected_model),
        config=config,
        owner_run_id="test",
        stage="planner",
        evidence_sink=None,
    )
    assert matched.model_identity == APPROVED_QWEN_MODEL_ID
    with pytest.raises(QwenClientError) as caught:
        _normalize_completion_response(
            response=completion("another-model"),
            config=config,
            owner_run_id="test",
            stage="planner",
            evidence_sink=None,
        )
    assert caught.value.code == "model_mismatch"
    assert caught.value.raw_responses[0].model_identity is None


# The enhancer prompt lives in the approved prompt registry with revision and digest.


def test_enhancer_prompt_is_a_registered_template_with_provenance() -> None:
    text, provenance = VlmPromptRenderer(ROOT).prompt_enhancer_system()
    assert text.strip()
    assert provenance.prompt_id == "PROMPT_ENHANCER_V07"
    assert provenance.revision == "V07"
    template = (ROOT / "prompts/vlm/prompt-enhancer.md").read_bytes()
    assert provenance.sha256 == hashlib.sha256(template).hexdigest()
    assert VlmPromptRenderer(ROOT).prompt_enhancer_system() == (text, provenance)
