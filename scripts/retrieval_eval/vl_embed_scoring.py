"""Production-scorer arms and the N059 gate arithmetic of the T-VL-EMBED evaluation (CPU).

Reviews A F-1 and B B-1 required the evaluation to score with the production scorer, not the dense
component alone. This module builds an FTS5 snapshot from the frozen corpus and an arm's document
vectors, then runs ``HybridReferenceRetriever.score_records_async`` (lexical channel, weights,
fusion and tie order exactly as the profile configures them) and the production
``apply_image_channel`` for the image arm. The records are deny-all: they gate nothing, as in
``evaluate_concept_retrieval``.

N059 (``auto_bundle.min_dense_cosine``): a raw-cosine top-1 gate is chosen on the fit clusters so
the fit negatives are all refused, then judged on the confirm clusters with a one-sided
Clopper-Pearson false-accept bound. The result is bound to the arm and width it was measured with.
"""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .metrics import clopper_pearson_upper, rate_with_bounds

DEADLINE_SECONDS = 600.0


def _records(
    assets: Sequence[Mapping[str, Any]],
    documents: Any,
    images: Any | None,
) -> tuple[Any, ...]:
    """Deny-all retrieval records: the document vector, the document text, an optional image."""

    from image_correction.reference_retrieval import RetrievalRecord
    from image_correction.references import (
        ApplicabilityGate,
        BindingStrength,
        GateName,
        GateState,
        ReferenceBindingCandidate,
        ReferenceRole,
        RightsAction,
        RightsPolicy,
    )

    records = []
    for index, asset in enumerate(assets):
        asset_id = str(asset["asset_id"])
        policy = RightsPolicy(
            policy_id=f"eval-deny-{asset_id}", version_id=f"eval-deny-{asset_id}-v1", permissions={}
        )
        candidate = ReferenceBindingCandidate(
            binding_id=f"eval-{asset_id}",
            requirement_id="eval-query",
            target_entity_id="eval-target",
            reference_asset_id=f"eval-{asset_id}",
            reference_version_id=f"eval-{asset_id}-v1",
            reference_sha256=str(asset["sha256"]),
            rights_policy_id=policy.policy_id,
            reference_role=ReferenceRole.COMPONENT_EVIDENCE,
            binding_strength=BindingStrength.VERIFY_ONLY,
            applicability_gates=tuple(
                ApplicabilityGate(name=name, state=GateState.UNKNOWN) for name in GateName
            ),
            required_rights_actions=frozenset({RightsAction.INDEX_TEXT}),
        )
        image = None
        if images is not None and asset["image_permitted"]:
            image = tuple(float(value) for value in images[index])
        records.append(
            RetrievalRecord(
                record_id=asset_id,
                searchable_text=str(asset["doc_text"]),
                evidence_document=f'{{"asset_id":"{asset_id}"}}',
                vector=tuple(float(value) for value in documents[index]),
                candidate=candidate,
                rights_policy=policy,
                image_vector=image,
            )
        )
    return tuple(records)


def channel_digest(identity: str, assets: Sequence[Mapping[str, Any]]) -> str:
    """The production image-channel digest of the permitted assets of one evaluation arm."""

    from image_correction.reference_image_channel import image_channel_digest

    return image_channel_digest(
        identity_sha256=hashlib.sha256(identity.encode("utf-8")).hexdigest(),
        image_max_soft_tokens=1,
        assets=((str(a["asset_id"]), str(a["sha256"])) for a in assets if a["image_permitted"]),
    )


async def score_hybrid(
    settings: Any,
    *,
    snapshot_path: Path,
    model: str,
    revision: str,
    assets: Sequence[Mapping[str, Any]],
    documents: Any,
    images: Any | None,
    identity: str,
    query_texts: Sequence[str],
    query_vectors: Any,
) -> list[tuple[Any, ...]]:
    """Every query's ``ScoredRetrievalRecord`` tuple, in the production rank order."""

    from image_correction.reference_retrieval import (
        HybridReferenceRetriever,
        HybridRetrievalSettings,
        build_retrieval_snapshot,
    )

    arm_settings = HybridRetrievalSettings.model_validate(
        {
            **settings.model_dump(mode="python"),
            "snapshot_path": snapshot_path,
            "embedding_model": model,
            "embedding_revision": revision,
            "dimensions": int(documents.shape[1]),
        }
    )
    records = _records(assets, documents, images)
    has_images = any(record.image_vector is not None for record in records)
    snapshot = build_retrieval_snapshot(
        arm_settings,
        records,
        image_channel_sha256=channel_digest(identity, assets) if has_images else None,
    )
    retriever = HybridReferenceRetriever(arm_settings)
    retriever.activate(snapshot)
    scored: list[tuple[Any, ...]] = []
    for text, vector in zip(query_texts, query_vectors, strict=True):
        result = await retriever.score_records_async(
            text,
            tuple(float(value) for value in vector),
            deadline_monotonic=time.monotonic() + DEADLINE_SECONDS,
        )
        scored.append(result.records)
    return scored


def with_image_channel(
    scored: Sequence[Sequence[Any]],
    query_vectors: Any,
    *,
    top_k: int,
    rrf_k: int,
    image_weight: float,
    digest: str,
) -> list[tuple[Any, ...]]:
    """The production channel applied to each query, re-ranked by the production total order."""

    from image_correction.reference_image_channel import ImageChannelThresholds, apply_image_channel

    thresholds = ImageChannelThresholds(
        top_k=top_k,
        # Eligibility never changes a rank: the floor is inert so only the rank fusion is judged.
        min_cosine=-1.0,
        rrf_k=rrf_k,
        text_weight=1.0,
        image_weight=image_weight,
        image_channel_sha256=digest,
    )
    merged = []
    for records, vector in zip(scored, query_vectors, strict=True):
        applied = apply_image_channel(records, tuple(float(v) for v in vector), thresholds)
        merged.append(
            tuple(
                sorted(
                    applied,
                    key=lambda item: (-item.fusion_score, -item.raw_cosine, item.record.record_id),
                )
            )
        )
    return merged


def matrices(
    scored: Sequence[Sequence[Any]], asset_ids: Sequence[str]
) -> tuple[Any, Any, list[tuple[str, float]]]:
    """Fused and raw-cosine matrices in asset order, and each query's top-1 (id, raw cosine)."""

    import numpy as np

    position = {asset_id: index for index, asset_id in enumerate(asset_ids)}
    fused = np.zeros((len(scored), len(asset_ids)))
    raw = np.zeros_like(fused)
    top: list[tuple[str, float]] = []
    for row, records in enumerate(scored):
        for item in records:
            column = position[item.record.record_id]
            fused[row, column] = item.fusion_score
            raw[row, column] = item.raw_cosine
        first = records[0]
        top.append((first.record.record_id, float(first.raw_cosine)))
    return fused, raw, top


# ---------------------------------------------------------------- N059


def _ceil4(value: float) -> float:
    return math.ceil(value * 1e4 - 1e-9) / 1e4


def minimum_trials(target: float, confidence: float) -> int:
    """The smallest number of negatives whose zero-event upper bound reaches ``target``."""

    trials = 1
    while clopper_pearson_upper(0, trials, confidence) > target:
        trials += 1
    return trials


def n059_section(
    rows: Sequence[Mapping[str, Any]],
    top: Sequence[tuple[str, float]],
    asset_concepts: Mapping[str, str],
    sides: Sequence[str],
    *,
    confidence: float,
    bound_target: float,
    min_no_match: int,
    min_near_miss: int,
    provisional: float,
) -> dict[str, Any]:
    """The raw-cosine top-1 gate for one arm: fit-chosen, confirm-judged, bound to the arm."""

    entries = []
    for row, (asset_id, cosine), side in zip(rows, top, sides, strict=True):
        positive = row["kind"] == "positive"
        entries.append(
            {
                "positive": positive,
                "kind": row["kind"],
                "side": side,
                "cosine": cosine,
                "correct": positive and asset_concepts[asset_id] == row["concept_id"],
            }
        )

    def negatives(side: str) -> list[dict[str, Any]]:
        return [e for e in entries if not e["positive"] and e["side"] == side]

    def positives(side: str) -> list[dict[str, Any]]:
        return [e for e in entries if e["positive"] and e["side"] == side]

    fit_negatives = negatives("fit")
    if not fit_negatives:
        raise ValueError("the fit side holds no negative query")
    chosen = _ceil4(max(e["cosine"] for e in fit_negatives) + 1e-9)

    def judged(gate: float) -> dict[str, Any]:
        confirm_negatives = negatives("confirm")
        accepted = [e for e in confirm_negatives if e["cosine"] >= gate]
        confirm_positives = positives("confirm")
        kept = [e for e in confirm_positives if e["correct"] and e["cosine"] >= gate]
        by_kind = {
            kind: rate_with_bounds(
                sum(1 for e in accepted if e["kind"] == kind),
                sum(1 for e in confirm_negatives if e["kind"] == kind),
                confidence,
            )
            for kind in ("no_match", "near_miss")
        }
        false_accept = rate_with_bounds(len(accepted), len(confirm_negatives), confidence)
        return {
            "gate": gate,
            "fit_false_accepts": sum(1 for e in fit_negatives if e["cosine"] >= gate),
            "fit_positive_retained": rate_with_bounds(
                sum(1 for e in positives("fit") if e["correct"] and e["cosine"] >= gate),
                len(positives("fit")),
                confidence,
            ),
            "confirm_false_accept": false_accept,
            "confirm_false_accept_by_kind": by_kind,
            "confirm_positive_retained": rate_with_bounds(
                len(kept), len(confirm_positives), confidence
            ),
            "false_accept_bound_met": bool(
                false_accept["upper"] is not None and false_accept["upper"] <= bound_target
            ),
        }

    confirm_negatives = negatives("confirm")
    no_match_total = sum(1 for e in entries if e["kind"] == "no_match")
    near_miss_total = sum(1 for e in entries if e["kind"] == "near_miss")
    return {
        "fit_chosen": judged(chosen),
        "provisional": judged(provisional),
        "counts": {
            "no_match": no_match_total,
            "near_miss": near_miss_total,
            "positives": sum(1 for e in entries if e["positive"]),
            "fit_negatives": len(fit_negatives),
            "confirm_negatives": len(confirm_negatives),
        },
        "powered": {
            "no_match_at_least_minimum": no_match_total >= min_no_match,
            "near_miss_at_least_minimum": near_miss_total >= min_near_miss,
            "confirm_negatives_for_bound": len(confirm_negatives)
            >= minimum_trials(bound_target, confidence),
        },
        "rule": "gate = smallest 4-decimal value above every fit-negative top-1 raw cosine",
        "bound_target": bound_target,
        "confidence": confidence,
    }


__all__ = [
    "DEADLINE_SECONDS",
    "channel_digest",
    "matrices",
    "minimum_trials",
    "n059_section",
    "score_hybrid",
    "with_image_channel",
]
