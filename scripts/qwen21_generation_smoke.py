"""Operator-run generation HTTP smoke; transport evidence never implies quality acceptance.

No service/model is started here. Repeat --config for individually configured runtimes.
Profiles must explicitly select qualification/qualified mode and verified field aliases;
--generator names one registered generator (the profile default when omitted).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import platform
import sys
from pathlib import Path
from typing import Any

from image_correction.config import load_runtime_settings
from image_correction.gpu_preflight import RunBinding, add_preflight_argument, enforce_preflight
from image_correction.image_generation import GenerationError
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.paths import resolve_project_path


def _package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "unrecorded"


async def run(args: argparse.Namespace) -> int:
    import image_correction

    root = Path(args.project_root).resolve(strict=True)
    if not Path(image_correction.__file__).resolve().is_relative_to(root / "src"):
        raise ValueError("smoke import origin differs from selected project")
    if type(args.count) is not int or args.count < 1:
        raise ValueError("smoke count must be a positive integer")
    # Step 1 of every GPU run (decision 337(2)): before any client call or output.
    refused = enforce_preflight(
        root,
        args.preflight_profile,
        RunBinding("qwen21_generation_smoke", tuple(args.config), (args.output,)),
    )
    if refused is not None:
        return refused
    output = resolve_project_path(
        root, args.output, approved_directories={"runs"}, require_exists=False
    )
    output.mkdir(parents=True, exist_ok=False)
    metadata: dict[str, Any] = {
        "evidence_class": "HTTP smoke; quality not evaluated",
        "platform": platform.platform(),
        "python": sys.version,
        "client_versions": {
            name: _package_version(name)
            for name in ("openai", "pydantic", "httpx", "httpx2", "Pillow")
        },
        "server_environment": (
            "not observed; supply server hardware/runtime records during qualification"
        ),
        "runs": [],
    }
    status = 0
    try:
        for index, config_path in enumerate(args.config):
            resolved = load_runtime_settings(config_path, root)
            pipeline = resolved.settings.generation_pipeline
            if pipeline is None:
                raise GenerationError("generation_not_configured", 503)
            # Unknown or disabled generator ids are refused, never rerouted.
            generator_id, generator = pipeline.select_generator(args.generator)
            config = generator.client
            assert config is not None
            entry: dict[str, Any] = {
                "generator_id": generator_id,
                "runtime": config.runtime,
                "identity": config.identity,
                "results": [],
            }
            metadata["runs"].append(entry)
            async with AsyncImageGenerationClient.from_resolved(
                resolved, generator_id=generator_id
            ) as client:
                for sample in range(args.count):
                    # Inference values/bounds come from the profile or explicit CLI prompt.
                    result = await client.generate(
                        args.prompt,
                        enhanced_prompt=args.enhanced_prompt,
                        seed=config.request.seed + sample * config.request.n,
                    )
                    for image_index, data in enumerate(result.pop("images")):
                        name = f"runtime-{index}-sample-{sample}-image-{image_index}"
                        path = output / f"{name}.{config.request.output_format}"
                        with path.open("xb") as handle:
                            handle.write(data)
                    entry["results"].append(result)
    except BaseException as error:
        metadata["failure_code"] = (
            error.code if isinstance(error, GenerationError) else "smoke_failed"
        )
        status = 1
        if not isinstance(error, Exception):
            raise
    finally:
        with (output / "environment-and-results.json").open("x", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2)
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", action="append", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--enhanced-prompt")
    parser.add_argument(
        "--generator",
        help="registered generator id (default: generation_pipeline.default_generator)",
    )
    parser.add_argument("--count", type=int, required=True)
    add_preflight_argument(parser)
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
