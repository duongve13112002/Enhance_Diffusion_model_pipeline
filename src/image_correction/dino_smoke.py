"""Explicit GPU smoke for selected variants; never invoked by default CPU tests."""

from __future__ import annotations

import argparse
import asyncio
import base64
import importlib.metadata
import json
import platform
import subprocess
from pathlib import Path
from typing import Any

from image_correction.safe_artifact_io import read_at_most
from image_correction.wait_limits import bounded_wait

from .dino_artifacts import DinoError, read_metadata
from .dino_environment import dino_environment
from .dino_identity import approved_dino_identity
from .dino_service import DinoService
from .dino_settings import DinoSettings, load_dino_service_settings, require_dino_service_settings
from .embedding_inputs import EmbeddingImageLimits, decode_embedding_images, parse_image_data_uri
from .paths import ProjectPaths


async def smoke_variant(settings: DinoSettings, root: Path, inputs: list[str]) -> dict[str, Any]:
    if settings.device_ids == ("cpu",):
        raise DinoError("gpu_smoke_requires_cuda")
    limits = EmbeddingImageLimits(
        settings.max_images_per_request,
        settings.max_image_bytes,
        settings.max_image_pixels,
        frozenset(settings.allowed_image_media_types),
    )
    encoded = tuple(parse_image_data_uri(value, limits) for value in inputs)
    images = decode_embedding_images(encoded, limits)
    service = DinoService(settings, root)
    try:
        started = asyncio.get_running_loop().time()
        # Independent requests exercise admission and dynamic batching.
        features = await asyncio.gather(*(service.embed((image,)) for image in images))
        latency = asyncio.get_running_loop().time() - started
        snapshot = service.snapshot()
        result = {
            "family": settings.family,
            "variant": settings.model_variant,
            "identity_sha256": service.identity_sha256,
            "settings": settings.model_dump(mode="json"),
            "inputs_sha256": [image.sha256 for image in images],
            "latency_seconds": latency,
            "scheduler": snapshot,
            "pooled": [batch[0].pooled.tolist() for batch in features],
            "patch_shapes": [list(batch[0].patches.shape) for batch in features],
        }
    finally:
        await service.close()
    result["after_close"] = service.snapshot()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Explicit DINO GPU smoke; no quality evaluation")
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument(
        "--variants",
        nargs="+",
        required=True,
        choices=[
            "dinov2/small",
            "dinov2/base",
            "dinov2/large",
            "dinov2/giant",
            "dinov3/vits16",
            "dinov3/vits16plus",
            "dinov3/vitb16",
            "dinov3/vitl16",
        ],
    )
    parser.add_argument("--images", nargs="+", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    resolved = load_dino_service_settings(args.config, args.project_root)
    settings = require_dino_service_settings(resolved)
    paths = ProjectPaths(Path(args.project_root))
    with dino_environment(settings, paths.root):
        return run_smoke(settings, paths, args)


def run_smoke(settings: DinoSettings, paths: ProjectPaths, args: argparse.Namespace) -> int:
    output = paths.resolve(args.output, approved_directories={"runs"})
    if output.exists():
        raise DinoError("output_exists")
    image_paths = [
        paths.resolve(path, approved_directories={"runs"}, require_exists=True)
        for path in args.images
    ]
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    inputs = []
    for path in image_paths:
        with path.open("rb") as handle:
            raw = read_at_most(handle, settings.max_image_bytes + 1)
        if len(raw) > settings.max_image_bytes or path.suffix.lower() not in media:
            raise DinoError("image_too_large")
        inputs.append(
            "data:"
            + media[path.suffix.lower()]
            + ";base64,"
            + base64.b64encode(raw).decode("ascii")
        )
    catalog = json.loads(
        read_metadata(
            paths.resolve(
                "configs/artifacts/dino-service-catalog.json",
                approved_directories={"configs"},
                require_exists=True,
            )
        )
    )
    import torch

    if not torch.cuda.is_available():
        raise DinoError("device_unavailable")
    # This command runs only in the separately authorized live script. No shell.
    driver = subprocess.run(
        ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
        capture_output=True,
        timeout=bounded_wait(settings.resource_probe_timeout_seconds),
        check=True,
    ).stdout
    if len(driver) > 65_536:
        raise DinoError("resource_unavailable")
    output.parent.mkdir(parents=True, exist_ok=True)
    environment = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "packages": {
            name: importlib.metadata.version(name)
            for name in ("torch", "transformers", "torchvision", "numpy", "Pillow")
        },
        "cuda_runtime": torch.version.cuda,
        "driver_versions": driver.decode("ascii").splitlines(),
        "devices": [
            {
                "id": device,
                "name": torch.cuda.get_device_name(device),
                "capability": torch.cuda.get_device_capability(device),
            }
            for device in settings.device_ids
        ],
    }
    # Write each result immediately; an unavailable larger model never erases earlier evidence.
    report: dict[str, Any] = {
        "schema": "dino-gpu-smoke-v1",
        "class": "GPU live",
        "environment": environment,
        "variants": [],
        "quality_evaluation": "not_run",
    }
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        for selection in args.variants:
            family, variant = selection.split("/")
            identity = approved_dino_identity(family, variant)
            record = catalog["models"][selection]
            candidate = DinoSettings.model_validate(
                {
                    **settings.model_dump(),
                    "family": family,
                    "model_variant": variant,
                    "model": identity.repository,
                    "revision": identity.revision,
                    "dimensions": identity.dimensions,
                    "manifest_sha256": identity.manifest_sha256,
                    "snapshot_path": record["manifest"]["destination"],
                }
            )
            try:
                result = asyncio.run(smoke_variant(candidate, paths.root, inputs))
            except Exception as error:
                report["variants"].append(
                    {
                        "family": family,
                        "variant": variant,
                        "status": "refused",
                        "code": error.code if isinstance(error, DinoError) else "smoke_failed",
                    }
                )
                handle.seek(0)
                json.dump(report, handle, allow_nan=False, indent=2)
                handle.truncate()
                handle.flush()
                raise DinoError("smoke_failed") from None
            report["variants"].append({"status": "passed", **result})
            handle.seek(0)
            json.dump(report, handle, allow_nan=False, indent=2)
            handle.truncate()
            handle.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
