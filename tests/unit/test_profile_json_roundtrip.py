"""A JSON dump of resolved settings must revalidate for every committed profile kind."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

import pytest

from image_correction.config import (
    SERVICE_PROFILE_KINDS,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_profile_payload,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]


def _committed_by_kind() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        match = re.search(
            r"^service_profile: (\w+)\s*$", path.read_text(encoding="utf-8"), re.MULTILINE
        )
        if match is not None:
            found.setdefault(match.group(1), []).append(path.relative_to(ROOT).as_posix())
    return found


BY_KIND = _committed_by_kind()
PROFILES = [(kind, path) for kind, paths in sorted(BY_KIND.items()) for path in paths]


def _payload(settings: RuntimeSettings, mode: Literal["json", "python"]) -> dict[str, Any]:
    return dict(runtime_settings_profile_payload(settings, mode=mode))


def _json_roundtrip(path: str) -> Any:
    settings = load_runtime_settings(path, ROOT).settings
    return RuntimeSettings.model_validate(
        json.loads(json.dumps(_payload(settings, "json")))
    ), settings


def test_every_standalone_profile_kind_has_a_committed_profile() -> None:
    assert set(SERVICE_PROFILE_KINDS) <= set(BY_KIND)


@pytest.mark.parametrize(("kind", "path"), PROFILES)
def test_a_json_dump_of_a_committed_profile_revalidates_to_the_same_settings(
    kind: str, path: str
) -> None:
    revalidated, settings = _json_roundtrip(path)

    assert revalidated.service_profile == (None if kind == "null" else kind)
    assert revalidated == settings


def test_a_standalone_vlm_profile_revalidates_from_its_json_dump() -> None:
    revalidated, settings = _json_roundtrip("configs/services/vlm.example.yaml")

    assert revalidated.execution == settings.execution
    assert isinstance(_payload(settings, "json")["execution"]["gpu_ids"], list)


STANDALONE_KINDS = [
    (kind, paths[0])
    for kind, paths in sorted(BY_KIND.items())
    if kind not in {"null", "correction"}
]


@pytest.mark.parametrize(("kind", "path"), STANDALONE_KINDS)
def test_a_python_dump_of_a_standalone_profile_revalidates_to_the_same_settings(
    kind: str, path: str
) -> None:
    settings = load_runtime_settings(path, ROOT).settings

    revalidated = RuntimeSettings.model_validate(_payload(settings, "python"))

    assert revalidated == settings
    assert revalidated.service_profile == kind


CHANGED_EXECUTION = [
    pytest.param({"gpu_ids": [1]}, id="gpu_ids"),
    pytest.param({"gpu_ids": [0, 1]}, id="more_gpu_ids"),
    pytest.param({"max_gpu_workers": 2}, id="max_gpu_workers"),
    pytest.param({"allow_warm_pool": True}, id="allow_warm_pool"),
]


@pytest.mark.parametrize("change", CHANGED_EXECUTION)
@pytest.mark.parametrize(("kind", "path"), STANDALONE_KINDS)
def test_a_standalone_profile_refuses_a_changed_execution_section_in_json_form(
    kind: str, path: str, change: dict[str, Any]
) -> None:
    settings = load_runtime_settings(path, ROOT).settings
    payload = json.loads(json.dumps(_payload(settings, "json")))
    payload["execution"] = {**payload["execution"], **change}

    with pytest.raises(ValueError, match=f"{kind} service profile declares unrelated sections"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(("kind", "path"), STANDALONE_KINDS)
def test_a_standalone_profile_refuses_a_changed_execution_section_in_python_form(
    kind: str, path: str
) -> None:
    settings = load_runtime_settings(path, ROOT).settings
    payload = _payload(settings, "python")
    payload["execution"] = {**payload["execution"], "gpu_ids": (1,)}

    with pytest.raises(ValueError, match=f"{kind} service profile declares unrelated sections"):
        RuntimeSettings.model_validate(payload)
