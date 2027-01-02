"""CPU contract: every tracked profile selects its intended editor route/backend (R2 WP6).

This loads each tracked ``configs/*.yaml`` profile through the real loader and asserts
the ordered candidate-policy route IDs and each route's backend, matching the
capability table in ``docs/editors.md`` and the switching recipe in
``configs/README.md``. It also proves the existing negative case: removing a route
that ``ordered_service_ids`` still references fails configuration loading with the
existing message, so an operator cannot silently break routing by editing one section
and forgetting the other.

No model, GPU, network call or credential read is exercised; this is a load-time
configuration contract only.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.external_openai_services import (
    ExternalServiceConfigurationError,
    openai_images_config_from_settings,
)
from image_correction.images_edit_served_evidence import (
    REPORT_NAME,
    SERVED_REPORT_KINDS,
    implementation_files_sha256,
)
from image_correction.openai_images_editor import OpenAIImagesEditConfig
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_non_runtime, is_noncomposable

_ROOT = Path(__file__).resolve().parents[2]

# Every tracked YAML profile's expected ordered candidate-policy route IDs, or ``None``
# for a profile that intentionally has no ``correction`` section (a component/service
# example that is not a durable-correction profile).
_EXPECTED_ORDER: dict[str, tuple[str, ...] | None] = {
    "configs/claude-vlm.example.yaml": None,
    # Decision 280: the dev GPU runs FLUX.2 Klein only.
    "configs/dev.yaml": ("flux2-klein-images-edit",),
    "configs/linux-h200.yaml": ("sdxl-images-edit",),
    "configs/external-editor.example.yaml": None,
    "configs/external-embeddings.example.yaml": None,
    "configs/external-knowledge.example.yaml": None,
    "configs/external-openai-images.example.yaml": None,
    "configs/external-qwen.example.yaml": None,
    "configs/external-sglang-qwen-image-2-1.example.yaml": ("sglang-qwen-image-2-1",),
    "configs/external-vllm-omni-flux2-klein.example.yaml": ("vllm-omni-flux2-klein",),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": ("vllm-omni-flux2-klein-9b",),
    "configs/external-sam3.example.yaml": None,
    "configs/flux2-klein-native-mask.example.yaml": None,
    "configs/qwen-image-2-1.example.yaml": None,
    "configs/r1-c06-three-route-evaluation.example.yaml": ("flux2-klein", "sdxl", "gemini-c06"),
    "configs/r1-gemini-planner-e2e.example.yaml": ("sdxl",),
    # R2 WP12-B2c: correction reaches the three-reference listener only through its
    # served Images Edit route; the profile serves no SDXL Images Edit route.
    "configs/r1-private-flux-evaluation.example.yaml": ("flux2-klein-images-edit",),
    "configs/r1-white-mug-e2e.example.yaml": ("sdxl",),
    "configs/vlm-llamacpp.example.yaml": None,
    "configs/vlm-sglang.example.yaml": None,
    "configs/vlm-vllm-served-model.example.yaml": None,
    "configs/vlm-vllm.example.yaml": None,
}

# Route ID -> expected backend, across every profile above that defines a
# ``correction.candidate_policy``. A route ID is reused with the same backend in every
# profile that defines it (the capability table in ``docs/editors.md`` documents each
# backend once).
_EXPECTED_BACKEND: dict[str, str] = {
    "flux2-klein": "flux2_klein_native_mask",
    "sdxl": "sdxl_inpainting",
    # R2 WP12-A2: Images Edit routes to the managed editor-serve listeners.
    "flux2-klein-images-edit": "external",
    "sdxl-images-edit": "external",
    "qwen-image-images-edit": "external",
    "gemini-c06": "gemini",
    "sglang-qwen-image-2-1": "external",
    "vllm-omni-flux2-klein": "external",
    "vllm-omni-flux2-klein-9b": "external",
}


def test_every_tracked_yaml_profile_is_covered_by_this_contract() -> None:
    """Guard against a new tracked profile silently skipping this route/backend check."""

    tracked = {
        path.relative_to(_ROOT).as_posix()
        for path in sorted(tracked_configs(_ROOT, "*.yaml", recursive=False))
        if not is_non_runtime(path.as_posix())
    }
    assert tracked == set(_EXPECTED_ORDER)


# A registered noncomposable profile keeps its documented order above but cannot load;
# test_noncomposable_profiles.py proves its recorded refusal instead.
@pytest.mark.parametrize(
    "profile_path", sorted(path for path in _EXPECTED_ORDER if not is_noncomposable(path))
)
def test_profile_orders_its_intended_routes_and_backends(
    project_root: Path, profile_path: str
) -> None:
    resolved = load_runtime_settings(profile_path, project_root)
    correction = resolved.settings.correction
    expected = _EXPECTED_ORDER[profile_path]
    if expected is None:
        assert correction is None, f"{profile_path} unexpectedly defines a correction section"
        return
    assert correction is not None, f"{profile_path} is missing its correction section"
    ordered = correction.candidate_policy.ordered_service_ids
    assert ordered == expected, profile_path
    # Every tracked profile states its editor fallback list; none is populated yet.
    assert correction.candidate_policy.fallback_service_ids == (), profile_path
    for route_id in ordered:
        route = resolved.settings.editor.services[route_id]
        assert route.backend == _EXPECTED_BACKEND[route_id], (profile_path, route_id)


def test_dev_profile_runs_flux_only_with_two_edit_rounds(project_root: Path) -> None:
    """Decisions 280 and 282c: FLUX.2 Klein only, no fallback, two same-editor rounds."""

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    settings = resolved.settings
    assert settings.correction is not None
    policy = settings.correction.candidate_policy
    assert policy.route_chain == ("flux2-klein-images-edit",)
    assert policy.fallback_service_ids == ()
    assert set(policy.route_chain).issubset(settings.correction.technical_verification)
    assert settings.correction.preservation["flux2-klein-images-edit"].strategy == "native_only"
    # SDXL stays defined for qualification and keeps its composite strategy (R-024).
    assert settings.correction.preservation["sdxl-images-edit"].strategy == (
        "deterministic_composite"
    )
    assert settings.execution.max_edit_rounds == 2
    assert settings.correction.service.candidate_timeout_seconds == 1400.0
    assert settings.correction.service.job_timeout_seconds == 4500.0
    qwen_route = settings.editor.services["qwen-image"]
    assert qwen_route.backend == "qwen_image_2_1"
    assert qwen_route.enabled and qwen_route.production_eligible and not qwen_route.evaluation_only
    assert settings.editor.local_services["qwen-image"].backend == "qwen_image_2_1"


# Served Images Edit routes whose live endpoint evidence is bound (R2 WP12-B1 for SDXL,
# WP12-B2 for FLUX.2 Klein and Qwen-Image-2.1; Windows RTX 5070). Every other ordered
# route keeps its fail-closed placeholder digest.
_LIVE_BOUND_ROUTES = {
    ("configs/dev.yaml", "sdxl-images-edit"),
    ("configs/dev.yaml", "flux2-klein-images-edit"),
    ("configs/dev.yaml", "qwen-image-images-edit"),
}


def _compose_bound_route_or_verify_old_report(
    project_root: Path, resolved: ResolvedRuntimeSettings, route_id: str
) -> OpenAIImagesEditConfig | None:
    """Old local GPU reports must fail closed until the planned re-qualification."""

    binding = resolved.settings.editor.openai_images_routes[route_id]
    assert binding.capability_evidence_path is not None
    report_path = (project_root / binding.capability_evidence_path).with_name(REPORT_NAME)
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        identity = (report.get("schema_version"), report.get("test"), report.get("listener_mode"))
        current = any(
            identity == (kind.schema_version, kind.test, kind.listener_mode)
            for kind in SERVED_REPORT_KINDS
        )
        if not current:
            # An old local report is refused either by its report kind or, when its
            # capability file predates required fields, already by the evidence schema.
            with pytest.raises(
                ExternalServiceConfigurationError,
                match=r"report kind or schema|capability evidence is invalid",
            ):
                openai_images_config_from_settings(resolved, route_id)
            return None
        kind = next(
            item
            for item in SERVED_REPORT_KINDS
            if identity == (item.schema_version, item.test, item.listener_mode)
        )
        recorded = report.get("implementation_files")
        if recorded != implementation_files_sha256(kind.implementation_files):
            with pytest.raises(
                ExternalServiceConfigurationError,
                match=r"implementation files changed|hash scope",
            ):
                openai_images_config_from_settings(resolved, route_id)
            return None
    return openai_images_config_from_settings(resolved, route_id)


@pytest.mark.parametrize("profile_path", ["configs/dev.yaml", "configs/linux-h200.yaml"])
def test_correction_reaches_managed_editors_only_through_images_edit(
    project_root: Path, profile_path: str
) -> None:
    """R2 WP12-A2: every ordered route is an Images Edit route to a served listener."""

    resolved = load_runtime_settings(profile_path, project_root)
    settings = resolved.settings
    assert settings.correction is not None
    managed = {
        local.base_url: local
        for local in (settings.editor.local, *settings.editor.local_services.values())
        if local is not None and local.deployment_mode == "managed_local"
    }
    for route_id in settings.correction.candidate_policy.ordered_service_ids:
        route = settings.editor.services[route_id]
        assert route.protocol == "openai_images_edit", (profile_path, route_id)
        binding = settings.editor.openai_images_routes[route_id]
        assert binding.data_boundary == "self_hosted"
        assert binding.production_qualification == "live_endpoint"
        if (profile_path, route_id) in _LIVE_BOUND_ROUTES:
            # R2 WP12-B1 bound live served-endpoint evidence. It lives under the ignored
            # runs/, so a fresh checkout without it must still fail closed.
            assert binding.capability_evidence_sha256 != "0" * 64
            assert binding.capability_evidence_path is not None
            if (project_root / binding.capability_evidence_path).is_file():
                _compose_bound_route_or_verify_old_report(project_root, resolved, route_id)
            else:
                with pytest.raises(ExternalServiceConfigurationError):
                    openai_images_config_from_settings(resolved, route_id)
        else:
            # Placeholder digest: composition fails closed until WP12-B binds evidence.
            assert binding.capability_evidence_sha256 == "0" * 64
            with pytest.raises(ExternalServiceConfigurationError):
                openai_images_config_from_settings(resolved, route_id)
        local = managed[binding.base_url]
        assert local.images_edit is not None
        assert local.images_edit.mask_encoding == binding.mask_encoding
        assert binding.request_timeout_seconds >= local.end_to_end_deadline_seconds


@pytest.mark.parametrize(
    "route_id",
    sorted(route for profile, route in _LIVE_BOUND_ROUTES if profile == "configs/dev.yaml"),
)
def test_bound_served_evidence_refuses_a_mismatched_digest(
    project_root: Path, route_id: str
) -> None:
    """R2 WP12-B2: one changed hex digit in a bound served-evidence digest fails closed."""

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    binding = payload["editor"]["openai_images_routes"][route_id]
    bound = binding["capability_evidence_sha256"]
    assert bound != "0" * 64
    binding["capability_evidence_sha256"] = ("1" if bound[0] == "0" else "0") + bound[1:]
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    # The evidence lives under the ignored runs/; without it the load fails earlier.
    present = (project_root / binding["capability_evidence_path"]).is_file()
    message = "hash does not match configuration" if present else "could not be loaded"
    with pytest.raises(ExternalServiceConfigurationError, match=message):
        openai_images_config_from_settings(resolved, route_id)


def test_reference_example_images_edit_route_is_bound_and_fails_closed_without_evidence(
    project_root: Path,
) -> None:
    """R2 WP12-B2c: the three-reference served route is bound and stays evaluation-only.

    Its served evidence lives under the ignored runs/, so a fresh checkout without it must
    still fail closed; an old report schema also fails until re-qualification. One changed
    digest digit fails closed.
    Its transport timeout and bounds are still validated against the listener it targets.
    """

    route_id = "flux2-klein-images-edit"
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    editor = resolved.settings.editor
    binding = editor.openai_images_routes[route_id]
    local = editor.local_services["flux2-klein"]
    assert editor.services[route_id].evaluation_only
    assert not editor.services[route_id].production_eligible
    assert binding.capability_evidence_sha256 != "0" * 64
    assert binding.capability_evidence_path is not None
    assert binding.max_reference_images == local.reference_hard_limit == 3
    assert local.images_edit is not None
    assert local.images_edit.mask_encoding == binding.mask_encoding
    assert binding.request_timeout_seconds >= local.end_to_end_deadline_seconds
    present = (project_root / binding.capability_evidence_path).is_file()
    if present:
        config = _compose_bound_route_or_verify_old_report(project_root, resolved, route_id)
        if config is not None:
            assert config.capability_evidence.max_reference_images == 3
    else:
        with pytest.raises(ExternalServiceConfigurationError):
            openai_images_config_from_settings(resolved, route_id)
    payload = resolved.settings.model_dump(mode="python")
    changed = payload["editor"]["openai_images_routes"][route_id]
    bound = changed["capability_evidence_sha256"]
    changed["capability_evidence_sha256"] = ("1" if bound[0] == "0" else "0") + bound[1:]
    tampered = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    message = "hash does not match configuration" if present else "could not be loaded"
    with pytest.raises(ExternalServiceConfigurationError, match=message):
        openai_images_config_from_settings(tampered, route_id)
    for field, value, message in (
        (
            "request_timeout_seconds",
            local.end_to_end_deadline_seconds - 1.0,
            "timeout undercuts its managed editor",
        ),
        (
            "max_concurrent_requests",
            local.max_concurrent_requests + 1,
            "bounds exceed its managed editor",
        ),
    ):
        payload = resolved.settings.model_dump(mode="python")
        payload["editor"]["openai_images_routes"][route_id][field] = value
        with pytest.raises(ValueError, match=message):
            RuntimeSettings.model_validate(payload)


def test_removing_an_ordered_route_fails_with_the_existing_message(project_root: Path) -> None:
    """Negative case: a route-chain entry with no matching route fails closed.

    Covers the primary order and the decision-282c fallback list.
    """

    for field, route_id in (
        ("ordered_service_ids", "flux2-klein-images-edit"),
        ("fallback_service_ids", "sdxl-images-edit"),
    ):
        payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
            mode="python"
        )
        # Placement planning binds the primary route on its own; isolate the chain check.
        payload["placement_planning"] = None
        payload["correction"]["review"]["automatic_add"]["enabled"] = False
        policy = payload["correction"]["candidate_policy"]
        if field == "fallback_service_ids":
            policy[field] = [route_id]
        assert route_id in policy[field]
        del payload["editor"]["services"][route_id]
        del payload["editor"]["openai_images_routes"][route_id]
        with pytest.raises(
            ValueError, match="candidate policy references an unknown editor service"
        ):
            RuntimeSettings.model_validate(payload)
