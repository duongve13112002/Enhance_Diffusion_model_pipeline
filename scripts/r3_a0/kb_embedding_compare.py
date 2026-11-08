"""R3-PHASE-A0 item e: Gemma vs Qwen embeddings on this knowledge base (CPU, evaluation only).

Records: one per ``database/<folder>``, ``semantic_text_v2`` of label = ``infor.txt`` line 1
and ``Depicts:`` = the rest (mirrors the P2 import proposal; the folders are not importable
yet). Queries: every prompt of the user's set. Each backend is this checkout's production
backend factory with the call shape the managed service uses (Qwen: instruction on queries
only; EmbeddingGemma 2: prompts by role), run in-process on the profile's device.

The gold map (``--keyword-map``) must carry ``status: confirmed`` (the PM confirms it before
any run); ``optional`` folders leave the ranking before scoring. Metrics, overall and per
language group: recall@k over gold groups, MRR,
best-gold minus best-other margin, top score on no-match queries and forbidden hits; no
threshold is fitted.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import math
import re
import sys
import time
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
    load_json,
    load_prompt_set,
    parse_gold,
    rank_metrics,
    require_inside,
    sha256_bytes,
    sha256_file,
)


def backend_factory(value: str):
    """Resolve the explicitly configured project adapter without choosing a model family."""
    module_name, separator, class_name = value.partition(":")
    # Protocol-bound namespace of this project's adapter interface, not a provider selector.
    if (
        not separator
        or not module_name.startswith("image_correction.")
        or any(not part.isidentifier() for part in module_name.split("."))
        or not class_name.isidentifier()
    ):
        raise ValueError("backend_factory_invalid")
    try:
        factory_type = getattr(importlib.import_module(module_name), class_name)
    except (ImportError, AttributeError) as error:
        raise ValueError("backend_factory_unavailable") from error
    if not isinstance(factory_type, type):
        raise ValueError("backend_factory_invalid")
    factory = factory_type()
    if not callable(factory):
        raise ValueError("backend_factory_invalid")
    return factory


def read_folder_record(folder: Path) -> tuple[str, str]:
    """``infor.txt``: first non-empty line is the label, the rest the description."""

    lines = [
        line.strip() for line in (folder / "infor.txt").read_text(encoding="utf-8-sig").splitlines()
    ]
    lines = [line for line in lines if line]
    if len(lines) < 2:
        raise ValueError(f"{folder.name}/infor.txt needs a label line and a description")
    return lines[0], " ".join(lines[1:])


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    if norm == 0.0:
        raise ValueError("zero vector")
    return dot / norm


def validate_map(
    raw: object, case_ids: Sequence[str], folders: Sequence[str]
) -> dict[str, dict[str, object]]:
    if not isinstance(raw, dict) or raw.get("status") != "confirmed":
        raise SystemExit("the keyword map must have status 'confirmed' (PM confirmation first)")
    entries = raw.get("cases")
    if not isinstance(entries, dict) or set(entries) != set(case_ids):
        raise SystemExit("the keyword map must name exactly the prompt-set case ids")
    groups = raw.get("language_groups")
    if not isinstance(groups, dict) or not groups:
        raise SystemExit("the keyword map needs language_groups")
    group_of = {lang: name for name, langs in groups.items() for lang in langs}
    if len(group_of) != sum(len(langs) for langs in groups.values()):
        raise SystemExit("a language is in more than one language group")
    known = set(folders)
    parsed: dict[str, dict[str, object]] = {}
    for case_id, entry in entries.items():
        gold = parse_gold(entry["gold"])
        forbid = tuple(entry.get("forbid", ()))
        optional = tuple(entry.get("optional", ()))
        gold_names = {name for group in gold for name in group}
        names = gold_names | set(forbid) | set(optional)
        if not names <= known:
            raise SystemExit(f"{case_id}: unknown folders {sorted(names - known)}")
        if gold_names & set(forbid):
            raise SystemExit(f"{case_id}: a folder is both gold and forbidden")
        if set(optional) & (gold_names | set(forbid)):
            raise SystemExit(f"{case_id}: an optional folder is also gold or forbidden")
        if entry.get("lang") not in group_of:
            raise SystemExit(f"{case_id}: language {entry.get('lang')!r} is in no language group")
        parsed[case_id] = {
            "gold": gold,
            "forbid": forbid,
            "optional": optional,
            "group": group_of[entry["lang"]],
        }
    return parsed


def score_case(
    ranked: Sequence[tuple[str, float]], entry: dict[str, object], ks: Sequence[int]
) -> dict[str, object]:
    """One query row; optional folders neither help nor hurt, so they leave the ranking."""

    scored = [item for item in ranked if item[0] not in entry["optional"]]
    return {
        "gold": [list(group) for group in entry["gold"]],
        "forbid": list(entry["forbid"]),
        "optional": list(entry["optional"]),
        "group": entry["group"],
        "top5": [list(item) for item in ranked[:5]],
        "metrics": rank_metrics(scored, entry["gold"], entry["forbid"], ks),
    }


def aggregate_by_group(rows: Sequence[dict[str, object]], ks: Sequence[int]) -> dict[str, object]:
    """Overall summary plus one per language group (rows carry ``group``)."""

    names = sorted({str(row["group"]) for row in rows})
    return {
        "all": aggregate(rows, ks),
        "by_language_group": {
            name: aggregate([row for row in rows if row["group"] == name], ks) for name in names
        },
    }


def aggregate(rows: Sequence[dict[str, object]], ks: Sequence[int]) -> dict[str, object]:
    scored = [row for row in rows if row["gold"]]
    none_rows = [row for row in rows if not row["gold"]]

    def mean(values: list[float]) -> float | None:
        return None if not values else round(sum(values) / len(values), 4)

    return {
        "queries": len(rows),
        "gold_queries": len(scored),
        "none_queries": len(none_rows),
        "recall_at": {
            str(k): mean([row["metrics"]["recall_at"][str(k)] for row in scored]) for k in ks
        },
        "mrr": mean([row["metrics"]["reciprocal_rank"] for row in scored]),
        "mean_margin": mean(
            [row["metrics"]["margin"] for row in scored if row["metrics"]["margin"] is not None]
        ),
        "negative_margin_queries": sum(
            1
            for row in scored
            if row["metrics"]["margin"] is not None and row["metrics"]["margin"] < 0
        ),
        "none_top_score_max": max((row["metrics"]["top_score"] for row in none_rows), default=None),
        "none_top_score_mean": mean([row["metrics"]["top_score"] for row in none_rows]),
        "gold_top1_score_mean": mean([row["metrics"]["top_score"] for row in scored]),
        "forbid_hit_queries": sum(1 for row in rows if row["metrics"]["forbid_hits"]),
    }


async def embed(
    encoder_api: str, backend, settings, texts: Sequence[str], role: str
) -> list[tuple[float, ...]]:
    vectors: list[tuple[float, ...]] = []
    size = settings.max_batch_inputs
    for start in range(0, len(texts), size):
        chunk = list(texts[start : start + size])
        if encoder_api == "encode":
            result = await backend.encode(
                chunk, instruction=settings.instruction if role == "query" else None
            )
        elif encoder_api == "encode_role":
            result = await backend.encode_role(chunk, role=role)
        else:
            raise ValueError("encoder_api_invalid")
        vectors.extend(result.vectors)
    if len(vectors) != len(texts):
        raise RuntimeError("backend returned a different number of vectors")
    return vectors


async def embed_managed(encoder_api, factory, settings, texts, role):
    """Use the profile scheduler and every selected device; close on drain or failure."""
    from dataclasses import asdict

    from image_correction.managed_embeddings import ManagedEmbeddingService

    class RoleBackend:
        def __init__(self, backend):
            self.backend = backend

        async def encode(self, inputs, *, instruction):
            if encoder_api == "encode":
                return await self.backend.encode(
                    inputs, instruction=settings.instruction if role == "query" else None
                )
            if encoder_api == "encode_role":
                return await self.backend.encode_role(inputs, role=role)
            raise ValueError("encoder_api_invalid")

        async def encode_role(self, inputs, *, role):
            return await self.encode(inputs, instruction=None)

        async def aclose(self):
            await self.backend.aclose()

    async def selected_factory(worker_settings, *, device_id):
        return RoleBackend(await factory(worker_settings, device_id=device_id))

    chunks = iter(
        enumerate(
            texts[start : start + settings.max_batch_inputs]
            for start in range(0, len(texts), settings.max_batch_inputs)
        )
    )
    results = {}
    async with ManagedEmbeddingService(settings, selected_factory) as service:

        async def worker():
            for index, chunk in chunks:
                result = await service.embed(chunk, input_kind=role)
                results[index] = result.vectors

        async with asyncio.TaskGroup() as group:
            for _ in range(settings.worker_count):
                group.create_task(worker())
        reading = asdict(service.load_reading())
    return [vector for index in sorted(results) for vector in results[index]], reading


async def run(args: argparse.Namespace) -> int:
    root = args.project_root.resolve(strict=True)
    data_root = require_inside(root, args.data_root)
    out = require_inside(root, args.out)
    map_path = require_inside(root, args.keyword_map)

    import image_correction
    from image_correction.config import load_runtime_settings
    from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings
    from image_correction.knowledge_text_projection import AssertionTextFacts, semantic_text_v2

    folders = sorted(path for path in (data_root / "database").iterdir() if path.is_dir())
    names = [folder.name for folder in folders]
    cases = load_prompt_set(data_root)
    gold_map = validate_map(load_json(map_path), [case.case_id for case in cases], names)
    records = []
    for folder in folders:
        label, description = read_folder_record(folder)
        text = semantic_text_v2([AssertionTextFacts(label, (), "depicts", description)], ())
        records.append(
            {"folder": folder.name, "text_sha256": sha256_bytes(text.encode("utf-8")), "text": text}
        )

    resolved = load_runtime_settings(require_inside(root, args.profile), root)
    settings = assemble_knowledge_runtime_settings(resolved).managed_embedding
    if settings is None:
        raise SystemExit("the profile has no managed embedding settings")
    if settings.family != args.backend_family:
        raise SystemExit(f"profile family {settings.family!r} is not the {args.backend} backend")
    # The backends require process-owned Torch precision, established before Torch loads,
    # exactly as the managed embedding server's startup does.
    from image_correction.resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((settings.allow_tf32,), "embedding_server")
    factory = backend_factory(args.backend_factory)

    begin = time.perf_counter()
    documents, document_loads = await embed_managed(
        args.encoder_api, factory, settings, [record["text"] for record in records], "document"
    )
    queries, query_loads = await embed_managed(
        args.encoder_api, factory, settings, [case.text for case in cases], "query"
    )
    embed_seconds = time.perf_counter() - begin
    rows = []
    for case, query in zip(cases, queries, strict=True):
        ranked = sorted(
            (
                (record["folder"], round(cosine(query, document), 6))
                for record, document in zip(records, documents, strict=True)
            ),
            key=lambda item: (-item[1], item[0]),
        )
        rows.append(
            {
                "case_id": case.case_id,
                "query_sha256": sha256_bytes(case.text.encode("utf-8")),
                **score_case(ranked, gold_map[case.case_id], args.ks),
            }
        )
    report = {
        "label": "evaluation-only retrieval comparison; no threshold fitted",
        "backend": args.backend,
        "backend_factory": args.backend_factory,
        "backend_family": settings.family,
        "encoder_api": args.encoder_api,
        "image_correction": str(Path(image_correction.__file__).resolve()),
        "profile": str(args.profile),
        "profile_sha256": sha256_file(require_inside(root, args.profile)),
        "keyword_map_sha256": sha256_file(map_path),
        "model": settings.model,
        "revision": settings.revision,
        "dtype": str(settings.dtype),
        "allow_tf32": settings.allow_tf32,
        "devices": list(settings.device_ids),
        "worker_count": settings.worker_count,
        "dimensions": len(documents[0]),
        "load_readings": {"document": document_loads, "query": query_loads},
        "embed_seconds": round(embed_seconds, 3),
        "records": [{k: v for k, v in record.items() if k != "text"} for record in records],
        "summary": aggregate_by_group(rows, args.ks),
        "queries": rows,
    }
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{args.backend}.json"
    if target.exists():
        raise SystemExit(f"refusing to overwrite {target}")
    target.write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    print(json.dumps({"backend": args.backend, **report["summary"]["all"]}, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--keyword-map", type=Path, required=True)
    parser.add_argument("--backend", required=True, help="report label")
    parser.add_argument("--backend-family", required=True)
    parser.add_argument("--backend-factory", required=True, help="project module:factory class")
    parser.add_argument("--encoder-api", choices=("encode", "encode_role"), required=True)
    parser.add_argument("--ks", type=int, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.backend) is None:
        parser.error("backend_label_invalid")
    if not args.backend_family.strip():
        parser.error("backend_family_invalid")
    if not args.ks or min(args.ks) < 1:
        parser.error("--ks must be positive")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
