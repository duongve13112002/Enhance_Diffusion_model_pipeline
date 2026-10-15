"""Backend-neutral evaluation generation through the production Images Generations client."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

from PIL import Image
from pydantic import Field, StrictBool, StrictInt, StrictStr, model_validator

from image_correction.config import load_runtime_settings
from image_correction.image_generation import (
    GenerationError,
    GenerationRequest,
    normalize_generation,
)
from image_correction.image_generation_client import (
    AsyncImageGenerationClient,
    GenerationClientSettings,
)

if TYPE_CHECKING or __package__:
    from .collect_references import atomic_json
    from .tool_config import (
        PRIVATE_AREA,
        GeneratorConfig,
        StrictModel,
        ToolError,
        configured_prompts,
        hard_case_selection,
        load_config,
        project_path,
    )
else:
    from collect_references import atomic_json
    from tool_config import (
        PRIVATE_AREA,
        GeneratorConfig,
        StrictModel,
        ToolError,
        configured_prompts,
        hard_case_selection,
        load_config,
        project_path,
    )


class GeneratedImageManifest(StrictModel):
    schema_version: Literal["r3-e2e-generated-v1"]
    prompt_id: StrictStr = Field(pattern=r"^[A-Za-z0-9_-]+$")
    seed: StrictInt = Field(ge=0)
    identity: dict[StrictStr, StrictStr]
    request: GenerationRequest
    request_policy_digest: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    profile_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    file: StrictStr
    size_bytes: StrictInt = Field(gt=0)
    qualified: StrictBool
    quality_acceptance: Literal["not_evaluated"]
    retrieval_time: StrictStr

    @model_validator(mode="after")
    def binding(self) -> Self:
        if (
            set(self.identity) != {"provider_id", "model", "model_revision", "runtime_revision"}
            or any(not v.strip() for v in self.identity.values())
            or self.seed != self.request.seed
            or self.request_policy_digest != self.request.policy_sha256
            or datetime.fromisoformat(self.retrieval_time).tzinfo is None
        ):
            raise ToolError("invalid_generation_manifest")
        if (
            Path(self.file).name != self.file
            or self.file != f"{self.prompt_id}-{self.seed}.{self.request.output_format}"
        ):
            raise ToolError("invalid_generation_file")
        return self


def selected_generator(resolved: Any) -> tuple[Any, GenerationClientSettings]:
    """The profile's default registered generator; absent, unknown or disabled is refused."""
    pipeline = resolved.settings.generation_pipeline
    if pipeline is None:
        raise ToolError("generation_not_configured")
    try:
        _, generator = pipeline.select_generator()
    except GenerationError as error:
        raise ToolError(error.code) from error
    settings = generator.client
    if settings is None:
        raise ToolError("generation_not_configured")
    return pipeline, settings


def generation_plan(
    config: GeneratorConfig, prompts: list[dict[str, Any]], resolved: Any
) -> list[dict[str, Any]]:
    pipeline, settings = selected_generator(resolved)
    # Device/model residency is owned by the configured service, never this HTTP client.
    listeners = [resolved.settings.editor.local, *resolved.settings.editor.local_services.values()]
    local = next(
        (item for item in listeners if item is not None and item.base_url == settings.base_url),
        None,
    )
    if local is None or local.deployment_mode != "managed_local" or local.device != config.device:
        raise ToolError("local_device_binding_mismatch")
    if config.device == "cuda" and (
        local.gpu_sharing is None or len(local.gpu_ids) != 1 or local.max_gpu_workers != 1
    ):
        raise ToolError("single_model_gpu_lease_required")
    plan = []
    for row in prompts:
        for seed in config.seeds:
            fields = {
                "seed": seed,
                "size": f"{config.width}x{config.height}",
                "num_inference_steps": config.steps,
                "true_cfg_scale": config.guidance,
                # One image per prompt and seed: the run binds exactly one image per receipt.
                "n": pipeline.resolve_count(1),
            }
            request = normalize_generation({"prompt": row["prompt"], **fields}, settings.request)
            plan.append(
                {
                    "prompt_id": row["id"],
                    "prompt": row["prompt"],
                    "fields": fields,
                    "request": request.model_dump(mode="json"),
                }
            )
    return plan


async def generate(
    root: Path,
    config: GeneratorConfig,
    plan: list[dict[str, Any]],
    resolved: Any,
    client_factory: Any = AsyncImageGenerationClient.from_resolved,
) -> dict[str, Any]:
    _, settings = selected_generator(resolved)
    output = project_path(root, config.output_directory, area=PRIVATE_AREA / "generated")
    profile = project_path(root, config.model_profile, area=Path("configs"))
    profile_sha = hashlib.sha256(profile.read_bytes()).hexdigest()
    # Exclusive run directory prevents accidental overwrite/resume of another run.
    output.mkdir(parents=True, exist_ok=False)
    report: dict[str, Any] = {
        "schema_version": "r3-e2e-generation-run-v1",
        "status": "running",
        "images": [],
        "quality_acceptance": "not_evaluated",
        "selection": [
            {
                "prompt_id": item["prompt_id"],
                "hard_case": item.get("hard_case"),
                "prompt_set": item.get("prompt_set"),
            }
            for item in plan
        ],
    }
    try:
        async with client_factory(resolved) as client:
            for item in plan:
                result = await client.generate(item["prompt"], **item["fields"])
                request = GenerationRequest.model_validate(result["request"])
                expected = GenerationRequest.model_validate(item["request"])
                if (
                    request.model_dump(exclude={"request_id"})
                    != expected.model_dump(exclude={"request_id"})
                    or result["identity"] != settings.identity
                ):
                    raise ToolError("generation_receipt_mismatch")
                images = result["images"]
                if len(images) != 1 or not isinstance(images[0], bytes):
                    raise ToolError("generation_image_count_mismatch")
                data = images[0]
                digest = hashlib.sha256(data).hexdigest()
                if result["image_sha256s"] != (digest,) or len(data) > settings.max_candidate_bytes:
                    raise ToolError("generation_hash_mismatch")
                with Image.open(io.BytesIO(data)) as image:
                    if image.size != request.dimensions or getattr(image, "n_frames", 1) != 1:
                        raise ToolError("generation_geometry_mismatch")
                    image.verify()
                filename = f"{item['prompt_id']}-{request.seed}.{request.output_format}"
                manifest = GeneratedImageManifest(
                    schema_version="r3-e2e-generated-v1",
                    prompt_id=item["prompt_id"],
                    seed=request.seed,
                    identity=result["identity"],
                    request=request,
                    request_policy_digest=request.policy_sha256,
                    profile_sha256=profile_sha,
                    sha256=digest,
                    file=filename,
                    size_bytes=len(data),
                    qualified=result["qualified"],
                    quality_acceptance="not_evaluated",
                    retrieval_time=datetime.now(UTC).isoformat(),
                )
                with project_path(root, output / filename).open("xb") as handle:
                    handle.write(data)
                atomic_json(root, output / (filename + ".json"), manifest.model_dump(mode="json"))
                report["images"].append(manifest.model_dump(mode="json"))
                atomic_json(root, output / "run-manifest.json", report)
        report["status"] = "complete"
    except BaseException:
        report["status"] = "failed"
        raise
    finally:
        atomic_json(root, output / "run-manifest.json", report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--prompts", help="Optional configured prompt path assertion.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--confirm-live", action="store_true")
    args = parser.parse_args()
    try:
        root = Path(args.project_root).absolute()
        evaluation = load_config(root, args.config)
        config = evaluation.generator
        prompts = configured_prompts(root, evaluation.prompt_set, args.prompts)
        resolved = load_runtime_settings(config.model_profile, root)
        plan = generation_plan(config, prompts, resolved)
        hard = hard_case_selection(
            evaluation.hard_cases, prompts, {}, evaluation.review.sample_seed
        )
        for item in plan:
            item["hard_case"] = hard["prompts"].get(item["prompt_id"])
            item["prompt_set"] = evaluation.prompt_set.model_dump()
        _, settings = selected_generator(resolved)
        if args.dry_run:
            print(
                json.dumps(
                    {
                        "identity": settings.identity,
                        "service_mode": settings.request.mode,
                        "device": config.device,
                        "plan": plan,
                    },
                    indent=2,
                )
            )
            return 0
        if not evaluation.collector.network_enabled:
            raise ToolError("network_disabled")
        if not args.confirm_live:
            raise ToolError("confirm_live_required")
        asyncio.run(generate(root, config, plan, resolved))
        return 0
    except (ValueError, OSError, KeyError) as error:
        print(f"generator refused: {type(error).__name__}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
