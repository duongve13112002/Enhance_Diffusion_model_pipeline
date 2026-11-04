"""Qwen3-VL-Embedding-2B retrieval evaluation (T-VL-EMBED, decision 558; R-261, R-236, R-262).

Three phases, one run directory ``runs/retrieval-eval/vl-embed/<run_id>/``:

``freeze``    reads the production knowledge store read-only, writes the corpus, the pre-registered
              query set, the seeded concept split and the protocol (grid, adopt rule), and hashes
              them into ``freeze.json``. No vector exists at this point; the files become read-only.
``embed``     one arm on one device: ``a0`` (Qwen3-Embedding-0.6B) or ``a1``
              (Qwen3-VL-Embedding-2B), through the family backend factory, never a CPU fallback
              for a GPU profile. It refuses to run when a frozen file changed.
``evaluate``  CPU only. Dense text arms A0/A1, the VL text to image arm A2 and the weighted
              reciprocal-rank fusion A3, overall and per language, per mixed-language family and
              for Vietnamese (accented and unaccented), with Clopper-Pearson bounds and the number
              of queries beside every rate, plus the frozen adopt-rule verdict. It flips no profile.

Comparison scope: the arms compare the embedding component of retrieval (cosine of the query vector
against each asset's document vector or image vector). Production hybrid retrieval adds an FTS5
lexical score that does not depend on the embedding model; it is excluded so the comparison
isolates the model. The fusion implements the same weighted reciprocal-rank formula as
``reference_image_channel.apply_image_channel``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import random
import stat
import sys
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .metrics import latency_summary, leak_matches, rate_with_bounds
from .vl_embed_queries import SPEC_TEXT, QuerySetError, build_rows, validate_rows

# Protocol-bound file names of the run directory.
CORPUS_NAME = "corpus.json"
QUERIES_NAME = "queries.jsonl"
SPLIT_NAME = "split.json"
PROTOCOL_NAME = "protocol.json"
SPEC_NAME = "spec.md"
FREEZE_NAME = "freeze.json"
VECTORS_DIR = "vectors"
REPORT_NAME = "report.json"
SUMMARY_NAME = "report.md"
_FROZEN = (CORPUS_NAME, QUERIES_NAME, SPLIT_NAME, PROTOCOL_NAME, SPEC_NAME)
# Protocol-bound artifact facts: the model's native width and the widths the run compares.
NATIVE_DIMENSIONS = 2048
SLICE_DIMENSIONS = (2048, 1024)
ARMS = ("a0", "a1")
# Pre-registered fusion grid (fitted on the fit concepts only); frozen in protocol.json.
FUSION_GRID: dict[str, list[Any]] = {
    "rrf_k": [10, 30, 60],
    "image_weight": [0.5, 1.0, 2.0],
    "top_k": [3, 5, 10],
}
PROTOCOL_PARAMETERS: dict[str, Any] = {
    "ks": [1, 5],
    "confidence": 0.95,
    "language_margin": 0.02,
    "language_min_queries": 10,
    "query_leak_ngram": 5,
    "native_dimensions": NATIVE_DIMENSIONS,
    "slice_dimensions": list(SLICE_DIMENSIONS),
    "fusion_grid": FUSION_GRID,
}
_CODE_FILES = ("vl_embed_eval.py", "vl_embed_queries.py", "metrics.py")
_STATIC_FORBIDDEN = ("concept-", "asset-", ".jpg", ".jpeg", ".png", ".webp", "sha256")


class EvaluationError(RuntimeError):
    """The run cannot continue: a frozen file changed, a setting is missing or a step failed."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _write_readonly(path: Path, data: bytes) -> None:
    if path.exists():
        raise EvaluationError(f"{path.name} already exists; a frozen file is never rewritten")
    path.write_bytes(data)
    os.chmod(path, stat.S_IREAD)


def _code_hashes() -> dict[str, str]:
    here = Path(__file__).resolve().parent
    return {name: _sha256((here / name).read_bytes()) for name in _CODE_FILES}


def spec_document() -> str:
    protocol = json.dumps(PROTOCOL_PARAMETERS, indent=2, sort_keys=True)
    return f"{SPEC_TEXT}\nProtocol parameters (frozen):\n\n```json\n{protocol}\n```\n"


# ---------------------------------------------------------------- freeze


def _load_heads(database: Path, policy: Any) -> dict[str, list[dict[str, Any]]]:
    # The qualified driver of the profile's knowledge store is the only SQLite chokepoint.
    from image_correction.sqlite_driver import SqliteDriver

    if not database.is_file():
        raise EvaluationError("the knowledge database is missing")
    uri = f"file:{database.as_posix()}?mode=ro&immutable=1"
    records: dict[str, list[dict[str, Any]]] = defaultdict(list)
    connection = SqliteDriver(policy).connect(uri, uri=True)
    try:
        for kind, raw in connection.execute(
            "SELECT r.record_kind, r.record_json FROM knowledge_heads h "
            "JOIN knowledge_records r ON r.version_id = h.version_id"
        ):
            records[str(kind)].append(json.loads(raw))
    finally:
        connection.close()
    return records


def _rights_uses(path: Path) -> Mapping[str, frozenset[Any]]:
    from image_correction.rights_classes import RightsClassUse

    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise EvaluationError("the rights-class map must be a JSON object")
    return {
        str(name): frozenset(RightsClassUse(value) for value in uses) for name, uses in raw.items()
    }


def export_corpus(data_root: Path, rights_path: Path, policy: Any) -> dict[str, Any]:
    """The approved-active assets with their concept, production document text and licence."""

    from image_correction.knowledge_text_projection import AssertionTextFacts, semantic_text_v3
    from image_correction.rights_classes import RightsClassUse, license_class_permits

    records = _load_heads(data_root / "knowledge.sqlite3", policy)
    uses = _rights_uses(rights_path)
    concepts = {item["record_id"]: item["payload"]["concept"] for item in records["concept"]}
    assertions = {item["record_id"]: item["payload"]["assertion"] for item in records["assertion"]}
    policies = {
        item["record_id"]: item["payload"]["rights_policy"] for item in records["rights_policy"]
    }
    assets: list[dict[str, Any]] = []
    for record in records["asset"]:
        if record["lifecycle_state"] != "active" or record["review"]["state"] != "approved":
            continue
        asset = record["payload"]["asset"]
        facts: list[Any] = []
        owners: set[str] = set()
        for assertion_id in asset["assertion_ids"]:
            assertion = assertions[assertion_id]
            concept = concepts[assertion["subject_id"]]
            owners.add(assertion["subject_id"])
            facts.append(
                AssertionTextFacts(
                    preferred_label=concept["preferred_label"],
                    label_values=tuple((concept.get("labels") or {}).values()),
                    predicate=assertion["predicate"],
                    object_or_value=assertion["object_or_value"],
                    description=concept.get("description"),
                )
            )
        if len(owners) != 1:
            raise EvaluationError(f"asset {asset['asset_id']} does not belong to one concept")
        digest = asset["sha256"]
        blob = data_root / "blobs" / digest[:2] / digest
        if _sha256(blob.read_bytes()) != digest:
            raise EvaluationError(f"blob {digest[:12]} does not match its hash")
        license_id = policies[asset["rights_policy_id"]].get("license_id")
        assets.append(
            {
                "asset_id": asset["asset_id"],
                "sha256": digest,
                "content_type": asset["content_type"],
                "concept_id": next(iter(owners)),
                "license_id": license_id,
                "image_permitted": license_class_permits(
                    license_id, RightsClassUse.IMAGE_INDEX, uses
                ),
                "doc_text": semantic_text_v3(tuple(facts), ()),
            }
        )
    assets.sort(key=lambda item: item["asset_id"])
    owned = {item["concept_id"] for item in assets}
    return {
        "concepts": [
            {
                "concept_id": concept_id,
                "preferred_label": concepts[concept_id]["preferred_label"],
                "labels": sorted((concepts[concept_id].get("labels") or {}).values()),
                "description": concepts[concept_id].get("description"),
            }
            for concept_id in sorted(owned)
        ],
        "assets": assets,
    }


def command_freeze(arguments: argparse.Namespace) -> dict[str, Any]:
    out = Path(arguments.out_dir)
    if out.exists():
        raise EvaluationError("the run directory exists; freeze writes a new directory only")
    from image_correction.config import load_runtime_settings

    knowledge = load_runtime_settings(arguments.profile, Path(arguments.root)).settings.knowledge
    if knowledge is None:
        raise EvaluationError("the profile has no knowledge section")
    corpus = export_corpus(
        Path(arguments.data_root), Path(arguments.rights_class_uses), knowledge.store.sqlite_policy
    )
    concepts = corpus["concepts"]
    rows = build_rows()
    labels = {item["concept_id"]: [item["preferred_label"], *item["labels"]] for item in concepts}
    forbidden = [
        *_STATIC_FORBIDDEN,
        *(item["concept_id"] for item in concepts),
        *(item["asset_id"] for item in corpus["assets"]),
    ]
    try:
        validate_rows(rows, labels, forbidden)
    except QuerySetError as error:
        raise EvaluationError(f"query set refused: {error}") from None
    leaks = leak_matches(
        [str(item["description"]) for item in concepts if item["description"]],
        {str(row["query_id"]): [str(row["text"])] for row in rows},
        int(PROTOCOL_PARAMETERS["query_leak_ngram"]),
    )
    if leaks:
        raise EvaluationError(f"queries copy description text: {leaks}")
    ids = sorted(item["concept_id"] for item in concepts)
    if not 0 < arguments.fit_concepts < len(ids):
        raise EvaluationError("fit-concepts must leave concepts on both sides")
    random.Random(arguments.seed).shuffle(ids)
    split = {
        "seed": arguments.seed,
        "fit": sorted(ids[: arguments.fit_concepts]),
        "confirm": sorted(ids[arguments.fit_concepts :]),
    }
    out.mkdir(parents=True)
    payloads = {
        CORPUS_NAME: _json_bytes(corpus),
        QUERIES_NAME: "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows
        ).encode("utf-8"),
        SPLIT_NAME: _json_bytes(split),
        PROTOCOL_NAME: _json_bytes(PROTOCOL_PARAMETERS),
        SPEC_NAME: spec_document().encode("utf-8"),
    }
    for name, data in payloads.items():
        _write_readonly(out / name, data)
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[str(row["language"])] += 1
    manifest = {
        "kind": "vl-embed-freeze-v1",
        "files": {name: _sha256(data) for name, data in payloads.items()},
        "code": _code_hashes(),
        "counts": {
            "concepts": len(concepts),
            "assets": len(corpus["assets"]),
            "image_permitted_assets": sum(1 for a in corpus["assets"] if a["image_permitted"]),
            "queries": len(rows),
            "by_language": dict(sorted(counts.items())),
        },
        "labels": "agent-authored; Vietnamese and other languages not native-reviewed",
    }
    _write_readonly(out / FREEZE_NAME, _json_bytes(manifest))
    return manifest


def verify_freeze(run: Path) -> dict[str, Any]:
    """Refuse a run whose frozen files differ from the hashes recorded before any vector."""

    manifest = json.loads((run / FREEZE_NAME).read_text(encoding="utf-8"))
    for name in _FROZEN:
        if _sha256((run / name).read_bytes()) != manifest["files"][name]:
            raise EvaluationError(f"{name} changed after the freeze")
    if not isinstance(manifest, dict):
        raise EvaluationError("freeze manifest is malformed")
    return manifest


def load_run(run: Path) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    corpus = json.loads((run / CORPUS_NAME).read_text(encoding="utf-8"))
    queries = [
        json.loads(line)
        for line in (run / QUERIES_NAME).read_text(encoding="utf-8").splitlines()
        if line
    ]
    split = json.loads((run / SPLIT_NAME).read_text(encoding="utf-8"))
    return corpus, queries, split


# ---------------------------------------------------------------- embed


def _device_index(device_id: str) -> int | None:
    return int(device_id.removeprefix("CUDA")) if device_id.startswith("CUDA") else None


def _vectors_of(result: Any) -> list[list[float]]:
    vectors = getattr(result, "vectors", result)
    return [[float(value) for value in vector] for vector in vectors]


async def _embed(arguments: argparse.Namespace) -> dict[str, Any]:
    import numpy as np

    from image_correction.config import load_runtime_settings
    from image_correction.embedding_families import (
        QWEN3_EMBEDDING_FAMILY,
        QWEN3_VL_EMBEDDING_FAMILY,
    )
    from image_correction.embedding_inputs import (
        EmbeddingImageLimits,
        EncodedEmbeddingImage,
        decode_embedding_image,
    )
    from image_correction.gpu_lease import (
        EMBEDDING_LEASE_LABEL,
        LeasedBackendFactory,
        gpu_lease_manager_from_settings,
    )
    from image_correction.knowledge_runtime import assemble_embedding_service_settings
    from image_correction.paths import ProjectPaths
    from image_correction.resources import initialize_owned_torch_precision

    run = Path(arguments.run_dir)
    verify_freeze(run)
    corpus, queries, _ = load_run(run)
    root = Path(arguments.root)
    resolved = load_runtime_settings(Path(arguments.profile), root)
    settings, _api = assemble_embedding_service_settings(resolved)
    family = settings.family
    expected = QWEN3_EMBEDDING_FAMILY if arguments.arm == "a0" else QWEN3_VL_EMBEDDING_FAMILY
    if family != expected:
        raise EvaluationError(f"arm {arguments.arm} needs family {expected}, profile has {family}")
    if arguments.arm == "a1" and settings.dimensions != NATIVE_DIMENSIONS:
        raise EvaluationError("arm a1 embeds at the native width; smaller widths are sliced")
    if len(settings.device_ids) != 1:
        raise EvaluationError("the evaluation embeds on exactly one configured device")
    device_id = settings.device_ids[0]
    index = _device_index(device_id)
    gpu_sharing = (
        resolved.settings.embedding.engine.gpu_sharing if resolved.settings.embedding else None
    )
    if index is not None and (gpu_sharing is None or arguments.cool_down_seconds is None):
        raise EvaluationError("a GPU embed needs the profile's host lease and --cool-down-seconds")
    initialize_owned_torch_precision((settings.allow_tf32,), "embedding_server")
    factory: Any
    if family == QWEN3_EMBEDDING_FAMILY:
        from image_correction.qwen_embedding_backend import TransformersQwenEmbeddingBackendFactory

        factory = TransformersQwenEmbeddingBackendFactory()
    else:
        from image_correction.qwen3_vl_embedding_backend import (
            TransformersQwen3VLEmbeddingBackendFactory,
        )

        factory = TransformersQwen3VLEmbeddingBackendFactory()
    if index is not None:
        manager = gpu_lease_manager_from_settings(
            ProjectPaths(root), gpu_sharing, label=EMBEDDING_LEASE_LABEL
        )
        if manager is not None:
            factory = LeasedBackendFactory(factory, manager)
    torch = sys.modules.get("torch")
    if index is not None:
        import torch as torch_module

        torch = torch_module
        # The peak counter exists only once the CUDA context is initialised.
        torch.cuda.init()
        torch.cuda.reset_peak_memory_stats(index)
    meta: dict[str, Any] = {
        "arm": arguments.arm,
        "family": family,
        "model": settings.model,
        "dimensions": settings.dimensions,
        "device_id": device_id,
        # The profile is a project-relative path: it is read against the project root.
        "profile_sha256": _sha256((root / arguments.profile).read_bytes()),
        "code": _code_hashes(),
    }
    started = time.perf_counter()
    backend: Any = await factory(settings, device_id=device_id)
    meta["load_seconds"] = time.perf_counter() - started
    arrays: dict[str, Any] = {}
    since_pause = 0

    async def pause() -> None:
        nonlocal since_pause
        if index is not None and since_pause >= arguments.chunk_texts:
            await asyncio.sleep(arguments.cool_down_seconds)
            since_pause = 0

    async def role(inputs: Sequence[Any], kind: str) -> list[list[float]]:
        nonlocal since_pause
        await pause()
        since_pause += len(inputs)
        if family == QWEN3_EMBEDDING_FAMILY:
            instruction = settings.instruction if kind == "query" else None
            return _vectors_of(await backend.encode(tuple(inputs), instruction=instruction))
        return _vectors_of(await backend.encode_role(tuple(inputs), role=kind))

    try:
        query_latencies: list[float] = []
        query_vectors: list[list[float]] = []
        for row in queries:
            tick = time.perf_counter()
            query_vectors.extend(await role((row["text"],), "query"))
            query_latencies.append(time.perf_counter() - tick)
        arrays["query"] = np.asarray(query_vectors, dtype=np.float32)
        meta["query_latency_seconds"] = latency_summary(query_latencies)
        documents = sorted({asset["doc_text"] for asset in corpus["assets"]})
        document_vectors: list[list[float]] = []
        tick = time.perf_counter()
        for offset in range(0, len(documents), settings.max_batch_inputs):
            document_vectors.extend(
                await role(documents[offset : offset + settings.max_batch_inputs], "document")
            )
        meta["document_seconds"] = time.perf_counter() - tick
        arrays["document"] = np.asarray(document_vectors, dtype=np.float32)
        meta["document_keys"] = [_sha256(text.encode("utf-8")) for text in documents]
        if arguments.arm == "a1":
            limits = EmbeddingImageLimits(
                max_images_per_input=1,
                max_image_bytes=int(settings.max_image_bytes or 0),
                max_image_pixels=int(settings.max_image_pixels or 0),
                allowed_media_types=frozenset(settings.allowed_image_media_types),
            )
            blobs = Path(arguments.data_root) / "blobs"
            permitted = [a for a in corpus["assets"] if a["image_permitted"]]
            seen: dict[str, list[float]] = {}
            image_latencies: list[float] = []
            for asset in permitted:
                digest = asset["sha256"]
                if digest in seen:
                    continue
                data = (blobs / digest[:2] / digest).read_bytes()
                if _sha256(data) != digest:
                    raise EvaluationError(f"blob {digest[:12]} does not match its hash")
                image = decode_embedding_image(
                    EncodedEmbeddingImage(
                        media_type=asset["content_type"], data=data, sha256=digest
                    ),
                    limits,
                )
                tick = time.perf_counter()
                seen[digest] = (await role((image,), "image"))[0]
                image_latencies.append(time.perf_counter() - tick)
            arrays["image"] = np.asarray(list(seen.values()), dtype=np.float32)
            meta["image_keys"] = list(seen)
            meta["image_latency_seconds"] = latency_summary(image_latencies)
        if torch is not None and index is not None:
            torch.cuda.synchronize(index)
            meta["peak_vram_reserved_bytes"] = int(torch.cuda.max_memory_reserved(index))
            meta["peak_vram_allocated_bytes"] = int(torch.cuda.max_memory_allocated(index))
    finally:
        await backend.aclose()
    vectors_dir = run / VECTORS_DIR
    vectors_dir.mkdir(exist_ok=True)
    np.savez(vectors_dir / f"{arguments.arm}.npz", **arrays)
    (vectors_dir / f"{arguments.arm}.json").write_bytes(_json_bytes(meta))
    return meta


def command_embed(arguments: argparse.Namespace) -> dict[str, Any]:
    return asyncio.run(_embed(arguments))


# ---------------------------------------------------------------- evaluate


def _normalised(matrix: Any, width: int) -> Any:
    import numpy as np

    sliced = np.asarray(matrix, dtype=np.float64)[:, :width]
    norms = np.linalg.norm(sliced, axis=1, keepdims=True)
    if not np.all(np.isfinite(norms)) or np.any(norms == 0.0):
        raise EvaluationError("an embedding vector is zero or not finite")
    return sliced / norms


def _order(scores: Any, tie: Any = None) -> Any:
    """Indices best first; equal scores fall back to ``tie`` (higher first), then to index."""

    import numpy as np

    keys = (np.arange(len(scores)),) if tie is None else (np.arange(len(scores)), -tie)
    return np.lexsort((*keys, -scores))


def fuse(
    text_scores: Any,
    image_scores: Any,
    has_image: Any,
    *,
    top_k: int,
    rrf_k: int,
    image_weight: float,
) -> Any:
    """Weighted reciprocal-rank fusion of the text order and the top image hits."""

    import numpy as np

    text_rank = np.empty(len(text_scores), dtype=np.int64)
    text_rank[_order(text_scores)] = np.arange(1, len(text_scores) + 1)
    fused = 1.0 / (rrf_k + text_rank)
    masked = np.where(has_image, image_scores, -np.inf)
    for position, asset in enumerate(_order(masked)[:top_k], start=1):
        if has_image[asset]:
            fused[asset] += image_weight / (rrf_k + position)
    return fused


def _query_outcomes(
    scores: Any,
    tie: Any,
    asset_concepts: Sequence[str],
    gold: Sequence[str],
    eligible: Any,
) -> list[dict[str, Any]]:
    """Per query: first gold asset rank, first gold concept rank, top-1 correctness and score."""

    outcomes = []
    for row, concept in enumerate(gold):
        masked = scores[row].copy()
        masked[~eligible] = -math.inf
        order = [i for i in _order(masked, None if tie is None else tie[row]) if eligible[i]]
        asset_rank = next(
            (rank for rank, i in enumerate(order, 1) if asset_concepts[i] == concept), None
        )
        seen: list[str] = []
        for i in order:
            if asset_concepts[i] not in seen:
                seen.append(asset_concepts[i])
        outcomes.append(
            {
                "asset_rank": asset_rank,
                "concept_rank": seen.index(concept) + 1 if concept in seen else None,
                "top_score": float(scores[row][order[0]]),
            }
        )
    return outcomes


def _slices(row: Mapping[str, Any]) -> list[str]:
    names = ["overall", f"lang:{row['language']}"]
    language = row["language"]
    if language in {"vi", "vi_plain"}:
        names.append("vietnamese")
    if language == "mixed":
        names.append("mixed")
        family = str(row["mix_family"])
        names.append(f"mix_family:{family}")
        names.append("mixed_with_vi" if "vi" in family.split("+") else "mixed_without_vi")
    return names


def _summarise(
    queries: Sequence[Mapping[str, Any]],
    outcomes: Sequence[Mapping[str, Any]],
    side: Sequence[str],
    confidence: float,
) -> dict[str, dict[str, Any]]:
    """slice -> counts, Recall@1/@5 with bounds and MRR (asset and concept level)."""

    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row, outcome, where in zip(queries, outcomes, side, strict=True):
        for name in _slices(row):
            grouped[f"{where}|{name}"].append(outcome)
            grouped[f"all|{name}"].append(outcome)
    table: dict[str, dict[str, Any]] = {}
    for key in sorted(grouped):
        items = grouped[key]
        entry: dict[str, Any] = {"queries": len(items)}
        for level in ("asset", "concept"):
            ranks = [item[f"{level}_rank"] for item in items]
            entry[level] = {
                "recall_at_1": rate_with_bounds(sum(r == 1 for r in ranks), len(ranks), confidence),
                "recall_at_5": rate_with_bounds(
                    sum(r is not None and r <= 5 for r in ranks), len(ranks), confidence
                ),
                "mrr": sum(0.0 if r is None else 1.0 / r for r in ranks) / len(ranks),
            }
        entry["wrong_top1"] = rate_with_bounds(
            sum(item["asset_rank"] != 1 for item in items), len(items), confidence
        )
        table[key] = entry
    return table


def _recall(table: Mapping[str, Any], key: str, measure: str) -> float | None:
    entry = table.get(key)
    return None if entry is None else entry["asset"][measure]["rate"]


def _score_key(outcomes: Sequence[Mapping[str, Any]]) -> tuple[float, float, float]:
    count = len(outcomes)
    ranks = [item["asset_rank"] for item in outcomes]
    return (
        sum(r == 1 for r in ranks) / count,
        sum(r is not None and r <= 5 for r in ranks) / count,
        sum(0.0 if r is None else 1.0 / r for r in ranks) / count,
    )


def _grid() -> list[dict[str, Any]]:
    return [
        {"rrf_k": k, "image_weight": w, "top_k": t}
        for k in FUSION_GRID["rrf_k"]
        for w in FUSION_GRID["image_weight"]
        for t in FUSION_GRID["top_k"]
    ]


def _verdict(tables: Mapping[str, Any], margin: float, minimum: int) -> dict[str, Any]:
    """The frozen adopt rule on the confirm split; it only reports and flips nothing."""

    def values(arm: str, key: str) -> tuple[float | None, float | None]:
        return (
            _recall(tables[arm], f"confirm|{key}", "recall_at_1"),
            _recall(tables[arm], f"confirm|{key}", "recall_at_5"),
        )

    def at_least(candidate: str, baselines: Sequence[str], key: str) -> bool:
        first, fifth = values(candidate, key)
        if first is None or fifth is None:
            return False
        for base in baselines:
            base_first, base_fifth = values(base, key)
            if base_first is None or base_fifth is None:
                return False
            if first < base_first or fifth < base_fifth:
                return False
        return True

    def worse_languages(candidate: str, baseline: str) -> list[dict[str, Any]]:
        found = []
        for key, entry in tables[candidate].items():
            where, _, name = key.partition("|")
            if where != "confirm" or not name.startswith("lang:") or entry["queries"] < minimum:
                continue
            ours = _recall(tables[candidate], key, "recall_at_5")
            theirs = _recall(tables[baseline], key, "recall_at_5")
            if ours is not None and theirs is not None and ours < theirs - margin:
                found.append(
                    {
                        "slice": name,
                        "queries": entry["queries"],
                        "candidate": ours,
                        "baseline": theirs,
                    }
                )
        return found

    def wrong(arm: str) -> float | None:
        entry = tables[arm].get("confirm|overall")
        return None if entry is None else entry["wrong_top1"]["rate"]

    verdict: dict[str, Any] = {}
    for arm in (name for name in tables if name.startswith("a1_")):
        checks = {
            "overall": at_least(arm, ["a0"], "overall"),
            "vietnamese": at_least(arm, ["a0"], "vietnamese"),
            "vi_accented": at_least(arm, ["a0"], "lang:vi"),
            "vi_unaccented": at_least(arm, ["a0"], "lang:vi_plain"),
        }
        languages = worse_languages(arm, "a0")
        verdict[arm] = {
            "text_default_candidate": all(checks.values()),
            "checks": checks,
            "languages_more_than_margin_worse_need_written_cause": languages,
        }
    for arm in (name for name in tables if name.startswith("a3_")):
        width = arm.split("_")[1]
        peers = ["a0", f"a1_{width}"]
        verdict[arm] = {
            "image_channel_default_on_candidate": all(
                at_least(arm, peers, key) for key in ("overall", "vietnamese")
            )
            and (wrong(arm) or 0.0) <= min(wrong(peer) or 0.0 for peer in peers),
            "wrong_top1": wrong(arm),
        }
    return verdict


def _markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# T-VL-EMBED evaluation report",
        "",
        f"Queries {report['counts']['queries']}, concepts {report['counts']['concepts']}, "
        f"assets {report['counts']['assets']} (image-indexable "
        f"{report['counts']['image_permitted_assets']}). Labels: {report['labels']}.",
        "",
    ]
    for arm, table in report["tables"].items():
        lines += [
            f"## {arm}",
            "",
            "| split | slice | n | R@1 | R@5 | MRR | concept R@1 |",
            "|---|---|---|---|---|---|---|",
        ]
        for key, entry in table.items():
            where, _, name = key.partition("|")
            first = entry["asset"]["recall_at_1"]["rate"]
            fifth = entry["asset"]["recall_at_5"]["rate"]
            concept = entry["concept"]["recall_at_1"]["rate"]
            lines.append(
                f"| {where} | {name} | {entry['queries']} | {first:.3f} | {fifth:.3f} | "
                f"{entry['asset']['mrr']:.3f} | {concept:.3f} |"
            )
        lines.append("")
    lines += [
        "## Verdict (frozen adopt rule, confirm split)",
        "",
        "```json",
        json.dumps(report["verdict"], indent=2, sort_keys=True),
        "```",
        "",
    ]
    return "\n".join(lines)


def command_evaluate(arguments: argparse.Namespace) -> dict[str, Any]:
    import numpy as np

    run = Path(arguments.run_dir)
    manifest = verify_freeze(run)
    corpus, queries, split = load_run(run)
    parameters = json.loads((run / PROTOCOL_NAME).read_text(encoding="utf-8"))
    confidence = float(parameters["confidence"])
    assets = corpus["assets"]
    concept_of = [asset["concept_id"] for asset in assets]
    gold = [row["concept_id"] for row in queries]
    side = ["fit" if concept in set(split["fit"]) else "confirm" for concept in gold]
    everyone = np.ones(len(assets), dtype=bool)
    has_image = np.array([asset["image_permitted"] for asset in assets], dtype=bool)
    data: dict[str, Any] = {}
    meta: dict[str, Any] = {}
    for arm in ARMS:
        loaded = np.load(run / VECTORS_DIR / f"{arm}.npz")
        data[arm] = {name: loaded[name] for name in loaded.files}
        meta[arm] = json.loads((run / VECTORS_DIR / f"{arm}.json").read_text(encoding="utf-8"))

    def document_matrix(arm: str, width: int) -> Any:
        keys = {key: i for i, key in enumerate(meta[arm]["document_keys"])}
        rows = [data[arm]["document"][keys[_sha256(a["doc_text"].encode("utf-8"))]] for a in assets]
        return _normalised(np.asarray(rows), width)

    def image_matrix(width: int) -> Any:
        keys = {key: i for i, key in enumerate(meta["a1"]["image_keys"])}
        dimension = data["a1"]["image"].shape[1]
        rows = [
            data["a1"]["image"][keys[a["sha256"]]] if a["image_permitted"] else np.zeros(dimension)
            for a in assets
        ]
        result = np.asarray(rows, dtype=np.float64)[:, :width]
        norms = np.linalg.norm(result, axis=1, keepdims=True)
        return np.where(norms > 0.0, result / np.where(norms > 0.0, norms, 1.0), 0.0)

    arms: dict[str, tuple[Any, Any]] = {}
    fusion: dict[str, Any] = {}
    a0_width = data["a0"]["query"].shape[1]
    arms["a0"] = (
        _normalised(data["a0"]["query"], a0_width) @ document_matrix("a0", a0_width).T,
        None,
    )
    for width in SLICE_DIMENSIONS:
        query = _normalised(data["a1"]["query"], width)
        text = query @ document_matrix("a1", width).T
        image = query @ image_matrix(width).T
        arms[f"a1_{width}"] = (text, None)
        arms[f"a2_{width}"] = (image, None)
        best: tuple[tuple[float, float, float], dict[str, Any]] | None = None
        fit_rows = [i for i, where in enumerate(side) if where == "fit"]
        for candidate in _grid():
            fused = np.stack(
                [fuse(text[i], image[i], has_image, **candidate) for i in range(len(queries))]
            )
            outcomes = _query_outcomes(
                fused[fit_rows], text[fit_rows], concept_of, [gold[i] for i in fit_rows], everyone
            )
            score = _score_key(outcomes)
            if best is None or score > best[0]:
                best = (score, candidate)
        if best is None:
            raise EvaluationError("the fusion grid is empty")
        chosen = best[1]
        fusion[str(width)] = {"chosen": chosen, "fit_scores": list(best[0])}
        arms[f"a3_{width}"] = (
            np.stack([fuse(text[i], image[i], has_image, **chosen) for i in range(len(queries))]),
            text,
        )
    tables: dict[str, Any] = {}
    for name, (scores, tie) in arms.items():
        eligible = has_image if name.startswith("a2_") else everyone
        outcomes = _query_outcomes(scores, tie, concept_of, gold, eligible)
        tables[name] = _summarise(queries, outcomes, side, confidence)
    report = {
        "kind": "vl-embed-report-v1",
        "freeze_sha256": _sha256((run / FREEZE_NAME).read_bytes()),
        "counts": manifest["counts"],
        "labels": manifest["labels"],
        "fusion": fusion,
        "embedding": {
            arm: {k: v for k, v in meta[arm].items() if not k.endswith("_keys")} for arm in ARMS
        },
        "tables": tables,
        "verdict": _verdict(
            tables, float(parameters["language_margin"]), int(parameters["language_min_queries"])
        ),
        "scope": "dense embedding component only; lexical channel excluded (same in every arm)",
        "code": _code_hashes(),
    }
    (run / REPORT_NAME).write_bytes(_json_bytes(report))
    (run / SUMMARY_NAME).write_text(_markdown(report), encoding="utf-8")
    return report


# ---------------------------------------------------------------- cli


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0] if __doc__ else None)
    commands = parser.add_subparsers(dest="command", required=True)
    freeze = commands.add_parser("freeze", help="export the corpus and freeze the query set")
    freeze.add_argument("--data-root", required=True, help="directory with knowledge.sqlite3")
    freeze.add_argument(
        "--profile", required=True, help="profile whose knowledge.store SQLite policy opens it"
    )
    freeze.add_argument("--root", required=True, help="project root of that profile")
    freeze.add_argument("--out-dir", required=True)
    freeze.add_argument("--rights-class-uses", required=True, help="local JSON class -> uses")
    freeze.add_argument("--seed", type=int, required=True)
    freeze.add_argument("--fit-concepts", type=int, required=True)
    embed = commands.add_parser("embed", help="embed one arm on one device")
    embed.add_argument("--run-dir", required=True)
    embed.add_argument("--arm", choices=ARMS, required=True)
    embed.add_argument("--profile", required=True, help="embed-serve profile of the arm's family")
    embed.add_argument("--root", required=True, help="project root holding models/")
    embed.add_argument("--data-root", required=True, help="directory with blobs/")
    embed.add_argument("--chunk-texts", type=int, required=True)
    embed.add_argument("--cool-down-seconds", type=float, default=None)
    evaluate = commands.add_parser("evaluate", help="score the arms and print the verdict")
    evaluate.add_argument("--run-dir", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    handlers = {
        "freeze": command_freeze,
        "embed": command_embed,
        "evaluate": command_evaluate,
    }
    try:
        result = handlers[arguments.command](arguments)
    except EvaluationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if arguments.command == "evaluate":
        print((Path(arguments.run_dir) / SUMMARY_NAME).read_text(encoding="utf-8"))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
