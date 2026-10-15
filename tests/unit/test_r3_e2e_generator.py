"""Generation client boundary doubles; no GPU/model/server/provider is invoked."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from test_r3_e2e_collector import REPO, config, prompts

from image_correction.generation_registry import GenerationPipelineSettings
from image_correction.image_generation_client import GenerationClientSettings
from scripts.r3_e2e import generate_images as g
from scripts.r3_e2e.tool_config import ToolError

# The full pipeline block carries sections the registry model does not own (retrieval,
# enhancement, deadlines, store, admission, ...); keep exactly the fields it declares.
REGISTRY_FIELDS = frozenset(GenerationPipelineSettings.model_fields)


def pipeline_for(mode: str) -> GenerationPipelineSettings:
    raw = yaml.safe_load((REPO / "configs/qwen-image-2-1.example.yaml").read_text(encoding="utf-8"))
    block = {k: v for k, v in raw["generation_pipeline"].items() if k in REGISTRY_FIELDS}
    block["generators"]["qwen-image-2.1"]["client"]["request"]["mode"] = mode
    return GenerationPipelineSettings.model_validate(block)


def client_settings(runtime: Any) -> GenerationClientSettings:
    _, settings = g.selected_generator(runtime)
    return settings


def resolved(root: Path, *, mode: str = "qualification") -> Any:
    pipeline = pipeline_for(mode)
    settings = pipeline.generators["qwen-image-2.1"].client
    assert settings is not None
    cfg = config().generator
    profile = root / cfg.model_profile
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text("fixture-profile: true\n", encoding="utf-8")
    local = SimpleNamespace(
        base_url=settings.base_url,
        deployment_mode="managed_local",
        device=cfg.device,
        gpu_sharing=SimpleNamespace(mode="dedicated"),
        gpu_ids=[0],
        max_gpu_workers=1,
    )
    return SimpleNamespace(
        settings=SimpleNamespace(
            generation_pipeline=pipeline,
            editor=SimpleNamespace(local=local, local_services={}),
        )
    )


class GenerationDouble:
    """Labelled production-client interface double returning synthetic tiny pixels."""

    def __init__(
        self,
        plan: list[dict[str, Any]],
        settings: Any,
        *,
        fail: bool = False,
        corrupt: str | None = None,
    ):
        self.plan, self.settings = plan, settings
        self.fail, self.corrupt = fail, corrupt
        self.calls: list[Any] = []
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args: Any):
        self.closed = True

    async def generate(self, prompt: str, **fields: Any):
        self.calls.append((prompt, fields))
        if self.fail:
            raise ToolError("labelled_boundary_failure")
        item = self.plan[len(self.calls) - 1]
        request = dict(item["request"])
        request["request_id"] = "fixture-call"
        data = tiny_image()
        result: dict[str, Any] = {
            "request": request,
            "identity": dict(self.settings.identity),
            "images": (data,),
            "image_sha256s": (hashlib.sha256(data).hexdigest(),),
            "qualified": False,
        }
        if self.corrupt == "identity":
            result["identity"]["runtime_revision"] = "wrong-runtime"
        elif self.corrupt == "hash":
            result["image_sha256s"] = ("0" * 64,)
        elif self.corrupt == "seed":
            result["request"]["seed"] += 1
        elif self.corrupt == "policy":
            result["request"]["policy_sha256"] = "0" * 64
        return result


def small_config():
    # Override deployed geometry in the labelled double policy to permit tiny CPU fixtures.
    return config().generator.model_copy(update={"width": 32, "height": 32})


def tiny_image() -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "red").save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_generation_manifest_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = small_config()
    runtime = resolved(tmp_path)
    plan = g.generation_plan(cfg, prompts(2), runtime)
    client = GenerationDouble(plan, client_settings(runtime))
    report = await g.generate(tmp_path, cfg, plan, runtime, lambda _: client)
    assert client.closed and len(client.calls) == 2
    assert report["status"] == "complete"
    assert report["quality_acceptance"] == "not_evaluated"
    for image in report["images"]:
        assert image["identity"] == client_settings(runtime).identity
        assert image["request_policy_digest"] == client_settings(runtime).request.policy_digest()
        assert image["request"]["precision"] == "bfloat16"
        assert image["seed"] == 182
        assert image["qualified"] is False
        assert (
            hashlib.sha256(
                (tmp_path / cfg.output_directory / image["file"]).read_bytes()
            ).hexdigest()
            == image["sha256"]
        )
    assert (
        json.loads(
            (tmp_path / cfg.output_directory / "run-manifest.json").read_text(encoding="utf-8")
        )["status"]
        == "complete"
    )
    with pytest.raises(FileExistsError):
        await g.generate(tmp_path, cfg, plan, runtime, lambda _: client)


@pytest.mark.parametrize("field", ["gpu_sharing", "gpu_ids", "max_gpu_workers"])
def test_gpu_lease_conflict_refusal(tmp_path: Path, field: str) -> None:
    runtime = resolved(tmp_path)
    setattr(
        runtime.settings.editor.local,
        field,
        None if field == "gpu_sharing" else [0, 1] if field == "gpu_ids" else 2,
    )
    with pytest.raises(ToolError, match="gpu_lease"):
        g.generation_plan(small_config(), prompts(), runtime)


def test_backend_boundary_device_override_and_inference_refusals(tmp_path: Path) -> None:
    runtime = resolved(tmp_path)
    cfg = small_config().model_copy(update={"device": "cpu", "seeds": [7, 8], "steps": 3})
    runtime.settings.editor.local.device = "cpu"
    plan = g.generation_plan(cfg, prompts(), runtime)
    assert [item["fields"]["seed"] for item in plan] == [7, 8]
    assert all(item["fields"]["num_inference_steps"] == 3 for item in plan)
    with pytest.raises(ValueError):
        g.generation_plan(cfg.model_copy(update={"width": 33}), prompts(), runtime)
    with pytest.raises(ValueError):
        g.generation_plan(cfg.model_copy(update={"steps": 1000}), prompts(), runtime)
    with pytest.raises(ToolError):
        g.generation_plan(cfg.model_copy(update={"device": "cuda"}), prompts(), runtime)


@pytest.mark.asyncio
@pytest.mark.parametrize("corrupt", ["identity", "hash", "seed", "policy"])
async def test_generation_receipt_binding_and_cleanup(tmp_path: Path, corrupt: str) -> None:
    runtime = resolved(tmp_path)
    cfg = small_config()
    plan = g.generation_plan(cfg, prompts(), runtime)
    client = GenerationDouble(plan, client_settings(runtime), corrupt=corrupt)
    with pytest.raises(ToolError):
        await g.generate(tmp_path, cfg, plan, runtime, lambda _: client)
    assert client.closed
    report = json.loads(
        (tmp_path / cfg.output_directory / "run-manifest.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "failed" and report["images"] == []
    assert not list((tmp_path / cfg.output_directory).glob("*.png"))


@pytest.mark.asyncio
async def test_model_not_loaded_on_disabled_mode_and_failure_stops(tmp_path: Path) -> None:
    runtime = resolved(tmp_path, mode="disabled")
    cfg = small_config()
    # The registry refuses a disabled generator already at plan time, never rerouting it.
    with pytest.raises(ToolError, match="generator_disabled"):
        g.generation_plan(cfg, prompts(2), runtime)
    with pytest.raises(ToolError, match="generator_disabled"):
        await g.generate(tmp_path, cfg, [], runtime, lambda _: pytest.fail("No client allowed"))
    assert not (tmp_path / cfg.output_directory).exists()
    runtime.settings.generation_pipeline = pipeline_for("qualification")
    plan = g.generation_plan(cfg, prompts(2), runtime)
    client = GenerationDouble(plan, client_settings(runtime), fail=True)
    with pytest.raises(ToolError):
        await g.generate(tmp_path, cfg, plan, runtime, lambda _: client)
    assert client.closed and len(client.calls) == 1


def test_dry_run_plan_prints_without_client_or_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = resolved(tmp_path)
    cfg = config()
    monkeypatch.setattr(g, "load_config", lambda *a: cfg)
    monkeypatch.setattr(g, "configured_prompts", lambda *a: prompts())
    monkeypatch.setattr(g, "load_runtime_settings", lambda *a: runtime)
    monkeypatch.setattr(g.asyncio, "run", lambda *a: pytest.fail("Dry run cannot run a client"))
    import sys

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generator",
            "--project-root",
            str(tmp_path),
            "--config",
            "unused",
            "--prompts",
            "unused",
            "--dry-run",
        ],
    )
    assert g.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["plan"][0]["fields"]["seed"] == 182
    assert report["identity"] == client_settings(runtime).identity
    assert not (tmp_path / cfg.generator.output_directory).exists()


@given(
    st.text().filter(
        lambda text: len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text)
    )
)
def test_generated_manifest_validation_hash_invariant(value: str) -> None:
    from datetime import UTC, datetime

    from image_correction.image_generation import normalize_generation

    settings = pipeline_for("qualification").generators["qwen-image-2.1"].client
    request = normalize_generation({"prompt": "A dog"}, settings.request)
    baseline = {
        "schema_version": "r3-e2e-generated-v1",
        "prompt_id": "e2e-0",
        "seed": request.seed,
        "identity": settings.identity,
        "request": request,
        "request_policy_digest": request.policy_sha256,
        "profile_sha256": "0" * 64,
        "sha256": "0" * 64,
        "file": f"e2e-0-{request.seed}.png",
        "size_bytes": 1,
        "qualified": False,
        "quality_acceptance": "not_evaluated",
        "retrieval_time": datetime.now(UTC).isoformat(),
    }
    assert g.GeneratedImageManifest.model_validate(baseline)
    with pytest.raises(ValueError):
        g.GeneratedImageManifest.model_validate({**baseline, "sha256": value})


def test_non_dry_run_requires_network_and_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    runtime = resolved(tmp_path)
    cfg = config()
    raw = cfg.model_dump()
    raw["collector"]["network_enabled"] = False
    from scripts.r3_e2e.tool_config import EvaluationConfig

    monkeypatch.setattr(g, "load_config", lambda *a: EvaluationConfig.model_validate(raw))
    monkeypatch.setattr(g, "configured_prompts", lambda *a: prompts())
    monkeypatch.setattr(g, "load_runtime_settings", lambda *a: runtime)
    monkeypatch.setattr(g.asyncio, "run", lambda *a: pytest.fail("No client before opt-in"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generator",
            "--project-root",
            str(tmp_path),
            "--config",
            "unused",
            "--prompts",
            "unused",
            "--confirm-live",
        ],
    )
    assert g.main() == 2
    assert not (tmp_path / cfg.generator.output_directory).exists()
    capsys.readouterr()
    raw["collector"]["network_enabled"] = True
    monkeypatch.setattr(sys, "argv", sys.argv[:-1])
    assert g.main() == 2
    assert not (tmp_path / cfg.generator.output_directory).exists()


def test_absent_pipeline_block_is_refused(tmp_path: Path) -> None:
    runtime = resolved(tmp_path)
    runtime.settings.generation_pipeline = None
    with pytest.raises(ToolError, match="generation_not_configured"):
        g.generation_plan(small_config(), prompts(), runtime)
    with pytest.raises(ToolError, match="generation_not_configured"):
        g.selected_generator(runtime)


def test_plan_uses_the_registry_default_generator_and_product_n(tmp_path: Path) -> None:
    runtime = resolved(tmp_path)
    plan = g.generation_plan(small_config(), prompts(), runtime)
    assert all(item["fields"]["n"] == 1 for item in plan)
    # A different registry default (disabled slot) is refused, never rerouted to another one.
    pipeline = runtime.settings.generation_pipeline
    reserved = pipeline.generators["qwen-image-2.1"].model_copy(update={"client": None})
    runtime.settings.generation_pipeline = pipeline.model_copy(
        update={"generators": {"qwen-image-2.1": reserved}}
    )
    with pytest.raises(ToolError, match="generator_disabled"):
        g.generation_plan(small_config(), prompts(), runtime)
