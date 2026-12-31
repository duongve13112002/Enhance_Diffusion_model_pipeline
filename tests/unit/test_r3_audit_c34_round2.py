"""C3/C4 PM-routed regressions; synthetic pixels and local contracts only."""

import hashlib
import io
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.config import CorrectionPreservationSettings
from image_correction.vast_flow_profile import build_parser
from image_correction.wp8_contracts import WP8ContractError, parse_wp8_settings
from tests.config_factories import keep_unchanged_off_payload

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("value", [0.0, -1.0, float("inf"), True])
def test_retention_override_refuses_invalid_profile_values(value):
    from image_correction.config import CorrectionServiceSettings

    profile = yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))
    service = profile["correction"]["service"]
    with pytest.raises(ValidationError, match="auto_reference_retention_interval_seconds"):
        CorrectionServiceSettings.model_validate(
            service | {"auto_reference_retention_interval_seconds": value}
        )


def test_retention_override_requires_an_explicit_dumped_choice():
    from image_correction.config import CorrectionServiceSettings

    profile = yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))
    service = dict(profile["correction"]["service"])
    service.pop("auto_reference_retention_interval_seconds")
    with pytest.raises(ValidationError, match="auto_reference_retention_interval_seconds"):
        CorrectionServiceSettings.model_validate(service)
    for value in (None, 0.37):
        settings = CorrectionServiceSettings.model_validate(
            service | {"auto_reference_retention_interval_seconds": value}
        )
        assert settings.model_dump()["auto_reference_retention_interval_seconds"] == value


@pytest.mark.parametrize("value", [0, 129, True, None])
def test_support_candidate_budget_refuses_invalid_profile_values(value):
    from image_correction.config import CorrectionServiceSettings

    profile = yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))
    service = profile["correction"]["service"]
    with pytest.raises(ValidationError, match="sam_max_candidates"):
        CorrectionServiceSettings.model_validate(service | {"sam_max_candidates": value})


def test_support_candidate_budget_is_required_and_reaches_the_sam_work_item():
    from dataclasses import replace

    from image_correction import support_assembly
    from image_correction.config import CorrectionServiceSettings
    from tests.unit.test_support_assembly import _request

    profile = yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))
    service = dict(profile["correction"]["service"])
    service.pop("sam_max_candidates")
    with pytest.raises(ValidationError, match="sam_max_candidates"):
        CorrectionServiceSettings.model_validate(service)
    settings = CorrectionServiceSettings.model_validate(service | {"sam_max_candidates": 7})
    request = replace(_request(), sam_max_candidates=settings.sam_max_candidates)
    source = support_assembly._source_payload(request)
    work = support_assembly._sam_work_item(request, source, request.reviewed_plan.plan.regions)
    assert work.request.queries
    assert all(query.max_candidates == 7 for query in work.request.queries)


@pytest.mark.parametrize("obsolete_value", [1, 2])
@pytest.mark.parametrize(
    "section,key",
    [
        # resources.max_resident_heavy_models is implemented (decision 636).
        ("generation", "quality_generations_per_row"),
    ],
)
def test_wp8_obsolete_ignored_choices_refuse_with_explanation(section, key, obsolete_value):
    payload = yaml.safe_load((ROOT / "configs/evaluation/wp8.example.yaml").read_text("utf-8"))
    payload[section][key] = obsolete_value
    with pytest.raises(WP8ContractError, match="unsupported until implemented"):
        parse_wp8_settings(yaml.safe_dump(payload).encode())


@pytest.mark.parametrize(
    "command,args",
    [
        ("render", ["--run-dir", "runs/unit"]),
        ("render-arm", ["--arm", "unit", "--run-dir", "runs/unit"]),
        ("comparison-spec", ["--group", "unit", "--output", "runs/unit.json"]),
        ("comparison-specs", ["--output-dir", "runs/unit"]),
    ],
)
def test_vast_cli_requires_explicit_base_profile(command, args):
    parser = build_parser()
    with pytest.raises(SystemExit) as caught:
        parser.parse_args([command, *args])
    assert caught.value.code == 2
    assert (
        parser.parse_args([command, *args, "--base-config", "configs/explicit.yaml"]).base_config
        == "configs/explicit.yaml"
    )


def _composite_settings():
    return {
        "strategy": "deterministic_composite",
        "inner_feather_px": 0,
        "png_compress_level": 6,
        "max_feather_pixel_passes": 1000,
        "candidate_color_metadata": "untagged",
        "restore_resample": "bicubic",
        "mask_dilation_px": 0,
        "mask_dilation_scope": "all",
        "max_resolution": 32,
        "keep_unchanged": keep_unchanged_off_payload(),
    }


def test_source_filter_is_required_and_has_no_source_default():
    with pytest.raises(ValidationError, match="source_resample"):
        CorrectionPreservationSettings.model_validate(_composite_settings())


def test_managed_qwen_cannot_supply_an_implicit_replica_strategy(project_tmp, monkeypatch):
    from types import SimpleNamespace

    import image_correction.qwen_service as service
    from image_correction.paths import ProjectPaths
    from tests.config_factories import make_qwen_server_config

    vision = SimpleNamespace(
        deployment_mode="managed_local", server_strategy=None, server_gpu_devices=()
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(vision=vision),
        component_paths={},
        project_paths=ProjectPaths(project_tmp),
    )
    monkeypatch.setattr(
        service,
        "_managed_qwen_base_config",
        lambda _resolved, *, measurement_artifacts: make_qwen_server_config(
            executable_path=project_tmp / "unit.exe",
            model_path=project_tmp / "unit.gguf",
            mmproj_path=project_tmp / "unit-projector.gguf",
            thinking=False,
            reasoning_budget_tokens=0,
        ),
    )
    with pytest.raises(ValueError, match="strategy"):
        service.managed_qwen_server_configs(resolved)


def test_wp8_positive_runtime_budgets_have_no_source_week_ceiling():
    payload = yaml.safe_load((ROOT / "configs/evaluation/wp8.example.yaml").read_text("utf-8"))
    payload["generation"]["generation_timeout_seconds"] = 900_000.0
    payload["budget"]["total_active_runtime_seconds"] = 1_000_000.0
    payload["budget"]["total_wall_runtime_seconds"] = 2_000_000.0
    settings = parse_wp8_settings(yaml.safe_dump(payload).encode())
    assert settings.generation.generation_timeout_seconds == 900_000.0
    assert settings.budget.total_wall_runtime_seconds == 2_000_000.0


def test_flux_backend_uses_an_explicit_prompt_budget_above_the_old_ceiling(project_tmp):
    from dataclasses import replace

    from image_correction.flux2_editor import Flux2KleinNativeMaskBackend
    from tests.support.precision import configured_cudnn
    from tests.unit.test_flux2_editor import NativePipeline, _flux_item, _flux_torch, backend_config

    config = replace(backend_config(project_tmp), prompt_max_tokens=600)
    pipeline = NativePipeline()
    torch = _flux_torch()
    torch.get_float32_matmul_precision = lambda: "highest"  # Labelled CPU selector double.
    backend = Flux2KleinNativeMaskBackend(config, pipeline_loader=lambda _config: (pipeline, torch))
    with configured_cudnn(torch, config.allow_tf32):
        try:
            backend.infer_raw_batch((_flux_item("unit prompt"),))
        finally:
            backend.unload()
    assert pipeline.calls[0]["max_sequence_length"] == 600


def test_flux_prompt_guard_requires_an_explicit_limit():
    from types import SimpleNamespace

    from image_correction.flux2_editor import require_prompts_within_encoder_limit
    from tests.unit.test_flux2_editor import FakeFluxTokenizer

    with pytest.raises(TypeError, match="limit"):
        require_prompts_within_encoder_limit(SimpleNamespace(tokenizer=FakeFluxTokenizer()), [])


def test_sam_candidate_budget_is_required_in_the_structured_query():
    from image_correction.sam3_contracts import SamQuery

    with pytest.raises(ValidationError, match="max_candidates"):
        SamQuery.model_validate({"query_id": "unit", "text": "unit fixture object"})


def test_cold_start_owner_release_failure_cannot_leave_a_successful_cycle():
    from image_correction.cold_start_harness import HarnessError, _release

    class BrokenOwner:
        def close(self):
            raise RuntimeError("unit owner release failure")

    with pytest.raises(HarnessError, match="child_cleanup_failed"):
        _release(BrokenOwner())


def test_runtime_role_is_an_explicit_nullable_profile_choice():
    from image_correction.config import RuntimeSettings

    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))
    raw.pop("service_profile", None)
    with pytest.raises(ValidationError, match="service_profile"):
        RuntimeSettings.model_validate(raw)


def test_committed_preservation_profiles_declare_the_source_filter():
    from tests.support.tracked_configs import tracked_configs

    checked = []
    for path in tracked_configs(ROOT):
        raw = yaml.safe_load(path.read_text("utf-8"))
        if not isinstance(raw, dict):
            continue
        if raw.get("schema_version") == "0.5" and "profile" in raw:
            assert "service_profile" in raw, path
        correction = raw.get("correction")
        if not isinstance(correction, dict):
            continue
        preservation = correction.get("preservation", {})
        for route, block in preservation.items():
            settings = CorrectionPreservationSettings.model_validate(block)
            assert settings.source_resample == (
                None if settings.strategy == "native_only" else "bicubic"
            )
            checked.append((str(path.relative_to(ROOT)), route))
    assert checked


@pytest.mark.parametrize("invalid", [None, "nearest", "unknown", 1, True])
def test_active_source_filter_refuses_invalid_profile_values(invalid):
    with pytest.raises(ValidationError, match="source_resample"):
        CorrectionPreservationSettings.model_validate(
            _composite_settings() | {"source_resample": invalid}
        )


@given(st.sampled_from(["bilinear", "bicubic", "lanczos"]))
def test_source_filter_is_consumed_and_bound_to_composite_provenance(filter_name):
    from dataclasses import replace

    from image_correction.composite_transport import is_planned_sent_source
    from image_correction.correction_composition import preservation_strategy_from_settings
    from image_correction.deterministic_composite import (
        CompositeInputs,
        CompositeRefusalError,
        CompositeResize,
        canonical_rgba8,
        deterministic_composite,
        downscaled_png,
        verify_composite_outcome,
    )
    from tests.unit.test_composite_transforms import BYTE_BOUND, PIXELS, SENT, SOURCE, _mask

    declared = CorrectionPreservationSettings.model_validate(
        _composite_settings() | {"source_resample": filter_name, "max_resolution": 80}
    )
    strategy = preservation_strategy_from_settings(
        declared, max_final_bytes=BYTE_BOUND, max_image_pixels=PIXELS
    )
    assert strategy.source_resample == filter_name
    mask = _mask((40, 24, 120, 72))
    decoded = canonical_rgba8(SOURCE, max_image_pixels=PIXELS, role="source")
    encoded = downscaled_png(decoded, SENT, 6, source_resample=filter_name)
    assert is_planned_sent_source(encoded, SOURCE, strategy, size_multiple=8)
    with Image.open(io.BytesIO(encoded)) as actual:
        expected = decoded.rgba.convert("RGB").resize(
            SENT, getattr(Image.Resampling, filter_name.upper())
        )
        assert actual.convert("RGB").tobytes() == expected.tobytes()
    resize = CompositeResize(
        sent_width=SENT[0],
        sent_height=SENT[1],
        size_multiple=8,
        max_resolution=80,
        sent_source_sha256=hashlib.sha256(encoded).hexdigest(),
        source_resample=filter_name,
    )
    inputs = CompositeInputs(
        source_bytes=SOURCE,
        raw_candidate_bytes=encoded,
        support_mask_png=mask,
        expected_source_sha256=hashlib.sha256(SOURCE).hexdigest(),
        expected_raw_candidate_sha256=hashlib.sha256(encoded).hexdigest(),
        expected_support_mask_sha256=hashlib.sha256(mask).hexdigest(),
        resize=resize,
    )
    outcome = deterministic_composite(inputs, strategy)
    assert outcome.provenance.source_resample == filter_name
    assert outcome.provenance.model_dump()["source_resample"] == filter_name
    verify_composite_outcome(inputs, outcome, max_image_pixels=PIXELS)
    other = "bilinear" if filter_name != "bilinear" else "lanczos"
    tampered = replace(
        outcome, provenance=outcome.provenance.model_copy(update={"source_resample": other})
    )
    with pytest.raises(CompositeRefusalError):
        verify_composite_outcome(inputs, tampered, max_image_pixels=PIXELS)
