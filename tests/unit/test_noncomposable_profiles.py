"""Each registered noncomposable tracked profile refuses for exactly its recorded reason.

Evidence class: ``unit``. Profile sweeps skip the registry entries, so this test keeps them
honest: a listed profile that starts loading, or fails for any additional reason, fails here.
The registry is empty since R3-VAST-READY a2 (the SGLang Qwen example now loads); the matching
mechanism is still exercised against a synthetic entry so a future registration is checked.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import ConfigurationError, RuntimeSettings, load_runtime_settings
from tests.support import tracked_profiles
from tests.support.tracked_profiles import (
    NONCOMPOSABLE_ERROR_LOCATIONS,
    NONCOMPOSABLE_TRACKED_PROFILES,
    is_noncomposable,
)

ROOT = Path(__file__).resolve().parents[2]
SGLANG_QWEN = "configs/external-sglang-qwen-image-2-1.example.yaml"
SYNTHETIC = "configs/synthetic-refusal.example.yaml"
SYNTHETIC_REASON = "Qwen Images Edit route requires its explicit prompt contract"


def _is_only_the_recorded_refusal(errors: Sequence[Mapping[str, Any]], profile: str) -> bool:
    """True only when the sole validation error is the registered location and exact message."""

    return (
        len(errors) == 1
        and errors[0]["type"] == "value_error"
        and tuple(errors[0]["loc"]) == tracked_profiles.NONCOMPOSABLE_ERROR_LOCATIONS[profile]
        # Pydantic renders a validator's ValueError as "Value error, <message>".
        and errors[0]["msg"]
        == f"Value error, {tracked_profiles.NONCOMPOSABLE_TRACKED_PROFILES[profile]}"
    )


@pytest.fixture
def synthetic_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(
        tracked_profiles.NONCOMPOSABLE_TRACKED_PROFILES, SYNTHETIC, SYNTHETIC_REASON
    )
    monkeypatch.setitem(
        tracked_profiles.NONCOMPOSABLE_ERROR_LOCATIONS, SYNTHETIC, ("editor", "openai_images")
    )


def test_every_registered_profile_records_its_error_location() -> None:
    assert set(NONCOMPOSABLE_ERROR_LOCATIONS) == set(NONCOMPOSABLE_TRACKED_PROFILES)


@pytest.mark.parametrize("profile", sorted(NONCOMPOSABLE_TRACKED_PROFILES))
def test_registered_profile_refuses_for_exactly_its_recorded_reason(profile: str) -> None:
    assert (ROOT / profile).is_file(), profile
    with pytest.raises(ConfigurationError, match="configuration did not pass validation") as caught:
        load_runtime_settings(profile, ROOT)
    cause = caught.value.__cause__
    assert isinstance(cause, ValidationError)
    assert _is_only_the_recorded_refusal(cause.errors(), profile), cause.errors()


def test_the_sglang_example_is_no_longer_registered_and_loads() -> None:
    assert not is_noncomposable(SGLANG_QWEN)
    resolved = load_runtime_settings(SGLANG_QWEN, ROOT)
    images = resolved.settings.editor.openai_images
    assert images is not None and images.qwen_prompt_contract is not None


def test_removing_the_sglang_contract_still_names_the_missing_rule() -> None:
    """Negative control: the example is not loadable by accident, the contract carries it."""

    raw = yaml.safe_load((ROOT / SGLANG_QWEN).read_text(encoding="utf-8"))
    raw["editor"]["openai_images"]["qwen_prompt_contract"] = None
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(raw)
    assert [error["msg"] for error in caught.value.errors()] == [
        "Value error, Qwen Images Edit route requires its explicit prompt contract"
    ]


def test_an_additional_invalid_setting_is_not_hidden_by_the_registry(
    synthetic_registry: None,
) -> None:
    """Negative control: a second, unrelated error must break the exact-refusal check."""

    raw = yaml.safe_load((ROOT / SGLANG_QWEN).read_text(encoding="utf-8"))
    raw["editor"]["openai_images"]["qwen_prompt_contract"] = None
    raw["policy"]["allow_cloud"] = "false"
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(raw)
    assert caught.value.error_count() == 2
    assert not _is_only_the_recorded_refusal(caught.value.errors(), SYNTHETIC)


def test_a_changed_message_or_location_is_not_accepted(synthetic_registry: None) -> None:
    """Negative controls: the exact message and location are both required."""

    exact = {
        "type": "value_error",
        "loc": ("editor", "openai_images"),
        "msg": f"Value error, {SYNTHETIC_REASON}",
    }
    assert _is_only_the_recorded_refusal([exact], SYNTHETIC)
    assert not _is_only_the_recorded_refusal(
        [{**exact, "msg": f"Value error, unrelated failure; {SYNTHETIC_REASON}"}], SYNTHETIC
    )
    assert not _is_only_the_recorded_refusal([{**exact, "msg": SYNTHETIC_REASON}], SYNTHETIC)
    assert not _is_only_the_recorded_refusal([{**exact, "loc": ("policy",)}], SYNTHETIC)
    assert not _is_only_the_recorded_refusal([{**exact, "type": "bool_type"}], SYNTHETIC)


def test_registry_matching_is_exact_by_path_suffix(synthetic_registry: None) -> None:
    assert is_noncomposable(SYNTHETIC)
    assert is_noncomposable(str(ROOT / SYNTHETIC))
    assert not is_noncomposable("configs/dev.yaml")
    assert not is_noncomposable("x" + SYNTHETIC)
