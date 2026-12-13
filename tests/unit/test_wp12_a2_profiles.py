"""CPU contract for the R2 WP12-A2 profile keys and the Images Edit binding cross-check.

Loads tracked profiles through the real loader and mutates validated payloads. No model,
GPU, network call or credential read is exercised.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings, load_runtime_settings
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import tracked_configs

_ROOT = Path(__file__).resolve().parents[2]
_PROFILES = sorted(
    path.relative_to(_ROOT).as_posix()
    for path in (
        *tracked_configs(_ROOT, "*.yaml", recursive=False),
        *tracked_configs(_ROOT, "*.yaml", subdir="configs/services", recursive=False),
    )
)


def _local_blocks(editor: dict[str, Any]) -> list[dict[str, Any]]:
    blocks = [editor["local"]] if isinstance(editor.get("local"), dict) else []
    blocks.extend((editor.get("local_services") or {}).values())
    return blocks


@pytest.mark.parametrize("profile", _PROFILES)
def test_tracked_profiles_declare_the_wp12_a2_keys(profile: str) -> None:
    raw = yaml.safe_load((_ROOT / profile).read_text(encoding="utf-8"))
    if isinstance(raw.get("vision"), dict):
        assert "weight_quantization" in raw["vision"], profile
    editor = raw.get("editor")
    if not isinstance(editor, dict):
        pytest.skip("profile has no editor section")
    assert "openai_images_routes" in editor, profile
    for block in _local_blocks(editor):
        assert "images_edit" in block, profile
    if isinstance(editor.get("openai_images"), dict):
        assert "prompt_projection" in editor["openai_images"], profile
    for binding in (editor.get("openai_images_routes") or {}).values():
        assert "prompt_projection" in binding, profile


def test_payload_without_the_optional_keys_still_loads(project_root: Path) -> None:
    """Ignored local profiles written before WP12-A2 keep loading with safe defaults."""

    payload = load_runtime_settings(
        "configs/flux2-klein-native-mask.example.yaml", project_root
    ).settings.model_dump(mode="python")
    editor = payload["editor"]
    del editor["openai_images_routes"]
    for block in _local_blocks(editor):
        block.pop("images_edit", None)
    loaded = RuntimeSettings.model_validate(payload)
    assert loaded.editor.openai_images_routes == {}
    assert all(
        local.images_edit is None
        for local in (loaded.editor.local, *loaded.editor.local_services.values())
        if local is not None
    )


def test_server_profile_keeps_completions_on_evidence_write_failure(project_root: Path) -> None:
    """Decision 26: H200 warns and continues; dev fails on an evidence write failure."""

    def policy(profile: str) -> str:
        settings = load_runtime_settings(profile, project_root).settings
        return settings.vision.reasoning_evidence.on_write_failure

    assert policy("configs/linux-h200.yaml") == "warn_and_continue"
    assert policy("configs/dev.yaml") == "fail"


def _dev(project_root: Path) -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )


def _served(payload: dict[str, Any], route_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return the Images Edit binding and every managed local block serving its URL.

    ``editor.local`` and the named ``local_services`` entry are one YAML anchor in dev,
    so both copies are mutated together.
    """

    editor = payload["editor"]
    binding = editor["openai_images_routes"][route_id]
    blocks = [
        block for block in _local_blocks(editor) if block.get("base_url") == binding["base_url"]
    ]
    assert blocks, f"no managed listener for {route_id}"
    return binding, blocks


def _break_served_endpoint(binding: dict[str, Any], local: dict[str, Any]) -> None:
    local["images_edit"] = None


def _break_mask_encoding(binding: dict[str, Any], local: dict[str, Any]) -> None:
    local["images_edit"]["mask_encoding"] = "binary"


def _break_extension_subset(binding: dict[str, Any], local: dict[str, Any]) -> None:
    local["images_edit"]["extension_fields"] = frozenset()


def _break_size_multiple(binding: dict[str, Any], local: dict[str, Any]) -> None:
    binding["source_size_multiple"] = local["source_size_multiple"] * 2


def _break_concurrency(binding: dict[str, Any], local: dict[str, Any]) -> None:
    binding["max_concurrent_requests"] = local["max_concurrent_requests"] + 1


def _break_candidate_bytes(binding: dict[str, Any], local: dict[str, Any]) -> None:
    binding["max_candidate_bytes"] = local["max_output_bytes"] - 1


def _break_input_bytes(binding: dict[str, Any], local: dict[str, Any]) -> None:
    binding["max_input_image_bytes"] = local["max_image_bytes"] + 1


def _break_timeout(binding: dict[str, Any], local: dict[str, Any]) -> None:
    deadline = local["request_deadline_seconds"] + (local["worker_startup_timeout_seconds"] or 0)
    binding["request_timeout_seconds"] = deadline - 1.0


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_break_served_endpoint, "serves no endpoint"),
        (_break_mask_encoding, "differs from its managed editor endpoint"),
        (_break_extension_subset, "differs from its managed editor endpoint"),
        (_break_size_multiple, "differs from its managed editor endpoint"),
        (_break_concurrency, "bounds exceed its managed editor"),
        (_break_candidate_bytes, "bounds exceed its managed editor"),
        (_break_input_bytes, "bounds exceed its managed editor"),
        (_break_timeout, "timeout undercuts its managed editor"),
    ],
)
@pytest.mark.parametrize("route_id", ["sdxl-images-edit", "flux2-klein-images-edit"])
def test_images_edit_binding_must_fit_its_managed_listener(
    project_root: Path, route_id: str, mutate: Any, message: str
) -> None:
    payload = _dev(project_root)
    RuntimeSettings.model_validate(copy.deepcopy(payload))
    binding, blocks = _served(payload, route_id)
    for local in blocks:
        mutate(binding, local)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("backend", ["flux2_klein_native_mask", "qwen_image_2_1"])
def test_streamed_editors_refuse_diffusers_cpu_offload(project_root: Path, backend: str) -> None:
    """Decision 34: the pinned WeeLLM stack cannot combine Diffusers offload (N039)."""

    payload = _dev(project_root)
    blocks = [block for block in _local_blocks(payload["editor"]) if block["backend"] == backend]
    assert blocks and all(block["enable_model_cpu_offload"] is False for block in blocks)
    RuntimeSettings.model_validate(copy.deepcopy(payload))
    for block in blocks:
        block["enable_model_cpu_offload"] = True
    with pytest.raises(ValueError, match="cannot enable Diffusers model CPU offload"):
        RuntimeSettings.model_validate(payload)


def test_sdxl_keeps_its_configurable_model_cpu_offload(project_root: Path) -> None:
    payload = _dev(project_root)
    blocks = [
        block for block in _local_blocks(payload["editor"]) if block["backend"] == "sdxl_inpainting"
    ]
    assert blocks
    for block in blocks:
        block["enable_model_cpu_offload"] = not block["enable_model_cpu_offload"]
    RuntimeSettings.model_validate(payload)


def test_binding_to_an_unmanaged_url_is_not_cross_checked(project_root: Path) -> None:
    payload = _dev(project_root)
    binding, blocks = _served(payload, "sdxl-images-edit")
    for local in blocks:
        local["images_edit"] = None
    binding["base_url"] = "http://127.0.0.1:8199/v1"
    # No managed listener owns that URL, so only the binding's own validation applies;
    # the correction composition still refuses it until live evidence exists.
    RuntimeSettings.model_validate(payload)


def test_two_different_managed_editors_cannot_share_one_listener(project_root: Path) -> None:
    """QA P3-3: the cross-check never picks one of two different blocks silently."""

    payload = _dev(project_root)
    _binding, blocks = _served(payload, "sdxl-images-edit")
    # dev's legacy ``editor.local`` mirrors its ``sdxl`` entry exactly: one runner.
    assert len(blocks) == 2 and blocks[0] == blocks[1]
    RuntimeSettings.model_validate(copy.deepcopy(payload))
    # Only the first block stops serving; the later twin used to overwrite it unseen.
    payload["editor"]["local"]["images_edit"] = None
    with pytest.raises(ValueError, match="two different managed editors share one listener URL"):
        RuntimeSettings.model_validate(payload)


_CORRECTION = "configs/services/correction.example.yaml"


def _order_a_project_route(payload: dict[str, Any], project_root: Path) -> None:
    """Order the external ``project_editor_v1`` route of the external-editor example."""

    external = load_runtime_settings(
        "configs/external-editor.example.yaml", project_root
    ).settings.model_dump(mode="python")["editor"]
    editor = payload["editor"]
    editor["local"] = external["local"]
    editor["local_services"] = external["local_services"]
    editor["services"]["external-editor"] = external["services"]["external-editor"]
    correction = payload["correction"]
    correction["candidate_policy"]["ordered_service_ids"] = ("external-editor",)
    for section in ("technical_verification", "preservation"):
        correction[section]["external-editor"] = correction[section]["editor-images-edit"]
    # Decision 301d: every verified route has its own edit-batching maximum.
    batching = correction["edit_batching"]["max_edits_per_request_by_route"]
    batching["external-editor"] = batching["editor-images-edit"]


def test_standalone_correction_orders_editors_only_through_images_edit(
    project_root: Path,
) -> None:
    """QA P2-3 (user decision 9): no ordered ``project_editor_v1`` route in a correction profile."""

    payload = load_runtime_settings(_CORRECTION, project_root).settings.model_dump(mode="python")
    loaded = RuntimeSettings.model_validate(copy.deepcopy(payload))
    (route_id,) = loaded.correction.candidate_policy.ordered_service_ids
    assert loaded.editor.services[route_id].protocol == "openai_images_edit"
    binding = loaded.editor.openai_images_for_route(route_id)
    assert binding is not None and binding.base_url.startswith("https://")
    assert loaded.editor.local is None and loaded.editor.local_services == {}
    _order_a_project_route(payload, project_root)
    with pytest.raises(ValueError, match="orders editors only through Images Edit routes"):
        RuntimeSettings.model_validate(payload)
    # Full profiles keep loading (editor-serve, qualification and the recorded R1/WP10
    # reproductions); their correction composition refuses the route instead.
    payload["service_profile"] = None
    # The ordered external route is not production eligible, which automatic review refuses
    # (a1 made the committed correction profile automatic), so this probe reviews by a person.
    review = payload["correction"]["review"]
    review["mode"] = "always_review"
    without_partial_results(payload)
    review.pop("automatic_protected_evidence", None)
    review.pop("automatic_global_pass", None)
    review.pop("automatic_plural_approval", None)
    review.pop("automatic_add", None)
    review.pop("automatic_count_removal", None)
    RuntimeSettings.model_validate(payload)
