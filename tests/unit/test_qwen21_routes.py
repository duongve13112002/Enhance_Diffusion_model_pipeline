"""CPU contracts of the Qwen-Image-2.1 route: CLI commands, managed serving and routing."""

from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

import image_correction.cli as cli_module
import image_correction.managed_service_server as server_module
import image_correction.qwen21_qualification as q
from image_correction.cli import main
from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.editor_service import (
    qwen21_backend_config_from_settings,
    qwen21_bundle_from_settings,
)
from image_correction.local_editor import LocalEditorError

EXAMPLE = "configs/qwen-image-2-1.example.yaml"


def _dev_payload(project_root: Path) -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )


def _single_kind_planning(payload: dict[str, Any]) -> dict[str, Any]:
    """Pin one placement kind and its 240 s planning stage.

    Dev plans 3 kinds in 720 s (decision 282b); 720 s plus three 1400 s candidate stages
    exceeds the 4500 s job budget, so a three-route dev variant plans one kind.
    """

    payload["placement_planning"]["max_placements_per_audit"] = 1
    payload["correction"]["service"]["planning_timeout_seconds"] = 240.0
    return payload


def _three_route_payload(project_root: Path) -> dict[str, Any]:
    """Dev with Qwen and SDXL as configured fallbacks and one edit round.

    Decision 280 makes the dev chain FLUX-only; the Qwen floors below are exercised through
    the decision-282c fallback list. One round keeps Qwen's 1080 s deadline inside the
    1400 s candidate stage.
    """

    payload = _single_kind_planning(_dev_payload(project_root))
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = (
        "qwen-image-images-edit",
        "sdxl-images-edit",
    )
    payload["execution"]["max_edit_rounds"] = 1
    # Decision 301d: a shorter batched pass keeps the chain's own candidate floor
    # (support + 2 x 2 passes x pass + cleanup = 1360 s) below the editor floors tested here.
    payload["correction"]["edit_batching"]["pass_timeout_seconds"] = 260.0
    return payload


def test_dev_profile_keeps_qwen_defined_outside_the_flux_only_chain(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    settings = resolved.settings
    local = settings.editor.local_services["qwen-image"]
    route = settings.editor.services["qwen-image"]
    assert settings.correction is not None
    ordered = settings.correction.candidate_policy.route_chain
    # Decision 280: the 8 GB dev chain is FLUX.2 Klein only; Qwen stays defined and
    # qualified so a configured order or fallback list can select it.
    assert ordered == ("flux2-klein-images-edit",)
    assert route.enabled and route.production_eligible and not route.evaluation_only
    assert "qwen-image-images-edit" in settings.correction.technical_verification
    assert settings.execution.max_edit_rounds == 2
    assert route.backend == local.backend == "qwen_image_2_1"
    assert local.qwen_image is not None
    assert local.qwen_image.use_kv_cache is False
    assert local.qwen_image.condition_resolution == 1024
    assert local.qwen_image.max_prompt_tokens == 2048
    assert local.worker_startup_timeout_seconds == 180.0
    # R2 WP12-B2: one two-request batch at 1536x1024 with margin (task record).
    assert local.request_deadline_seconds == 900.0
    assert (local.max_batch_size, local.max_concurrent_requests) == (2, 2)
    # R2 P4b (user decision 114): N = 2 ordered references of up to 1536x1024 each
    # (N = 3 peaked at 6308 MiB, above the 6144 MiB budget), with no client-side
    # cap (Qwen forbids one) and a frame that
    # carries a reference request; the 2048 capacity-one listener keeps none.
    assert local.reference_evaluation_enabled and route.reference_evaluation_enabled
    assert (local.reference_hard_limit, local.reference_soft_limit) == (2, 2)
    assert local.reference_overflow_mode == "strict"
    assert local.max_total_reference_pixels == 2 * 1536 * 1024
    assert local.max_pixels_per_reference is None
    assert local.worker_max_frame_bytes == 268_435_456
    images = settings.editor.openai_images_routes["qwen-image-images-edit"]
    assert images.max_reference_images == 2 and images.reference_max_pixels is None
    large = settings.editor.local_services["qwen-image-2048"]
    assert large.concurrency_mode == "capacity_one"
    assert not large.reference_evaluation_enabled and large.reference_hard_limit == 0
    service = settings.correction.service
    assert service.job_timeout_seconds > service.planning_timeout_seconds + len(ordered) * (
        service.candidate_timeout_seconds
    )
    example = load_runtime_settings(EXAMPLE, project_root).settings
    example_route = example.editor.services["qwen-image"]
    assert example_route.evaluation_only and not example_route.production_eligible
    assert example.editor.local is not None
    assert example.editor.local.reference_hard_limit == 1


@pytest.mark.parametrize(
    ("section", "field", "value", "message"),
    (
        ("qwen_image", "condition_resolution", 1000, "condition"),
        ("qwen_image", "max_prompt_tokens", 16, "prompt"),
        # True is a profile choice the loader bounds by the RAM budget (decision 369).
        ("local", "weellm_cache_to_ram", 1, "cache"),
        ("local", "guidance_scale", 4.0, "guidance"),
    ),
)
def test_qwen_route_settings_reject_unsupported_values(
    project_root: Path, section: str, field: str, value: object, message: str
) -> None:
    payload = _dev_payload(project_root)
    local = payload["editor"]["local_services"]["qwen-image"]
    target = local["qwen_image"] if section == "qwen_image" else local
    target[field] = value
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


def test_qwen_route_overrides_are_consumed(project_root: Path) -> None:
    payload = _dev_payload(project_root)
    local = payload["editor"]["local_services"]["qwen-image"]
    local["qwen_image"]["use_kv_cache"] = True
    local["qwen_image"]["condition_resolution"] = 768
    local["qwen_image"]["max_prompt_tokens"] = 1024
    local["qwen_prompt_contract"]["condition_resolution"] = 768
    local["qwen_prompt_contract"]["max_prompt_tokens"] = 1024
    route = payload["editor"]["openai_images_routes"]["qwen-image-images-edit"]
    route["qwen_prompt_contract"]["condition_resolution"] = 768
    route["qwen_prompt_contract"]["max_prompt_tokens"] = 1024
    # Every route on the shared listener must mirror the listener's prompt contract.
    base_route = payload["editor"]["openai_images_routes"]["qwen-image-base-images-edit"]
    base_route["qwen_prompt_contract"]["condition_resolution"] = 768
    base_route["qwen_prompt_contract"]["max_prompt_tokens"] = 1024
    local["inference_steps"] = 12
    # Decision 369 (Q4): a non-default RAM cache choice reaches the worker config.
    local["weellm_cache_to_ram"] = True
    # B3: non-default byte budgets reach the worker config unchanged (no GB conversion).
    gpu = local["resources"]["gpu_ids"][0]
    local["resources"].update(
        gpu_vram_budget_bytes={gpu: 9 << 29}, gpu_reserve_bytes=1 << 29, ram_budget_bytes=12 << 30
    )
    # R2 P4b: the dev listener's N = 2 is a profile value; N = 1 is consumed.
    local.update(
        reference_hard_limit=1,
        reference_soft_limit=1,
        max_total_reference_pixels=1 * 1536 * 1024,
    )
    route["max_reference_images"] = 1
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    settings = resolved.settings.editor.local_services["qwen-image"]
    bundle = SimpleNamespace(
        official_snapshot=project_root / "models" / "editors" / "qwen-image-2.1" / "official",
        transformer_gguf=Path("unused"),
        text_encoder=Path("unused"),
        vae=Path("unused"),
    )
    captured: dict[str, Any] = {}

    class CaptureError(Exception):
        pass

    def capture(**values: Any) -> None:
        captured.update(values)
        raise CaptureError

    import image_correction.editor_service as editor_service_module

    original = editor_service_module.Qwen21BackendConfig
    editor_service_module.Qwen21BackendConfig = capture  # type: ignore[assignment,misc]
    try:
        with pytest.raises(CaptureError):
            qwen21_backend_config_from_settings(
                project_root,
                bundle,  # type: ignore[arg-type]
                settings,
                gpu_id=0,
            )
    finally:
        editor_service_module.Qwen21BackendConfig = original  # type: ignore[misc]
    assert captured["use_kv_cache"] is True
    assert captured["cache_to_ram"] is True
    assert captured["condition_resolution"] == 768
    assert captured["max_prompt_tokens"] == 1024
    assert captured["inference_steps"] == 12
    assert captured["reference_evaluation_enabled"] is True
    assert (captured["reference_hard_limit"], captured["reference_soft_limit"]) == (1, 1)
    assert captured["max_total_reference_pixels"] == 1 * 1536 * 1024
    images = resolved.settings.editor.openai_images_routes["qwen-image-images-edit"]
    assert images.max_reference_images == 1
    assert captured["vram_budget_bytes"] == 9 << 29
    assert captured["vram_reserve_bytes"] == 1 << 29
    assert captured["ram_budget_bytes"] == 12 << 30


def test_dev_qwen_reference_bounds_fail_closed(project_root: Path) -> None:
    """R2 P4a: the route never carries more than the listener serves, and the
    listener's worker frame must hold a reference input batch."""

    # The dev listener serves N = 2: a route asking for the old N = 3 is refused.
    for too_many in (3, 4):
        wide = _dev_payload(project_root)
        route = wide["editor"]["openai_images_routes"]["qwen-image-images-edit"]
        route["max_reference_images"] = too_many
        with pytest.raises(ValueError, match="bounds exceed its managed editor"):
            RuntimeSettings.model_validate(wide)
    narrow = _dev_payload(project_root)
    narrow["editor"]["local_services"]["qwen-image"]["worker_max_frame_bytes"] = 134_217_728
    with pytest.raises(ValueError, match="reference input batch"):
        RuntimeSettings.model_validate(narrow)
    capped = _dev_payload(project_root)
    capped["editor"]["openai_images_routes"]["qwen-image-images-edit"]["reference_max_pixels"] = (
        1536 * 1024
    )
    with pytest.raises(ValueError, match=r"unsupported for qwen-image-2\.1"):
        RuntimeSettings.model_validate(capped)


def test_qwen_production_order_is_overridable_by_config_only(project_root: Path) -> None:
    payload = _single_kind_planning(_dev_payload(project_root))
    # A three-route order remains an explicit, supported override of the FLUX-only default.
    ordered = ("flux2-klein-images-edit", "sdxl-images-edit", "qwen-image-images-edit")
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = ordered
    payload["execution"]["max_edit_rounds"] = 1
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    assert settings.correction.candidate_policy.route_chain == ordered
    # Two Qwen rounds (2 x 1080 s) no longer fit the 1400 s candidate stage.
    payload["execution"]["max_edit_rounds"] = 2
    with pytest.raises(ValueError, match="every edit round's editor"):
        RuntimeSettings.model_validate(payload)


def test_job_budget_must_cover_every_ordered_candidate_stage(project_root: Path) -> None:
    # The fallback routes count: one candidate stage per chained route.
    payload = _three_route_payload(project_root)
    service = payload["correction"]["service"]
    service["job_timeout_seconds"] = (
        service["planning_timeout_seconds"] + 3 * service["candidate_timeout_seconds"] - 1
    )
    with pytest.raises(ValueError, match="job budget must cover planning plus every ordered"):
        RuntimeSettings.model_validate(payload)
    service["job_timeout_seconds"] = (
        service["planning_timeout_seconds"] + 3 * service["candidate_timeout_seconds"]
    )
    RuntimeSettings.model_validate(payload)
    # Removing the Qwen fallback lowers the requirement (non-default override).
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = ["sdxl-images-edit"]
    service["job_timeout_seconds"] = (
        service["planning_timeout_seconds"] + 2 * service["candidate_timeout_seconds"]
    )
    RuntimeSettings.model_validate(payload)


def test_candidate_budget_must_cover_the_slowest_editor_route(project_root: Path) -> None:
    payload = _three_route_payload(project_root)
    local = payload["editor"]["local_services"]["qwen-image"]
    binding = payload["editor"]["openai_images_routes"]["qwen-image-images-edit"]
    end_to_end = local["worker_startup_timeout_seconds"] + local["request_deadline_seconds"]
    binding["request_timeout_seconds"] = end_to_end - 60.0
    # R2 WP12-A2: the Images Edit binding must cover the listener's startup plus deadline.
    with pytest.raises(ValueError, match="timeout undercuts its managed editor"):
        RuntimeSettings.model_validate(payload)
    binding["request_timeout_seconds"] = end_to_end
    # Qwen is a configured fallback, so its transport budget sets the candidate floor.
    RuntimeSettings.model_validate(payload)
    payload["correction"]["service"]["candidate_timeout_seconds"] -= 1.0
    with pytest.raises(ValueError, match="candidate stage must cover support"):
        RuntimeSettings.model_validate(payload)


_QWEN_GEOMETRY = (
    "      # so it does not fit the 8 GB profile (H200 follow-up; task record).\n"
    "      source_max_side: 1536\n"
    "      source_max_pixels: 1572864\n"
)
# Anchored on the comment above each value: since R2 WP12-B2b the capacity-one 2048x2048
# listener and its route repeat the same deadline and timeout values.
_QWEN_DEADLINE = (
    "      # measured, roughly 420 s end to end) with about 2x margin (task record).\n"
    "      request_deadline_seconds: 900.0\n"
)
_QWEN_BASE_ROUTE_TIMEOUT = (
    "      # Same bound as the refs-2 route: the listener's 900 s deadline plus 180 s startup.\n"
    "      request_timeout_seconds: 1080.0\n"
)
_QWEN_ROUTE_TIMEOUT = (
    "      # Covers the listener's end-to-end deadline (900 s request + 180 s startup).\n"
    "      request_timeout_seconds: 1080.0\n"
)


def _dev_yaml_with(
    project_root: Path, tmp_path: Path, *replacements: tuple[str, str]
) -> tuple[Path, Path]:
    """Copy configs/dev.yaml into a throwaway root with exact, counted replacements."""

    text = (project_root / "configs" / "dev.yaml").read_text(encoding="utf-8")
    for old, new in replacements:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    root = tmp_path / "project"
    (root / "configs").mkdir(parents=True)
    profile = root / "configs" / "dev.yaml"
    profile.write_text(text, encoding="utf-8", newline="\n")
    return root, profile


def test_qwen_geometry_and_deadline_overrides_load_through_the_yaml_loader(
    project_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2 WP12-B2: the 8 GB size and deadline are profile values, not source defaults."""

    dev = load_runtime_settings("configs/dev.yaml", project_root).settings
    dev_local = dev.editor.local_services["qwen-image"]
    assert (dev_local.source_max_side, dev_local.source_max_pixels) == (1536, 1536 * 1024)
    assert dev_local.end_to_end_deadline_seconds == 1080.0
    root, profile = _dev_yaml_with(
        project_root,
        tmp_path,
        (
            _QWEN_GEOMETRY,
            _QWEN_GEOMETRY.replace("1536\n", "1024\n").replace("1572864", "1048576"),
        ),
        (_QWEN_DEADLINE, _QWEN_DEADLINE.replace("900.0", "600.0")),
        (_QWEN_ROUTE_TIMEOUT, _QWEN_ROUTE_TIMEOUT.replace("1080.0", "780.0")),
    )
    resolved = load_runtime_settings(profile, root)
    local = resolved.settings.editor.local_services["qwen-image"]
    route = resolved.settings.editor.openai_images_routes["qwen-image-images-edit"]
    assert (local.source_max_side, local.source_max_pixels) == (1024, 1024 * 1024)
    assert local.request_deadline_seconds == 600.0
    assert local.end_to_end_deadline_seconds == route.request_timeout_seconds == 780.0
    # The other WeeLLM listener keeps its own geometry.
    assert resolved.settings.editor.local_services["flux2-klein"].source_max_side == 1536
    captured: dict[str, Any] = {}

    class CaptureError(Exception):
        pass

    def capture(**values: Any) -> None:
        captured.update(values)
        raise CaptureError

    import image_correction.editor_service as editor_service_module

    monkeypatch.setattr(editor_service_module, "Qwen21BackendConfig", capture)
    bundle = SimpleNamespace(
        official_snapshot=Path("unused"),
        transformer_gguf=Path("unused"),
        text_encoder=Path("unused"),
        vae=Path("unused"),
    )
    with pytest.raises(CaptureError):
        qwen21_backend_config_from_settings(
            root,
            bundle,  # type: ignore[arg-type]
            local,
            gpu_id=0,
        )
    assert (captured["source_max_side"], captured["source_max_pixels"]) == (1024, 1_048_576)


@pytest.mark.parametrize(
    ("replacement", "cause"),
    [
        # The deadline outgrows the route's transport timeout (1,080 s covers 900 + 180).
        (
            (_QWEN_DEADLINE, _QWEN_DEADLINE.replace("900.0", "1000.0")),
            "timeout undercuts its managed editor",
        ),
        # Decision 315: no 3,600 s source bound; a longer deadline is refused only by the route
        # relation (the transport timeout must cover it).
        (
            (_QWEN_DEADLINE, _QWEN_DEADLINE.replace("900.0", "3500.0")),
            "timeout undercuts its managed editor",
        ),
        (
            (
                _QWEN_GEOMETRY,
                _QWEN_GEOMETRY.replace("source_max_side: 1536", "source_max_side: 8"),
            ),
            "source-canvas bounds are contradictory",
        ),
    ],
)
def test_qwen_geometry_and_deadline_failures_are_refused_at_load(
    project_root: Path, tmp_path: Path, replacement: tuple[str, str], cause: str
) -> None:
    root, profile = _dev_yaml_with(project_root, tmp_path, replacement)
    with pytest.raises(ConfigurationError, match="did not pass validation") as caught:
        load_runtime_settings(profile, root)
    assert cause in str(caught.value.__cause__)


def test_a_qwen_source_side_above_8192_and_a_long_deadline_load(
    project_root: Path, tmp_path: Path
) -> None:
    # Decision 315: the geometry and the end-to-end deadline are profile values with no source
    # ceiling (the former 8,192 side and 3,600 s bounds are gone); the relations stay refused.
    root, profile = _dev_yaml_with(
        project_root,
        tmp_path,
        (
            _QWEN_GEOMETRY,
            _QWEN_GEOMETRY.replace("source_max_side: 1536", "source_max_side: 8208"),
        ),
        (_QWEN_DEADLINE, _QWEN_DEADLINE.replace("900.0", "3500.0")),
        (_QWEN_ROUTE_TIMEOUT, _QWEN_ROUTE_TIMEOUT.replace("1080.0", "3800.0")),
        (_QWEN_BASE_ROUTE_TIMEOUT, _QWEN_BASE_ROUTE_TIMEOUT.replace("1080.0", "3800.0")),
        ("  drain_deadline_seconds: 1400\n", "  drain_deadline_seconds: 3800\n"),
    )
    local = load_runtime_settings(profile, root).settings.editor.local_services["qwen-image"]
    assert local.source_max_side == 8208
    assert local.request_deadline_seconds == 3500.0


def test_bundle_helper_rejects_incomplete_settings(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    flux = resolved.settings.editor.local_services["flux2-klein"]
    with pytest.raises(LocalEditorError) as caught:
        qwen21_bundle_from_settings(resolved.project_paths, flux)
    assert caught.value.code == "setup_required"


@pytest.mark.parametrize(
    ("command", "extra"),
    (
        (
            "qwen21-live-qualification",
            [
                "--source-image",
                "runs/s.png",
                "--prompt",
                "p",
                "--seed",
                "1",
                "--output-dir",
                "runs/o",
            ],
        ),
        (
            "qwen21-service-qualification",
            [
                "--base-report",
                "runs/b.json",
                "--prompt-a",
                "a",
                "--prompt-b",
                "b",
                "--seed-a",
                "1",
                "--seed-b",
                "2",
                "--output-dir",
                "runs/o",
            ],
        ),
        ("qwen21-http-qualification", ["--prompt", "p", "--seed-a", "1", "--seed-b", "2"]),
    ),
)
def test_qwen_live_commands_require_confirmation(
    command: str,
    extra: list[str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "run_qwen21_live_qualification",
        "run_qwen21_service_concurrency_qualification",
        "run_qwen21_http_qualification",
    ):
        monkeypatch.setattr(cli_module, name, lambda *_a, **_k: pytest.fail("must not run"))
    argv = [command, "--config", "configs/dev.yaml", "--route-id", "qwen-image", *extra]
    assert main(argv) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_qwen_live_commands_bind_the_named_route(
    project_root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    calls: list[tuple[str, object, dict[str, Any]]] = []

    def recorder(name: str, result: object) -> Any:
        def run(resolved: object, *args: object, **kwargs: Any) -> object:
            calls.append((name, resolved, {"args": args, **kwargs}))
            return result

        return run

    monkeypatch.setattr(
        cli_module,
        "run_qwen21_live_qualification",
        recorder("base", SimpleNamespace(evidence_type="gpu_live", cases=(1,))),
    )
    monkeypatch.setattr(
        cli_module,
        "run_qwen21_service_concurrency_qualification",
        recorder("service", SimpleNamespace(evidence_type="gpu_live")),
    )
    monkeypatch.setattr(
        cli_module,
        "run_qwen21_http_qualification",
        recorder(
            "http", SimpleNamespace(evidence_type="http_gpu_live", exercised_reference_count=0)
        ),
    )
    common = ["--project-root", str(project_root), "--config", "configs/dev.yaml"]
    common += ["--route-id", "qwen-image", "--confirm-live"]
    assert (
        main(
            [
                "qwen21-live-qualification",
                *common,
                "--source-image",
                "runs/s.png",
                "--prompt",
                "Paint it blue.",
                "--seed",
                "7",
                "--output-dir",
                "runs/o",
            ]
        )
        == 0
    )
    base_payload = json.loads(capsys.readouterr().out)
    assert base_payload["prompt_too_long_rejected"] is True
    assert base_payload["service_concurrency_proven"] is False
    assert (
        main(
            [
                "qwen21-service-qualification",
                *common,
                "--base-report",
                "runs/b.json",
                "--prompt-a",
                "a",
                "--prompt-b",
                "b",
                "--seed-a",
                "1",
                "--seed-b",
                "2",
                "--output-dir",
                "runs/o2",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["service_microbatch_observed"] is True
    assert (
        main(
            [
                "qwen21-http-qualification",
                *common,
                "--prompt",
                "p",
                "--seed-a",
                "1",
                "--seed-b",
                "2",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["pixel_exact_supported"] is False
    base_call, service_call, http_call = calls
    assert base_call[1].settings.editor.local.backend == "qwen_image_2_1"
    assert base_call[2]["seed"] == 7
    assert service_call[2]["seeds"] == (1, 2)
    assert http_call[2]["route_id"] == "qwen-image"
    wrong = ["qwen21-live-qualification", *common]
    wrong[wrong.index("qwen-image")] = "flux2-klein"
    wrong += [
        "--source-image",
        "runs/s.png",
        "--prompt",
        "p",
        "--seed",
        "1",
        "--output-dir",
        "runs/o",
    ]
    assert main(wrong) == 2
    capsys.readouterr()
    assert len(calls) == 3


def test_editor_bootstrap_verifies_qwen_offline_and_refuses_download(
    project_root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    verified: list[object] = []
    monkeypatch.setattr(
        cli_module,
        "qwen21_bundle_from_settings",
        lambda _paths, local: verified.append(local) or object(),
    )
    argv = ["editor-bootstrap", "--project-root", str(project_root), "--config", EXAMPLE]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["artifact_verified"] is True
    assert len(verified) == 1

    def missing(_paths: object, _local: object) -> object:
        raise LocalEditorError("setup_required", "missing")

    monkeypatch.setattr(cli_module, "qwen21_bundle_from_settings", missing)
    assert main(argv) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "editor_artifact_verification"


def _service_double(events: list[object]) -> Any:
    class Service:
        config = SimpleNamespace(
            max_concurrent_requests=2, shutdown_timeout_seconds=4, worker_count=1
        )

        def attach_gpu_leases(self, leases: Any) -> None:
            # The dev profile shares its CUDA editor through a host lease (WP12-A1).
            events.append(("gpu_leases", leases.snapshot()["slot_gpu_ids"]))

        def close(self, *, timeout_seconds: float) -> None:
            events.append(("closed", timeout_seconds))

    return Service()


def test_serve_editor_builds_the_qwen_route_from_its_binding(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    events: list[object] = []
    monkeypatch.setattr(server_module, "managed_runtime_environment", lambda *_a: nullcontext())
    # R2 P4a: the dev route now serves references, so serving first requires its
    # current HTTP report (test doubles of the binding and the report validator).
    monkeypatch.setattr(
        q, "load_qwen21_route_binding", lambda _resolved, route_id: ("binding", route_id)
    )
    monkeypatch.setattr(
        q, "validate_qwen21_http_report", lambda _resolved, binding: events.append(binding)
    )
    monkeypatch.setattr(
        q,
        "qwen21_service_from_settings",
        lambda _resolved, route_id: events.append(("route", route_id)) or _service_double(events),
    )
    monkeypatch.setattr(server_module, "create_editor_app", lambda _service, **_kwargs: FastAPI())

    def runner(_app: FastAPI, **kwargs: Any) -> None:
        events.append(("port", kwargs["port"]))

    server_module.serve_editor_service(resolved, service_id="qwen-image-editor", run_server=runner)
    assert events == [
        ("binding", "qwen-image"),
        ("route", "qwen-image"),
        ("gpu_leases", {"0": [0]}),
        ("port", 8102),
        ("closed", 4),
    ]


def test_serve_editor_refuses_qwen_without_current_evidence(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The profile binds current evidence; a digest that no longer matches must refuse
    # before any bundle verification, model load or server start.
    payload = _dev_payload(project_root)
    service = payload["editor"]["local_services"]["qwen-image"]["service"]
    service["capability_evidence_sha256"] = "0" * 64
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    monkeypatch.setattr(server_module, "managed_runtime_environment", lambda *_a: nullcontext())
    with pytest.raises(server_module.ManagedServiceServerError, match="Qwen-Image route evidence"):
        server_module.serve_editor_service(
            resolved, service_id="qwen-image-editor", run_server=lambda *_a, **_k: None
        )


def test_reference_route_requires_http_evidence_except_the_owned_child(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = load_runtime_settings(EXAMPLE, project_root)
    events: list[object] = []
    monkeypatch.setattr(server_module, "managed_runtime_environment", lambda *_a: nullcontext())
    monkeypatch.setattr(q, "load_qwen21_route_binding", lambda *_a: events.append("binding"))

    def stale(*_args: object) -> None:
        raise q.Qwen21QualificationError("stale")

    monkeypatch.setattr(q, "validate_qwen21_http_report", stale)
    monkeypatch.setattr(
        q,
        "qwen21_service_from_settings",
        lambda *_a: events.append("service") or _service_double(events),
    )
    monkeypatch.setattr(server_module, "create_editor_app", lambda _service, **_kwargs: FastAPI())
    with pytest.raises(server_module.ManagedServiceServerError, match="route evidence is invalid"):
        server_module.serve_editor_service(
            resolved, service_id="qwen-image-editor", run_server=lambda *_a, **_k: None
        )
    assert "service" not in events
    server_module.serve_editor_service(
        resolved,
        service_id="qwen-image-editor",
        run_server=lambda *_a, **_k: None,
        http_qualification_child=True,
    )
    assert events[-3:] == ["service", ("gpu_leases", {"0": [0]}), ("closed", 4)]


def test_reference_enabled_qwen_route_is_refused_for_correction(project_root: Path) -> None:
    from image_correction.correction_production import (
        CorrectionProductionError,
        _load_route_capabilities,
    )

    # The dev profile enables references (R2 P4a); the private route stays refused.
    payload = _dev_payload(project_root)
    assert payload["editor"]["local_services"]["qwen-image"]["reference_hard_limit"] == 2
    route = payload["editor"]["services"]["qwen-image"]
    assert route["reference_evaluation_enabled"] is True
    route.update(production_eligible=False, evaluation_only=True)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    with pytest.raises(CorrectionProductionError, match="only through a served Images Edit route"):
        _load_route_capabilities(resolved, "qwen-image")


@pytest.mark.parametrize(
    ("field", "seconds", "error"),
    [
        ("candidate_timeout_seconds", 1399.0, "candidate stage must cover support"),
        ("candidate_timeout_seconds", 1400.0, None),
        ("job_timeout_seconds", 4439.0, "job budget must cover planning plus every ordered"),
        ("job_timeout_seconds", 4440.0, None),
    ],
)
def test_dev_three_route_deadline_floor_boundaries(
    project_root: Path, field: str, seconds: float, error: str | None
) -> None:
    payload = _three_route_payload(project_root)
    service = payload["correction"]["service"]
    # Freeze the companion budget: neither floor can be masked by the other.
    service.update(candidate_timeout_seconds=1400.0, job_timeout_seconds=4440.0)
    service[field] = seconds
    if error is not None:
        with pytest.raises(ValueError, match=error):
            RuntimeSettings.model_validate(payload)
    else:
        settings = RuntimeSettings.model_validate(payload)
        assert settings.correction is not None
        assert getattr(settings.correction.service, field) == seconds


@pytest.mark.parametrize(
    ("seconds", "error"), [(2479.0, "every edit round's editor"), (2480.0, None)]
)
def test_two_qwen_edit_rounds_need_their_own_candidate_floor(
    project_root: Path, seconds: float, error: str | None
) -> None:
    # Decision 282c: 300 s support + 2 x 1080 s Qwen deadline + 20 s cleanup = 2480 s.
    payload = _three_route_payload(project_root)
    payload["execution"]["max_edit_rounds"] = 2
    service = payload["correction"]["service"]
    service.update(candidate_timeout_seconds=seconds, job_timeout_seconds=240.0 + 3 * 2480.0)
    # S2: the drain covers the longer candidate stage, so the round floor decides.
    payload["scaling"]["drain_deadline_seconds"] = int(seconds)
    if error is not None:
        with pytest.raises(ValueError, match=error):
            RuntimeSettings.model_validate(payload)
    else:
        settings = RuntimeSettings.model_validate(payload)
        assert settings.execution.max_edit_rounds == 2


def test_dev_non_default_candidate_and_job_deadlines_are_preserved(project_root: Path) -> None:
    payload = _dev_payload(project_root)
    payload["correction"]["service"].update(
        candidate_timeout_seconds=1500.0, job_timeout_seconds=4800.0
    )
    payload["scaling"]["drain_deadline_seconds"] = 1500
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    assert settings.correction.service.candidate_timeout_seconds == 1500.0
    assert settings.correction.service.job_timeout_seconds == 4800.0
