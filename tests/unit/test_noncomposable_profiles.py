"""Each registered noncomposable tracked profile refuses for exactly its recorded reason.

Evidence class: ``unit``. Profile sweeps skip the registry entries, so this test keeps them
honest: a listed profile that starts loading, or fails for any additional reason, fails here.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import ConfigurationError, RuntimeSettings, load_runtime_settings
from tests.support.tracked_profiles import (
    NONCOMPOSABLE_ERROR_LOCATIONS,
    NONCOMPOSABLE_TRACKED_PROFILES,
    is_noncomposable,
)

ROOT = Path(__file__).resolve().parents[2]
SGLANG_QWEN = "configs/external-sglang-qwen-image-2-1.example.yaml"


def _is_only_the_recorded_refusal(error: ValidationError, profile: str) -> bool:
    """True only when the sole validation error is the registered location and message."""

    errors = error.errors()
    return (
        len(errors) == 1
        and errors[0]["type"] == "value_error"
        and tuple(errors[0]["loc"]) == NONCOMPOSABLE_ERROR_LOCATIONS[profile]
        and str(errors[0]["msg"]).endswith(NONCOMPOSABLE_TRACKED_PROFILES[profile])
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
    assert _is_only_the_recorded_refusal(cause, profile), cause.errors()


def test_an_additional_invalid_setting_is_not_hidden_by_the_registry() -> None:
    """Negative control: a second, unrelated error must break the exact-refusal check."""

    raw = yaml.safe_load((ROOT / SGLANG_QWEN).read_text(encoding="utf-8"))
    raw["policy"]["allow_cloud"] = "false"
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(raw)
    assert caught.value.error_count() == 2
    assert not _is_only_the_recorded_refusal(caught.value, SGLANG_QWEN)


def test_registry_matching_is_exact_by_path_suffix() -> None:
    name = next(iter(NONCOMPOSABLE_TRACKED_PROFILES))
    assert is_noncomposable(name)
    assert is_noncomposable(str(ROOT / name))
    assert not is_noncomposable("configs/dev.yaml")
    assert not is_noncomposable("x" + name)
