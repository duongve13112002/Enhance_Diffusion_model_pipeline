"""Ready probe of the knowledge service for the test UI launcher (R-267, decision 1087).

The knowledge service reports healthy before its first catalogue build ends, a failed build is
silent and a job asks each pool once, so a job started too early runs without the route. This
asks the runtime profile's ``concept-pool-v1`` client for one text until the answer is ``ok``.
Only a missing catalogue or a slow first answer is waited for; every other answer stops at once.

Every value is a required argument (the launch profile states them). Exit codes: 0 ready, 2
refused or timed out (one JSON line with a fixed code), 3 unexpected error. The text and the key
are never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import secrets
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Final

from image_correction.concept_pool_client import ConceptPoolClientError
from image_correction.concept_pool_contracts import (
    CONCEPT_POOL_CONTRACT_VERSION,
    ConceptPoolRequest,
)
from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.paths import ProjectPathError, ProjectPaths

# Protocol-bound failure codes of the pool: no usable catalogue yet, a slow answer of the service,
# and a slow answer as the client sees it. Nothing else can become ready by waiting.
_WAITED_FAILURES: Final = ("catalogue_unusable", "retrieval_timeout", "knowledge_timeout")


class ProbeError(RuntimeError):
    """A refusal with a fixed ``code``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def wait_ready(
    client_factory: Callable[[], Any],
    request: ConceptPoolRequest,
    *,
    wait_seconds: float,
    poll_seconds: float,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> tuple[float, int]:
    """Ask until the pool answers ``ok``: the seconds waited and the requests made."""

    started = clock()
    polls = 0
    while True:
        polls += 1
        try:
            answer = await client_factory().pool(request)
            status, failure = answer.status, answer.failure
        except ConceptPoolClientError as error:
            status, failure = "failed", error.code
        waited = clock() - started
        if status == "ok":
            return waited, polls
        if failure not in _WAITED_FAILURES:
            raise ProbeError(f"concept_pool_{failure}")
        remaining = wait_seconds - waited
        if remaining <= 0:
            raise ProbeError("probe_timeout")
        print(json.dumps({"waiting": failure, "waited_seconds": round(waited, 1)}), flush=True)
        await sleep(min(poll_seconds, remaining))


def _seconds(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("a positive number of seconds is required")
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True, help="runtime profile under configs/")
    parser.add_argument("--text", required=True, help="one text to ask the pool for")
    parser.add_argument("--wait-seconds", type=_seconds, required=True)
    parser.add_argument("--poll-seconds", type=_seconds, required=True)
    return parser


def client_factory(root: Path, config: Path) -> Callable[[], Any]:
    """The pool client factory of one runtime profile (the key is read only by a built client)."""

    from image_correction.generation_pipeline_runtime import concept_pool_client_factory

    try:
        paths = ProjectPaths(root)
        resolved = paths.resolve(config, approved_directories={"configs"}, require_exists=True)
        return concept_pool_client_factory(load_runtime_settings(resolved, paths.root))
    except (ConfigurationError, ProjectPathError, ValueError):
        # ValueError: a profile without the knowledge client of the concept route.
        raise ProbeError("runtime_profile_invalid") from None


def run(
    argv: Sequence[str],
    factory_for: Callable[[Path, Path], Callable[[], Any]] = client_factory,
) -> int:
    args = _parser().parse_args(list(argv))
    try:
        try:
            request = ConceptPoolRequest(
                contract_version=CONCEPT_POOL_CONTRACT_VERSION,
                job_id=f"warmup-{secrets.token_hex(8)}",
                text=args.text,
            )
        except ValueError:
            raise ProbeError("probe_text_invalid") from None
        factory = factory_for(args.project_root.resolve(strict=True), args.config)
        waited, polls = asyncio.run(
            wait_ready(
                factory,
                request,
                wait_seconds=args.wait_seconds,
                poll_seconds=args.poll_seconds,
            )
        )
    except ProbeError as error:
        print(json.dumps({"error": error.code}))
        return 2
    print(json.dumps({"ready": True, "waited_seconds": round(waited, 1), "polls": polls}))
    return 0


def main() -> int:
    try:
        return run(sys.argv[1:])
    except Exception as error:
        print(json.dumps({"error": "unexpected", "type": type(error).__name__}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
