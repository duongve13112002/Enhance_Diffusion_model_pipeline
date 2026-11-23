"""Operator-run live batch measurement of one generator endpoint (R3-FIX-282, decision 282a).

Calls the qualified endpoint of one registered generator with n = 1, 2, ... up to the
client's per-call ``request.max_n`` (or a lower ``--max-n``), one call at a time, and stops at
the first failure. With ``--parallel`` above 1 it then sends that many concurrent calls at
the largest passing n to show whether the endpoint overlaps them. The JSON record holds the
profile digest, generator identity and runtime, the effective request of every call, per-call
seconds, image hashes (no image bytes) and the exact failure code. The operator copies the
record digest into ``generators.<id>.batch.measurement_sha256`` and the record's
``measured_binding_sha256`` (the generator's runtime, endpoint, identity and request, which the
profile check recomputes) with ``status: measured``, ``seconds_per_call`` and
``parallel_calls``; nothing here edits a profile. An existing output file is refused before
any call.

No service or model is started here; peak VRAM is not observable over the protocol and is
recorded as ``not_reported``. Exit 1 on a setup failure or when no call passes.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import platform
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from image_correction.config import load_runtime_settings
from image_correction.generation_registry import GeneratorSettings, batch_measurement_binding
from image_correction.gpu_preflight import RunBinding, add_preflight_argument, enforce_preflight
from image_correction.image_generation import GenerationError
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.paths import resolve_project_path
from image_correction.reviewed_authorizations import runtime_config_sha256

# Protocol-bound: the record schema written by this script.
RECORD_SCHEMA = "generation_batch_measurement_v1"

Generate = Callable[..., Awaitable[dict[str, Any]]]


def _call_record(n: int, seed: int, seconds: float, result: dict[str, Any]) -> dict[str, Any]:
    return {
        "n": n,
        "seed": seed,
        "seconds": seconds,
        "request": result["request"],
        "image_sha256s": list(result["image_sha256s"]),
        "qualified": result["qualified"],
    }


def seeds_needed(max_n: int, parallel: int) -> int:
    """Distinct seeds of a full sweep (1 + ... + max_n) plus the concurrent probe."""

    return max_n * (max_n + 1) // 2 + (parallel * max_n if parallel > 1 else 0)


async def _timed(generate: Generate, prompt: str, n: int, seed: int) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        result = await generate(prompt, n=n, seed=seed)
    except GenerationError as error:
        return {
            "n": n,
            "seed": seed,
            "seconds": time.perf_counter() - started,
            "failure_code": error.code,
        }
    return _call_record(n, seed, time.perf_counter() - started, result)


async def measure(
    generate: Generate, *, prompt: str, max_n: int, base_seed: int, parallel: int
) -> dict[str, Any]:
    """The sequential n sweep, then the concurrent probe at the largest passing n.

    Seeds never repeat: every call takes the next ``n`` seeds after the previous call.
    """

    if max_n < 1 or parallel < 1:
        raise ValueError("max_n and parallel must be positive")
    seed = base_seed
    sweep: list[dict[str, Any]] = []
    largest = 0
    for n in range(1, max_n + 1):
        record = await _timed(generate, prompt, n, seed)
        seed += n
        sweep.append(record)
        if "failure_code" in record:
            break
        largest = n
    concurrent: dict[str, Any] | None = None
    if parallel > 1 and largest:
        seeds = [seed + index * largest for index in range(parallel)]
        started = time.perf_counter()
        calls = await asyncio.gather(*(_timed(generate, prompt, largest, item) for item in seeds))
        concurrent = {
            "calls": parallel,
            "n": largest,
            "wall_seconds": time.perf_counter() - started,
            "results": list(calls),
            "all_passed": all("failure_code" not in item for item in calls),
        }
    passing = [item for item in sweep if item["n"] == largest and "failure_code" not in item]
    return {
        "sweep": sweep,
        "largest_passing_n": largest,
        "seconds_per_call_at_largest_n": passing[0]["seconds"] if passing else None,
        "concurrent": concurrent,
    }


async def run(args: argparse.Namespace) -> int:
    import image_correction

    root = Path(args.project_root).resolve(strict=True)
    if not Path(image_correction.__file__).resolve().is_relative_to(root / "src"):
        raise ValueError("measurement import origin differs from the selected project")
    # Step 1 of every GPU run (decision 337(2)): before any client call or output.
    refused = enforce_preflight(
        root,
        args.preflight_profile,
        RunBinding("generation_batch_measure", (args.config,), (args.output,)),
    )
    if refused is not None:
        return refused
    output = resolve_project_path(
        root, args.output, approved_directories={"runs"}, require_exists=False
    )
    resolved = load_runtime_settings(args.config, root)
    pipeline = resolved.settings.generation_pipeline
    if pipeline is None:
        raise GenerationError("generation_not_configured", 503)
    # Unknown or disabled generator ids are refused, never rerouted.
    generator_id, generator = pipeline.select_generator(args.generator)
    # A hosted generator has no batch to measure and every call would be paid.
    config = generator.client if isinstance(generator, GeneratorSettings) else None
    if config is None:
        raise GenerationError("generator_kind_mismatch", 400)
    limit = config.request.max_n
    max_n = limit if args.max_n is None else args.max_n
    if not 1 <= max_n <= limit:
        raise ValueError(f"--max-n must be 1..{limit} (client request.max_n)")
    if not 1 <= args.parallel <= config.max_concurrent_requests:
        raise ValueError(
            f"--parallel must be 1..{config.max_concurrent_requests} "
            "(client max_concurrent_requests)"
        )
    if config.request.seed + seeds_needed(max_n, args.parallel) - 1 > config.request.max_seed:
        raise ValueError("the measurement seeds would exceed request.max_seed")
    record: dict[str, Any] = {
        "schema": RECORD_SCHEMA,
        "evidence_class": "live batch measurement; quality not evaluated",
        "profile": args.config,
        "runtime_config_sha256": runtime_config_sha256(resolved),
        "generator_id": generator_id,
        "runtime": config.runtime,
        "identity": dict(config.identity),
        "measured_binding_sha256": batch_measurement_binding(config),
        "request_max_n": limit,
        "max_concurrent_requests": config.max_concurrent_requests,
        "peak_vram": "not_reported",
        "platform": platform.platform(),
        "python": sys.version,
    }
    status = 1
    output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the record before any call (review P3-i): an existing file is refused here,
    # so it can neither waste the calls nor replace their exception in ``finally``.
    with output.open("xb") as handle:
        try:
            # The plain transport: prompt enhancement would add VLM time to every call.
            async with AsyncImageGenerationClient.from_resolved(
                resolved, generator_id=generator_id, with_enhancer=False
            ) as client:
                record["result"] = await measure(
                    client.generate,
                    prompt=args.prompt,
                    max_n=max_n,
                    base_seed=config.request.seed,
                    parallel=args.parallel,
                )
            status = 0 if record["result"]["largest_passing_n"] else 1
        except GenerationError as error:
            record["failure_code"] = error.code
        finally:
            body = json.dumps(record, indent=2, sort_keys=True).encode("utf-8")
            handle.write(body)
            print(f"record {output} sha256 {hashlib.sha256(body).hexdigest()}")
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument(
        "--generator",
        help="registered generator id (default: generation_pipeline.default_generator)",
    )
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--output", required=True, help="new JSON record path under runs/")
    parser.add_argument("--max-n", type=int, help="largest n to try (default: request.max_n)")
    parser.add_argument("--parallel", type=int, required=True, help="concurrent calls to probe")
    add_preflight_argument(parser)
    args = parser.parse_args()
    if args.parallel < 1:
        parser.error("--parallel must be positive")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
