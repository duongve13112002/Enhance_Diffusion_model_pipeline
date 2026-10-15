"""``rerank-pool``: rerank the candidate pool of one ``evaluate-windows`` run (step 22).

The pool of a query is the first ``pool_size`` concepts one stage of that run ranked; the
reranker scores (prompt, concept text) for each, and the pool is reordered by score (pool
rank breaks ties). Recall is reported for the reranked and the pool order of the same rows,
so the lift is measured on identical candidates; a gold outside the pool stays a miss. A
query whose pool is empty is never scored but keeps its row, counted as a miss.

With ``flagged_pool_size > 0`` (step 23) the pool also takes the first concepts of the run's
``flagged_top`` (rule-6 ambiguous windows of ``concept_mentions``) that the plain pool lacks,
appended after it and marked ``flagged_only``. Such a concept needs the reranker stage's
negation check before it may be accepted; no check runs here (``not_run``), so the report
counts it apart and never treats it as an acceptance.

The run loads the in-process reranker backend once under the host GPU lease, scores the
queries of one side in chunks with a cool-down between them, stops when the cumulative
per-prompt p95 exceeds the profile's limit (the partial report is still written), and
unloads in every case. Committed profiles and the artifact manifest come from
``--code-root``; data, runs and model weights from ``--project-root``.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import math
import platform
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
)

from .evaluate_concept_retrieval import (
    PER_QUERY_NAME,
    REPORT_NAME,
    UNCOVERED_SCRIPT,
    EvaluationError,
    _file_sha256,
    _grouped,
    _load_base,
    _write_report,
)
from .metrics import latency_summary, nearest_rank, rank_metrics
from .store import load_queries, parse_jsonl, resolve_root, sha256_bytes, store_root
from .vectors import concept_text
from .window_stage import STAGES

# Protocol-bound: the profile's single top-level key, and the lease label this run
# writes into the host lease markers (gpu_lease label grammar).
PROFILE_KEY = "rerank_eval"
RERANKER_LEASE_LABEL = "reranker"
SIDE_CHOICES = ("fit", "confirm", "all")
# Protocol-bound: this evaluation runs no negation check on flagged-only candidates.
FLAGGED_NEGATION_CHECK = "not_run"
# Wire-bound: the evaluation profile is a small YAML file.
_MAX_PROFILE_BYTES = 65_536


class PoolEmbedder(BaseModel):
    """The embedder the pool run must have used (its report's query identity)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    family: StrictStr = Field(min_length=1)
    model: StrictStr = Field(min_length=1)
    revision: StrictStr = Field(min_length=1)


class RerankEvalProfile(BaseModel):
    """Validated ``rerank_eval`` block; every key is required (decision 315)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reranker_profile: StrictStr = Field(min_length=1)
    pool_stage: StrictStr
    pool_size: StrictInt = Field(ge=1)
    # Rule-6 flagged candidates appended after the plain pool; 0 adds none.
    flagged_pool_size: StrictInt = Field(ge=0)
    pool_embedder: PoolEmbedder
    query_chunk_size: StrictInt = Field(ge=1)
    cool_down_seconds: StrictFloat = Field(ge=0)
    stop_p95_seconds: StrictFloat = Field(gt=0)

    @field_validator("pool_stage")
    @classmethod
    def known_stage(cls, value: str) -> str:
        if value not in STAGES:
            raise ValueError(f"pool_stage must be one of {', '.join(STAGES)}")
        return value

    @field_validator("cool_down_seconds", "stop_p95_seconds")
    @classmethod
    def finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("must be finite")
        return value


def _under_configs(code_root: Path, path: Path) -> Path:
    base = (code_root / "configs").resolve()
    resolved = (path if path.is_absolute() else code_root / path).resolve()
    if not resolved.is_relative_to(base):
        raise EvaluationError(f"{path} must lie under the code root's configs/")
    return resolved


def load_rerank_eval_profile(code_root: Path, path: Path) -> tuple[RerankEvalProfile, Path]:
    from image_correction.config import UniqueKeySafeLoader

    resolved = _under_configs(code_root, path)
    data = resolved.read_bytes()
    if not 0 < len(data) <= _MAX_PROFILE_BYTES:
        raise EvaluationError("the rerank evaluation profile is empty or too large")
    try:
        raw = yaml.load(data.decode("utf-8"), Loader=UniqueKeySafeLoader)
        if not isinstance(raw, dict) or set(raw) != {PROFILE_KEY}:
            raise EvaluationError(f"the profile holds exactly one {PROFILE_KEY!r} block")
        return RerankEvalProfile.model_validate(raw[PROFILE_KEY]), resolved
    except (UnicodeError, yaml.YAMLError, ValidationError) as error:
        raise EvaluationError(f"{path} is not a valid rerank evaluation profile: {error}") from None


def _pool_rows(
    root: Path, run_id: str, stage: str, side: str
) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    run_dir = store_root(root) / "reports" / run_id
    report_bytes = (run_dir / REPORT_NAME).read_bytes()
    report = json.loads(report_bytes)
    if not isinstance(report, dict) or "stages" not in report:
        raise EvaluationError(f"run {run_id} is not an evaluate-windows run")
    if side != "all" and report["inputs"]["split_sha256"] is None:
        raise EvaluationError(f"run {run_id} has no split, so it has no {side} side")
    rows = [
        row
        for row in parse_jsonl(
            (run_dir / PER_QUERY_NAME).read_bytes(), str(run_dir / PER_QUERY_NAME)
        )
        if row["stage"] == stage and (side == "all" or row["side"] == side)
    ]
    identifiers = [row["query_id"] for row in rows]
    if len(set(identifiers)) != len(identifiers):
        raise EvaluationError(f"run {run_id} has a query twice in stage {stage}")
    return report, sha256_bytes(report_bytes), rows


def _check_pool_run(
    report: Mapping[str, Any],
    profile: RerankEvalProfile,
    base_sha: str,
    query_sha: str,
) -> None:
    inputs = report["inputs"]
    if inputs["base_sha256"] != base_sha or inputs["queries_sha256"] != query_sha:
        raise EvaluationError("the pool run was made for another base or query set")
    identity = inputs["query_identity"]
    expected = profile.pool_embedder
    if (identity["family"], identity["model"], identity["revision"]) != (
        expected.family,
        expected.model,
        expected.revision,
    ):
        raise EvaluationError("the pool run used another embedder than the profile names")
    if profile.pool_size > max(report["settings"]["ks"]):
        raise EvaluationError("the pool run keeps fewer candidates than pool_size")
    if profile.flagged_pool_size:
        if report["settings"].get("unaccented_cue_spans") != "keep_flagged":
            raise EvaluationError("flagged_pool_size needs a pool run with keep_flagged cue spans")
        if profile.flagged_pool_size > max(report["settings"]["ks"]):
            raise EvaluationError("the pool run keeps fewer flagged candidates than requested")


def _summary(rows: Sequence[Mapping[str, Any]], ks: Sequence[int]) -> dict[str, Any]:
    """Mean recall of the reranked and the pool order over gold rows; top scores of the rest."""

    gold = [row for row in rows if row["gold"]]
    others = [row for row in rows if not row["gold"]]
    summary: dict[str, Any] = {"queries": len(rows), "gold_queries": len(gold)}
    if gold:
        for name in ("reranked", "pool"):
            metrics = [row[f"{name}_metrics"] for row in gold]
            summary[name] = {
                "recall_at": {
                    str(k): sum(item["recall_at"][str(k)] for item in metrics) / len(gold)
                    for k in ks
                },
                "mrr": sum(item["reciprocal_rank"] for item in metrics) / len(gold),
            }
        summary["gold_in_pool"] = sum(1 for row in gold if row["gold_in_pool"]) / len(gold)
    top = [row["max_score"] for row in others if row["max_score"] is not None]
    summary["no_gold_top_score"] = {
        "queries": len(others),
        "p50": nearest_rank(top, 0.5),
        "p95": nearest_rank(top, 0.95),
        "max": max(top, default=None),
    }
    forbidding = [row for row in rows if row["forbid"]]

    def forbidden_first(order: str) -> int:
        # An empty pool has no top-1.
        return sum(1 for row in forbidding if row[order][:1] and row[order][0] in row["forbid"])

    summary["forbidden_top1"] = {
        "queries": len(forbidding),
        "reranked": forbidden_first("reranked_order"),
        "pool": forbidden_first("pool_order"),
    }
    flagged_top1 = [row for row in rows if row["top1_flagged_only"]]
    summary["flagged_only"] = {
        "queries_with_candidates": sum(1 for row in rows if row["flagged_only"]),
        "gold_only_via_flagged": sum(1 for row in gold if row["gold_only_via_flagged"]),
        # A flagged-only top-1 is never an acceptance here: its negation check is not run.
        "top1": len(flagged_top1),
        "top1_gold": sum(1 for row in flagged_top1 if row["reranked_order"][0] in row["gold"]),
        "top1_forbidden": sum(
            1 for row in flagged_top1 if row["reranked_order"][0] in row["forbid"]
        ),
        "top1_without_gold": sum(1 for row in flagged_top1 if not row["gold"]),
    }
    return summary


def _sections(rows: Sequence[Mapping[str, Any]], ks: Sequence[int]) -> dict[str, Any]:
    """Decision 370: uncovered-script rows are reported apart from every gated aggregate."""

    def summarize(group: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return _summary(group, ks)

    gated = [row for row in rows if not row["uncovered_script"]]
    return {
        "all": summarize(gated),
        "by_side": _grouped(gated, lambda row: row["side"], summarize),
        "by_slice": _grouped(gated, lambda row: row["slice"], summarize),
        "by_language": _grouped(gated, lambda row: row["language"], summarize),
        UNCOVERED_SCRIPT: summarize([row for row in rows if row["uncovered_script"]]),
    }


def _row(
    pool_row: Mapping[str, Any],
    pool: Sequence[str],
    flagged_only: Sequence[str],
    result: Any | None,
    latency: float | None,
    ks: Sequence[int],
) -> dict[str, Any]:
    """One report row; an empty pool has no ``result`` and no latency."""

    scores = result.scores if result is not None else ()
    token_counts = result.token_counts if result is not None else ()
    truncated = result.truncated if result is not None else ()
    by_concept = dict(zip(pool, scores, strict=True))
    position = {concept: index for index, concept in enumerate(pool)}
    reranked = sorted(pool, key=lambda concept: (-by_concept[concept], position[concept]))
    gold, optional = pool_row["gold"], pool_row["optional"]
    row: dict[str, Any] = {
        key: pool_row[key]
        for key in (
            "query_id",
            "side",
            "slice",
            "source_slice",
            "uncovered_script",
            "language",
            "style",
            "mode",
            "gold",
            "optional",
            "forbid",
        )
    }
    row.update(
        {
            "pool_order": list(pool),
            "reranked_order": reranked,
            "scores": {concept: by_concept[concept] for concept in reranked},
            "max_score": max(scores, default=None),
            "gold_in_pool": any(concept in by_concept for concept in gold),
            "flagged_only": list(flagged_only),
            "flagged_negation_check": FLAGGED_NEGATION_CHECK if flagged_only else None,
            "top1_flagged_only": bool(reranked) and reranked[0] in flagged_only,
            "gold_only_via_flagged": bool(gold)
            and any(g in flagged_only for g in gold)
            and not any(g in by_concept and g not in flagged_only for g in gold),
            "gold_scores": {g: by_concept.get(g) for g in gold},
            "forbid_scores": {f: by_concept[f] for f in pool_row["forbid"] if f in by_concept},
            "max_pair_tokens": max(token_counts, default=None),
            "truncated_pairs": sum(truncated),
            "latency_seconds": latency,
        }
    )
    if gold:
        row["reranked_metrics"] = rank_metrics(reranked, gold, optional, ks)
        row["pool_metrics"] = rank_metrics(pool, gold, optional, ks)
    return row


async def _rerank(
    backend: Any,
    work: Sequence[tuple[Mapping[str, Any], str, list[str], list[str], list[str]]],
    profile: RerankEvalProfile,
    request_timeout: float,
    ks: Sequence[int],
    sleep: Callable[[float], Awaitable[None]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    stopped: dict[str, Any] = {"stopped": False, "chunks": 0}
    for offset in range(0, len(work), profile.query_chunk_size):
        if offset:
            await sleep(profile.cool_down_seconds)
        chunk = work[offset : offset + profile.query_chunk_size]
        for pool_row, text, pool, flagged_only, documents in chunk:
            if not pool:
                # Nothing to score: the row stays in the report as a miss.
                rows.append(_row(pool_row, pool, flagged_only, None, None, ks))
                continue
            started = time.perf_counter()
            try:
                result = await asyncio.wait_for(
                    backend.score(text, documents), timeout=request_timeout
                )
            except TimeoutError:
                raise EvaluationError(
                    f"query {pool_row['query_id']} exceeded the reranker request timeout"
                ) from None
            latency = time.perf_counter() - started
            if len(result.scores) != len(pool):
                raise EvaluationError("the reranker returned another number of scores")
            latencies.append(latency)
            rows.append(_row(pool_row, pool, flagged_only, result, latency, ks))
        stopped["chunks"] += 1
        p95 = nearest_rank(latencies, 0.95)
        if p95 is not None and p95 > profile.stop_p95_seconds:
            stopped.update({"stopped": True, "reason": "p95_latency_exceeded", "p95": p95})
            break
    return rows, stopped


def run(
    arguments: argparse.Namespace,
    *,
    inner_factory: Any | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Rerank one side of a pool run; ``inner_factory`` replaces the Transformers loader."""

    from image_correction.gpu_lease import LeasedBackendFactory, gpu_lease_manager_from_settings
    from image_correction.paths import ProjectPaths
    from image_correction.reranker import load_reranker_profile

    root = resolve_root(arguments.project_root)
    code_root = resolve_root(arguments.code_root) if arguments.code_root else root
    profile, profile_path = load_rerank_eval_profile(code_root, arguments.profile)
    reranker_path = _under_configs(code_root, Path(profile.reranker_profile))
    reranker = load_reranker_profile(code_root, reranker_path)
    service = reranker.service
    if len(service.device_ids) != 1:
        raise EvaluationError("the evaluation runs one reranker worker on exactly one device")
    if profile.pool_size + profile.flagged_pool_size > service.max_documents_per_request:
        raise EvaluationError(
            "pool_size plus flagged_pool_size exceeds the reranker max_documents_per_request"
        )
    ks = sorted(set(arguments.k))
    if max(ks) > profile.pool_size:
        raise EvaluationError("a reported k exceeds pool_size")
    report_dir = store_root(root) / "reports" / arguments.run_id
    if report_dir.exists():
        raise EvaluationError(f"run {arguments.run_id} already exists")
    concepts, base_manifest = _load_base(arguments, root)
    queries, query_manifest = load_queries(root, arguments.queries, concepts)
    pool_report, pool_report_sha, pool_rows = _pool_rows(
        root, arguments.pool_run_id, profile.pool_stage, arguments.side
    )
    _check_pool_run(pool_report, profile, base_manifest["sha256"], query_manifest["sha256"])
    projection = pool_report["settings"]["text_projection"]
    texts = {query.query_id: query.text for query in queries}
    documents = {concept.concept_id: concept_text(concept, projection) for concept in concepts}
    work = []
    for pool_row in pool_rows:
        text = texts.get(pool_row["query_id"])
        pool = [item["concept_id"] for item in pool_row["top"][: profile.pool_size]]
        flagged = (
            [item["concept_id"] for item in pool_row["flagged_top"][: profile.flagged_pool_size]]
            if profile.flagged_pool_size
            else []
        )
        # Flagged candidates only add: appended after the plain pool, never reordering it.
        flagged_only = [concept for concept in flagged if concept not in pool]
        pool += flagged_only
        if text is None or any(concept not in documents for concept in pool):
            raise EvaluationError(f"pool row {pool_row['query_id']} is not in the base or set")
        pool_documents = [documents[concept] for concept in pool]
        # Refuse before the model loads; the backend applies the same bounds per request.
        if len(text) > service.max_query_characters or any(
            len(document) > service.max_document_characters for document in pool_documents
        ):
            raise EvaluationError(f"query {pool_row['query_id']} exceeds the reranker bounds")
        work.append((pool_row, text, pool, flagged_only, pool_documents))
    empty = sum(1 for item in work if not item[2])

    # The precision baseline must be set before anything imports Torch.
    from image_correction import resources

    resources.initialize_owned_torch_precision((service.identity.allow_tf32,), "cli")
    if inner_factory is None:
        from image_correction.qwen_reranker_backend import TransformersQwenRerankerBackendFactory

        inner_factory = TransformersQwenRerankerBackendFactory(root, manifest_root=code_root)
    manager = gpu_lease_manager_from_settings(
        ProjectPaths(root), service.gpu_sharing, label=RERANKER_LEASE_LABEL
    )
    factory = inner_factory if manager is None else LeasedBackendFactory(inner_factory, manager)
    device_id = service.device_ids[0]

    async def execute() -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
        started = time.perf_counter()
        backend = await asyncio.wait_for(
            factory(service, device_id=device_id), timeout=service.load_timeout_seconds
        )
        timing: dict[str, Any] = {"load_seconds": time.perf_counter() - started}
        try:
            rows, stopped = await _rerank(
                backend, work, profile, service.request_timeout_seconds, ks, sleep
            )
            timing["peak_vram_reserved_bytes"] = backend.peak_vram_bytes()
        finally:
            closing = time.perf_counter()
            await asyncio.wait_for(backend.aclose(), timeout=service.close_timeout_seconds)
            timing["unload_seconds"] = time.perf_counter() - closing
        timing["total_seconds"] = time.perf_counter() - started
        return rows, stopped, timing

    rows, stopped, timing = asyncio.run(execute())
    latencies = [row["latency_seconds"] for row in rows if row["latency_seconds"] is not None]
    tokens = [float(row["max_pair_tokens"]) for row in rows if row["max_pair_tokens"] is not None]
    report = {
        "run_id": arguments.run_id,
        "created_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "inputs": {
            "profile": profile_path.relative_to(code_root).as_posix(),
            "profile_sha256": _file_sha256(profile_path),
            "reranker_profile": reranker_path.relative_to(code_root).as_posix(),
            "reranker_profile_sha256": _file_sha256(reranker_path),
            "reranker_identity": service.identity.model_dump(mode="json"),
            "reranker_identity_sha256": service.identity.digest(),
            "manifest_sha256": service.manifest_sha256,
            "pool_run_id": arguments.pool_run_id,
            "pool_report_sha256": pool_report_sha,
            "pool_query_identity": pool_report["inputs"]["query_identity"],
            "base_sha256": base_manifest["sha256"],
            "queries_sha256": query_manifest["sha256"],
            "split_sha256": pool_report["inputs"]["split_sha256"],
        },
        "settings": {
            **profile.model_dump(mode="json"),
            "side": arguments.side,
            "ks": ks,
            "text_projection": projection,
            "device_id": device_id,
            "order": "score_desc_then_pool_rank",
            "flagged_only_negation_check": FLAGGED_NEGATION_CHECK,
            # In-process backend calls, one prompt at a time: not a service latency.
            "latency_scope": "in_process_per_prompt",
        },
        "run": {
            **stopped,
            **timing,
            "queries_selected": len(pool_rows),
            "queries_scored": len(latencies),
            "queries_with_empty_pool": empty,
            "latency_seconds": latency_summary(latencies),
            "max_pair_tokens": {
                "p95": nearest_rank(tokens, 0.95),
                "max": max(tokens, default=None),
            },
            "truncated_pairs": sum(row["truncated_pairs"] for row in rows),
        },
        "sections": _sections(rows, ks),
    }
    _write_report(report_dir, report, rows)
    return {
        "report": str(report_dir / REPORT_NAME),
        "run": {
            key: report["run"][key] for key in ("stopped", "queries_scored", "latency_seconds")
        },
        "all": report["sections"]["all"],
    }


def command_rerank_pool(arguments: argparse.Namespace) -> dict[str, Any]:
    return run(arguments)
