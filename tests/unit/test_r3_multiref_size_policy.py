"""Profile, route and pipeline-class contracts of ``reference_size_policy`` (decision 447).

Evidence class: ``unit``. Settings tests edit a copy of a tracked profile's raw YAML and
validate it with the production schema; the generation-route test uses a labelled pipeline
double and proves only which pipeline class the generation route asks for.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from test_flux2_generation import RegularPipeline, backend

from image_correction import flux2_image_backend
from image_correction.config import RuntimeSettings
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
R1_PRIVATE = "configs/r1-private-flux-evaluation.example.yaml"
VLLM_OMNI = "configs/external-vllm-omni-flux2-klein.example.yaml"
DEV = "configs/dev.yaml"
FLUX_ROUTE = "flux2-klein-images-edit"
FLUX_LISTENER = "flux2-klein"
QWEN_ROUTE = "qwen-image-images-edit"


def _raw(profile: str) -> dict[str, Any]:
    with (ROOT / profile).open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    assert isinstance(payload, dict)
    return payload


def _validate(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(copy.deepcopy(payload))


def _refused(payload: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _validate(payload)


def _listener(payload: dict[str, Any]) -> dict[str, Any]:
    return payload["editor"]["local_services"][FLUX_LISTENER]  # type: ignore[no-any-return]


def _binding(payload: dict[str, Any]) -> dict[str, Any]:
    return payload["editor"]["openai_images_routes"][FLUX_ROUTE]  # type: ignore[no-any-return]


def test_committed_profiles_state_the_policy_they_were_qualified_for() -> None:
    settings = _validate(_raw(R1_PRIVATE))
    assert settings.editor.local_services[FLUX_LISTENER].reference_size_policy == "per_reference"
    assert settings.editor.openai_images_routes[FLUX_ROUTE].reference_size_policy == "per_reference"
    # External vLLM-Omni stays fail-closed until its per-reference handling is verified.
    omni = _validate(_raw(VLLM_OMNI))
    assert omni.editor.openai_images is not None
    assert omni.editor.openai_images.reference_size_policy == "one_size"
    for profile in ("configs/external-vllm-omni-flux2-klein-9b.example.yaml",):
        nine_b = _validate(_raw(profile))
        assert nine_b.editor.openai_images is not None
        assert nine_b.editor.openai_images.reference_size_policy == "one_size"
    h200 = _raw("configs/linux-h200.yaml")
    external = [
        block
        for block in h200["editor"]["openai_images_routes"].values()
        if block["reference_max_pixels"] is not None
    ]
    assert external and all(block["reference_size_policy"] == "one_size" for block in external)


@pytest.mark.parametrize("policy", ["one_size", "per_reference"])
def test_both_policies_are_accepted_when_listener_and_binding_agree(policy: str) -> None:
    payload = _raw(R1_PRIVATE)
    _listener(payload)["reference_size_policy"] = policy
    _binding(payload)["reference_size_policy"] = policy
    settings = _validate(payload)
    assert settings.editor.local_services[FLUX_LISTENER].reference_size_policy == policy
    assert settings.editor.openai_images_routes[FLUX_ROUTE].reference_size_policy == policy


def test_a_binding_that_differs_from_its_listener_is_refused_both_ways() -> None:
    for listener_policy, binding_policy in (
        ("one_size", "per_reference"),
        ("per_reference", "one_size"),
    ):
        payload = _raw(R1_PRIVATE)
        _listener(payload)["reference_size_policy"] = listener_policy
        _binding(payload)["reference_size_policy"] = binding_policy
        _refused(payload, "reference size policy differs from its managed editor")


@pytest.mark.parametrize("invalid", [None, "", "uniform", "per-reference", "ONE_SIZE", 1, True])
def test_an_invalid_policy_on_a_capped_listener_or_binding_is_refused(invalid: Any) -> None:
    on_listener = _raw(R1_PRIVATE)
    _listener(on_listener)["reference_size_policy"] = invalid
    with pytest.raises(ValidationError):
        _validate(on_listener)
    on_binding = _raw(R1_PRIVATE)
    _binding(on_binding)["reference_size_policy"] = invalid
    with pytest.raises(ValidationError):
        _validate(on_binding)


def test_a_missing_policy_key_is_refused_on_the_listener_and_the_binding() -> None:
    no_listener = _raw(R1_PRIVATE)
    del _listener(no_listener)["reference_size_policy"]
    _refused(no_listener, "local editor profile must declare every setting explicitly")
    no_binding = _raw(R1_PRIVATE)
    del _binding(no_binding)["reference_size_policy"]
    _refused(no_binding, "reference_size_policy explicitly")
    no_external = _raw(VLLM_OMNI)
    del no_external["editor"]["openai_images"]["reference_size_policy"]
    with pytest.raises(ValidationError):
        _validate(no_external)


def test_a_policy_without_a_cap_or_on_a_listener_without_references_is_refused() -> None:
    external = _raw(VLLM_OMNI)
    external["editor"]["openai_images"]["reference_size_policy"] = None
    _refused(external, "required by, and only valid with")
    sdxl = _raw(R1_PRIVATE)
    sdxl["editor"]["local"]["reference_size_policy"] = "one_size"
    _refused(sdxl, "apply only to a managed FLUX.2 Klein listener with references")


def test_a_capped_listener_without_a_policy_value_is_refused() -> None:
    payload = _raw(R1_PRIVATE)
    _listener(payload)["reference_size_policy"] = None
    _binding(payload)["reference_size_policy"] = None
    with pytest.raises(ValidationError):
        _validate(payload)


def test_the_qwen_route_declares_no_cap_and_no_policy_and_refuses_both() -> None:
    """Qwen-Image-2.1 sizes each condition image itself; nothing reaches ``ReferenceCap``."""

    payload = _raw(DEV)
    route = payload["editor"]["openai_images_routes"][QWEN_ROUTE]
    assert route["reference_max_pixels"] is None and route["reference_size_policy"] is None
    route["reference_size_policy"] = "one_size"
    _refused(payload, "required by, and only valid with")
    capped = _raw(DEV)
    capped_route = capped["editor"]["openai_images_routes"][QWEN_ROUTE]
    capped_route["reference_max_pixels"] = 1_048_576
    capped_route["reference_size_policy"] = "per_reference"
    with pytest.raises(ValidationError, match=r"unsupported for qwen-image-2\.1"):
        _validate(capped)


def _cap_blocks(editor: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    """Every binding and local-editor block of one profile with its cap key."""

    blocks: list[tuple[dict[str, Any], str]] = []
    bindings = [editor.get("openai_images"), *(editor.get("openai_images_routes") or {}).values()]
    blocks += [(block, "reference_max_pixels") for block in bindings if isinstance(block, dict)]
    listeners = [editor.get("local"), *(editor.get("local_services") or {}).values()]
    blocks += [
        (block, "max_pixels_per_reference") for block in listeners if isinstance(block, dict)
    ]
    return blocks


def test_every_committed_profile_pairs_the_policy_with_its_cap() -> None:
    """A committed block states the policy exactly where it states a cap (all tracked YAML)."""

    checked = 0
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        editor = raw.get("editor") if isinstance(raw, dict) else None
        if not isinstance(editor, dict):
            continue
        for block, cap_key in _cap_blocks(editor):
            if cap_key not in block:
                continue
            assert "reference_size_policy" in block, (path, cap_key)
            assert (block["reference_size_policy"] is None) == (block[cap_key] is None), path
            checked += 1
    assert checked > 40


class _StopError(Exception):
    pass


def test_the_generation_route_loads_the_regular_per_image_pipeline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mask-less (generation, global edit) path asks for ``Flux2KleinPipeline``.

    Code proof: ``flux2_image_backend.py`` ``_load`` passes ``pipeline_name="Flux2KleinPipeline"``
    when ``_regular`` is set (``select_regular``, called for a mask-less edit and for
    generation); the native-mask path loads ``Flux2KleinInpaintPipeline`` instead.
    """

    asked: list[str] = []

    def fake_loader(_config: Any, *, pipeline_name: str = "Flux2KleinInpaintPipeline") -> Any:
        asked.append(pipeline_name)
        raise _StopError

    monkeypatch.setattr(flux2_image_backend, "_load_pinned_weellm_pipeline", fake_loader)
    core = backend(project_tmp, RegularPipeline())
    core.pipeline_loader = None
    core.select_regular()
    with pytest.raises(_StopError):
        core._load()
    assert asked == ["Flux2KleinPipeline"]


def test_the_regular_pipeline_never_gets_the_inpaint_hook(project_tmp: Path) -> None:
    pipeline = RegularPipeline()
    core = backend(
        project_tmp,
        pipeline,
        reference_evaluation_enabled=True,
        reference_size_policy="per_reference",
        reference_hard_limit=3,
        reference_soft_limit=3,
        max_total_reference_pixels=4096,
    )
    core.select_regular()
    try:
        core._load()
        assert not hasattr(pipeline, "_image_correction_per_reference")
    finally:
        core.unload()
