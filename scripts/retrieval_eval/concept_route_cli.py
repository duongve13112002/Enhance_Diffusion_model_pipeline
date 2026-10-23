"""Commands of the concept-route spike (R3-CONCEPT-ROUTE-A; decisions 434, 435).

Order of a run: ``concept-texts`` and ``freeze-window-prompts`` (CPU, once), ``restore``
(restorer on the GPU), ``embed`` (embedder on the GPU), ``pool`` (CPU: E1/E2 curves),
``smoke`` (VLM on synthetic cases), ``preregister`` (CPU, fixes k and the threshold from the
E2 curve), ``select`` (VLM, E3; refuses to start without the pre-registration), ``report``
(CPU). One heavy model at a time; every command takes every number as a required argument.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from image_correction.knowledge_auto_bundles import normalize_ingress_text

from . import concept_route as route
from . import concept_route_prompts as prompts
from .metrics import latency_summary
from .store import (
    MANIFEST_NAME,
    inside,
    parse_jsonl,
    resolve_root,
    sha256_bytes,
    store_root,
    write_bound,
)

RESTORATIONS_NAME = "restorations.jsonl"
RANKINGS_NAME = "rankings.jsonl"
SELECTIONS_NAME = "selections.jsonl"
# Test-only: synthetic smoke cases for the text-only VLM path; none is a store concept or a
# query of any frozen set, and the smoke result is never scored.
SMOKE_CASES = (
    ("smoke-1", "bình hoa gốm xanh", (("Bình hoa gốm xanh", ""), ("Bình trà sứ trắng", ""))),
    ("smoke-2", "xe đạp địa hình", (("Bình hoa gốm xanh", ""), ("Bình trà sứ trắng", ""))),
    ("smoke-3", "bình trà sứ đen", (("Bình trà sứ trắng", ""), ("Bình trà sứ xanh", ""))),
)


def _utc() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Indented JSON with LF line ends on every platform (the tracked files are LF)."""

    text = json.dumps(payload, ensure_ascii=False, indent=1) + "\n"
    path.write_bytes(text.encode("utf-8"))


def _parse_thresholds(value: str) -> list[float | None]:
    return [None if part.strip() == "none" else float(part) for part in value.split(",")]


def _parse_ints(value: str) -> list[int]:
    return [int(part) for part in value.split(",")]


def _parse_names(value: str) -> list[str]:
    return [part.strip() for part in value.split(",")]


def _add(parser: argparse.ArgumentParser, *names: str) -> None:
    kinds: dict[str, Any] = {
        "chunk-size": int,
        "chunk-texts": int,
        "chunk-calls": int,
        "cool-down-seconds": float,
        "max-characters": int,
        "max-reason-characters": int,
        "local-attempts": int,
        "call-timeout-seconds": float,
        "coverage-target": float,
        "confidence": float,
        "max-false-matches": int,
        "min-core-recall": float,
        "max-consecutive-failures": int,
        "ks": _parse_ints,
        "thresholds": _parse_thresholds,
        "gate-classes": _parse_names,
        "pick-relations": prompts.parse_pick_relations,
    }
    for name in names:
        parser.add_argument(f"--{name}", type=kinds.get(name, str), required=True)


def _add_inputs(parser: argparse.ArgumentParser) -> None:
    _add(
        parser,
        "project-root",
        "queryset",
        "queryset-sha256",
        "context",
        "context-sha256",
        "window",
        "window-sha256",
        "concepts",
        "concepts-sha256",
    )


def _load_inputs(
    arguments: argparse.Namespace,
) -> tuple[Path, list[route.Item], list[route.ConceptText]]:
    root = resolve_root(Path(arguments.project_root))
    items = route.load_items(
        inside(root, Path(arguments.queryset)),
        arguments.queryset_sha256,
        inside(root, Path(arguments.context)),
        arguments.context_sha256,
        inside(root, Path(arguments.window)),
        arguments.window_sha256,
    )
    concepts = route.load_concept_csv(
        inside(root, Path(arguments.concepts)), arguments.concepts_sha256
    )
    return root, items, concepts


def load_restorations(
    directory: Path, items: Sequence[route.Item]
) -> tuple[dict[str, dict[str, Any]], str]:
    """The restorations of exactly these items, each bound to its text by sha256."""

    data = (directory / RESTORATIONS_NAME).read_bytes()
    manifest = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    if manifest["sha256"] != sha256_bytes(data):
        raise route.RouteError("the restorations changed after the run")
    rows = {row["item_id"]: row for row in parse_jsonl(data, RESTORATIONS_NAME)}
    if set(rows) != {item.item_id for item in items} or len(rows) != len(items):
        raise route.RouteError("the restorations do not cover exactly the run's items")
    for item in items:
        row = rows[item.item_id]
        if row["text_sha256"] != sha256_bytes(item.text.encode("utf-8")):
            raise route.RouteError(f"{item.item_id}: the restoration is not bound to the text")
        if (row["status"] == "restored") != isinstance(row["restored_text"], str):
            raise route.RouteError(f"{item.item_id}: inconsistent restoration status")
    return rows, sha256_bytes(data)


def effective_text(item: route.Item, row: Mapping[str, Any]) -> str | None:
    """The restored guess in the production keyword form, or ``None`` when none was kept."""

    if row["status"] != "restored":
        return None
    return normalize_ingress_text(row["restored_text"], field="keyword")


def load_rankings(directory: Path) -> tuple[dict[str, dict[str, list[tuple[str, float]]]], str]:
    data = (directory / RANKINGS_NAME).read_bytes()
    manifest = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    if manifest["sha256"] != sha256_bytes(data):
        raise route.RouteError("the rankings changed after the run")
    result: dict[str, dict[str, list[tuple[str, float]]]] = {"E1": {}, "E2": {}}
    for row in parse_jsonl(data, RANKINGS_NAME):
        result[row["arm"]][row["item_id"]] = [(c, float(s)) for c, s in row["ranked"]]
    return result, sha256_bytes(data)


def command_concept_texts(arguments: argparse.Namespace) -> dict[str, Any]:
    concepts = route.concepts_from_snapshot(
        Path(arguments.snapshot), arguments.expected_snapshot_id, arguments.max_characters
    )
    digest = route.write_concept_csv(Path(arguments.output), concepts)
    return {"concepts": len(concepts), "sha256": digest}


def command_freeze_window_prompts(arguments: argparse.Namespace) -> dict[str, Any]:
    """The generation prompts of the window, identical in every given plan, written once."""

    cases: dict[str, str] | None = None
    for plan in arguments.plan.split(","):
        loaded = json.loads(Path(plan).read_text(encoding="utf-8"))["plan"]["cases"]
        current = {case["case_id"]: case["prompt"] for case in loaded}
        if len(current) != len(loaded) or cases not in (None, current):
            raise route.RouteError("the plans differ or repeat a case id")
        cases = current
    assert cases is not None
    output = Path(arguments.output)
    if output.exists():
        raise route.RouteError(f"{output} exists; the window prompts are written once")
    import csv

    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(route.WINDOW_COLUMNS)
        writer.writerows(sorted(cases.items()))
    return {"prompts": len(cases), "sha256": sha256_bytes(output.read_bytes())}


def command_restore(arguments: argparse.Namespace) -> dict[str, Any]:
    from image_correction import resources
    from image_correction.diacritics_restoration import load_restorer_profile
    from image_correction.diacritics_restorer_backend import TransformersRestorerBackendFactory
    from image_correction.gpu_lease import LeasedBackendFactory, gpu_lease_manager_from_settings
    from image_correction.paths import ProjectPaths

    from .rerank_pool import _under_configs
    from .restore_prompts import RESTORER_LEASE_LABEL, _restore

    root, items, _ = _load_inputs(arguments)
    code_root = resolve_root(Path(arguments.code_root))
    profile = _under_configs(code_root, Path(arguments.restorer_profile))
    settings = load_restorer_profile(code_root, profile)
    if settings.device_ids != ("cpu",) and settings.gpu_sharing is None:
        raise route.RouteError("a GPU restorer runs under the host lease")
    output = inside(root, Path(arguments.output_dir), base=store_root(root) / "reports")
    resources.initialize_owned_torch_precision((settings.identity.allow_tf32,), "cli")
    manager = gpu_lease_manager_from_settings(
        ProjectPaths(root), settings.gpu_sharing, label=RESTORER_LEASE_LABEL
    )
    inner = TransformersRestorerBackendFactory(root, manifest_root=code_root)
    factory = inner if manager is None else LeasedBackendFactory(inner, manager)
    device_id = settings.device_ids[0]
    work = [(item.item_id, item.text, None) for item in items]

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
                asyncio.sleep,
            )
            timing["peak_vram_reserved_bytes"] = backend.peak_vram_bytes()
        finally:
            closing = time.perf_counter()
            await asyncio.wait_for(backend.aclose(), timeout=settings.close_timeout_seconds)
            timing["unload_seconds"] = time.perf_counter() - closing
        timing["total_seconds"] = time.perf_counter() - started
        return rows, timing

    rows, timing = asyncio.run(execute())
    out_rows = [
        {
            "item_id": row["query_id"],
            "text_sha256": row["text_sha256"],
            "status": row["status"],
            "restored_text": row["restored_text"],
            "input_tokens": row["input_tokens"],
            "output_tokens": row["output_tokens"],
            "latency_seconds": row["latency_seconds"],
        }
        for row in rows
    ]
    latencies = [r["latency_seconds"] for r in out_rows if r["latency_seconds"] is not None]
    meta = {
        "kind": "concept-route-restorations",
        "created_utc": _utc(),
        "restorer_profile_sha256": sha256_bytes(profile.read_bytes()),
        "restorer_identity": settings.identity.model_dump(mode="json"),
        "manifest_sha256": settings.manifest_sha256,
        "chunk_size": arguments.chunk_size,
        "cool_down_seconds": arguments.cool_down_seconds,
        "timing": timing,
        "statuses": dict(sorted(Counter(r["status"] for r in out_rows).items())),
        "model_calls": len(latencies),
        "latency_seconds": latency_summary(latencies),
    }
    write_bound(output, RESTORATIONS_NAME, out_rows, meta)
    return {
        "statuses": meta["statuses"],
        "latency_seconds": meta["latency_seconds"],
        "timing": timing,
    }


async def _embed(arguments: argparse.Namespace) -> dict[str, Any]:
    from .dense_calibration import check_identity, load_snapshot
    from .evaluate_concept_retrieval import (
        EmbedPacing,
        _embedding_gpu_sharing,
        _knowledge_settings,
        embed_texts,
    )
    from .vectors import score_identities

    root, items, concepts = _load_inputs(arguments)
    rows, _ = load_restorations(Path(arguments.restorations_dir), items)
    profile = inside(root, Path(arguments.profile))
    knowledge = _knowledge_settings(root, profile)
    query_identity, _document = score_identities(
        knowledge.managed_embedding, knowledge.retrieval.text_projection
    )
    snapshot = load_snapshot(inside(root, Path(arguments.snapshot)), arguments.expected_snapshot_id)
    check_identity(query_identity, snapshot.identity)
    queries = {item.text for item in items}
    queries |= {t for i in items if (t := effective_text(i, rows[i.item_id])) is not None}
    documents = sorted({text for concept in concepts for text in concept.vector_texts()})
    output = inside(root, Path(arguments.output_dir), base=store_root(root) / "reports")
    summary = await embed_texts(
        knowledge,
        store_root(root) / "vectors",
        sorted(queries),
        documents,
        project_root=root,
        gpu_sharing=_embedding_gpu_sharing(root, profile),
        pacing=EmbedPacing(arguments.chunk_texts, arguments.cool_down_seconds),
    )
    text_rows = [
        {"kind": "query", "text_sha256": sha256_bytes(t.encode())} for t in sorted(queries)
    ]
    text_rows += [{"kind": "document", "text_sha256": sha256_bytes(t.encode())} for t in documents]
    meta = {
        "kind": "concept-route-embedding",
        "created_utc": _utc(),
        "profile_sha256": sha256_bytes(profile.read_bytes()),
        "snapshot_id": arguments.expected_snapshot_id,
        "summary": summary,
    }
    write_bound(output, "texts.jsonl", text_rows, meta)
    return {"queries": len(queries), "documents": len(documents), "summary": summary}


def command_embed(arguments: argparse.Namespace) -> dict[str, Any]:
    return asyncio.run(_embed(arguments))


def command_pool(arguments: argparse.Namespace) -> dict[str, Any]:
    from .evaluate_concept_retrieval import _knowledge_settings
    from .vectors import read_vector, score_identities

    root, items, concepts = _load_inputs(arguments)
    rows, restorations_sha = load_restorations(Path(arguments.restorations_dir), items)
    knowledge = _knowledge_settings(root, inside(root, Path(arguments.profile)))
    query_identity, document_identity = score_identities(
        knowledge.managed_embedding, knowledge.retrieval.text_projection
    )
    vectors_root = store_root(root) / "vectors"
    concept_vectors = {
        c.concept_id: [read_vector(vectors_root, document_identity, t) for t in c.vector_texts()]
        for c in concepts
    }
    by_id = {c.concept_id: c for c in concepts}
    rankings: dict[str, dict[str, list[tuple[str, float]]]] = {"E1": {}, "E2": {}}
    output_rows = []
    for item in items:
        guess = effective_text(item, rows[item.item_id])
        for arm, text in (("E1", item.text), ("E2", guess or item.text)):
            ranked = route.rank_concepts(
                read_vector(vectors_root, query_identity, text), concept_vectors
            )
            rankings[arm][item.item_id] = ranked
            output_rows.append(
                {
                    "item_id": item.item_id,
                    "arm": arm,
                    "text_sha256": sha256_bytes(text.encode("utf-8")),
                    "ranked": [[c, s] for c, s in ranked],
                }
            )
    report = route.pool_report(
        items,
        rankings,
        by_id,
        arguments.ks,
        arguments.thresholds,
        arguments.confidence,
        arguments.gate_classes,
    )
    output = inside(root, Path(arguments.output_dir), base=store_root(root) / "reports")
    meta = {
        "kind": "concept-route-pool",
        "created_utc": _utc(),
        "restorations_sha256": restorations_sha,
        "concept_texts_sha256": arguments.concepts_sha256,
        "ks": arguments.ks,
        "thresholds": arguments.thresholds,
    }
    write_bound(output, RANKINGS_NAME, output_rows, meta)
    _write_json(output / "report.json", {**meta, **report})
    return {
        arm: {"grid_rows": len(v["grid"]), "top1_errors": len(v["top1_errors"])}
        for arm, v in report.items()
    }


def _input_hashes(arguments: argparse.Namespace, root: Path) -> dict[str, str]:
    _, items, _ = _load_inputs(arguments)
    _, restorations_sha = load_restorations(Path(arguments.restorations_dir), items)
    _, rankings_sha = load_rankings(Path(arguments.pool_dir))
    return {
        "queryset_sha256": arguments.queryset_sha256,
        "context_sha256": arguments.context_sha256,
        "window_sha256": arguments.window_sha256,
        "concept_texts_sha256": arguments.concepts_sha256,
        "restorations_sha256": restorations_sha,
        "rankings_sha256": rankings_sha,
        "vlm_profile_sha256": sha256_bytes(inside(root, Path(arguments.vlm_profile)).read_bytes()),
        "vlm_stage": arguments.vlm_stage,
    }


def _write_preregistration(
    arguments: argparse.Namespace,
    root: Path,
    items: Sequence[route.Item],
    pool: Mapping[str, Any],
    grids: Mapping[str, Any],
    coverage_target: float,
) -> dict[str, Any]:
    """The base pre-registration around an already settled pool (written once)."""

    gate_classes = route.validate_gate_classes(arguments.gate_classes, items)
    prompt = prompts.REGISTRY.get(arguments.prompt_id)
    if prompt is None:
        raise route.RouteError(f"{arguments.prompt_id!r} is not a registered selection prompt")
    output = Path(arguments.output)
    if output.exists():
        raise route.RouteError(f"{output} exists; the pre-registration is written once")
    prereg = {
        "created_utc": _utc(),
        "pool": dict(pool),
        "grids": dict(grids),
        "coverage_target": coverage_target,
        "pass_bar": {
            "max_false_matches": arguments.max_false_matches,
            "min_core_recall": arguments.min_core_recall,
            "confidence": arguments.confidence,
            "gate_classes": list(gate_classes),
        },
        "selection": {
            "prompt_id": prompt.prompt_id,
            "prompt_sha256": prompt.sha256,
            **prompts.selection_facts(prompt, arguments.pick_relations),
            "max_reason_characters": arguments.max_reason_characters,
            "local_attempts": arguments.local_attempts,
            "candidate_order": "pool score, highest first",
        },
        "inputs": _input_hashes(arguments, root),
        "tuning_set_notice": arguments.set_notice,
    }
    _write_json(output, prereg)
    return {
        "k": pool["k"],
        "threshold": pool["threshold"],
        "sha256": sha256_bytes(output.read_bytes()),
    }


def command_preregister(arguments: argparse.Namespace) -> dict[str, Any]:
    root, items, _ = _load_inputs(arguments)
    rankings, _ = load_rankings(Path(arguments.pool_dir))
    gate = route.gate_items(items, arguments.gate_classes)
    positions = [route.gold_position(rankings["E2"][i.item_id], i.expected) for i in gate]
    k, threshold = route.choose_pool(
        positions, arguments.ks, arguments.thresholds, arguments.coverage_target
    )
    pool = {
        "arm": "E2",
        "k": k,
        "threshold": threshold,
        "rule": "lowest k reaching the coverage target without a threshold, then the "
        "highest grid threshold that keeps the target at that k",
        "hits": route.covered(positions, k, threshold),
        "trials": len(gate),
    }
    grids = {"ks": arguments.ks, "thresholds": arguments.thresholds}
    return _write_preregistration(arguments, root, items, pool, grids, arguments.coverage_target)


def command_preregister_fixed_pool(arguments: argparse.Namespace) -> dict[str, Any]:
    """Pre-register a measurement set with the pool of an earlier pre-registration (decision
    441): k and the threshold are read from that file, never re-derived from this set's rows;
    the set's own coverage of the pool is recorded as information only. The command order
    note in the module docstring applies, with this command in place of ``preregister``."""

    root, items, _ = _load_inputs(arguments)
    rankings, _ = load_rankings(Path(arguments.pool_dir))
    source = route.load_preregistration(
        inside(root, Path(arguments.pool_from)), arguments.pool_from_sha256
    )
    if set(source) != set(route.PREREG_KEYS):
        raise route.RouteError(
            "the pool source keys differ from the frozen pre-registration schema"
        )
    k, threshold = source["pool"]["k"], source["pool"]["threshold"]
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise route.RouteError("the source pool k is not a positive integer")
    if threshold is not None and (isinstance(threshold, bool) or not isinstance(threshold, float)):
        raise route.RouteError("the source pool threshold is not a number or null")
    gate = route.gate_items(items, arguments.gate_classes)
    positions = [route.gold_position(rankings["E2"][i.item_id], i.expected) for i in gate]
    pool = {
        "arm": "E2",
        "k": k,
        "threshold": threshold,
        "rule": "fixed: k and threshold copied from the pre-registration "
        f"{arguments.pool_from_sha256}",
        "hits": route.covered(positions, k, threshold),
        "trials": len(gate),
    }
    grids = {"ks": [k], "thresholds": [threshold]}
    return _write_preregistration(arguments, root, items, pool, grids, source["coverage_target"])


def _load_vlm_profile(root: Path, profile: str) -> Any:
    """Load the VLM profile and bind its own source JSON for the role resolver.

    A standalone ``service_profile: vlm`` profile cannot be revalidated from a JSON dump of
    its resolved settings (the dump turns the ``execution`` placeholder tuple into a list, so
    the section no longer reads as unset). The resolver accepts the profile's own source
    instead, which is the validated YAML the run was configured with.
    """

    from dataclasses import replace

    from image_correction.config import load_profile_yaml, load_runtime_settings

    path = inside(root, Path(profile))
    resolved = load_runtime_settings(path, root)
    if resolved.vlm_source_config_json is not None:
        return resolved
    source = json.dumps(load_profile_yaml(path.read_bytes().decode("utf-8")))
    return replace(resolved, vlm_source_config_json=source)


def _run_calls(
    arguments: argparse.Namespace,
    root: Path,
    calls: Sequence[tuple[str, str, Sequence[str]]],
    *,
    max_reason_characters: int,
    attempts: int,
    prompt: prompts.SelectionPrompt,
    pick_relations: Sequence[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run text-only selection calls one at a time on the leased local VLM server."""

    from image_correction.qwen_client import ManagedQwenClientPool, QwenClientError
    from image_correction.qwen_service import managed_qwen_supervisor_pool

    resolved = _load_vlm_profile(root, arguments.vlm_profile)
    vlm = resolved.settings.vlm
    if vlm is None:
        raise route.RouteError("the VLM profile has no vlm selection")
    descriptor = vlm.descriptor(arguments.vlm_stage)
    supervisor = managed_qwen_supervisor_pool(resolved)
    clients = ManagedQwenClientPool(resolved, pool=supervisor)
    results: list[dict[str, Any]] = []
    meta: dict[str, Any] = {
        "model_id": descriptor.model_id,
        "artifact_revision": descriptor.artifact_revision,
        "quantization": descriptor.quantization,
    }
    try:
        started = time.perf_counter()
        with supervisor.lease():
            meta["startup_seconds"] = time.perf_counter() - started
            for index, (key, user_text, ids) in enumerate(calls):
                if index and index % arguments.chunk_calls == 0:
                    time.sleep(arguments.cool_down_seconds)
                results.append(
                    _one_call(
                        clients,
                        key,
                        user_text,
                        ids,
                        owner_run_id=arguments.run_id,
                        stage=arguments.vlm_stage,
                        timeout=arguments.call_timeout_seconds,
                        max_reason=max_reason_characters,
                        attempts=attempts,
                        prompt=prompt,
                        pick_relations=pick_relations,
                        client_error=QwenClientError,
                    )
                )
    finally:
        clients.stop()
    return results, meta


def _one_call(
    clients: Any,
    key: str,
    user_text: str,
    ids: Sequence[str],
    *,
    owner_run_id: str,
    stage: str,
    timeout: float,
    max_reason: int,
    attempts: int,
    prompt: prompts.SelectionPrompt,
    pick_relations: Sequence[str],
    client_error: type[Exception],
) -> dict[str, Any]:
    schema = prompt.schema(ids, max_reason)
    log: list[dict[str, Any]] = []
    total = 0.0
    for _ in range(attempts):
        began = time.perf_counter()
        try:
            with clients.session(stage=stage) as session:
                raw = session.client.request_inline_completion(
                    system_text=prompt.system,
                    user_text=user_text,
                    images=(),
                    owner_run_id=owner_run_id,
                    stage=stage,
                    response_schema=schema,
                    timeout_seconds=timeout,
                )
        except client_error as error:
            seconds = time.perf_counter() - began
            total += seconds
            log.append(
                {
                    "error": f"client:{getattr(error, 'code', type(error).__name__)}",
                    "seconds": seconds,
                }
            )
            continue
        seconds = time.perf_counter() - began
        total += seconds
        parsed = prompt.parse(raw.content, ids, max_reason, pick_relations)
        entry = {
            "response_sha256": raw.sha256,
            "finish_reason": raw.finish_reason,
            "seconds": seconds,
        }
        if parsed is None:
            log.append({**entry, "error": "parse:reply_invalid"})
            continue
        log.append(entry)
        return {
            "key": key,
            "status": "parsed",
            "picks": list(parsed.picks),
            "reason": parsed.reason,
            "relations": dict(parsed.relations),
            "latency_seconds": total,
            "attempts": log,
        }
    return {
        "key": key,
        "status": "failed",
        "picks": [],
        "reason": None,
        "relations": {},
        "latency_seconds": total,
        "attempts": log,
    }


def command_smoke(arguments: argparse.Namespace) -> dict[str, Any]:
    root = resolve_root(Path(arguments.project_root))
    calls = []
    for key, query, candidates in SMOKE_CASES:
        pool = [
            {"id": wire, "label": label, "description": description or None}
            for wire, (label, description) in zip(
                route.wire_ids(len(candidates)), candidates, strict=True
            )
        ]
        payload = {
            "task": "concept_selection",
            "query": query,
            "restored_query": None,
            "candidates": pool,
        }
        calls.append(
            (
                key,
                json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                route.wire_ids(len(candidates)),
            )
        )
    results, meta = _run_calls(
        arguments,
        root,
        calls,
        max_reason_characters=arguments.max_reason_characters,
        attempts=1,
        prompt=prompts.V01,
        pick_relations=(),
    )
    output = inside(root, Path(arguments.output_dir), base=store_root(root) / "reports")
    write_bound(output, "smoke.jsonl", results, {"kind": "concept-route-smoke", **meta})
    return {
        "results": [
            (r["key"], r["status"], r["picks"], round(r["latency_seconds"], 2)) for r in results
        ],
        **meta,
    }


def selection_plan(
    arguments: argparse.Namespace,
    items: Sequence[route.Item],
    concepts: Sequence[route.ConceptText],
    prereg: Mapping[str, Any],
) -> tuple[
    dict[str, dict[str, Any]],
    list[tuple[str, str, Sequence[str]]],
    dict[str, list[tuple[str, float]]],
]:
    """The ``no_pool`` records, the (item id, payload, wire ids) calls and the pools of a run."""

    rows, _ = load_restorations(Path(arguments.restorations_dir), items)
    rankings, _ = load_rankings(Path(arguments.pool_dir))
    by_id = {c.concept_id: c for c in concepts}
    k, threshold = prereg["pool"]["k"], prereg["pool"]["threshold"]
    records: dict[str, dict[str, Any]] = {}
    calls: list[tuple[str, str, Sequence[str]]] = []
    pools: dict[str, list[tuple[str, float]]] = {}
    for item in items:
        pool = route.pool_of(rankings["E2"][item.item_id], k, threshold)
        pools[item.item_id] = pool
        if not pool:
            records[item.item_id] = {
                "item_id": item.item_id,
                "status": "no_pool",
                "pool_ids": [],
                "picks": [],
                "reason": None,
                "latency_seconds": 0.0,
            }
            continue
        user_text = route.selection_user_text(
            item, effective_text(item, rows[item.item_id]), pool, by_id
        )
        calls.append((item.item_id, user_text, route.wire_ids(len(pool))))
    return records, calls, pools


def command_select(arguments: argparse.Namespace) -> dict[str, Any]:
    root, items, concepts = _load_inputs(arguments)
    prereg = route.load_preregistration(
        inside(root, Path(arguments.preregistration)), arguments.preregistration_sha256
    )
    prompt, pick_relations = prompts.resolve_prompt(prereg["selection"])
    route.preregistration_bindings(prereg, _input_hashes(arguments, root), prompt.sha256)
    records, calls, pools = selection_plan(arguments, items, concepts, prereg)
    max_reason = prereg["selection"]["max_reason_characters"]
    results, meta = _run_calls(
        arguments,
        root,
        calls,
        max_reason_characters=max_reason,
        attempts=prereg["selection"]["local_attempts"],
        prompt=prompt,
        pick_relations=pick_relations,
    )
    for result in results:
        pool = pools[result["key"]]
        wire_to_concept = dict(zip(route.wire_ids(len(pool)), (c for c, _ in pool), strict=True))
        records[result["key"]] = {
            "item_id": result["key"],
            "status": result["status"],
            "pool_ids": [c for c, _ in pool],
            "picks": [wire_to_concept[w] for w in result["picks"]],
            "reason": result["reason"],
            "relations": {wire_to_concept[w]: r for w, r in result["relations"].items()},
            "latency_seconds": result["latency_seconds"],
            "attempts": result["attempts"],
        }
    output = inside(root, Path(arguments.output_dir), base=store_root(root) / "reports")
    ordered = [records[item.item_id] for item in items]
    write_bound(
        output,
        SELECTIONS_NAME,
        ordered,
        {
            "kind": "concept-route-selections",
            "created_utc": _utc(),
            "preregistration_sha256": arguments.preregistration_sha256,
            **meta,
        },
    )
    return {
        "calls": len(results),
        "failed": sum(r["status"] == "failed" for r in results),
        "no_pool": sum(r["status"] == "no_pool" for r in ordered),
        **meta,
    }


def command_report(arguments: argparse.Namespace) -> dict[str, Any]:
    root, items, concepts = _load_inputs(arguments)
    prereg = route.load_preregistration(
        inside(root, Path(arguments.preregistration)), arguments.preregistration_sha256
    )
    rows, _ = load_restorations(Path(arguments.restorations_dir), items)
    rankings, _ = load_rankings(Path(arguments.pool_dir))
    by_id = {c.concept_id: c for c in concepts}
    directory = Path(arguments.selections_dir)
    selections = {
        r["item_id"]: r
        for r in parse_jsonl((directory / SELECTIONS_NAME).read_bytes(), SELECTIONS_NAME)
    }
    selection_meta = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    restoration_meta = json.loads(
        (Path(arguments.restorations_dir) / MANIFEST_NAME).read_text(encoding="utf-8")
    )
    confidence = prereg["pass_bar"]["confidence"]
    k, threshold = prereg["pool"]["k"], prereg["pool"]["threshold"]
    e3 = route.select_report(items, selections, by_id, prereg["pass_bar"], confidence)
    pool_arms = route.pool_report(
        items,
        rankings,
        by_id,
        [k],
        [threshold],
        confidence,
        prereg["pass_bar"].get("gate_classes") or (),
    )
    frozen = route.frozen_items(items)
    restorer = [r["latency_seconds"] for r in rows.values() if r["latency_seconds"] is not None]
    call_latencies = [
        selections[i.item_id]["latency_seconds"]
        for i in frozen
        if selections[i.item_id]["status"] != "no_pool"
    ]
    per_query = [
        (rows[i.item_id]["latency_seconds"] or 0.0) + selections[i.item_id]["latency_seconds"]
        for i in frozen
    ]
    changed = [
        i.item_id
        for i in frozen
        if rankings["E1"][i.item_id][0][0] != rankings["E2"][i.item_id][0][0]
    ]

    def listing(item: route.Item) -> dict[str, Any]:
        record = selections[item.item_id]
        return {
            "id": item.item_id,
            "query": item.raw,
            "kind": item.klass,
            "expected": [by_id[c].label for c in item.expected],
            "restored": effective_text(item, rows[item.item_id]),
            "pool": [by_id[c].label for c in record["pool_ids"]],
            "picks": [by_id[c].label for c in record["picks"]],
            "status": record["status"],
            "reason": record.get("reason"),
            "outcome": e3["rows"][item.item_id]["kind"],
        }

    non_frozen = [i for i in items if i.set_name != "frozen"]
    report: dict[str, Any] = {
        "tuning_set_notice": prereg["tuning_set_notice"],
        "preregistration": {k_: prereg[k_] for k_ in ("pool", "pass_bar", "selection", "inputs")},
        "verdict": "PASS" if e3["gate"]["passes"] else "FAIL",
        "e3": {key: e3[key] for key in ("gate", "classes", "wrong_sibling_errors")},
        "pool_at_chosen": pool_arms,
        "restorer": {
            "statuses": restoration_meta["statuses"],
            "timing": restoration_meta["timing"],
            "model_call_latency_seconds": latency_summary(restorer),
            "e2_changed_top1_queries": changed,
        },
        "latency": {
            "selection_call": route.latency_block(call_latencies),
            "selection_startup_seconds": selection_meta.get("startup_seconds"),
            "restorer_plus_selection_per_frozen_query": route.latency_block(per_query),
            "budget_note": (
                "H200 full-job budget 40 s (decision 386); these are 8 GB values, not H200 figures"
            ),
        },
        "haiku_plan_not_run": {
            "frozen_calls": sum(selections[i.item_id]["status"] != "no_pool" for i in frozen),
            "other_set_calls": sum(
                selections[i.item_id]["status"] != "no_pool" for i in non_frozen
            ),
            "repairs": "at most one per failed reply",
        },
        "context": [listing(i) for i in items if i.set_name == "context"],
        "window": [listing(i) for i in items if i.set_name == "window"],
        "failures": [
            {"id": i.item_id, "attempts": selections[i.item_id].get("attempts")}
            for i in items
            if selections[i.item_id]["status"] == "failed"
        ],
    }
    output = inside(root, Path(arguments.output_dir), base=store_root(root) / "reports")
    output.mkdir(parents=True, exist_ok=False)
    _write_json(output / "report.json", report)
    return {"verdict": report["verdict"], "gate": report["e3"]["gate"]}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, handler: Any, *names: str, inputs: bool = False) -> None:
        child = sub.add_parser(name)
        if inputs:
            _add_inputs(child)
        _add(child, *names)
        child.set_defaults(handler=handler)

    command(
        "concept-texts",
        command_concept_texts,
        "snapshot",
        "expected-snapshot-id",
        "max-characters",
        "output",
    )
    command("freeze-window-prompts", command_freeze_window_prompts, "plan", "output")
    command(
        "restore",
        command_restore,
        "code-root",
        "restorer-profile",
        "chunk-size",
        "cool-down-seconds",
        "output-dir",
        inputs=True,
    )
    command(
        "embed",
        command_embed,
        "profile",
        "snapshot",
        "expected-snapshot-id",
        "restorations-dir",
        "chunk-texts",
        "cool-down-seconds",
        "output-dir",
        inputs=True,
    )
    command(
        "pool",
        command_pool,
        "profile",
        "restorations-dir",
        "ks",
        "thresholds",
        "confidence",
        "gate-classes",
        "output-dir",
        inputs=True,
    )
    vlm = (
        "vlm-profile",
        "vlm-stage",
        "run-id",
        "chunk-calls",
        "cool-down-seconds",
        "call-timeout-seconds",
    )
    command("smoke", command_smoke, "project-root", "max-reason-characters", "output-dir", *vlm)
    bar = (
        "gate-classes",
        "max-false-matches",
        "min-core-recall",
        "confidence",
        "prompt-id",
        "pick-relations",
        "max-reason-characters",
        "local-attempts",
        "set-notice",
    )
    command(
        "preregister",
        command_preregister,
        "restorations-dir",
        "pool-dir",
        "vlm-profile",
        "vlm-stage",
        "ks",
        "thresholds",
        "coverage-target",
        *bar,
        "output",
        inputs=True,
    )
    command(
        "preregister-fixed-pool",
        command_preregister_fixed_pool,
        "restorations-dir",
        "pool-dir",
        "vlm-profile",
        "vlm-stage",
        "pool-from",
        "pool-from-sha256",
        *bar,
        "output",
        inputs=True,
    )
    command(
        "select",
        command_select,
        "restorations-dir",
        "pool-dir",
        "preregistration",
        "preregistration-sha256",
        "output-dir",
        *vlm,
        inputs=True,
    )
    command(
        "report",
        command_report,
        "restorations-dir",
        "pool-dir",
        "preregistration",
        "preregistration-sha256",
        "selections-dir",
        "output-dir",
        inputs=True,
    )
    from . import concept_route_claude as claude

    command(
        "claude-preregister",
        claude.command_claude_preregister,
        "restorations-dir",
        "pool-dir",
        "vlm-profile",
        "card-profile",
        "base-preregistration",
        "base-preregistration-sha256",
        "job-id",
        "max-consecutive-failures",
        "output",
        inputs=True,
    )
    command(
        "claude-select",
        claude.command_claude_select,
        "restorations-dir",
        "pool-dir",
        "preregistration",
        "preregistration-sha256",
        "vlm-profile",
        "card-profile",
        "call-timeout-seconds",
        "output-dir",
        inputs=True,
    )
    command(
        "claude-report",
        claude.command_claude_report,
        "restorations-dir",
        "pool-dir",
        "preregistration",
        "preregistration-sha256",
        "selections-dir",
        "base-selections-dir",
        "output-dir",
        inputs=True,
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    print(json.dumps(arguments.handler(arguments), ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
