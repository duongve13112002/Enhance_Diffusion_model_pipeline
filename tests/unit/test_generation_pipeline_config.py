"""GEN-PIPELINE configuration: deadlines, store, admission, acceptance caps, profiles.

Every setting is explicit, validated, present in the tracked profiles and has a non-default
override test and a refusal test (CLAUDE.md section 5 configuration audit). Dummy paths only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    STANDALONE_OPTIONAL_SECTIONS,
    ConfigurationError,
    GenerationAcceptanceSettings,
    GenerationAdmissionSettings,
    GenerationDeadlineSettings,
    GenerationPipelineSettings,
    GenerationStoreSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from tests.config_factories import (
    generation_acceptance_payload,
    generation_admission_payload,
    generation_deadlines_payload,
    generation_store_payload,
)
from tests.unit.test_claude_escalation import overlaid

ROOT = Path(__file__).resolve().parents[2]
PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/qwen-image-2-1.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
)


def deadlines(**updates: object) -> GenerationDeadlineSettings:
    return GenerationDeadlineSettings.model_validate(generation_deadlines_payload(**updates))


def store(**updates: object) -> GenerationStoreSettings:
    return GenerationStoreSettings.model_validate(generation_store_payload(**updates))


def admission(**updates: object) -> GenerationAdmissionSettings:
    return GenerationAdmissionSettings.model_validate(generation_admission_payload(**updates))


def acceptance(**updates: object) -> GenerationAcceptanceSettings:
    return GenerationAcceptanceSettings.model_validate(generation_acceptance_payload(**updates))


# --- deadlines ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("job_seconds", 9_000),
        ("planning_seconds", 120),
        ("retrieval_seconds", 45),
        ("enhancement_seconds", 90),
        ("generation_seconds", 1_800),
        ("verification_seconds", 600),
    ],
)
def test_each_deadline_takes_a_non_default_value(field: str, value: int) -> None:
    settings = deadlines(**{field: value})
    assert getattr(settings, field) == value and settings != deadlines()


@pytest.mark.parametrize("field", list(generation_deadlines_payload()))
def test_every_deadline_must_be_declared(field: str) -> None:
    payload = generation_deadlines_payload()
    del payload[field]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationDeadlineSettings.model_validate(payload)


@pytest.mark.parametrize("field", list(generation_deadlines_payload()))
@pytest.mark.parametrize("value", [0, -1, True, 60.0, "60", None])
def test_deadlines_refuse_out_of_range_and_non_integer_values(field: str, value: object) -> None:
    with pytest.raises(ValidationError, match=field):
        deadlines(**{field: value})


def test_the_stage_deadlines_must_fit_inside_the_job_deadline() -> None:
    total = 300 + 300 + 600 + 3_600 + 1_800
    assert deadlines(job_seconds=total)
    with pytest.raises(ValidationError, match="cannot exceed generation_pipeline job_seconds"):
        deadlines(job_seconds=total - 1)


def test_an_unknown_deadline_field_is_refused() -> None:
    with pytest.raises(ValidationError, match="surprise"):
        deadlines(surprise=1)


# --- store ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("database_path", "./data/other/jobs.sqlite3"),
        ("artifact_root", "./runs/other-generation"),
        ("busy_timeout_ms", 250),
        ("idempotency_ttl_seconds", 60),
        ("retention_seconds", 1),
        ("retention_seconds", 31_536_000),
        ("max_recovery_jobs", 5),
    ],
)
def test_each_store_setting_takes_a_non_default_value(field: str, value: object) -> None:
    settings = store(**{field: value})
    assert getattr(settings, field) == value and settings != store()


@pytest.mark.parametrize("field", list(generation_store_payload()))
def test_every_store_setting_must_be_declared(field: str) -> None:
    payload = generation_store_payload()
    del payload[field]
    with pytest.raises(ValidationError):
        GenerationStoreSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"busy_timeout_ms": 0}, "busy_timeout_ms"),
        ({"idempotency_ttl_seconds": 0}, "idempotency_ttl_seconds"),
        ({"retention_seconds": 0}, "retention_seconds"),
        ({"retention_seconds": -1}, "retention_seconds"),
        ({"retention_seconds": True}, "retention_seconds"),
        ({"max_recovery_jobs": 0}, "max_recovery_jobs"),
        ({"max_recovery_jobs": 1.5}, "max_recovery_jobs"),
    ],
)
def test_the_store_refuses_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        store(**updates)


def test_the_interruption_policy_defaults_to_fail_and_resume_is_accepted() -> None:
    assert store().interruption_policy == "fail"
    assert store().max_resumes_per_job == 2
    resumed = store(interruption_policy="resume", max_resumes_per_job=5)
    assert (resumed.interruption_policy, resumed.max_resumes_per_job) == ("resume", 5)
    assert store(max_resumes_per_job=0).max_resumes_per_job == 0
    assert store(max_resumes_per_job=10).max_resumes_per_job == 10


@pytest.mark.parametrize("value", [-1, True, 1.5, "2", None])
def test_the_resume_budget_refuses_values_outside_its_bound(value: object) -> None:
    with pytest.raises(ValidationError, match="max_resumes_per_job"):
        store(max_resumes_per_job=value)


def test_the_resume_budget_is_required() -> None:
    payload = generation_store_payload()
    del payload["max_resumes_per_job"]
    with pytest.raises(ValidationError, match="must declare every setting explicitly"):
        GenerationStoreSettings.model_validate(payload)


@pytest.mark.parametrize("value", ["pause", "", "FAIL", None, True, 1])
def test_the_interruption_policy_refuses_anything_but_fail_or_resume(value: object) -> None:
    with pytest.raises(ValidationError, match="interruption_policy"):
        store(interruption_policy=value)


def _runtime_with(section: str, **updates: object) -> RuntimeSettings:
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    payload["generation_pipeline"][section].update(updates)
    return RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "updates",
    [
        {"database_path": "../outside/jobs.sqlite3"},
        {"database_path": "/tmp/jobs.sqlite3"},
        {"artifact_root": "../outside"},
        {"artifact_root": "./models/generation"},
        {"database_path": "./data/generation/x", "artifact_root": "./data/generation/x"},
    ],
)
def test_store_paths_outside_the_approved_directories_are_refused(updates: dict[str, Any]) -> None:
    settings = _runtime_with("store", **updates)
    with pytest.raises((ConfigurationError, ValueError)):
        resolve_runtime_settings(settings, ROOT)


def test_the_committed_store_paths_resolve_inside_the_project() -> None:
    resolved = resolve_runtime_settings(_runtime_with("store"), ROOT)
    for name in ("generation_database", "generation_artifact_root"):
        assert ROOT.resolve() in Path(resolved.component_paths[name]).resolve().parents


# --- admission ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_concurrent_jobs", 6),
        ("max_queue_jobs", 0),
        ("max_queue_jobs", 100),
        ("max_concurrent_heavy_stages", 3),
        ("generator_busy_retries", 0),
        ("generator_busy_retries", 5),
        ("generator_busy_backoff_seconds", 0.5),
        ("max_prompt_characters", 1),
        ("max_prompt_characters", 65_536),
        ("prompt_text_hold_entries", 0),
        ("prompt_text_hold_entries", 5_000),
        ("prompt_text_hold_bytes", 0),
        ("prompt_text_hold_bytes", 10**10),
        ("prompt_text_hold_seconds", 0.0),
        ("prompt_text_hold_seconds", 1e9),
    ],
)
def test_each_admission_setting_takes_a_non_default_value(field: str, value: object) -> None:
    settings = admission(**{field: value})
    assert getattr(settings, field) == value and settings != admission()


@pytest.mark.parametrize("field", list(generation_admission_payload()))
def test_every_admission_setting_must_be_declared(field: str) -> None:
    payload = generation_admission_payload()
    del payload[field]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationAdmissionSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"max_concurrent_jobs": 1}, "max_concurrent_jobs"),
        ({"max_queue_jobs": -1}, "max_queue_jobs"),
        ({"max_concurrent_heavy_stages": 0}, "max_concurrent_heavy_stages"),
        ({"max_concurrent_heavy_stages": True}, "max_concurrent_heavy_stages"),
        ({"generator_busy_retries": -1}, "generator_busy_retries"),
        ({"generator_busy_backoff_seconds": 0.0}, "generator_busy_backoff_seconds"),
        ({"generator_busy_backoff_seconds": float("inf")}, "generator_busy_backoff_seconds"),
        ({"generator_busy_backoff_seconds": float("nan")}, "generator_busy_backoff_seconds"),
        ({"max_prompt_characters": 0}, "max_prompt_characters"),
        ({"max_prompt_characters": True}, "max_prompt_characters"),
        ({"max_prompt_characters": 8.5}, "max_prompt_characters"),
        ({"prompt_text_hold_entries": -1}, "prompt_text_hold_entries"),
        ({"prompt_text_hold_entries": True}, "prompt_text_hold_entries"),
        ({"prompt_text_hold_entries": 2.5}, "prompt_text_hold_entries"),
        ({"prompt_text_hold_entries": "32"}, "prompt_text_hold_entries"),
        ({"prompt_text_hold_bytes": -1}, "prompt_text_hold_bytes"),
        ({"prompt_text_hold_bytes": True}, "prompt_text_hold_bytes"),
        ({"prompt_text_hold_bytes": 1.5}, "prompt_text_hold_bytes"),
        ({"prompt_text_hold_seconds": -0.1}, "prompt_text_hold_seconds"),
        ({"prompt_text_hold_seconds": float("inf")}, "prompt_text_hold_seconds"),
        ({"prompt_text_hold_seconds": float("nan")}, "prompt_text_hold_seconds"),
        ({"prompt_text_hold_seconds": "60"}, "prompt_text_hold_seconds"),
        ({"prompt_text_hold_seconds": None}, "prompt_text_hold_seconds"),
    ],
)
def test_admission_refuses_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        admission(**updates)


@pytest.mark.parametrize("field", ["verdict_reason_characters", "verdict_rows_bytes"])
@pytest.mark.parametrize("value", [0, -1, True, "8", 8.5, None])
def test_verdict_admission_caps_are_strict_and_positive(field: str, value: object) -> None:
    assert getattr(admission(**{field: 8}), field) == 8
    with pytest.raises(ValidationError, match=field):
        admission(**{field: value})


def test_verdict_byte_ceiling_matches_the_record_budget() -> None:
    from image_correction.config import VERDICT_ROWS_BYTES_CEILING
    from image_correction.generation_jobs import MAX_RECORD_BYTES, RECORD_BYTES_PER_CANDIDATE
    from image_correction.image_generation import MAX_CANDIDATES_PER_JOB

    ceiling = MAX_RECORD_BYTES - MAX_CANDIDATES_PER_JOB * RECORD_BYTES_PER_CANDIDATE
    assert admission(verdict_rows_bytes=ceiling).verdict_rows_bytes == VERDICT_ROWS_BYTES_CEILING
    with pytest.raises(ValidationError, match="job-level record budget"):
        admission(verdict_rows_bytes=ceiling + 1)


def test_generation_limits_above_the_former_ceilings_are_profile_values() -> None:
    big = 10**12
    assert deadlines(job_seconds=big, generation_seconds=86_401).generation_seconds == 86_401
    assert deadlines(job_seconds=big, verification_seconds=big // 2).job_seconds == big
    assert store(busy_timeout_ms=60_001).busy_timeout_ms == 60_001
    assert store(idempotency_ttl_seconds=31_536_001).idempotency_ttl_seconds == 31_536_001
    assert store(retention_seconds=big).retention_seconds == big
    assert store(max_recovery_jobs=100_001).max_recovery_jobs == 100_001
    assert store(max_resumes_per_job=101, max_resumes_bound=101).max_resumes_per_job == 101
    assert admission(max_queue_jobs=4_097).max_queue_jobs == 4_097
    assert admission(max_prompt_characters=65_537).max_prompt_characters == 65_537
    assert admission(prompt_text_hold_entries=10**9).prompt_text_hold_entries == 10**9
    assert admission(prompt_text_hold_bytes=10**15).prompt_text_hold_bytes == 10**15
    assert admission(prompt_text_hold_seconds=1e15).prompt_text_hold_seconds == 1e15
    assert admission(generator_busy_retries=11).generator_busy_retries == 11
    assert acceptance(max_identity_references_per_call=65).max_identity_references_per_call == 65
    assert acceptance(max_identity_extra_calls=9).max_identity_extra_calls == 9


@pytest.mark.parametrize("seconds", [61.0, 1e9, 1e18])
def test_admission_backoff_has_no_source_ceiling(seconds: float) -> None:
    assert (
        admission(generator_busy_backoff_seconds=seconds).generator_busy_backoff_seconds == seconds
    )


# --- identity-judge caps (acceptance) -------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_identity_references_per_call", 1),
        ("max_identity_references_per_call", 64),
        ("max_identity_extra_calls", 0),
        ("max_identity_extra_calls", 8),
    ],
)
def test_each_identity_cap_takes_a_non_default_value(field: str, value: int) -> None:
    settings = acceptance(**{field: value})
    assert getattr(settings, field) == value and settings != acceptance()


@pytest.mark.parametrize("field", ["max_identity_references_per_call", "max_identity_extra_calls"])
def test_every_identity_cap_must_be_declared(field: str) -> None:
    payload = generation_acceptance_payload()
    del payload[field]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationAcceptanceSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"max_identity_references_per_call": 0}, "max_identity_references_per_call"),
        ({"max_identity_references_per_call": True}, "max_identity_references_per_call"),
        ({"max_identity_extra_calls": -1}, "max_identity_extra_calls"),
        ({"max_identity_extra_calls": 1.0}, "max_identity_extra_calls"),
    ],
)
def test_the_identity_caps_refuse_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        acceptance(**updates)


# --- the block, the profiles and the digest -------------------------------------------------------


@pytest.mark.parametrize(
    "section", ["deadlines", "store", "admission", "roster_style", "reference_send"]
)
def test_the_pipeline_block_requires_every_section(section: str) -> None:
    pipeline = load_runtime_settings("configs/dev.yaml", ROOT).settings.generation_pipeline
    assert pipeline is not None
    values = pipeline.model_dump(mode="python")
    del values[section]
    with pytest.raises(ValidationError, match="declare every section explicitly"):
        GenerationPipelineSettings.model_validate(values)


def _pipeline_of(profile: str) -> GenerationPipelineSettings:
    """The block through the real loader, or the raw block of a profile that is documented as
    non-composable on its own (the external SGLang example needs a separate editor section)."""

    if profile == "configs/external-sglang-qwen-image-2-1.example.yaml":
        raw = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
        return GenerationPipelineSettings.model_validate(raw["generation_pipeline"])
    pipeline = load_runtime_settings(profile, ROOT).settings.generation_pipeline
    assert pipeline is not None
    return pipeline


@pytest.mark.parametrize("profile", PROFILES)
def test_the_committed_profiles_keep_the_pipeline_off_and_declare_every_new_setting(
    profile: str,
) -> None:
    pipeline = _pipeline_of(profile)
    assert pipeline.enabled is False
    assert pipeline.retrieval.mode == "off" and pipeline.enhancement.mode == "off"
    assert pipeline.deadlines.job_seconds >= 1
    assert pipeline.admission.max_concurrent_heavy_stages == (
        1 if profile in {"configs/dev.yaml", "configs/evaluation/r3-gen-8gb.example.yaml"} else 4
    )
    assert pipeline.acceptance.max_identity_references_per_call == 4
    assert pipeline.acceptance.max_identity_extra_calls == 1
    assert pipeline.store.retention_seconds == 604_800
    assert pipeline.store.interruption_policy == "fail"
    assert pipeline.store.max_resumes_per_job == 2
    assert pipeline.admission.max_prompt_characters == 8_192
    # Decision 567: today's values of the three prompt-text hold bounds, in every profile.
    assert pipeline.admission.prompt_text_hold_entries == 32
    assert pipeline.admission.prompt_text_hold_bytes == 4_194_304
    assert pipeline.admission.prompt_text_hold_seconds == 3_600.0
    assert pipeline.admission.verdict_reason_characters == 1024
    assert pipeline.admission.verdict_rows_bytes == 131_072


@pytest.mark.parametrize("profile", PROFILES)
def test_the_profile_text_names_each_new_setting(profile: str) -> None:
    text = (ROOT / profile).read_text(encoding="utf-8")
    for name in (
        "job_seconds:",
        "retention_seconds:",
        "idempotency_ttl_seconds:",
        "max_concurrent_heavy_stages:",
        "interruption_policy: fail",
        "max_resumes_per_job: 2",
        "max_prompt_characters:",
        "prompt_text_hold_entries: 32",
        "prompt_text_hold_bytes: 4194304",
        "prompt_text_hold_seconds: 3600.0",
        "verdict_reason_characters: 1024",
        "verdict_rows_bytes: 131072",
        "max_identity_references_per_call:",
        "max_identity_extra_calls:",
    ):
        assert name in text, name


def test_the_correction_service_may_host_the_pipeline_block() -> None:
    assert "generation_pipeline" in STANDALONE_OPTIONAL_SECTIONS["correction"]


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("deadlines", "job_seconds", 9_000),
        ("store", "retention_seconds", 60),
        ("admission", "max_prompt_characters", 100),
        ("admission", "max_concurrent_heavy_stages", 2),
        ("acceptance", "max_identity_extra_calls", 0),
    ],
)
def test_a_changed_setting_changes_the_profile_dump_and_so_its_digest(
    section: str, field: str, value: int
) -> None:
    base = load_runtime_settings("configs/dev.yaml", ROOT).settings
    changed = _runtime_with(section, **{field: value})
    assert changed.model_dump(mode="json") != base.model_dump(mode="json")
    assert RuntimeSettings.model_validate(changed.model_dump(mode="json")) == changed


def _enabled_payload() -> dict[str, Any]:
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    payload["generation_pipeline"]["enabled"] = True
    client = payload["generation_pipeline"]["generators"]["flux2-klein"]["client"]
    client["request"]["mode"] = "qualification"
    return payload


def test_enabling_the_pipeline_is_accepted_only_with_the_planner_and_a_qwen_verifier() -> None:
    assert RuntimeSettings.model_validate(_enabled_payload()).generation_pipeline.enabled
    payload = _enabled_payload()
    payload["verification"]["provider_id"] = "claude"
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)
    payload = _enabled_payload()
    payload["requirement_planner"] = None
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


# --- Claude verification escalation with an enabled pipeline (decision 248) --------------


def _escalated_payload(**roles: bool) -> dict[str, Any]:

    payload = overlaid("dev")
    pipeline = payload["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    switches = payload["claude"]["escalation"]["roles"]
    for role, enabled in roles.items():
        switches[role]["enabled"] = enabled
    return payload


def test_an_enabled_pipeline_loads_with_claude_verification_escalation() -> None:
    loaded = RuntimeSettings.model_validate(_escalated_payload(verification=True))
    assert loaded.generation_pipeline is not None and loaded.generation_pipeline.enabled
    assert loaded.claude is not None and loaded.claude.escalation.allows("verification")


def test_generation_escalation_needs_the_observation_first_protocol_precisely() -> None:
    payload = _escalated_payload(verification=True)
    payload["verification"]["protocol"] = "full_payload_v06"
    with pytest.raises(ValidationError, match="generation_verification_escalation_protocol"):
        RuntimeSettings.model_validate(payload)
    # The refusal needs the verification role on; without it the protocol is the profile's.
    payload = _escalated_payload(verification=False)
    payload["verification"]["protocol"] = "full_payload_v06"
    assert RuntimeSettings.model_validate(payload).generation_pipeline.enabled
    # With the pipeline off, correction keeps its own verification escalation.
    payload = _escalated_payload(verification=True)
    payload["generation_pipeline"]["enabled"] = False
    payload["verification"]["protocol"] = "full_payload_v06"
    assert RuntimeSettings.model_validate(payload).claude.escalation.allows("verification")
