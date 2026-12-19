"""R3-VLMN-R3 A4 (decision 479): ``trust_env`` is a required profile value in every Gemini block.

Blocks: ``editor.gemini``, ``requirement_planner.gemini_planner``, ``vlm_diagnostic`` and a
``generation_pipeline.generators`` entry of kind ``gemini`` (the Gemini VLM provider has its own
``transport.trust_env``, tested with its settings). Per block: a non-default override reaches both
httpx argument dictionaries and the pinned client, a missing or non-boolean value is refused, and
every committed profile that carries the block says ``false``. CPU only, no key, no network.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from google.genai import types
from pydantic import BaseModel, ValidationError

from image_correction.config import (
    GeminiEditorSettings as ProfileEditorBlock,
)
from image_correction.config import (
    GeminiPlannerSettings,
    RuntimeSettings,
    UniqueKeySafeLoader,
    VlmDiagnosticSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.gemini_client_pin import declared_trust_env, pinned_gemini_client_from_options
from image_correction.gemini_editor import (
    GeminiEditorPreflight,
    gemini_adapter_settings_from_runtime,
)
from image_correction.gemini_flash_lite_planner import _http_options as planner_http_options
from image_correction.generation_registry import GeminiGeneratorSettings
from image_correction.vlm_diagnostic import _http_options as diagnostic_http_options
from tests.config_factories import make_gemini_editor_settings
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.tracked_configs import tracked_configs
from tests.unit.claude_fixtures import ROOT

pytestmark = pytest.mark.usefixtures("no_network")

CONFIGS = ROOT / "configs"
GENERATOR_OVERLAY = CONFIGS / "overlays" / "gemini-generator.example.yaml"
DUMMY_KEY = "dummy-trust-env-block-key-0123456789"


def load(path: Path) -> dict[str, Any]:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader)


def editor_block(raw: dict[str, Any]) -> dict[str, Any] | None:
    return (raw.get("editor") or {}).get("gemini")


def planner_block(raw: dict[str, Any]) -> dict[str, Any] | None:
    return (raw.get("requirement_planner") or {}).get("gemini_planner")


def diagnostic_block(raw: dict[str, Any]) -> dict[str, Any] | None:
    return raw.get("vlm_diagnostic")


def generator_blocks(raw: dict[str, Any]) -> list[dict[str, Any]]:
    generators = ((raw.get("generation_pipeline") or {}).get("generators")) or {}
    return [entry for entry in generators.values() if entry.get("kind") == "gemini"]


BLOCKS: dict[str, tuple[type[BaseModel], Callable[[dict[str, Any]], Any]]] = {
    "editor.gemini": (ProfileEditorBlock, editor_block),
    "requirement_planner.gemini_planner": (GeminiPlannerSettings, planner_block),
    "vlm_diagnostic": (VlmDiagnosticSettings, diagnostic_block),
    "generators.gemini": (GeminiGeneratorSettings, lambda raw: generator_blocks(raw)[0]),
}


def reference_block(name: str) -> dict[str, Any]:
    if name == "generators.gemini":
        source = load(GENERATOR_OVERLAY)
    elif name == "requirement_planner.gemini_planner":
        source = load(CONFIGS / "overlays/r1-gemini-primary.example.yaml")
    else:
        source = load(CONFIGS / "dev.yaml")
    block = BLOCKS[name][1](source)
    assert block is not None
    return copy.deepcopy(block)


@pytest.mark.parametrize("name", sorted(BLOCKS))
@pytest.mark.parametrize("value", [False, True])
def test_the_block_accepts_either_boolean_and_keeps_it(name: str, value: bool) -> None:
    model = BLOCKS[name][0]
    block = reference_block(name)
    block["trust_env"] = value

    assert model.model_validate(block).trust_env is value  # type: ignore[attr-defined]


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_the_block_refuses_a_missing_trust_env(name: str) -> None:
    model = BLOCKS[name][0]
    block = reference_block(name)
    del block["trust_env"]

    with pytest.raises(ValidationError):
        model.model_validate(block)


@pytest.mark.parametrize("name", sorted(BLOCKS))
@pytest.mark.parametrize("value", ["false", "true", 0, 1, None, [], {}])
def test_the_block_refuses_a_trust_env_that_is_not_a_boolean(name: str, value: object) -> None:
    model = BLOCKS[name][0]
    block = reference_block(name)
    block["trust_env"] = value

    with pytest.raises(ValidationError):
        model.model_validate(block)


def committed_profiles() -> list[Path]:
    return tracked_configs(ROOT, "*.yaml")


def test_every_committed_profile_block_says_false() -> None:
    seen: dict[str, int] = dict.fromkeys(BLOCKS, 0)
    for path in committed_profiles():
        raw = load(path)
        if not isinstance(raw, dict):
            continue
        found = {
            "editor.gemini": [editor_block(raw)],
            "requirement_planner.gemini_planner": [planner_block(raw)],
            "vlm_diagnostic": [diagnostic_block(raw)],
            "generators.gemini": generator_blocks(raw),
        }
        for name, blocks in found.items():
            for block in blocks:
                if block is None:
                    continue
                seen[name] += 1
                assert block.get("trust_env") is False, f"{path.relative_to(ROOT)}: {name}"
    # Each block exists in at least one committed profile, so the loop above checked something.
    assert all(count > 0 for count in seen.values()), seen


@pytest.mark.parametrize("value", [False, True])
def test_the_editor_adapter_writes_its_profile_value_into_both_argument_dictionaries(
    value: bool,
) -> None:
    seen: list[types.HttpOptions] = []

    def factory(*, api_key: str, http_options: types.HttpOptions) -> Any:
        seen.append(http_options)
        return object()

    preflight = GeminiEditorPreflight(
        make_gemini_editor_settings(trust_env=value),
        None,  # type: ignore[arg-type]
        client_factory=factory,
    )
    preflight._new_client(DUMMY_KEY)

    (options,) = seen
    assert options.client_args == {"follow_redirects": False, "trust_env": value}
    assert options.async_client_args == {"follow_redirects": False, "trust_env": value}
    assert declared_trust_env(options) is value


@pytest.mark.parametrize("value", [False, True])
def test_the_runtime_mapping_carries_the_editor_block_value(
    project_root: Path, value: bool
) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    payload["editor"]["gemini"]["trust_env"] = value
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)

    assert gemini_adapter_settings_from_runtime(resolved).trust_env is value


@pytest.mark.parametrize("value", [False, True])
def test_the_planner_options_carry_the_planner_value(value: bool) -> None:
    options = planner_http_options(30.0, trust_env=value)

    assert options.client_args is not None and options.async_client_args is not None
    assert options.client_args["trust_env"] is value
    assert options.async_client_args["trust_env"] is value
    assert declared_trust_env(options) is value


@pytest.mark.parametrize("value", [False, True])
def test_the_diagnostic_options_carry_the_diagnostic_value(value: bool) -> None:
    options = diagnostic_http_options(30.0, trust_env=value)

    assert options.client_args is not None and options.async_client_args is not None
    assert options.client_args["trust_env"] is value
    assert options.async_client_args["trust_env"] is value
    assert declared_trust_env(options) is value


@pytest.mark.parametrize("value", [False, True])
def test_the_options_of_each_site_build_a_client_with_that_transport_choice(value: bool) -> None:
    for options in (
        planner_http_options(30.0, trust_env=value),
        diagnostic_http_options(30.0, trust_env=value),
    ):
        client = pinned_gemini_client_from_options(api_key=DUMMY_KEY, http_options=options)
        api = client._api_client  # type: ignore[attr-defined]
        assert api._httpx_client._trust_env is value
        assert api._async_httpx_client._trust_env is value
