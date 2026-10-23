"""R3-Q2-PARSERS (decisions 449, 452): the two ``reply_excerpt_bytes`` profile values.

Every committed profile that declares ``generation_pipeline.retrieval.reference_verification`` or a
``merged_vlm`` block carries the key (512 in the base profiles); the 446 rerun overlay and the Haiku
arm overlay carry the measurement value (16384, decision 452) with its note, while the run-439
overlay keeps 512 and declares no reference-verification cap; a non-default value reaches the
settings the parsers read, and a missing or invalid one is refused.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_generation_retrieval_config import ROOT, _payload
from tests.unit.test_merged_vlm_config import COMMITTED as MERGED_PROFILES

BASE_VALUE = 512
MEASUREMENT_VALUE = 16_384
NOTE = "Measurement value, decision 452; choose the cap from observed lengths."
RUN_OVERLAYS = (
    "configs/overlays/route-a-generation-context.example.yaml",
    "configs/overlays/claude-haiku-primary-arm.example.yaml",
)
RUN_439_OVERLAY = "configs/overlays/route-a-generation.example.yaml"


def _yaml(path: str) -> dict[str, Any]:
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))


def _verification_profiles() -> list[str]:
    found = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        relative = path.relative_to(ROOT).as_posix()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        retrieval = ((data.get("generation_pipeline") or {}).get("retrieval")) or {}
        if "reference_verification" in retrieval and "schema_version" in data:
            found.append(relative)
    return found


VERIFICATION_PROFILES = _verification_profiles()


def test_the_discovery_finds_the_profiles_that_verify_references() -> None:
    assert {"configs/dev.yaml", "configs/linux-h200.yaml"} <= set(VERIFICATION_PROFILES)
    assert len(VERIFICATION_PROFILES) >= 6


@pytest.mark.parametrize("path", VERIFICATION_PROFILES)
def test_every_profile_with_reference_verification_carries_the_base_cap(path: str) -> None:
    block = _yaml(path)["generation_pipeline"]["retrieval"]["reference_verification"]
    assert block["reply_excerpt_bytes"] == BASE_VALUE


@pytest.mark.parametrize("path", MERGED_PROFILES)
def test_every_profile_with_a_merged_block_carries_the_base_cap(path: str) -> None:
    assert _yaml(path)["merged_vlm"]["reply_excerpt_bytes"] == BASE_VALUE


@pytest.mark.parametrize("path", RUN_OVERLAYS)
def test_the_run_overlays_carry_the_measurement_value_with_its_note(path: str) -> None:
    text = (ROOT / path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    retrieval = (data.get("generation_pipeline") or {}).get("retrieval") or {}
    values = [
        (retrieval.get("reference_verification") or {}).get("reply_excerpt_bytes"),
        (retrieval.get("concept_selection") or {}).get("reply_excerpt_bytes"),
        (data.get("merged_vlm") or {}).get("reply_excerpt_bytes"),
    ]
    declared = [value for value in values if value is not None]
    assert declared and set(declared) == {MEASUREMENT_VALUE}
    assert text.count(NOTE) == len(declared)


def test_the_run_439_overlay_keeps_its_cap_and_adds_no_verification_cap() -> None:
    retrieval = _yaml(RUN_439_OVERLAY)["generation_pipeline"]["retrieval"]
    assert retrieval["concept_selection"]["reply_excerpt_bytes"] == BASE_VALUE
    assert "reference_verification" not in retrieval


def test_a_non_default_reference_verification_cap_reaches_the_settings() -> None:
    payload = _payload("configs/dev.yaml")
    payload["generation_pipeline"]["retrieval"]["reference_verification"]["reply_excerpt_bytes"] = (
        MEASUREMENT_VALUE
    )
    settings = RuntimeSettings.model_validate(payload)
    assert settings.generation_pipeline is not None
    block = settings.generation_pipeline.retrieval.reference_verification
    assert block.reply_excerpt_bytes == MEASUREMENT_VALUE


@pytest.mark.parametrize("value", [-1, 1.5, "512", None, True])
def test_a_profile_with_an_invalid_cap_is_refused(value: object) -> None:
    payload = _payload("configs/dev.yaml")
    payload["generation_pipeline"]["retrieval"]["reference_verification"]["reply_excerpt_bytes"] = (
        value
    )
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)
    payload = _payload("configs/dev.yaml")
    payload["merged_vlm"]["reply_excerpt_bytes"] = value
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_a_profile_without_a_cap_is_refused_not_defaulted() -> None:
    payload = _payload("configs/dev.yaml")
    del payload["generation_pipeline"]["retrieval"]["reference_verification"]["reply_excerpt_bytes"]
    with pytest.raises(ValidationError, match="declare every setting"):
        RuntimeSettings.model_validate(payload)
    payload = _payload("configs/dev.yaml")
    del payload["merged_vlm"]["reply_excerpt_bytes"]
    with pytest.raises(ValidationError, match="declare every setting"):
        RuntimeSettings.model_validate(payload)


def test_the_merged_service_exposes_the_cap_the_edit_check_reads() -> None:
    from tests.unit.merged_vlm_service_doubles import TransportDouble, service_for

    service = service_for(TransportDouble(), reply_excerpt_bytes=2048)
    assert service.reply_excerpt_bytes == 2048
