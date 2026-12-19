"""Decision 1011 Q5. Alias labels stay in job records and out of verdict identity."""

from __future__ import annotations

from copy import deepcopy
from functools import cache
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, runtime_settings_profile_payload
from image_correction.reviewed_authorizations import runtime_config_sha256
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_vlm_selection import split_verifier_payload


@cache
def profile() -> dict[str, Any]:
    return bind_used_roles(split_verifier_payload())


def digest(raw: dict[str, Any]) -> str:
    return runtime_config_sha256(SimpleNamespace(settings=RuntimeSettings.model_validate(raw)))


@given(st.integers(min_value=0, max_value=2**32 - 1))
def test_backend_names_and_declaration_order_do_not_enter_runtime_evidence(suffix: int) -> None:
    raw = deepcopy(profile())
    # An inactive list exercises the same serialization as unanimity and agreement.
    raw["vlm_role_backends"]["model_memory"] = ["remote_verifier", "local_vlm"]
    expected = digest(raw)
    names = {key: f"b-{suffix}.{i}" for i, key in enumerate(raw["vlm_backends"])}
    raw["vlm_backends"] = {
        names[key]: value for key, value in reversed(raw["vlm_backends"].items())
    }
    for role, member in raw["vlm_role_backends"].items():
        raw["vlm_role_backends"][role] = (
            [names[key] for key in member] if isinstance(member, list) else names[member]
        )
    assert digest(raw) == expected
    settings = RuntimeSettings.model_validate(raw)
    assert runtime_settings_profile_payload(settings)["vlm_backends"] == raw["vlm_backends"]
    assert settings.vlm_backend_sharing()
    assert all(group["backend"] in names.values() for group in settings.vlm_backend_sharing())
    raw["vlm_role_backends"]["model_memory"].reverse()
    assert digest(raw) != expected


def test_evidence_binds_same_model_connection_and_capabilities() -> None:
    raw = deepcopy(profile())
    expected = digest(raw)
    raw["vlm_role_backends"]["generation_verifier"] = "remote_verifier"
    assert digest(raw) != expected
    raw["vlm_role_backends"]["generation_verifier"] = "local_vlm"
    raw["vlm_backends"]["local_vlm"]["capabilities"]["max_images"] = 3
    assert digest(raw) != expected
    raw["vlm_role_backends"]["generation_verifier"] = "missing"
    with pytest.raises(ValidationError, match="not defined"):
        digest(raw)


def test_identical_aliases_cannot_change_the_selection_by_sorting_differently() -> None:
    raw = deepcopy(profile())
    raw["vlm_backends"]["alias"] = raw["vlm_backends"]["local_vlm"]
    expected = digest(raw)
    raw["vlm_role_backends"]["audit"] = "alias"
    assert digest(raw) == expected
    raw["vlm_backends"] = dict(reversed(raw["vlm_backends"].items()))
    assert digest(raw) == expected
