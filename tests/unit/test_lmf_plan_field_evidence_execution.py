"""Plan choices reach execution boundaries; all runtime/transport adapters are CPU doubles."""

from __future__ import annotations

import hashlib
import io
import json
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
import yaml
from PIL import Image

from image_correction import flux2_private_http as flux
from image_correction import images_edit_qualification as qualification
from image_correction import sam3_parity as parity
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import ImageSize
from image_correction.qualification_settings import QualificationFixturePlan
from scripts import wp13_qwen_live as runner
from tests.support.qualification import TEST_FIXTURE_PLAN
from tests.unit import test_flux2_private_http as flux_fixtures
from tests.unit import test_images_edit_qualification as qualification_fixtures
from tests.unit import test_sam3_parity as parity_fixtures
from tests.unit.test_lmf_plan_field_evidence_validation import WP13

FLUX: Any = flux_fixtures
QUALIFICATION: Any = qualification_fixtures
PARITY: Any = parity_fixtures


def test_wp13_choices_reach_run_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    config = tmp_path / "configs/evaluation/wp13-audit.local.yaml"
    config.parent.mkdir(parents=True)
    profile = {
        "requirement_planner": {"provider": "test-planner", "gemini_fallback": {"enabled": False}},
        "vlm": {"roles": {"planner": "test-planner"}},
        "vision": {"deployment_mode": "managed_local", "runtime": "llama_cpp"},
    }
    config.write_text(yaml.safe_dump(profile), encoding="utf-8")
    source = tmp_path / "src/image_correction/requirement_planner.py"
    source.parent.mkdir(parents=True)
    source.write_text("test-owned source identity", encoding="utf-8")
    (tmp_path / "runs").mkdir()
    case_file = tmp_path / "configs/evaluation/alternate-cases.json"
    case_file.parent.mkdir(parents=True, exist_ok=True)
    case_file.write_text("test-owned case identity", encoding="utf-8")
    document = {
        **WP13,
        "cases": "configs/evaluation/alternate-cases.json",
        "case_schema": "alternate-cases/2",
        "max_input_bytes": 8192,
        "base_profile": "configs/alternate.yaml",
        "request_timeout_seconds": 17.0,
        "max_planner_attempts": 7,
        "gpu_probe_timeout_seconds": 11.0,
    }
    plan = runner.RunPlan.model_validate(document)
    monkeypatch.setattr(runner, "load_run_plan", lambda _: (plan, "a" * 64))
    monkeypatch.setattr(runner, "enforce_preflight", lambda *_: None)
    monkeypatch.setattr(runner, "runtime_gpu_ids", lambda *_: ())
    vision = SimpleNamespace(
        deployment_mode="managed_local",
        runtime="llama_cpp",
        model_alias="test-only",
        gguf_sha256="b" * 64,
        mmproj_sha256="c" * 64,
        runtime_release="test-only",
        runtime_revision="test-only",
        request_parameters=lambda _: SimpleNamespace(thinking=False, seed=13),
    )
    planner = SimpleNamespace(
        gemini_fallback=SimpleNamespace(enabled=False),
        request_timeout_seconds=60.0,
        max_atomic_excerpt_units=8,
    )
    settings = SimpleNamespace(
        require_vision=lambda: vision,
        requirement_planner=planner,
        vlm_diagnostic=None,
        claude=None,
        verification=SimpleNamespace(provider_id="local", model_id="test-only"),
        count_verification=None,
        merged_vlm=None,
        placement_planning=None,
        generation_pipeline=None,
    )
    monkeypatch.setattr(
        runner, "load_runtime_settings", lambda *_: SimpleNamespace(settings=settings)
    )
    observed: dict[str, Any] = {"probe": []}

    def cases(path: Path, *, schema: str, max_bytes: int) -> tuple[list[dict[str, Any]], bool]:
        observed["cases"] = (path.relative_to(tmp_path).as_posix(), schema, max_bytes)
        return [{"id": "audit"}], False

    def derivation(*args: Any, **kwargs: Any) -> None:
        observed["base_profile"] = kwargs["base_path"]

    def snapshot(timeout: float) -> dict[str, Any]:
        observed["probe"].append(timeout)
        return {"status": "ok", "rows": ["0, CPU double, 0 MiB, 8192 MiB"]}

    class RuntimeDouble:
        def close(self) -> None:
            observed["closed"] = True

    async def plan_double(*args: Any) -> Any:
        observed["timeout"] = args[2]
        return SimpleNamespace(ledger=object(), fallback_used=False)

    def record(*args: Any) -> dict[str, Any]:
        observed["attempts"] = args[4]
        return {"id": "audit", "path_check": "qwen_called", "evaluation_path": "qwen_path"}

    monkeypatch.setattr(runner, "_verify_fresh_profile", derivation)
    monkeypatch.setattr(runner, "_cases", cases)
    monkeypatch.setattr(runner, "_gpu_snapshot", snapshot)
    monkeypatch.setattr(
        runner, "requirement_audit_runtime_from_settings", lambda _: RuntimeDouble()
    )
    monkeypatch.setattr(runner, "_invocation", lambda *_: (object(), ()))
    monkeypatch.setattr(runner, "_plan", plan_double)
    monkeypatch.setattr(runner, "_record", record)
    assert (
        runner.command_run(
            Namespace(
                confirm_live=True,
                gpu_memory_tolerance_mib=0,
                config="configs/evaluation/wp13-audit.local.yaml",
                label="audit",
                run_plan="unused",
                output_root="runs",
                preflight_profile="test-only",
            )
        )
        == 0
    )
    assert observed == {
        "cases": ("configs/evaluation/alternate-cases.json", "alternate-cases/2", 8192),
        "probe": [11.0, 11.0],
        "base_profile": "configs/alternate.yaml",
        "timeout": 17.0,
        "attempts": 7,
        "closed": True,
    }
    record_document = json.loads((tmp_path / "runs/audit/run-manifest.json").read_bytes())
    assert record_document["run_plan"] == plan.model_dump(mode="json")


def fixture_plan(**changes: Any) -> QualificationFixturePlan:
    return QualificationFixturePlan.model_validate(
        {**TEST_FIXTURE_PLAN.model_dump(mode="json"), **changes}
    )


def test_invalid_geometry_divisor_reaches_written_mask(tmp_path: Path) -> None:
    probe = QUALIFICATION._probe(
        "http://127.0.0.1:1", fixture_plan=fixture_plan(invalid_geometry_divisor=4)
    )
    masks, _ = qualification.write_exercise_inputs(probe, tmp_path)
    with Image.open(io.BytesIO(masks["geometry"])) as image:
        assert image.size == (probe.width // 4, probe.height // 4)


def test_reference_variants_reach_pixels_and_bindings() -> None:
    variants = [
        {
            "label": "quarter-turn",
            "transpose": "ROTATE_90",
            "role_description": "Test-owned rotated appearance cue.",
            "subject": "turned surface",
        }
    ]
    plan = fixture_plan(reference_variants=variants)
    source = FLUX._asymmetric_png()
    request = flux._reference_request(
        source,
        FLUX.png(64, 64, color=255),
        ImageSize(width=64, height=64),
        cast(Any, SimpleNamespace(capabilities=FLUX._reference_capabilities())),
        prompt="Change texture.",
        seed=11,
        count=1,
        fixture_plan=plan,
    )
    assert len(request.references) == 1
    reference = request.references[0]
    assert reference.role_description == variants[0]["role_description"]
    assert reference.subject == "turned surface"
    expected = io.BytesIO()
    with Image.open(io.BytesIO(source)) as image:
        image.convert("RGB").transpose(Image.Transpose.ROTATE_90).save(
            expected, format="PNG", optimize=False
        )
    assert reference.image.descriptor.sha256 == hashlib.sha256(expected.getvalue()).hexdigest()
    with pytest.raises(flux.FluxHttpError, match="exercised bound"):
        flux._reference_request(
            source,
            FLUX.png(64, 64, color=255),
            ImageSize(width=64, height=64),
            cast(Any, SimpleNamespace(capabilities=FLUX._reference_capabilities())),
            prompt="Change texture.",
            seed=11,
            count=2,
            fixture_plan=plan,
        )


def test_cap_fill_reaches_cap_probe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = fixture_plan(cap_probe_fill=[7, 19, 31])
    source = FLUX._asymmetric_png()
    request = flux._reference_request(
        source,
        FLUX.png(64, 64, color=255),
        ImageSize(width=64, height=64),
        cast(Any, SimpleNamespace(capabilities=FLUX._reference_capabilities())),
        prompt="Change texture.",
        seed=11,
        count=1,
        fixture_plan=plan,
    )
    observed: list[tuple[int, int, int]] = []
    real_png = flux._reference_cap_probe_png

    def png(side: int, *, fill: tuple[int, int, int]) -> bytes:
        result = real_png(side, fill=fill)
        with Image.open(io.BytesIO(result)) as image:
            observed.append(cast(tuple[int, int, int], image.getpixel((0, 0))))
        return result

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            422,
            json={
                "error": {"code": "reference_too_large", "message": "test-only", "retryable": False}
            },
        )

    real_client = httpx.Client
    monkeypatch.setattr(flux, "_reference_cap_probe_png", png)
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    local = SimpleNamespace(
        max_pixels_per_reference=16,
        source_size_multiple=4,
        max_image_pixels=4096,
        max_total_reference_pixels=4096,
    )
    flux._require_reference_cap_refusal(
        "http://127.0.0.1:1/v1", request, cast(Any, local), 30.0, fixture_plan=plan
    )
    assert observed == [(7, 19, 31)]


def test_sam_image_identity_and_budget_reach_fixture_and_record(tmp_path: Path) -> None:
    resolved = cast(ResolvedRuntimeSettings, PARITY._resolved(tmp_path))
    fixture = PARITY._fixture(resolved)
    document = json.loads(fixture.read_bytes())
    root = resolved.project_paths.root
    image_path = root / "runs/fixtures/alternative.png"
    Image.new("RGB", (64, 64), (7, 19, 31)).save(image_path)
    digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
    document.update(
        case_id="alternate-case",
        image_path="runs/fixtures/alternative.png",
        image_sha256=digest,
        max_image_pixels=4096,
    )
    fixture.write_text(json.dumps(document), encoding="utf-8")
    result = parity.run_sam3_parity(
        resolved,
        fixture=fixture,
        output_directory="runs/audit-parity",
        adapter_factory=lambda config: PARITY._FakeAdapter(config, [], []),
    )
    report = json.loads(result.evidence_path.read_bytes())
    assert report["fixture_case"] == "alternate-case"
    assert report["fixture_sha256"] == digest
    selected = parity.ParityFixturePlan.model_validate(document)
    item = parity._load_fixture(image_path, 30.0, 100_000, selected)
    assert item.image_bytes == image_path.read_bytes()
    with pytest.raises(parity.Sam3ParityError, match="pixel bound"):
        parity._load_fixture(
            image_path,
            30.0,
            100_000,
            parity.ParityFixturePlan.model_validate({**document, "max_image_pixels": 4095}),
        )
    with pytest.raises(parity.Sam3ParityError, match="digest differs"):
        parity._load_fixture(
            image_path,
            30.0,
            100_000,
            parity.ParityFixturePlan.model_validate({**document, "image_sha256": "0" * 64}),
        )
