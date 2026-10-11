"""Profile override and failure tests of R2 WP12-B2d (the token guard by model identity).

Evidence class: ``unit``. Each test edits a copy of a tracked profile's raw YAML and
validates it with the production schema, or maps a validated profile with an explicitly
unvalidated ``model_copy`` to reach a defensive runtime check; no evidence file, model,
tokenizer or service is used.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from annotated_types import Le
from pydantic import ValidationError

from image_correction.config import (
    EDITOR_SOURCE_MAX_PIXELS_LIMIT,
    FLUX_REFERENCE_MAX_PIXELS,
    MANAGED_FLUX_LISTENER_BACKEND,
    LocalEditorSettings,
    RuntimeSettings,
    load_runtime_settings,
    managed_flux_listener_serves,
    resolve_runtime_settings,
)
from image_correction.external_openai_services import (
    ExternalServiceConfigurationError,
    managed_listener_for,
    openai_images_prompt_token_counter,
)
from image_correction.qwen_prompt_tokens import QwenPromptCounter

ROOT = Path(__file__).resolve().parents[2]
DEV = "configs/dev.yaml"
R1_PRIVATE = "configs/r1-private-flux-evaluation.example.yaml"
VLLM_OMNI = "configs/external-vllm-omni-flux2-klein.example.yaml"
FLUX_ROUTE = "flux2-klein-images-edit"
FOUR_B_TOKENIZER = "./models/editors/flux2-klein-native-mask/components/tokenizer"
GUARD_MESSAGE = "FLUX and Qwen Images Edit routes require a project-local prompt tokenizer"


def _raw(profile: str) -> dict[str, Any]:
    with (ROOT / profile).open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    assert isinstance(payload, dict)
    return payload


def _validate(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(copy.deepcopy(payload))


def test_the_managed_flux_listener_backend_is_the_native_mask_backend() -> None:
    assert MANAGED_FLUX_LISTENER_BACKEND == "flux2_klein_native_mask"


@pytest.mark.parametrize(
    "updates",
    [
        # QA P3-2: the label alone once exempted a binding from the guard.
        {"runtime_id": "editor-serve", "prompt_tokenizer_path": None},
        # The same relabel on a loopback URL no listener of this profile serves.
        {
            "runtime_id": "editor-serve",
            "prompt_tokenizer_path": None,
            "base_url": "http://127.0.0.1:8199/v1",
            "allow_remote_endpoint": False,
            "service_api_key_file": None,
        },
    ],
    ids=["relabel", "relabel-loopback"],
)
def test_a_relabelled_external_flux_binding_still_needs_its_tokenizer(
    updates: dict[str, Any],
) -> None:
    payload = _raw(VLLM_OMNI)
    payload["editor"]["openai_images"].update(updates)
    with pytest.raises(ValidationError, match=GUARD_MESSAGE):
        _validate(payload)
    # Override: with its tokenizer the same relabelled binding loads, and it is guarded.
    payload["editor"]["openai_images"]["prompt_tokenizer_path"] = FOUR_B_TOKENIZER
    images = _validate(payload).editor.openai_images
    assert images is not None and images.prompt_tokenizer_path == FOUR_B_TOKENIZER


def test_a_flux_binding_to_a_managed_listener_of_another_backend_needs_its_tokenizer() -> None:
    """A FLUX.2 Klein binding aimed at the managed Qwen listener is not exempt.

    Since decision 271 the endpoint identity check refuses the foreign binding first: one
    OpenAI Images endpoint serves one model identity, so it never reaches the token guard.
    """

    payload = _raw(DEV)
    qwen_url = payload["editor"]["local_services"]["qwen-image"]["base_url"]
    payload["editor"]["openai_images_routes"][FLUX_ROUTE]["base_url"] = qwen_url
    with pytest.raises(
        ValidationError, match="an OpenAI Images endpoint cannot serve two model identities"
    ):
        _validate(payload)


def test_managed_flux_listener_serves_follows_the_listener_backend(project_root: Path) -> None:
    editor = load_runtime_settings(DEV, project_root).settings.editor
    binding = editor.openai_images_routes[FLUX_ROUTE]
    listener = managed_listener_for(editor, binding.base_url)
    assert listener is not None and managed_flux_listener_serves(binding, listener)
    assert not managed_flux_listener_serves(binding, None)
    assert not managed_flux_listener_serves(binding, editor.local_services["qwen-image"])
    assert not managed_flux_listener_serves(binding, editor.local_services["sdxl"])
    external = listener.model_copy(update={"deployment_mode": "external"})
    assert not managed_flux_listener_serves(binding, external)
    qwen_binding = editor.openai_images_routes["qwen-image-images-edit"]
    assert not managed_flux_listener_serves(qwen_binding, listener)


def _with_flux_binding(dev: Any, project_root: Path, **updates: Any) -> Any:
    # Test double: an unvalidated copy, as a caller bypassing the schema would build.
    editor = dev.settings.editor
    routes = dict(editor.openai_images_routes)
    changed = {**routes, FLUX_ROUTE: routes[FLUX_ROUTE].model_copy(update=updates)}
    settings = dev.settings.model_copy(
        update={"editor": editor.model_copy(update={"openai_images_routes": changed})}
    )
    return resolve_runtime_settings(settings, project_root)


def test_the_runtime_guard_repeats_the_configuration_rule(project_root: Path) -> None:
    """Defensive: a binding that skipped validation still cannot compose unguarded."""

    dev = load_runtime_settings(DEV, project_root)
    with pytest.raises(ExternalServiceConfigurationError, match="requires prompt_tokenizer_path"):
        openai_images_prompt_token_counter(
            _with_flux_binding(
                dev, project_root, base_url="http://127.0.0.1:8199/v1", prompt_tokenizer_path=None
            ),
            FLUX_ROUTE,
        )
    # P3: a Qwen-Image binding is guarded too. With the approved processor installed it
    # loads the exact counter; without it the binding is a setup error, never unguarded.
    try:
        qwen_counter = openai_images_prompt_token_counter(dev, "qwen-image-images-edit")
    except ExternalServiceConfigurationError as error:
        assert "approved Qwen prompt processor is not set up" in str(error)
    else:
        assert isinstance(qwen_counter, QwenPromptCounter)
    # A binding of a model family without a prompt guard never loads a counter.
    assert openai_images_prompt_token_counter(dev, "sdxl-images-edit") is None


def test_the_runtime_guard_counts_with_the_approved_tokenizer(project_root: Path) -> None:
    """The real profile, and an explicit tokenizer override, compose their counter."""

    if not (project_root / FOUR_B_TOKENIZER.removeprefix("./")).is_dir():
        pytest.skip("the approved FLUX.2 Klein 4B tokenizer is not installed locally")
    dev = load_runtime_settings(DEV, project_root)
    assert openai_images_prompt_token_counter(dev, FLUX_ROUTE) is not None
    overridden = _with_flux_binding(dev, project_root, prompt_tokenizer_path=FOUR_B_TOKENIZER)
    assert openai_images_prompt_token_counter(overridden, FLUX_ROUTE) is not None


def test_the_listener_reference_cap_field_is_bound_by_the_named_source_limit() -> None:
    """The ``le`` bound is ``EDITOR_SOURCE_MAX_PIXELS_LIMIT``, not a repeated literal."""

    field = LocalEditorSettings.model_fields["max_pixels_per_reference"]
    assert Le(le=EDITOR_SOURCE_MAX_PIXELS_LIMIT) in field.metadata
    payload = _raw(R1_PRIVATE)
    local = payload["editor"]["local_services"]["flux2-klein"]
    local["max_pixels_per_reference"] = EDITOR_SOURCE_MAX_PIXELS_LIMIT + 1
    with pytest.raises(
        ValidationError, match=f"less than or equal to {EDITOR_SOURCE_MAX_PIXELS_LIMIT}"
    ):
        _validate(payload)
    # At the field bound the value parses, and the FLUX range check refuses it instead.
    local["max_pixels_per_reference"] = EDITOR_SOURCE_MAX_PIXELS_LIMIT
    with pytest.raises(ValidationError, match="max_pixels_per_reference is outside its supported"):
        _validate(payload)
    assert FLUX_REFERENCE_MAX_PIXELS < EDITOR_SOURCE_MAX_PIXELS_LIMIT
