"""Configuration tests for the evaluation-only VLM diagnostic arm (R2 WP9)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    VlmDiagnosticSettings,
    load_runtime_settings,
)
from image_correction.gemini_call_ledger import GEMINI_CALL_LIMIT_STORAGE_BOUND
from tests.config_factories import make_execution_settings, verification_settings
from tests.support.partial_off import without_partial_results
from tests.support.runtime_settings_dicts import required_service_keys
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_non_runtime

ROOT = Path(__file__).resolve().parents[2]


def dev_payload() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))


def diagnostic_block(**overrides: Any) -> dict[str, Any]:
    block = copy.deepcopy(dev_payload()["vlm_diagnostic"])
    block.update(overrides)
    return block


def enabled_payload(**overrides: Any) -> dict[str, Any]:
    payload = dev_payload()
    values: dict[str, Any] = {
        "enabled": True,
        "stage_routes": {
            "planner": "gemini_diagnostic",
            "audit": "gemini_diagnostic",
            "verification": "gemini_diagnostic",
        },
    }
    values.update(overrides)
    payload["vlm_diagnostic"] = diagnostic_block(**values)
    payload["policy"]["allow_cloud"] = True
    payload["correction"] = None
    without_partial_results(payload)
    return payload


def write_profile(root: Path, relative: str, payload: dict[str, Any]) -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return relative


def test_dev_profile_declares_a_disabled_block_and_production_declares_null() -> None:
    dev = load_runtime_settings("configs/dev.yaml", ROOT)
    diagnostic = dev.settings.vlm_diagnostic
    assert diagnostic is not None and diagnostic.enabled is False
    assert diagnostic.stage_routes.gemini_stages() == ()
    assert diagnostic.max_paid_calls == 25
    assert diagnostic.transport_retries == 0 and diagnostic.max_attempts_per_call == 1
    assert dev.credential_paths["vlm_diagnostic_gemini"].parent.name == ".secrets"
    assert (
        dev.component_paths["vlm_diagnostic_call_ledger"]
        != dev.component_paths["gemini_call_ledger"]
    )
    production = load_runtime_settings("configs/linux-h200.yaml", ROOT)
    assert production.settings.vlm_diagnostic is None
    assert "vlm_diagnostic_gemini" not in production.credential_paths


def test_every_tracked_runtime_profile_declares_the_key() -> None:
    # Evaluation case lists, the WP8 harness settings and rubric, and the curator import profile
    # (a CLI-only file, never a service profile) are not runtime profiles.
    skipped = {
        "knowledge-curator-import.example.yaml",
        "sprint4-cases.yaml",
        "wp9-diagnostic-cases.yaml",
        "wp8-rubric.yaml",
        "wp8.example.yaml",
        # Generation-jobs HTTP client settings for the driver (R3-CORRECT-HTTP), not a profile.
        "r3-gen-8gb-correction-client.example.yaml",
        # Edit-jobs HTTP client settings of the R-267 test UI (correction-edit-jobs/1).
        "r3-edit-8gb-correction-client.example.yaml",
        # The same client settings aimed at the second edit-jobs port (8071).
        "r3-edit-8gb-correction-8071-client.example.yaml",
        # Settings of the R-267 test UI itself (r3-test-ui/1), not a runtime profile.
        "r3-test-ui.example.yaml",
        # Launch profile of the R-267 test UI stack (r3-test-ui-launch/1), not a runtime profile.
        "r3-test-ui-launch.example.yaml",
        # The same two kinds for the round flow on the page (decision 1087).
        "r3-test-ui-fullon.example.yaml",
        "r3-test-ui-launch-fullon.example.yaml",
        # R3-CONCEPT-RETRIEVAL tool settings, none a runtime profile: the card runner block, the
        # reranker and diacritics-restorer service documents (own loaders), the rerank-pool
        # evaluation settings and the two fitted window-acceptance profiles.
        "r3-concept-cards.example.yaml",
        "reranker.example.yaml",
        "diacritics-restorer.example.yaml",
        "r3-rerank-eval.example.yaml",
        "r3-window-acceptance-gemma2.example.yaml",
        "r3-window-acceptance-qwen3.example.yaml",
        # Evaluation tools only (R3-E2E collector settings), not a profile.
        "r3-e2e-collector.example.yaml",
        # Per-job preflight gate settings (R3-RUN-PREFLIGHT, scripts/r3_e2e/preflight_check.py).
        "r3-preflight.example.yaml",
        # Pre-run verdict gate settings (T-AUDIT-GATES G2, scripts/r3_e2e/previous_job_gate.py).
        "r3-verdict-gate.example.yaml",
        # Harness settings of the pc_r2 measurement (R3-PCR2-MEASURE), not a profile.
        "r3-pcr2-measure.example.yaml",
    }
    # Tool documents name their own schema (a runtime profile declares none): the SAM 3
    # dump/recount settings (R3-SAM-COUNT-SWEEP) and the live-run preflight profiles
    # (R3-GPU-PREFLIGHT) and the negation-judgement spike profile (R3-NEGATION-VLM-SPIKE, which
    # names its schema under ``schema_version``) and the R-261 judging report profile
    # (R3-FEATURES-E3, an offline report script's thresholds, not a runtime profile). Any other
    # declared schema is still swept.
    tool_schemas = {
        "sam-count-sweep-profile/1",
        "gpu-preflight-profile/1",
        "negation-vlm-spike-profile/1",
        "r3-judging-report-profile-v1",
        # The LMF experiment profiles name a base runtime profile; they are not one themselves.
        # The decision 691 negation measurement profile names a base runtime profile too.
        "lmf691-negation-profile/1",
        "lmf1-experiment-profile/1",
        "lmf1-experiment-profile/2",
        "lmf1-experiment-profile/3",
    }
    profiles = [
        path
        for path in sorted(tracked_configs(ROOT, "*.yaml"))
        # configs/overlays/ holds key fragments to apply to a profile, not profiles;
        # configs/hosts/ holds host resource profiles (host-resources/1), not runtime profiles.
        if path.name not in skipped
        and not is_non_runtime(path.as_posix())
        and path.parent.name not in {"overlays", "hosts"}
        and not path.name.endswith(".local.yaml")
    ]
    swept = 0
    for path in profiles:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if raw.get("schema") in tool_schemas or raw.get("schema_version") in tool_schemas:
            continue
        swept += 1
        assert "vlm_diagnostic" in raw, path.name
        if path.name != "dev.yaml":
            assert raw["vlm_diagnostic"] is None, path.name
    assert swept >= 25


def test_omitting_the_key_fails_at_load(tmp_path: Path) -> None:
    payload = dev_payload()
    del payload["vlm_diagnostic"]
    relative = write_profile(tmp_path, "configs/dev-copy.yaml", payload)
    with pytest.raises(ConfigurationError, match="vlm_diagnostic explicitly"):
        load_runtime_settings(relative, tmp_path)


def test_an_enabled_block_loads_only_from_an_ignored_evaluation_profile(tmp_path: Path) -> None:
    payload = enabled_payload(
        max_paid_calls=3,
        thinking_level="high",
        sampling_temperature=0.4,
        response_format_mode="prompt_only",
        max_output_tokens=2048,
        request_timeout_seconds=45.0,
        call_ledger_path="./runs/wp9/diag-ledger.sqlite3",
        evidence_directory="./runs/wp9/evidence",
        stage_routes={
            "planner": "configured_vision",
            "audit": "gemini_diagnostic",
            "verification": "configured_vision",
        },
    )
    for relative in ("configs/dev.yaml", "configs/evaluation/wp9-x.yaml", "configs/x.local.yaml"):
        write_profile(tmp_path, relative, payload)
        with pytest.raises(ConfigurationError, match=r"configs/evaluation/\*\.local\.yaml"):
            load_runtime_settings(relative, tmp_path)
    relative = write_profile(tmp_path, "configs/evaluation/wp9-x.local.yaml", payload)
    resolved = load_runtime_settings(relative, tmp_path)
    diagnostic = resolved.settings.vlm_diagnostic
    assert diagnostic is not None and diagnostic.enabled
    assert diagnostic.max_paid_calls == 3
    assert diagnostic.thinking_level == "high"
    assert diagnostic.sampling_temperature == 0.4
    assert diagnostic.response_format_mode == "prompt_only"
    assert diagnostic.max_output_tokens == 2048
    assert diagnostic.request_timeout_seconds == 45.0
    assert diagnostic.stage_routes.gemini_stages() == ("audit",)
    assert diagnostic.stage_routes.provider_for("planner") == "configured_vision"
    assert resolved.component_paths["vlm_diagnostic_call_ledger"] == (
        tmp_path.resolve() / "runs" / "wp9" / "diag-ledger.sqlite3"
    )
    assert resolved.component_paths["vlm_diagnostic_evidence"] == (
        tmp_path.resolve() / "runs" / "wp9" / "evidence"
    )


def test_the_production_profile_refuses_an_enabled_block(tmp_path: Path) -> None:
    production = yaml.safe_load((ROOT / "configs" / "linux-h200.yaml").read_text("utf-8"))
    production["vlm_diagnostic"] = enabled_payload()["vlm_diagnostic"]
    production.setdefault("policy", {})["allow_cloud"] = True
    # In place, the location rule refuses it; as an evaluation copy, its correction
    # service does.
    write_profile(tmp_path, "configs/linux-h200.yaml", production)
    with pytest.raises(ConfigurationError, match="ignored"):
        load_runtime_settings("configs/linux-h200.yaml", tmp_path)
    relative = write_profile(tmp_path, "configs/evaluation/h200.local.yaml", production)
    with pytest.raises(ConfigurationError) as caught:
        load_runtime_settings(relative, tmp_path)
    assert "correction service" in str(caught.value.__cause__)


def validation_message(payload: dict[str, Any]) -> str:
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(payload)
    return str(caught.value)


def test_enabled_block_requires_allow_cloud_and_no_correction() -> None:
    payload = enabled_payload()
    payload["policy"]["allow_cloud"] = False
    assert "requires policy.allow_cloud" in validation_message(payload)
    payload = enabled_payload()
    payload["correction"] = dev_payload()["correction"]
    assert "next to a correction service" in validation_message(payload)
    RuntimeSettings.model_validate(enabled_payload())


def test_enabled_block_requires_the_vision_profile() -> None:
    payload = {
        "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
        "verification": verification_settings("model"),
        "execution": make_execution_settings(),
        "profile": "diagnostic-without-vision",
        "policy": {
            "allow_pose_change": False,
            "allow_layout_change": False,
            "placement_approval": "review_required",
            "require_same_size": True,
            "reference_asset_paste": False,
            "generated_region_reinsert": False,
            "allow_cloud": True,
            "allow_global_edit": False,
            "allow_partial_result": False,
            "change_kind_ceiling": [],
            "preservation_mode": "semantic",
        },
        "vlm_diagnostic": enabled_payload()["vlm_diagnostic"],
        "gemini": {"approved_models": ["gemini-3.1-flash-lite"]},
    } | required_service_keys()
    assert "requires the Qwen vision profile" in validation_message(payload)


def test_a_standalone_service_profile_cannot_carry_the_block() -> None:
    payload = yaml.safe_load((ROOT / "configs/services/vlm.example.yaml").read_text("utf-8"))
    payload["vlm_diagnostic"] = diagnostic_block()
    assert "unrelated sections" in validation_message(payload)


@pytest.mark.parametrize("value", [-1, True, 0.0, "0", None])
def test_retries_must_be_a_non_negative_integer(value: object) -> None:
    with pytest.raises(ValidationError, match="transport_retries"):
        VlmDiagnosticSettings.model_validate(diagnostic_block(transport_retries=value))


@pytest.mark.parametrize("value", [0, -1, True, 1.0])
def test_attempts_per_call_must_be_a_positive_integer(value: object) -> None:
    with pytest.raises(ValidationError, match=r"max_attempts_per_call|must equal"):
        VlmDiagnosticSettings.model_validate(diagnostic_block(max_attempts_per_call=value))


@pytest.mark.parametrize("retries", [1, 2])
def test_counted_retries_set_the_attempts_per_call(retries: int) -> None:
    # Decision 319(7): retries are a profile value; the attempts per call state the same budget.
    loaded = VlmDiagnosticSettings.model_validate(
        diagnostic_block(transport_retries=retries, max_attempts_per_call=retries + 1)
    )
    assert (loaded.transport_retries, loaded.max_attempts_per_call) == (retries, retries + 1)
    with pytest.raises(ValidationError, match=r"must equal 1 \+ transport_retries"):
        VlmDiagnosticSettings.model_validate(
            diagnostic_block(transport_retries=retries, max_attempts_per_call=1)
        )


def test_the_paid_call_cap_must_cover_one_call_with_its_retries() -> None:
    with pytest.raises(ValidationError, match="cannot cover one call with its retries"):
        VlmDiagnosticSettings.model_validate(
            diagnostic_block(max_paid_calls=2, transport_retries=2, max_attempts_per_call=3)
        )


@pytest.mark.parametrize("value", [0, -1, GEMINI_CALL_LIMIT_STORAGE_BOUND + 1, True, 3.0, "25"])
def test_paid_call_cap_refuses_invalid_values(value: object) -> None:
    with pytest.raises(ValidationError, match="max_paid_calls"):
        VlmDiagnosticSettings.model_validate(diagnostic_block(max_paid_calls=value))


def test_paid_call_cap_is_required_and_has_no_source_ceiling() -> None:
    # Decision 314(1): the user's cap (25 in the dev profile) is configuration; 26 and more load.
    block = diagnostic_block()
    del block["max_paid_calls"]
    with pytest.raises(ValidationError, match="every"):
        VlmDiagnosticSettings.model_validate(block)
    for wide in (40, 5_000, GEMINI_CALL_LIMIT_STORAGE_BOUND):
        assert (
            VlmDiagnosticSettings.model_validate(
                diagnostic_block(max_paid_calls=wide)
            ).max_paid_calls
            == wide
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("model", "gemini-3.1-flash"),
        ("provider", "vertex_ai"),
        ("purpose", "production"),
        ("data_boundary", "local"),
        ("thinking_level", "off"),
        ("response_format_mode", "json_object"),
        ("sampling_temperature", 2.5),
        ("max_total_image_bytes", 20_000_000 + 1),
        ("max_response_bytes", 0),
        ("request_timeout_seconds", 0.0),
        ("request_timeout_seconds", float("nan")),
        ("request_timeout_seconds", float("inf")),
        ("request_timeout_seconds", "45"),
        ("max_output_tokens", 0),
        ("max_output_tokens", -1),
        ("max_output_tokens", None),
        ("max_output_tokens", 2048.0),
        ("ledger_busy_timeout_ms", 0),
        ("ledger_busy_timeout_ms", -1),
        ("ledger_busy_timeout_ms", None),
        ("ledger_busy_timeout_ms", True),
    ],
)
def test_identity_and_bounds_are_strict(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        VlmDiagnosticSettings.model_validate(diagnostic_block(**{field: value}))


@pytest.mark.parametrize("seconds", [600.5, 1e9, 1e18])
def test_request_timeout_has_no_source_ceiling(seconds: float) -> None:
    block = diagnostic_block(request_timeout_seconds=seconds)
    assert VlmDiagnosticSettings.model_validate(block).request_timeout_seconds == seconds


@pytest.mark.parametrize("field", ["model", "thinking_level", "sampling_temperature", "enabled"])
def test_every_setting_is_explicit(field: str) -> None:
    block = diagnostic_block()
    del block[field]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        VlmDiagnosticSettings.model_validate(block)


def test_stage_routing_must_match_the_switch() -> None:
    with pytest.raises(ValidationError, match="at least one stage"):
        VlmDiagnosticSettings.model_validate(diagnostic_block(enabled=True))
    with pytest.raises(ValidationError, match="every stage to configured_vision"):
        VlmDiagnosticSettings.model_validate(
            diagnostic_block(
                stage_routes={
                    "planner": "gemini_diagnostic",
                    "audit": "configured_vision",
                    "verification": "configured_vision",
                }
            )
        )
    with pytest.raises(ValidationError, match="name every stage"):
        VlmDiagnosticSettings.model_validate(
            diagnostic_block(stage_routes={"planner": "configured_vision"})
        )
    settings = VlmDiagnosticSettings.model_validate(diagnostic_block())
    with pytest.raises(ValueError, match="not a diagnostic VLM stage"):
        settings.stage_routes.provider_for("base")


@pytest.mark.parametrize(
    "value", ["./gemini.api-key", ".secrets/nested/key", "/abs/.secrets/key", "../.secrets/k"]
)
def test_credential_must_be_a_direct_secret_child(value: str) -> None:
    with pytest.raises(ValidationError, match=r"direct child of \.secrets"):
        VlmDiagnosticSettings.model_validate(diagnostic_block(api_key_file=value))


def test_credential_shares_only_the_gemini_provider_owner() -> None:
    payload = dev_payload()
    payload["vlm_diagnostic"] = diagnostic_block(api_key_file="./.secrets/gemini.api-key")
    RuntimeSettings.model_validate(payload)
    payload["correction"]["service"]["inbound_api_key_file"] = "./.secrets/shared.key"
    payload["vlm_diagnostic"] = diagnostic_block(api_key_file="./.secrets/shared.key")
    assert "must not be shared" in validation_message(payload)


def test_the_diagnostic_needs_its_own_ledger(tmp_path: Path) -> None:
    payload = dev_payload()
    payload["vlm_diagnostic"] = diagnostic_block(
        call_ledger_path=".\\.tmp\\GEMINI-call-ledger.sqlite3"
    )
    assert "its own Gemini call ledger" in validation_message(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("call_ledger_path", "./data/diag.sqlite3"),
        ("call_ledger_path", "../outside.sqlite3"),
        ("evidence_directory", "./.tmp/evidence"),
        ("evidence_directory", "../runs"),
    ],
)
def test_ledger_and_evidence_paths_stay_in_project_storage(
    tmp_path: Path, field: str, value: str
) -> None:
    payload = dev_payload()
    payload["vlm_diagnostic"] = diagnostic_block(**{field: value})
    relative = write_profile(tmp_path, "configs/dev.yaml", payload)
    with pytest.raises(ConfigurationError):
        load_runtime_settings(relative, tmp_path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ledger_busy_timeout_ms", 1),
        ("ledger_busy_timeout_ms", 60_000),
        ("ledger_busy_timeout_ms", 2_500),
        # Decision 315: no source ceiling; values above the former bounds load.
        ("ledger_busy_timeout_ms", 60_001),
        ("request_timeout_seconds", 600.0),
        ("request_timeout_seconds", 45.0),
        ("max_output_tokens", 1),
        ("max_output_tokens", 65_536),
        ("max_output_tokens", 65_537),
        ("max_output_tokens", 2_048),
    ],
)
def test_numeric_operational_bounds_accept_non_default_values(field: str, value: object) -> None:
    settings = VlmDiagnosticSettings.model_validate(diagnostic_block(**{field: value}))
    assert getattr(settings, field) == value


def test_ledger_busy_timeout_override_loads_from_a_profile(tmp_path: Path) -> None:
    payload = dev_payload()
    payload["vlm_diagnostic"] = diagnostic_block(ledger_busy_timeout_ms=2_500)
    relative = write_profile(tmp_path, "configs/dev.yaml", payload)
    diagnostic = load_runtime_settings(relative, tmp_path).settings.vlm_diagnostic
    assert diagnostic is not None and diagnostic.ledger_busy_timeout_ms == 2_500


def test_the_service_profile_refusal_holds_when_reached_directly() -> None:
    """Defense in depth: the standalone-section guard normally refuses first."""

    settings = RuntimeSettings.model_validate(enabled_payload())
    reached = settings.model_copy(update={"service_profile": "vlm"})
    with pytest.raises(ValueError, match="refused in a service profile"):
        reached.validate_vlm_diagnostic()
    payload = yaml.safe_load((ROOT / "configs/services/vlm.example.yaml").read_text("utf-8"))
    payload["vlm_diagnostic"] = enabled_payload()["vlm_diagnostic"]
    with pytest.raises(ValidationError, match="unrelated sections"):
        RuntimeSettings.model_validate(payload)
