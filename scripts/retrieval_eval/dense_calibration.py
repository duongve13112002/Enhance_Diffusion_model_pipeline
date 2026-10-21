"""Dense-threshold calibration of the keyword query path (R3-COSINE-CALIB; R-261, R-225).

Embeds only the frozen query set with the production query path and scores it against the
vectors a production snapshot already stores, so the document side is exactly what the
window used. The module refuses a query identity that differs from the snapshot's
``embedding_identity``. Selection rule (decision 434): the lowest threshold with no false
match on the scored negatives, plus a safety margin above the highest-scoring negative; when a
negative reaches the exact-label positives or a core positive has a wrong top-1 concept, the
verdict is "threshold alone cannot fix it (B2)" and no threshold is proposed.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import random
import statistics
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from image_correction.concept_decision import ScoreIdentity
from image_correction.knowledge_auto_bundles import normalize_ingress_text
from image_correction.reference_retrieval import _raw_cosine

from .metrics import nearest_rank, rate_with_bounds
from .store import inside, resolve_root, sha256_bytes, store_root, write_bound

# Protocol-bound: the schema of the frozen query set and of the production snapshot.
QUERY_COLUMNS = (
    "query_id",
    "query",
    "normalized_query",
    "language",
    "class",
    "expected_concept_id",
    "expected_label",
    "source_field",
)
SNAPSHOT_CONTRACT = "knowledge-production-snapshot-v3"
EXACT_CLASS = "pos_exact"
# Classes whose top-1 concept must be right; a wrong one is a sibling error (B2).
CORE_CLASSES = ("pos_exact", "pos_fold", "pos_alias", "amb_sibling")
# ScoreIdentity attribute -> snapshot ``embedding_identity`` key.
IDENTITY_KEYS = {
    "family": "family",
    "model": "model",
    "revision": "revision",
    "dimensions": "dimensions",
    "dtype": "dtype",
    "allow_tf32": "allow_tf32",
    "max_length_tokens": "max_length_tokens",
    "instruction_sha256": "query_prompt_sha256",
}

Embedder = Callable[[Sequence[str]], Awaitable[Mapping[str, Sequence[float]]]]


class CalibrationError(ValueError):
    """The query set, snapshot or identity cannot support a calibration."""


@dataclass(frozen=True)
class Policy:
    """Every number of the selection rule; the CLI requires each of them."""

    confidence: float
    margin: float
    decimals: int
    bootstrap_resamples: int
    bootstrap_seed: int
    max_bootstrap_sd: float


@dataclass(frozen=True)
class CalibQuery:
    query_id: str
    text: str
    klass: str
    expected: tuple[str, ...]

    @property
    def negative(self) -> bool:
        return self.klass.startswith("neg_")


@dataclass(frozen=True)
class SnapshotRecord:
    record_id: str
    concept_id: str
    vector: tuple[float, ...]


@dataclass(frozen=True)
class Snapshot:
    snapshot_id: str
    identity: Mapping[str, Any]
    records: tuple[SnapshotRecord, ...]


@dataclass(frozen=True)
class Scored:
    query: CalibQuery
    s1: float
    top1: str
    s_true: float | None

    @property
    def correct(self) -> bool:
        return self.top1 in self.query.expected


def load_queryset(path: Path, expected_sha256: str) -> tuple[CalibQuery, ...]:
    data = path.read_bytes()
    if sha256_bytes(data) != expected_sha256:
        raise CalibrationError("the query set does not match its frozen sha256")
    reader = csv.DictReader(data.decode("utf-8").splitlines())
    if tuple(reader.fieldnames or ()) != QUERY_COLUMNS:
        raise CalibrationError("the query set columns differ from the frozen schema")
    queries: list[CalibQuery] = []
    for row in reader:
        text = normalize_ingress_text(row["query"], field="keyword")
        expected = tuple(filter(None, row["expected_concept_id"].split("|")))
        klass = row["class"]
        if text != row["normalized_query"]:
            raise CalibrationError(
                f"{row['query_id']}: normalized_query is not the production form"
            )
        if klass.startswith("neg_") == bool(expected):
            raise CalibrationError(
                f"{row['query_id']}: negatives take no concept, positives need one"
            )
        if not klass.startswith(("neg_", "pos_", "amb_")):
            raise CalibrationError(f"{row['query_id']}: unknown class {klass!r}")
        queries.append(CalibQuery(row["query_id"], text, klass, expected))
    if len({q.text for q in queries}) != len(queries):
        raise CalibrationError("two queries share one normalised text")
    if not any(q.negative for q in queries) or all(q.negative for q in queries):
        raise CalibrationError("the query set needs negatives and positives")
    return tuple(queries)


def load_snapshot(path: Path, expected_snapshot_id: str) -> Snapshot:
    document = json.loads(path.read_text(encoding="utf-8"))
    descriptor = document["descriptor"]
    if document["contract_version"] != SNAPSHOT_CONTRACT:
        raise CalibrationError("the snapshot contract version is not supported")
    if descriptor["snapshot_id"] != expected_snapshot_id:
        raise CalibrationError("the snapshot id is not the expected window snapshot")
    records: list[SnapshotRecord] = []
    for record in document["records"]:
        evidence = json.loads(record["evidence_document"])["evidence"]
        concepts = {item["subject"]["concept_id"] for item in evidence}
        vector = tuple(float(value) for value in record["vector"])
        if len(concepts) != 1 or len(vector) != descriptor["dimensions"]:
            raise CalibrationError(f"{record['record_id']}: one concept and full vector expected")
        records.append(SnapshotRecord(record["record_id"], next(iter(concepts)), vector))
    if len(records) != descriptor["record_count"]:
        raise CalibrationError("the snapshot record count differs from its descriptor")
    return Snapshot(descriptor["snapshot_id"], document["embedding_identity"], tuple(records))


def check_identity(query_identity: ScoreIdentity, snapshot_identity: Mapping[str, Any]) -> None:
    """Refuse any query-side identity field that differs from the snapshot's."""

    differences = [
        f"{field}: {getattr(query_identity, field)!r} != {snapshot_identity.get(key)!r}"
        for field, key in IDENTITY_KEYS.items()
        if getattr(query_identity, field) != snapshot_identity.get(key)
    ]
    if differences:
        raise CalibrationError(
            "query identity differs from the snapshot: " + "; ".join(differences)
        )


def score_queries(
    queries: Sequence[CalibQuery], snapshot: Snapshot, vectors: Mapping[str, Sequence[float]]
) -> list[Scored]:
    known = {record.concept_id for record in snapshot.records}
    scored = []
    for query in queries:
        if missing := [c for c in query.expected if c not in known]:
            raise CalibrationError(f"{query.query_id}: {missing} is not in the snapshot")
        vector = tuple(vectors[query.text])
        # Production order: raw cosine descending, then record id.
        cosines = sorted(
            (-_raw_cosine(vector, r.vector), r.record_id, r.concept_id) for r in snapshot.records
        )
        true = [-c for c, _, concept in cosines if concept in query.expected]
        scored.append(Scored(query, -cosines[0][0], cosines[0][2], max(true) if true else None))
    return scored


def _summary(values: Sequence[float]) -> dict[str, float | None]:
    return {
        "min": min(values, default=None),
        "p10": nearest_rank(values, 0.1),
        "median": nearest_rank(values, 0.5),
        "p90": nearest_rank(values, 0.9),
        "max": max(values, default=None),
    }


def b2_reasons(scored: Sequence[Scored], max_negative: float) -> list[dict[str, Any]]:
    reasons: list[dict[str, Any]] = []
    exact = [r.s_true for r in scored if r.query.klass == EXACT_CLASS and r.s_true is not None]
    if exact and max_negative >= min(exact):
        reasons.append(
            {
                "code": "negative_at_or_above_exact_positive",
                "max_negative": max_negative,
                "lowest_exact_positive": min(exact),
            }
        )
    wrong = [r.query.query_id for r in scored if r.query.klass in CORE_CLASSES and not r.correct]
    if wrong:
        reasons.append({"code": "sibling_top1_error", "query_ids": wrong})
    return reasons


def propose(max_negative: float, policy: Policy) -> float:
    scale = float(10**policy.decimals)
    return math.ceil(round((max_negative + policy.margin) * scale, 6)) / scale


def class_stats(
    scored: Sequence[Scored], threshold: float, max_negative: float, confidence: float
) -> dict[str, dict[str, Any]]:
    report: dict[str, dict[str, Any]] = {}
    for klass in sorted({r.query.klass for r in scored}):
        rows = [r for r in scored if r.query.klass == klass]
        entry: dict[str, Any] = {"n": len(rows), "s1": _summary([r.s1 for r in rows])}
        if rows[0].query.negative:
            matches = sum(r.s1 >= threshold for r in rows)
            entry["false_match"] = rate_with_bounds(matches, len(rows), confidence)
        else:
            true = [r.s_true for r in rows if r.s_true is not None]
            hits = sum(r.s1 >= threshold and r.correct for r in rows)
            entry["recall"] = rate_with_bounds(hits, len(rows), confidence)
            entry["wrong_top1_above_threshold"] = sum(
                r.s1 >= threshold and not r.correct for r in rows
            )
            entry["top1_correct"] = rate_with_bounds(
                sum(r.correct for r in rows), len(rows), confidence
            )
            entry["s_true"] = _summary(true)
            p10 = nearest_rank(true, 0.1)
            entry["margin"] = None if p10 is None else p10 - max_negative
        report[klass] = entry
    return report


def bootstrap(scored: Sequence[Scored], policy: Policy) -> dict[str, Any]:
    """Concept-cluster bootstrap: a row belongs to its expected concept (negatives: top-1)."""

    clusters: dict[str, list[Scored]] = {}
    for row in scored:
        key = row.top1 if row.query.negative else row.query.expected[0]
        clusters.setdefault(key, []).append(row)
    keys = sorted(clusters)
    generator = random.Random(policy.bootstrap_seed)
    thresholds: list[float] = []
    recalls: list[float] = []
    for _ in range(policy.bootstrap_resamples):
        sample = [r for key in generator.choices(keys, k=len(keys)) for r in clusters[key]]
        negatives = [r.s1 for r in sample if r.query.negative]
        core = [r for r in sample if r.query.klass in CORE_CLASSES]
        if not negatives or not core:
            continue
        threshold = max(negatives) + policy.margin
        thresholds.append(threshold)
        recalls.append(sum(r.s1 >= threshold and r.correct for r in core) / len(core))
    if len(thresholds) < 2:
        raise CalibrationError("the bootstrap produced fewer than two usable resamples")
    sd = statistics.stdev(thresholds)
    return {
        "concepts": len(keys),
        "resamples_used": len(thresholds),
        "threshold_mean": statistics.fmean(thresholds),
        "threshold_sd": sd,
        "threshold_p025": nearest_rank(thresholds, 0.025),
        "threshold_p975": nearest_rank(thresholds, 0.975),
        "core_recall_mean": statistics.fmean(recalls),
        "core_recall_p025": nearest_rank(recalls, 0.025),
        "core_recall_p975": nearest_rank(recalls, 0.975),
        "sd_within_limit": sd <= policy.max_bootstrap_sd,
    }


def build_report(scored: Sequence[Scored], policy: Policy) -> dict[str, Any]:
    max_negative = max(r.s1 for r in scored if r.query.negative)
    reasons = b2_reasons(scored, max_negative)
    candidate = propose(max_negative, policy)
    return {
        "verdict": "threshold alone cannot fix it (B2)" if reasons else "threshold proposed",
        "proposed_min_dense_cosine": None if reasons else candidate,
        "b2_reasons": reasons,
        "max_negative_s1": max_negative,
        "lowest_zero_false_match_exclusive": max_negative,
        "margin": policy.margin,
        "stats_threshold": candidate,
        "stats_threshold_is_diagnostic_only": bool(reasons),
        "classes": class_stats(scored, candidate, max_negative, policy.confidence),
        "bootstrap": bootstrap(scored, policy),
    }


async def run(
    *,
    queryset_path: Path,
    queryset_sha256: str,
    snapshot_path: Path,
    expected_snapshot_id: str,
    query_identity: ScoreIdentity,
    embedder: Embedder,
    policy: Policy,
) -> tuple[list[Scored], dict[str, Any]]:
    """Identity first: a mismatch refuses before the embedder (the GPU) is touched."""

    queries = load_queryset(queryset_path, queryset_sha256)
    snapshot = load_snapshot(snapshot_path, expected_snapshot_id)
    check_identity(query_identity, snapshot.identity)
    vectors = await embedder([q.text for q in queries])
    scored = score_queries(queries, snapshot, vectors)
    return scored, build_report(scored, policy)


def render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        f"# Dense threshold calibration: {report['verdict']}",
        "",
        f"- proposed `min_dense_cosine`: {report['proposed_min_dense_cosine']}",
        f"- highest negative s1: {report['max_negative_s1']:.4f}; margin {report['margin']}",
        f"- B2 reasons: {json.dumps(report['b2_reasons'], ensure_ascii=False)}",
        f"- class statistics at {report['stats_threshold']}"
        + (
            " (diagnostic only, no threshold proposed)"
            if report["stats_threshold_is_diagnostic_only"]
            else ""
        ),
        "",
        "| class | n | s1 min / median / max | recall or false match (95% bound) | margin |",
        "|---|---|---|---|---|",
    ]
    for klass, entry in report["classes"].items():
        s1 = entry["s1"]
        rate = entry.get("recall") or entry["false_match"]
        bound = rate["lower"] if "recall" in entry else rate["upper"]
        lines.append(
            f"| {klass} | {entry['n']} | {s1['min']:.3f} / {s1['median']:.3f} / {s1['max']:.3f} "
            f"| {rate['count']}/{rate['trials']} ({bound:.3f}) | {entry.get('margin')} |"
        )
    lines += ["", f"bootstrap: {json.dumps(report['bootstrap'])}", ""]
    return "\n".join(lines)


def write_outputs(
    directory: Path, scored: Sequence[Scored], report: Mapping[str, Any], meta: Mapping[str, Any]
) -> None:
    rows = [
        {
            "query_id": r.query.query_id,
            "class": r.query.klass,
            "s1": r.s1,
            "top1": r.top1,
            "s_true": r.s_true,
            "correct": r.correct,
        }
        for r in scored
    ]
    write_bound(directory, "scores.jsonl", rows, meta)
    (directory / "report.json").write_text(
        json.dumps({**meta, **report}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    (directory / "report.md").write_text(render_markdown(report), encoding="utf-8")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    for name, kind in (
        ("project-root", Path),
        ("profile", Path),
        ("queryset", Path),
        ("queryset-sha256", str),
        ("snapshot", Path),
        ("expected-snapshot-id", str),
        ("output-dir", Path),
        ("chunk-texts", int),
        ("cool-down-seconds", float),
        ("confidence", float),
        ("margin", float),
        ("decimals", int),
        ("bootstrap-resamples", int),
        ("bootstrap-seed", int),
        ("max-bootstrap-sd", float),
    ):
        parser.add_argument(f"--{name}", type=kind, required=True)
    return parser


async def _main(arguments: argparse.Namespace) -> int:
    from .evaluate_concept_retrieval import (
        EmbedPacing,
        _embedding_gpu_sharing,
        _knowledge_settings,
        embed_texts,
    )
    from .vectors import read_vector, score_identities

    root = resolve_root(arguments.project_root)
    profile = inside(root, arguments.profile)
    knowledge = _knowledge_settings(root, profile)
    query_identity, _ = score_identities(
        knowledge.managed_embedding, knowledge.retrieval.text_projection
    )
    vectors_root = store_root(root) / "vectors"
    embed_summary: dict[str, Any] = {}

    async def embedder(texts: Sequence[str]) -> dict[str, Sequence[float]]:
        embed_summary.update(
            await embed_texts(
                knowledge,
                vectors_root,
                list(texts),
                [],
                project_root=root,
                gpu_sharing=_embedding_gpu_sharing(root, profile),
                pacing=EmbedPacing(arguments.chunk_texts, arguments.cool_down_seconds),
            )
        )
        return {text: read_vector(vectors_root, query_identity, text) for text in texts}

    policy = Policy(
        arguments.confidence,
        arguments.margin,
        arguments.decimals,
        arguments.bootstrap_resamples,
        arguments.bootstrap_seed,
        arguments.max_bootstrap_sd,
    )
    output = inside(root, arguments.output_dir, base=store_root(root) / "reports")
    scored, report = await run(
        queryset_path=inside(root, arguments.queryset),
        queryset_sha256=arguments.queryset_sha256,
        snapshot_path=inside(root, arguments.snapshot),
        expected_snapshot_id=arguments.expected_snapshot_id,
        query_identity=query_identity,
        embedder=embedder,
        policy=policy,
    )
    meta = {
        "queryset_sha256": arguments.queryset_sha256,
        "snapshot_id": arguments.expected_snapshot_id,
        "profile_sha256": sha256_bytes(profile.read_bytes()),
        "policy": asdict(policy),
        "embed": embed_summary,
    }
    write_outputs(output, scored, report, meta)
    print(report["verdict"], report["proposed_min_dense_cosine"])
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(_main(_parser().parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
