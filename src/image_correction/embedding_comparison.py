"""R3-E3 evaluation contracts and dense retrieval statistics (no production defaults)."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from statistics import fmean, pstdev
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    model_validator,
)

from .paths import resolve_project_path

# Protocol-bound evaluation vocabulary and numerical vector safety invariant.
Family = Literal["qwen3_embedding", "embeddinggemma2"]
Split = Literal["calibration", "confirmation"]
PositiveInt = Annotated[StrictInt, Field(gt=0)]
Seconds = Annotated[StrictFloat, Field(gt=0.0, allow_inf_nan=False)]
Fraction = Annotated[StrictFloat, Field(gt=0.0, lt=1.0, allow_inf_nan=False)]


class EvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class BackendConfig(EvaluationModel):
    family: Family
    profile: str
    interpreter: str
    port: StrictInt = Field(ge=1024, le=65535)


class CalibrationConfig(EvaluationModel):
    negative_quantile: Fraction
    positive_quantile: Fraction
    clean_gap: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    gap_fraction: Fraction
    alpha: Fraction
    max_far_upper: Fraction
    minimum_useful_recall: Fraction
    bootstrap_repetitions: PositiveInt
    bootstrap_seed: StrictInt = Field(ge=0)
    bootstrap_low: Fraction
    bootstrap_high: Fraction
    maximum_threshold_sd: Seconds
    category_max_far: Fraction
    confirmation_max_far: Fraction
    confirmation_min_recall: Fraction
    language_gap_warning: Seconds

    @model_validator(mode="after")
    def consistent(self) -> CalibrationConfig:
        if self.bootstrap_low >= self.bootstrap_high:
            raise ValueError("bootstrap interval must be ordered")
        return self


def reference_precision_name(device: str, dtype: str, allow_tf32: bool) -> str:
    """Protocol-bound reference identity for validated or verified precision."""
    return f"{device}-{dtype}" + ("-tf32" if device == "cuda" and allow_tf32 else "")


class ReferenceConfig(EvaluationModel):
    """Gemma comparison reference; all deployment choices are explicit in the profile."""

    enabled: StrictBool
    device: Literal["cuda", "cpu"]
    dtype: Literal["float32", "bfloat16"]
    allow_tf32: StrictBool

    @property
    def precision_name(self) -> str:
        return reference_precision_name(self.device, self.dtype, self.allow_tf32)

    @property
    def result_key(self) -> str:
        return f"gemma-reference-{self.precision_name}"


class ComparisonConfig(EvaluationModel):
    schema_version: Literal["r3-e3-v1"]
    source_root: str
    dataset: str
    dataset_manifest: str
    sanity_dataset: str
    backends: list[BackendConfig] = Field(min_length=2, max_length=2)
    k_values: list[PositiveInt] = Field(min_length=1)
    query_limit: PositiveInt
    batch_size: PositiveInt
    concurrency: StrictInt = Field(ge=2, le=4)
    gemma_arms: list[Literal["baseline", "titled"]] = Field(min_length=2, max_length=2)
    text_forms: list[Literal["canonical_json_v1", "prose_v1"]] = Field(min_length=2, max_length=2)
    qwen_candidate_instruction: str = Field(min_length=1)
    embedding_passes: StrictInt = Field(ge=2, le=2)
    reference: ReferenceConfig
    gemma_mrl_dimensions: list[StrictInt]
    warmup_count: StrictInt = Field(ge=0)
    latency_repetitions: PositiveInt
    latency_batch_sizes: list[PositiveInt] = Field(min_length=1)
    startup_seconds: Seconds
    request_seconds: Seconds
    shutdown_seconds: Seconds
    poll_seconds: Seconds
    resource_probe_seconds: Seconds
    sample_seconds: Seconds
    cooldown_seconds: StrictFloat = Field(ge=300.0, allow_inf_nan=False)
    lease_seconds: Seconds
    baseline_max_mib: StrictInt = Field(ge=0)
    return_tolerance_mib: StrictInt = Field(ge=0)
    unit_norm_tolerance: Fraction
    output_parent: str
    temp_parent: str
    cache_parent: str
    calibration: CalibrationConfig

    @model_validator(mode="after")
    def consistent(self) -> ComparisonConfig:
        if [b.family for b in self.backends] != ["qwen3_embedding", "embeddinggemma2"]:
            raise ValueError("run Qwen then Gemma, exactly once each")
        if len({b.port for b in self.backends}) != 2:
            raise ValueError("backend ports must differ")
        if self.gemma_arms != ["baseline", "titled"]:
            raise ValueError("Gemma needs baseline then titled")
        if self.text_forms != ["canonical_json_v1", "prose_v1"]:
            raise ValueError("evaluate both frozen text forms in order")
        if self.k_values != sorted(set(self.k_values)):
            raise ValueError("k values must be ordered and unique")
        if self.gemma_mrl_dimensions != [512, 256]:
            raise ValueError("offline Gemma MRL analysis must include 512 and 256")
        if self.poll_seconds > min(self.startup_seconds, self.shutdown_seconds):
            raise ValueError("poll interval exceeds lifecycle deadline")
        if self.sample_seconds > self.request_seconds:
            raise ValueError("sampling interval exceeds request deadline")
        if self.lease_seconds >= self.request_seconds:
            raise ValueError("lease timeout must fit inside request deadline")
        if len(set(self.latency_batch_sizes)) != len(self.latency_batch_sizes):
            raise ValueError("latency batch sizes must be unique")
        return self

    def resolve_paths(self, root: Path) -> dict[str, Path]:
        paths = {
            name: resolve_project_path(
                root, getattr(self, name), require_exists=name == "source_root"
            )
            for name in ("source_root", "dataset", "dataset_manifest", "sanity_dataset")
        }
        if not (paths["source_root"] / "src/image_correction/__init__.py").is_file():
            raise ValueError("source_root must hold the selected implementation")
        for backend in self.backends:
            paths[backend.family + "_profile"] = resolve_project_path(root, backend.profile)
            profile = paths[backend.family + "_profile"]
            if not any(
                profile.is_relative_to(directory)
                for directory in (root.resolve() / "configs", paths["source_root"] / "configs")
            ):
                raise ValueError("base profile must be inside canonical or selected source configs")
            paths[backend.family + "_interpreter"] = resolve_project_path(
                root, backend.interpreter, require_exists=True
            )
        paths["output_parent"] = resolve_project_path(
            root, self.output_parent, approved_directories={"runs"}
        )
        if not paths["output_parent"].is_relative_to(root.resolve() / "runs/r3-e3"):
            raise ValueError("live evidence must stay under runs/r3-e3")
        paths["temp_parent"] = resolve_project_path(
            root, self.temp_parent, approved_directories={".tmp"}
        )
        paths["cache_parent"] = resolve_project_path(
            root, self.cache_parent, approved_directories={".cache"}
        )
        for path in paths.values():
            if ".secrets" in path.relative_to(root.resolve()).parts:
                raise ValueError("evaluation input must not name secrets")
        return paths


class Record(EvaluationModel):
    kind: Literal["record"]
    id: str
    title: str
    alias_vi: str
    category: str
    facets: dict[str, str]
    description: str
    siblings: list[str]
    split: Split
    synthetic_test_data: Literal[True]

    def text(self, form: str) -> str:
        if form == "prose_v1":
            return (
                f"{self.title}. Vietnamese alias: {self.alias_vi}. Category: {self.category}. "
                + "; ".join(f"{k}: {v}" for k, v in sorted(self.facets.items()))
                + f". {self.description} Synthetic evaluation specification."
            )
        if form != "canonical_json_v1":
            raise ValueError("unknown text form")
        return canonical_bytes(
            {
                "domain": {"category": self.category},
                "asset": {"display_name": self.title, "aliases": [self.alias_vi]},
                "applicability": self.facets,
                "evidence": {"description": self.description, "synthetic_test_data": True},
                "rights": {"evaluation_only": True},
                "transfer": {"identity": "synthetic_specification"},
            }
        ).decode()


class Query(EvaluationModel):
    kind: Literal["query"]
    id: str
    text: str
    category: str
    phrasing: str
    label: Literal["positive", "near_miss", "no_match"]
    acceptable: list[str]
    near_miss: list[str]
    cluster: str
    split: Split
    synthetic_test_data: Literal[True]

    @model_validator(mode="after")
    def labels(self) -> Query:
        if bool(self.acceptable) != (self.label == "positive"):
            raise ValueError("positive labels alone need acceptable records")
        if set(self.acceptable) & set(self.near_miss):
            raise ValueError("match and near-miss labels overlap")
        return self


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def load_dataset(path: Path | bytes) -> tuple[list[Record], list[Query]]:
    """Parse one buffer; byte callers never reopen a verified snapshot by path."""
    records, queries = [], []
    encoded = path if isinstance(path, bytes) else path.read_bytes()
    for line in encoded.decode("utf-8").splitlines():
        raw = json.loads(line)
        if raw.get("kind") == "record":
            records.append(Record.model_validate(raw))
        elif raw.get("kind") == "query":
            queries.append(Query.model_validate(raw))
        else:
            raise ValueError("unknown evaluation row")
    ids = {r.id for r in records}
    if len(ids) != len(records) or len({q.id for q in queries}) != len(queries):
        raise ValueError("duplicate evaluation ids")
    if not records or not queries:
        raise ValueError("empty evaluation data")
    split = {r.id: r.split for r in records}
    for query in queries:
        if not set(query.acceptable + query.near_miss) <= ids:
            raise ValueError("unknown label target")
        if any(split[r] != query.split for r in query.acceptable):
            raise ValueError("object phrasings cross the frozen split")
    return records, queries


def verify_dataset_manifest(path: Path | bytes, dataset: Path | bytes) -> None:
    manifest_bytes = path if isinstance(path, bytes) else path.read_bytes()
    dataset_bytes = dataset if isinstance(dataset, bytes) else dataset.read_bytes()
    raw = json.loads(manifest_bytes)
    if raw["sha256"] != hashlib.sha256(dataset_bytes).hexdigest():
        raise ValueError("frozen dataset hash mismatch")
    records, queries = load_dataset(dataset_bytes)
    counts = {
        label: sum(q.label == label for q in queries)
        for label in ("positive", "near_miss", "no_match")
    }
    if len(records) != 48 or counts != {"positive": 192, "near_miss": 24, "no_match": 80}:
        raise ValueError("dataset does not satisfy N059 counts")
    if sum(r.split == "calibration" for r in records) != 36:
        raise ValueError("object split does not satisfy N059")
    if sum(q.label == "no_match" and q.split == "calibration" for q in queries) != 56:
        raise ValueError("negative split does not satisfy N059")


def quantile(values: Sequence[float], p: float) -> float:
    if not values or not 0 <= p <= 1 or any(not math.isfinite(v) for v in values):
        raise ValueError("quantile needs finite values and a probability")
    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    low = math.floor(position)
    high = math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def distribution(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "status": "not_available"}
    return {
        "count": len(values),
        "mean": fmean(values),
        "sd": pstdev(values),
        "min": min(values),
        "p05": quantile(values, 0.05),
        "p10": quantile(values, 0.1),
        "p50": quantile(values, 0.5),
        "p95": quantile(values, 0.95),
        "max": max(values),
    }


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or len(a) != len(b) or any(not math.isfinite(v) for v in (*a, *b)):
        raise ValueError("invalid cosine vectors")
    denominator = math.sqrt(sum(v * v for v in a) * sum(v * v for v in b))
    if denominator == 0:
        raise ValueError("zero cosine vector")
    return max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b, strict=True)) / denominator))


def score_rows(
    records: Sequence[Record],
    queries: Sequence[Query],
    docs: Sequence[Sequence[float]],
    vectors: Sequence[Sequence[float]],
    ks: Sequence[int],
) -> list[dict[str, Any]]:
    if len(records) != len(docs) or len(queries) != len(vectors):
        raise ValueError("embedding counts disagree")
    rows = []
    for query, vector in zip(queries, vectors, strict=True):
        scores = {r.id: cosine(vector, d) for r, d in zip(records, docs, strict=True)}
        ranked = sorted(scores, key=lambda key: (-scores[key], key))
        relevant = set(query.acceptable)
        ranks = [i for i, key in enumerate(ranked, 1) if key in relevant]
        recalls = (
            {str(k): sum(key in relevant for key in ranked[:k]) / len(relevant) for k in ks}
            if relevant
            else {}
        )
        dcg = sum(1 / math.log2(i + 1) for i in ranks if i <= 10)
        idcg = sum(1 / math.log2(i + 1) for i in range(1, min(len(relevant), 10) + 1))
        rows.append(
            {
                "query": query.model_dump(),
                "scores": scores,
                "ranking": ranked,
                "s1": scores[ranked[0]],
                "s_true": max((scores[k] for k in relevant), default=None),
                "s_near": max((scores[k] for k in query.near_miss), default=None),
                "recall": recalls,
                "rr": 1 / ranks[0] if ranks else 0.0,
                "ndcg10": dcg / idcg if idcg else None,
            }
        )
    return rows


def ranking_metrics(rows: Sequence[dict[str, Any]], ks: Sequence[int]) -> dict[str, Any]:
    positives = [r for r in rows if r["query"]["label"] == "positive"]
    return {
        "positive_queries": len(positives),
        "recall": {str(k): fmean(r["recall"][str(k)] for r in positives) for k in ks}
        if positives
        else {},
        "mrr": fmean(r["rr"] for r in positives) if positives else None,
        "ndcg10": fmean(r["ndcg10"] for r in positives) if positives else None,
    }


@lru_cache(maxsize=1024)  # Safety-bound memory cap for repeated exact-count inversions.
def binomial_upper(x: int, n: int, alpha: float) -> float:
    """Exact one-sided Clopper-Pearson bound, finite binomial CDF inversion."""
    if not 0 <= x <= n or n < 1 or not 0 < alpha < 1:
        raise ValueError("invalid binomial counts")
    if x == n:
        return 1.0
    low, high = 0.0, 1.0
    # Safety-bound numerical convergence; not a deployment choice.
    for _ in range(80):
        p = (low + high) / 2
        cdf = sum(math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(x + 1))
        if cdf > alpha:
            low = p
        else:
            high = p
    return (low + high) / 2


def proportion(successes: int, total: int, alpha: float) -> dict[str, Any]:
    if not total:
        return {"n": 0, "status": "not_available"}
    return {
        "x": successes,
        "n": total,
        "rate": successes / total,
        "one_sided_lower": 1 - binomial_upper(total - successes, total, alpha),
        "one_sided_upper": binomial_upper(successes, total, alpha),
    }


def fit_threshold(
    positive: Sequence[float], negative: Sequence[float], cfg: CalibrationConfig
) -> dict[str, Any]:
    if not positive or not negative:
        return {"status": "insufficient_data", "threshold": None}
    n95 = quantile(negative, cfg.negative_quantile)
    p10 = quantile(positive, cfg.positive_quantile)
    gap = p10 - n95
    status = "clean_gap" if gap >= cfg.clean_gap else "weak_separation"
    threshold: float | None = n95 + cfg.gap_fraction * gap if status == "clean_gap" else None
    if threshold is None:
        # Inclusive A2 admission: count ties together; no nextafter escape hatch.
        for candidate in sorted({*positive, *negative}):
            count = sum(value >= candidate for value in negative)
            if binomial_upper(count, len(negative), cfg.alpha) <= cfg.max_far_upper:
                threshold = candidate
                break
    recall = sum(s >= threshold for s in positive) / len(positive) if threshold is not None else 0.0
    if threshold is None or recall < cfg.minimum_useful_recall:
        status = "not_useful"
    return {
        "status": status,
        "threshold": threshold,
        "N95": n95,
        "P10": p10,
        "gap": gap,
        "recall": recall,
        "far": proportion(sum(v >= threshold for v in negative), len(negative), cfg.alpha)
        if threshold is not None
        else None,
    }


def operating_counts(
    rows: Sequence[dict[str, Any]], threshold: float, cfg: CalibrationConfig
) -> dict[str, Any]:
    objects: dict[str, list[bool]] = defaultdict(list)
    positives = [r for r in rows if r["query"]["label"] == "positive"]
    negatives = [r for r in rows if r["query"]["label"] == "no_match"]
    for row in positives:
        objects[row["query"]["cluster"]].append(row["s_true"] >= threshold)
    return {
        "far": proportion(sum(r["s1"] >= threshold for r in negatives), len(negatives), cfg.alpha),
        "query_recall": proportion(
            sum(r["s_true"] >= threshold for r in positives), len(positives), cfg.alpha
        ),
        "object_recall_all_phrasings": proportion(
            sum(all(v) for v in objects.values()), len(objects), cfg.alpha
        ),
        "near_miss_admission_before_gates": sum(
            r["s1"] >= threshold for r in rows if r["query"]["label"] == "near_miss"
        ),
    }


def calibrate(rows: Sequence[dict[str, Any]], cfg: CalibrationConfig) -> dict[str, Any]:
    calibration = [r for r in rows if r["query"]["split"] == "calibration"]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    negatives = []
    for row in calibration:
        if row["query"]["label"] == "positive":
            groups[row["query"]["cluster"]].append(row)
        elif row["query"]["label"] == "no_match":
            negatives.append(row)
    fitted = fit_threshold(
        [r["s_true"] for g in groups.values() for r in g], [r["s1"] for r in negatives], cfg
    )
    if fitted["threshold"] is None or fitted["status"] == "not_useful":
        return {"fit": fitted, "confirmation": "not_run: calibration not useful"}
    rng = random.Random(cfg.bootstrap_seed)
    thresholds = []
    bootstrap_failed = 0
    clusters = list(groups.values())
    for _ in range(cfg.bootstrap_repetitions):
        p = [r["s_true"] for _ in clusters for r in rng.choice(clusters)]
        n = [rng.choice(negatives)["s1"] for _ in negatives]
        result = fit_threshold(p, n, cfg)
        if result["threshold"] is None or result["status"] == "not_useful":
            bootstrap_failed += 1
        else:
            thresholds.append(result["threshold"])
    stability = {
        "repetitions": cfg.bootstrap_repetitions,
        "failed": bootstrap_failed,
        "distribution": distribution(thresholds),
        "interval": [
            quantile(thresholds, cfg.bootstrap_low),
            quantile(thresholds, cfg.bootstrap_high),
        ]
        if thresholds
        else None,
        "stable": bool(thresholds)
        and not bootstrap_failed
        and pstdev(thresholds) <= cfg.maximum_threshold_sd,
        "raw_thresholds": thresholds,
    }
    categories = sorted(
        {r["query"]["category"] for r in calibration if r["query"]["category"] != "out_of_domain"}
    )
    leave_out = {}
    for category in categories:
        training = [r for r in calibration if r["query"]["category"] != category]
        refit = fit_threshold(
            [r["s_true"] for r in training if r["query"]["label"] == "positive"],
            [r["s1"] for r in training if r["query"]["label"] == "no_match"],
            cfg,
        )
        held = [r for r in calibration if r["query"]["category"] == category]
        counts = (
            operating_counts(held, refit["threshold"], cfg)
            if refit["threshold"] is not None
            else {}
        )
        leave_out[category] = {
            "fit": refit,
            "held": counts,
            "passed": bool(counts) and counts["far"].get("rate", 1) <= cfg.category_max_far,
        }
    threshold = fitted["threshold"]  # Frozen before H is evaluated; never tuned on H.
    confirmation = operating_counts(
        [r for r in rows if r["query"]["split"] == "confirmation"], threshold, cfg
    )
    english = [
        r["s_true"]
        for r in rows
        if r["query"]["label"] == "positive" and r["query"]["phrasing"].startswith("en_")
    ]
    vietnamese = [
        r["s_true"]
        for r in rows
        if r["query"]["label"] == "positive" and r["query"]["phrasing"] in ("vi", "vi_folded")
    ]
    return {
        "fit": fitted,
        "stability": stability,
        "leave_category_out": leave_out,
        "calibration": operating_counts(calibration, threshold, cfg),
        "confirmation": confirmation,
        "confirmation_passed": confirmation["far"].get("rate", 1) <= cfg.confirmation_max_far
        and confirmation["object_recall_all_phrasings"].get("rate", 0)
        >= cfg.confirmation_min_recall,
        "english_minus_vietnamese_mean": fmean(english) - fmean(vietnamese)
        if english and vietnamese
        else None,
        "language_alias_review_required": bool(english and vietnamese)
        and fmean(english) - fmean(vietnamese) >= cfg.language_gap_warning,
        "categories": {
            c: operating_counts([r for r in rows if r["query"]["category"] == c], threshold, cfg)
            for c in categories
        },
        "language": {
            p: distribution(
                [
                    r["s_true"]
                    for r in rows
                    if r["query"]["label"] == "positive" and r["query"]["phrasing"] == p
                ]
            )
            for p in sorted(
                {r["query"]["phrasing"] for r in rows if r["query"]["label"] == "positive"}
            )
        },
    }


def separation(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    positives = [r["s_true"] for r in rows if r["query"]["label"] == "positive"]
    negatives = [r["s1"] for r in rows if r["query"]["label"] == "no_match"]
    relevant: list[float] = []
    irrelevant: list[float] = []
    for row in rows:
        for key, value in row["scores"].items():
            (relevant if key in row["query"]["acceptable"] else irrelevant).append(value)
    variance = (pstdev(positives) ** 2 + pstdev(negatives) ** 2) / 2 if negatives else 0
    return {
        "relevant_pairs": distribution(relevant),
        "irrelevant_pairs": distribution(irrelevant),
        "positive_s_true": distribution(positives),
        "no_match_s1": distribution(negatives),
        "roc_auc_diagnostic": fmean(
            1.0 if p > n else 0.5 if p == n else 0.0 for p in positives for n in negatives
        )
        if negatives
        else None,
        "d_prime": (fmean(positives) - fmean(negatives)) / math.sqrt(variance)
        if variance
        else None,
    }


def lexical_diagnostics(
    records: Sequence[Record],
    texts: Sequence[str],
    rows: Sequence[dict[str, Any]],
    *,
    candidate_limit: int,
    lexical_weight: float,
    dense_weight: float,
    threshold: float | None,
) -> list[dict[str, Any]]:
    """Synthetic FTS5 diagnostic matching the production lexical grammar and rank mapping."""
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE search_index USING fts5("
            "record_id UNINDEXED, searchable_text, tokenize='unicode61')"
        )
        connection.executemany(
            "INSERT INTO search_index VALUES (?, ?)",
            [(r.id, text) for r, text in zip(records, texts, strict=True)],
        )
        result = []
        for row in rows:
            tokens = tuple(
                dict.fromkeys(t.casefold() for t in re.findall(r"[^\W_]+", row["query"]["text"]))
            )
            expression = " OR ".join(f'"{token}"' for token in tokens)
            hits = (
                connection.execute(
                    "SELECT record_id FROM search_index WHERE search_index MATCH ? "
                    "ORDER BY bm25(search_index), record_id LIMIT ?",
                    (expression, candidate_limit),
                ).fetchall()
                if tokens
                else []
            )
            lexical = {r[0]: 1 / rank for rank, r in enumerate(hits, 1)}
            fused = {
                key: (lexical_weight * lexical.get(key, 0.0) + dense_weight * (value + 1) / 2)
                / (lexical_weight + dense_weight)
                for key, value in row["scores"].items()
            }
            ranked = sorted(fused, key=lambda key: (-fused[key], -row["scores"][key], key))
            relevant = set(row["query"]["acceptable"])
            first = next((i for i, key in enumerate(ranked, 1) if key in relevant), None)
            ranks = [i for i, key in enumerate(ranked, 1) if key in relevant]
            idcg = sum(1 / math.log2(i + 1) for i in range(1, min(len(relevant), 10) + 1))
            result.append(
                {
                    "query_id": row["query"]["id"],
                    "lexical_rank": [r[0] for r in hits],
                    "fused_scores": fused,
                    "fused_ranking": ranked,
                    "fused_rr": 1 / first if first else 0.0,
                    "fused_recall": {
                        k: sum(key in relevant for key in ranked[: int(k)]) / len(relevant)
                        for k in row["recall"]
                    }
                    if relevant
                    else {},
                    "fused_ndcg10": sum(1 / math.log2(i + 1) for i in ranks if i <= 10) / idcg
                    if idcg
                    else None,
                    "lexical_rescue": bool(
                        relevant
                        and hits
                        and hits[0][0] in relevant
                        and threshold is not None
                        and row["s_true"] < threshold
                    ),
                }
            )
        return result
    finally:
        connection.close()


def bootstrap_ranking(
    rows: Sequence[dict[str, Any]],
    ks: Sequence[int],
    cfg: CalibrationConfig,
    paired: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["query"]["label"] == "positive":
            groups[row["query"]["cluster"]].append(row)
    paired_by_id = {r["query"]["id"]: r for r in paired} if paired is not None else None
    if paired_by_id is not None and any(
        r["query"]["id"] not in paired_by_id for g in groups.values() for r in g
    ):
        raise ValueError("paired bootstrap needs identical query ids")
    samples: dict[str, list[float]] = defaultdict(list)
    rng = random.Random(cfg.bootstrap_seed)
    clusters = list(groups.values())
    if not clusters:
        return {"status": "not_available"}
    for _ in range(cfg.bootstrap_repetitions):
        chosen = [r for _ in clusters for r in rng.choice(clusters)]
        values = ranking_metrics(chosen, ks)
        other = (
            ranking_metrics([paired_by_id[r["query"]["id"]] for r in chosen], ks)
            if paired_by_id
            else None
        )
        for key in ("mrr", "ndcg10"):
            samples[key].append(values[key] - other[key] if other else values[key])
        for k in ks:
            samples[f"recall@{k}"].append(
                values["recall"][str(k)] - other["recall"][str(k)]
                if other
                else values["recall"][str(k)]
            )
    return {
        key: {
            "p05": quantile(v, cfg.bootstrap_low),
            "p95": quantile(v, cfg.bootstrap_high),
            "mean": fmean(v),
            "sd": pstdev(v),
        }
        for key, v in samples.items()
    }


def fixed_far_diagnostics(rows: Sequence[dict[str, Any]], cfg: CalibrationConfig) -> dict[str, Any]:
    positives = [r["s_true"] for r in rows if r["query"]["label"] == "positive"]
    negatives = [r["s1"] for r in rows if r["query"]["label"] == "no_match"]
    results = {}
    # Protocol-bound diagnostic operating points specified by N060 section 10.
    for target in (0.01, 0.05):
        candidates = [
            s
            for s in sorted({*positives, *negatives})
            if negatives and sum(v >= s for v in negatives) / len(negatives) <= target
        ]
        threshold = candidates[0] if candidates else None
        results[str(target)] = {
            "threshold": threshold,
            "counts": operating_counts(rows, threshold, cfg) if threshold is not None else None,
            "selection": "empirical diagnostic, never threshold fitting",
        }
    return results
