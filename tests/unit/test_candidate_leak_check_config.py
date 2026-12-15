"""Audit 953 C3 configuration, validation and identity-digest tests (R-258 / R-261 / dec. 315)."""

from __future__ import annotations

import copy
import math
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    GenerationAcceptanceSettings,
    GenerationCandidateLeakCheckSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
)
from image_correction.reviewed_authorizations import runtime_config_sha256
from image_correction.visual_composition import visual_verifier_settings_from_runtime
from tests.config_factories import (
    generation_acceptance_payload,
    generation_candidate_leak_check_payload,
    text_reader_payload,
    text_verification_payload,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.tracked_configs import tracked_configs
from tests.unit.claude_fixtures import ROOT

pytestmark = pytest.mark.usefixtures("no_network")

LEAK_FIELDS = (
    "mode",
    "min_span_bytes",
    "check_reference_image_text",
    "check_reference_descriptions",
    "watermark_check",
    "timeout_seconds",
)


def _dev_raw() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))


def _with_dev_leak_check(
    leak_block: dict[str, Any],
    *,
    text_verification: dict[str, Any] | None = None,
) -> Any:
    raw = _dev_raw()
    raw["generation_pipeline"]["acceptance"]["candidate_leak_check"] = leak_block
    raw["text_verification"] = text_verification
    encoded = yaml.safe_dump(raw, sort_keys=False).encode("utf-8")
    return load_runtime_settings("configs/dev.yaml", ROOT, encoded=encoded)


def test_default_off_profile_and_vlm_prompt_watermark_validate() -> None:
    off_settings = GenerationCandidateLeakCheckSettings.model_validate(
        generation_candidate_leak_check_payload()
    )
    assert off_settings.mode == "off"
    assert off_settings.min_span_bytes is None
    assert off_settings.check_reference_image_text is False
    assert off_settings.check_reference_descriptions is False
    assert off_settings.watermark_check == "off"
    assert off_settings.timeout_seconds is None

    watermark_only = GenerationCandidateLeakCheckSettings.model_validate(
        generation_candidate_leak_check_payload(watermark_check="vlm_prompt")
    )
    assert watermark_only.mode == "off"
    assert watermark_only.watermark_check == "vlm_prompt"


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "mode": "ocr",
            "min_span_bytes": 12,
            "check_reference_image_text": True,
            "check_reference_descriptions": False,
            "watermark_check": "off",
            "timeout_seconds": 18.5,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 24,
            "check_reference_image_text": False,
            "check_reference_descriptions": True,
            "watermark_check": "vlm_prompt",
            "timeout_seconds": 30.0,
        },
        {
            # Decision 315: no source le= ceiling on min_span_bytes or timeout_seconds.
            "mode": "ocr",
            "min_span_bytes": 1_000_000,
            "check_reference_image_text": True,
            "check_reference_descriptions": True,
            "watermark_check": "vlm_prompt",
            "timeout_seconds": 86_400.0,
        },
    ],
)
def test_non_default_ocr_overrides_validate(overrides: dict[str, object]) -> None:
    settings = GenerationCandidateLeakCheckSettings.model_validate(
        generation_candidate_leak_check_payload(**overrides)
    )
    for key, value in overrides.items():
        assert getattr(settings, key) == value


@pytest.mark.parametrize("missing_key", LEAK_FIELDS)
def test_missing_field_refused_by_explicit_profile(missing_key: str) -> None:
    payload = generation_candidate_leak_check_payload()
    del payload[missing_key]
    with pytest.raises(ValidationError):
        GenerationCandidateLeakCheckSettings.model_validate(payload)


def test_missing_candidate_leak_check_on_acceptance_refused() -> None:
    acceptance = generation_acceptance_payload()
    del acceptance["candidate_leak_check"]
    with pytest.raises(ValidationError):
        GenerationAcceptanceSettings.model_validate(acceptance)


def test_extra_key_on_candidate_leak_check_refused() -> None:
    payload = generation_candidate_leak_check_payload(extra_unknown=1)
    with pytest.raises(ValidationError):
        GenerationCandidateLeakCheckSettings.model_validate(payload)


@pytest.mark.parametrize(
    "bad_overrides",
    [
        {"mode": "off", "min_span_bytes": 12},
        {"mode": "off", "timeout_seconds": 5.0},
        {"mode": "off", "check_reference_image_text": True},
        {"mode": "off", "check_reference_descriptions": True},
        {"mode": "auto"},
        {"watermark_check": "ocr"},
        {"watermark_check": "on"},
        {"mode": "off", "check_reference_image_text": 1},
        {"mode": "off", "check_reference_descriptions": "false"},
        {
            "mode": "ocr",
            "min_span_bytes": None,
            "check_reference_image_text": True,
            "timeout_seconds": 10.0,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 0,
            "check_reference_image_text": True,
            "timeout_seconds": 10.0,
        },
        {
            "mode": "ocr",
            "min_span_bytes": -4,
            "check_reference_image_text": True,
            "timeout_seconds": 10.0,
        },
        {
            "mode": "ocr",
            "min_span_bytes": True,
            "check_reference_image_text": True,
            "timeout_seconds": 10.0,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 16,
            "check_reference_image_text": False,
            "check_reference_descriptions": False,
            "timeout_seconds": 10.0,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 16,
            "check_reference_image_text": True,
            "timeout_seconds": None,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 16,
            "check_reference_image_text": True,
            "timeout_seconds": 0.0,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 16,
            "check_reference_image_text": True,
            "timeout_seconds": -2.0,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 16,
            "check_reference_image_text": True,
            "timeout_seconds": math.nan,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 16,
            "check_reference_image_text": True,
            "timeout_seconds": math.inf,
        },
        {
            "mode": "ocr",
            "min_span_bytes": 16,
            "check_reference_image_text": True,
            "timeout_seconds": True,
        },
    ],
)
def test_invalid_candidate_leak_check_combinations_refused(
    bad_overrides: dict[str, object],
) -> None:
    payload = generation_candidate_leak_check_payload(**bad_overrides)
    with pytest.raises(ValidationError):
        GenerationCandidateLeakCheckSettings.model_validate(payload)


def test_runtime_cross_field_refuses_ocr_mode_without_text_verification_readers() -> None:
    ocr_block = generation_candidate_leak_check_payload(
        mode="ocr",
        min_span_bytes=16,
        check_reference_image_text=True,
        check_reference_descriptions=True,
        timeout_seconds=10.0,
    )
    with pytest.raises(ConfigurationError):
        _with_dev_leak_check(ocr_block, text_verification=None)

    empty_readers_tv = text_verification_payload(
        default_mode="off", min_agreeing_readers=None, readers=[]
    )
    with pytest.raises(ConfigurationError):
        _with_dev_leak_check(ocr_block, text_verification=empty_readers_tv)

    valid_tv = text_verification_payload(min_agreeing_readers=1, readers=[text_reader_payload()])
    resolved = _with_dev_leak_check(ocr_block, text_verification=valid_tv)
    assert resolved.settings.generation_pipeline is not None
    assert resolved.settings.generation_pipeline.acceptance.candidate_leak_check.mode == "ocr"


def test_identity_payload_preserves_off_digest_and_captures_active_settings() -> None:
    base = load_runtime_settings("configs/dev.yaml", ROOT)
    base_identity = runtime_settings_identity_payload(base.settings)
    assert "candidate_leak_check" not in base_identity["generation_pipeline"]["acceptance"]

    valid_tv = text_verification_payload(min_agreeing_readers=1, readers=[text_reader_payload()])
    dev_with_readers = _with_dev_leak_check(
        generation_candidate_leak_check_payload(), text_verification=valid_tv
    )
    off_sha = runtime_config_sha256(dev_with_readers)

    watermark_on = _with_dev_leak_check(
        generation_candidate_leak_check_payload(watermark_check="vlm_prompt"),
        text_verification=valid_tv,
    )
    assert (
        runtime_settings_identity_payload(watermark_on.settings)["generation_pipeline"][
            "acceptance"
        ]["candidate_leak_check"]["watermark_check"]
        == "vlm_prompt"
    )
    assert runtime_config_sha256(watermark_on) != off_sha
    assert (
        visual_verifier_settings_from_runtime(watermark_on.settings).watermark_check == "vlm_prompt"
    )
    assert visual_verifier_settings_from_runtime(base.settings).watermark_check == "off"

    ocr_base = _with_dev_leak_check(
        generation_candidate_leak_check_payload(
            mode="ocr",
            min_span_bytes=16,
            check_reference_image_text=True,
            check_reference_descriptions=True,
            watermark_check="off",
            timeout_seconds=10.0,
        ),
        text_verification=valid_tv,
    )
    ocr_sha = runtime_config_sha256(ocr_base)
    assert ocr_sha != off_sha

    for variant in (
        {"min_span_bytes": 24},
        {"check_reference_image_text": False},
        {"check_reference_descriptions": False},
        {"watermark_check": "vlm_prompt"},
        {"timeout_seconds": 25.0},
    ):
        updated_block = {
            "mode": "ocr",
            "min_span_bytes": 16,
            "check_reference_image_text": True,
            "check_reference_descriptions": True,
            "watermark_check": "off",
            "timeout_seconds": 10.0,
            **variant,
        }
        varied = _with_dev_leak_check(updated_block, text_verification=valid_tv)
        assert runtime_config_sha256(varied) != ocr_sha


def test_all_tracked_yamls_with_generation_acceptance_declare_candidate_leak_check() -> None:
    checked = 0
    for path in tracked_configs(ROOT, "*.yaml"):
        rel_parts = path.relative_to(ROOT).parts
        if "overlays" in rel_parts:
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            continue
        pipeline = raw.get("generation_pipeline")
        if not isinstance(pipeline, dict) or "acceptance" not in pipeline:
            continue
        checked += 1
        acceptance = copy.deepcopy(pipeline["acceptance"])
        assert isinstance(acceptance, dict) and "candidate_leak_check" in acceptance, (
            f"{path} is missing generation_pipeline.acceptance.candidate_leak_check"
        )
        GenerationAcceptanceSettings.model_validate(acceptance)
        if raw.get("service_profile") in {None, "correction"} and "vision" in raw:
            rel = path.relative_to(ROOT).as_posix()
            load_runtime_settings(rel, ROOT)
    assert checked >= 5
