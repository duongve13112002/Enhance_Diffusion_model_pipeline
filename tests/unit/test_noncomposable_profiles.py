"""Each registered noncomposable tracked profile refuses for exactly its recorded reason.

Evidence class: ``unit``. Profile sweeps skip the registry entries, so this test keeps them
honest: a listed profile that starts loading, or fails for any additional reason, fails here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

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


def _is_only_the_recorded_refusal(errors: Sequence[Mapping[str, Any]], profile: str) -> bool:
    """True only when the sole validation error is the registered location and exact message."""

    return (
        len(errors) == 1
        and errors[0]["type"] == "value_error"
        and tuple(errors[0]["loc"]) == NONCOMPOSABLE_ERROR_LOCATIONS[profile]
        # Pydantic renders a validator's ValueError as "Value error, <message>".
        and errors[0]["msg"] == f"Value error, {NONCOMPOSABLE_TRACKED_PROFILES[profile]}"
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


def test_sglang_example_refusal_names_the_qwen_prompt_contract_rule() -> None:
    """The literal rule text is asserted here, not read back from the registry."""

    with pytest.raises(ConfigurationError, match="configuration did not pass validation") as caught:
        load_runtime_settings(SGLANG_QWEN, ROOT)
    cause = caught.value.__cause__
    assert isinstance(cause, ValidationError)
    assert [error["msg"] for error in cause.errors()] == [
        "Value error, Qwen Images Edit route requires its explicit prompt contract"
    ]


def test_an_additional_invalid_setting_is_not_hidden_by_the_registry() -> None:
    """Negative control: a second, unrelated error must break the exact-refusal check."""

    raw = yaml.safe_load((ROOT / SGLANG_QWEN).read_text(encoding="utf-8"))
    raw["policy"]["allow_cloud"] = "false"
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(raw)
    assert caught.value.error_count() == 2
    assert not _is_only_the_recorded_refusal(caught.value.errors(), SGLANG_QWEN)


def test_a_changed_message_or_location_is_not_accepted() -> None:
    """Negative controls: the exact message and location are both required."""

    reason = NONCOMPOSABLE_TRACKED_PROFILES[SGLANG_QWEN]
    exact = {
        "type": "value_error",
        "loc": NONCOMPOSABLE_ERROR_LOCATIONS[SGLANG_QWEN],
        "msg": f"Value error, {reason}",
    }
    assert _is_only_the_recorded_refusal([exact], SGLANG_QWEN)
    assert not _is_only_the_recorded_refusal(
        [{**exact, "msg": f"Value error, unrelated failure; {reason}"}], SGLANG_QWEN
    )
    assert not _is_only_the_recorded_refusal([{**exact, "msg": reason}], SGLANG_QWEN)
    assert not _is_only_the_recorded_refusal([{**exact, "loc": ("policy",)}], SGLANG_QWEN)
    assert not _is_only_the_recorded_refusal([{**exact, "type": "bool_type"}], SGLANG_QWEN)


def test_registry_matching_is_exact_by_path_suffix() -> None:
    name = next(iter(NONCOMPOSABLE_TRACKED_PROFILES))
    assert is_noncomposable(name)
    assert is_noncomposable(str(ROOT / name))
    assert not is_noncomposable("configs/dev.yaml")
    assert not is_noncomposable("x" + name)
