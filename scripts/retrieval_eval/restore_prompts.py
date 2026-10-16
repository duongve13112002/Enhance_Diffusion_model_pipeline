"""``restore-prompts``: diacritics restoration of one query-set side (lever (c)).

Each selected prompt goes through the pinned restorer once (``diacritics_restoration``
rules: only an unaccented prompt is eligible, over-limit input is refused, the restored
text is kept only under fold integrity). The run writes ``restorations/<run-id>/``: one
row per selected query, bound to its text by sha256, plus a report with the restorer
identity, the manifest digest, per-prompt latency and peak VRAM.

``embed`` and ``evaluate-windows`` read a restorations run with ``--restorations``: the
restored text of a ``restored`` row is planned into windows like a prompt, and those
windows only add candidates (``restored_top``); they never change a plain ranking.

The run loads the in-process backend once under the host GPU lease, restores the prompts
one call each in chunks with a cool-down between them, and unloads in every case.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import platform
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from image_correction.concept_pool_stack import RestorerTimeoutError, restore_prompt

from .evaluate_concept_retrieval import (
    PER_QUERY_NAME,
    REPORT_NAME,
    EvaluationError,
    _file_sha256,
    _load_base,
    _load_split,
    _per_query_text,
    _write_report,
)
from .metrics import latency_summary
from .store import inside, load_queries, parse_jsonl, resolve_root, sha256_bytes, store_root

if TYPE_CHECKING:
    from image_correction.diacritics_restoration import RestorerIdentity

# Protocol-bound: the lease label this run writes into the host lease markers, the side
# choices, and the statuses whose call ran the model (the others are decided before it).
RESTORER_LEASE_LABEL = "restorer"
SIDE_CHOICES = ("fit", "confirm", "all")
GENERATED_STATUSES = frozenset({"incomplete", "integrity_failed", "unchanged", "restored"})


def restorations_dir(root: Path, run_id: str) -> Path:
    return inside(root, store_root(root) / "restorations" / run_id, base=store_root(root))


def load_restorations(
    root: Path,
    run_id: str,
    base_sha: str,
    query_sha: str,
    texts: Mapping[str, str],
    *,
    restorer: RestorerIdentity,
) -> tuple[dict[str, Any], str, dict[str, dict[str, Any]]]:
    """A restorations run bound to this base and query set; rows by query id.

    The run must come from the pinned restorer (model, revision and artifact manifest
    digest; pre-mortem R10) with exactly the consumer's ``restorer`` identity (dtype, TF32,
    token limits and beams too: they change the text), its saved rows must be the ones the
    run wrote (``per_query_sha256``), and every row must name a query of the set, with the
    sha256 of its current text, so a restored text can never be paired with another prompt.
    """

    from image_correction.diacritics_restoration import (
        RESTORER_MANIFEST_SHA256,
        RESTORER_MODEL,
        RESTORER_REVISION,
    )

    run_dir = restorations_dir(root, run_id)
    report_bytes = (run_dir / REPORT_NAME).read_bytes()
    report = json.loads(report_bytes)
    if not isinstance(report, dict) or report.get("kind") != "restorations":
        raise EvaluationError(f"run {run_id} is not a restorations run")
    inputs = report["inputs"]
    identity = inputs.get("restorer_identity")
    if (
        not isinstance(identity, dict)
        or identity != restorer.model_dump(mode="json")
        or identity.get("model") != RESTORER_MODEL
        or identity.get("revision") != RESTORER_REVISION
        or inputs.get("manifest_sha256") != RESTORER_MANIFEST_SHA256
    ):
        raise EvaluationError(f"restorations run {run_id} comes from another restorer")
    if inputs["base_sha256"] != base_sha or inputs["queries_sha256"] != query_sha:
        raise EvaluationError("the restorations run was made for another base or query set")
    rows_bytes = (run_dir / PER_QUERY_NAME).read_bytes()
    if inputs.get("per_query_sha256") != sha256_bytes(rows_bytes):
        raise EvaluationError(f"restorations run {run_id} rows changed after the run")
    rows: dict[str, dict[str, Any]] = {}
    for row in parse_jsonl(rows_bytes, str(run_dir / PER_QUERY_NAME)):
        query_id = row["query_id"]
        if query_id in rows:
            raise EvaluationError(f"restorations run {run_id} has query {query_id} twice")
        text = texts.get(query_id)
        if text is None or sha256_bytes(text.encode("utf-8")) != row["text_sha256"]:
            raise EvaluationError(f"restoration {query_id} is not bound to the query text")
        if (row["status"] == "restored") != isinstance(row["restored_text"], str):
            raise EvaluationError(f"restoration {query_id} has an inconsistent status")
        rows[query_id] = row
    return report, sha256_bytes(report_bytes), rows


async def _restore(
    backend: Any,
    work: Sequence[tuple[str, str, str | None]],
    chunk_size: int,
    cool_down_seconds: float,
    request_timeout: float,
    sleep: Callable[[float], Awaitable[None]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for offset in range(0, len(work), chunk_size):
        if offset:
            await sleep(cool_down_seconds)
        for query_id, text, side in work[offset : offset + chunk_size]:
            started = time.perf_counter()
            try:
                outcome = await restore_prompt(backend, text, timeout=request_timeout)
            except RestorerTimeoutError:
                raise EvaluationError(
                    f"query {query_id} exceeded the restorer request timeout"
                ) from None
            latency = time.perf_counter() - started
            rows.append(
                {
                    "query_id": query_id,
                    "side": side,
                    "text_sha256": sha256_bytes(text.encode("utf-8")),
                    "status": outcome.status,
                    "restored_text": outcome.text,
                    "input_tokens": outcome.input_tokens,
                    "output_tokens": outcome.output_tokens,
                    # Only a call that ran the model has a model latency.
                    "latency_seconds": latency if outcome.status in GENERATED_STATUSES else None,
                }
            )
    return rows


def run(
    arguments: argparse.Namespace,
    *,
    inner_factory: Any | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Restore one side of a query set; ``inner_factory`` replaces the Transformers loader."""

    from image_correction.diacritics_restoration import load_restorer_profile
    from image_correction.gpu_lease import LeasedBackendFactory, gpu_lease_manager_from_settings
    from image_correction.paths import ProjectPaths

    from .rerank_pool import _under_configs

    root = resolve_root(arguments.project_root)
    code_root = resolve_root(arguments.code_root) if arguments.code_root else root
    profile_path = _under_configs(code_root, arguments.restorer_profile)
    settings = load_restorer_profile(code_root, profile_path)
    if len(settings.device_ids) != 1:
        raise EvaluationError("the evaluation runs one restorer worker on exactly one device")
    if settings.device_ids != ("cpu",) and settings.gpu_sharing is None:
        raise EvaluationError("a GPU restorer runs under the host lease")
    report_dir = restorations_dir(root, arguments.run_id)
    if report_dir.exists():
        raise EvaluationError(f"restorations run {arguments.run_id} already exists")
    concepts, base_manifest = _load_base(arguments, root)
    queries, query_manifest = load_queries(root, arguments.queries, concepts)
    split = _load_split(root, arguments.split, base_manifest["sha256"], query_manifest["sha256"])
    sides = split["query_side"]
    work = [
        (query.query_id, query.text, sides[query.query_id])
        for query in queries
        if arguments.side == "all" or sides[query.query_id] == arguments.side
    ]
    if not work:
        raise EvaluationError("no query is selected")

    # The precision baseline must be set before anything imports Torch.
    from image_correction import resources

    resources.initialize_owned_torch_precision((settings.identity.allow_tf32,), "cli")
    if inner_factory is None:
        from image_correction.diacritics_restorer_backend import TransformersRestorerBackendFactory

        inner_factory = TransformersRestorerBackendFactory(root, manifest_root=code_root)
    manager = gpu_lease_manager_from_settings(
        ProjectPaths(root), settings.gpu_sharing, label=RESTORER_LEASE_LABEL
    )
    factory = inner_factory if manager is None else LeasedBackendFactory(inner_factory, manager)
    device_id = settings.device_ids[0]

    async def execute() -> tuple[list[dict[str, Any]], dict[str, Any]]:
        started = time.perf_counter()
        backend = await asyncio.wait_for(
            factory(settings, device_id=device_id), timeout=settings.load_timeout_seconds
        )
        timing: dict[str, Any] = {"load_seconds": time.perf_counter() - started}
        try:
            rows = await _restore(
                backend,
                work,
                arguments.chunk_size,
                arguments.cool_down_seconds,
                settings.request_timeout_seconds,
                sleep,
            )
            timing["peak_vram_reserved_bytes"] = backend.peak_vram_bytes()
        finally:
            closing = time.perf_counter()
            await asyncio.wait_for(backend.aclose(), timeout=settings.close_timeout_seconds)
            timing["unload_seconds"] = time.perf_counter() - closing
        timing["total_seconds"] = time.perf_counter() - started
        return rows, timing

    rows, timing = asyncio.run(execute())
    latencies = [row["latency_seconds"] for row in rows if row["latency_seconds"] is not None]
    report = {
        "kind": "restorations",
        "run_id": arguments.run_id,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "inputs": {
            "restorer_profile": profile_path.relative_to(code_root).as_posix(),
            "restorer_profile_sha256": _file_sha256(profile_path),
            "restorer_identity": settings.identity.model_dump(mode="json"),
            "manifest_sha256": settings.manifest_sha256,
            # The rows decide acceptance through ``restored_text``, so the file is bound.
            "per_query_sha256": sha256_bytes(_per_query_text(rows).encode("utf-8")),
            "base_sha256": base_manifest["sha256"],
            "queries_sha256": query_manifest["sha256"],
            "split_sha256": split["file_sha256"],
        },
        "settings": {
            "side": arguments.side,
            "device_id": device_id,
            "chunk_size": arguments.chunk_size,
            "cool_down_seconds": arguments.cool_down_seconds,
            # In-process backend calls, one prompt at a time: not a service latency.
            "latency_scope": "in_process_per_prompt",
        },
        "run": {
            **timing,
            "queries_selected": len(work),
            "statuses": dict(sorted(Counter(row["status"] for row in rows).items())),
            "model_calls": len(latencies),
            "latency_seconds": latency_summary(latencies),
            # The first call carries the device warm-up; reported apart.
            "first_call_seconds": latencies[0] if latencies else None,
            "latency_seconds_after_first": latency_summary(latencies[1:]),
        },
    }
    _write_report(report_dir, report, rows)
    return {"report": str(report_dir / REPORT_NAME), "run": report["run"]}


def command_restore_prompts(arguments: argparse.Namespace) -> dict[str, Any]:
    return run(arguments)
