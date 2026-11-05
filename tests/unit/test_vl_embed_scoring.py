"""The T-VL-EMBED production-scorer arms and the N059 gate arithmetic (CPU, synthetic vectors).

Evidence class: ``unit``. Tiny two-dimensional vectors run through the real
``HybridReferenceRetriever`` and the real ``apply_image_channel`` (review A F-1 / review B B-1: the
evaluation must score with the production scorer, not the dense component alone). No model is
loaded and nothing here measures retrieval quality.
"""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from image_correction.reference_retrieval import HybridRetrievalSettings
from scripts.retrieval_eval import vl_embed_scoring as sc
from scripts.retrieval_eval.metrics import clopper_pearson_upper
from tests.sqlite_support import TEST_SQLITE_POLICY

ASSETS = [
    {
        "asset_id": "a-north",
        "sha256": "1" * 64,
        "doc_text": "north gate pagoda",
        "image_permitted": True,
    },
    {
        "asset_id": "a-east",
        "sha256": "2" * 64,
        "doc_text": "east bridge market",
        "image_permitted": True,
    },
    {
        "asset_id": "a-south",
        "sha256": "3" * 64,
        "doc_text": "south harbour lantern",
        "image_permitted": False,
    },
]
DOCUMENTS = np.array([[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]])
IMAGES = np.array([[1.0, 0.0], [0.0, 1.0], [0.0, 0.0]])


def _settings(root: Path, weight_dense: float = 0.75) -> HybridRetrievalSettings:
    return HybridRetrievalSettings(
        project_root=root,
        snapshot_path=root / "index" / "unused.sqlite3",
        embedding_model="test/model",
        embedding_revision="rev",
        dimensions=2,
        lexical_backend="sqlite_fts5",
        text_projection="canonical_json_v1",
        lexical_form="unicode61_v1",
        lexical_column_weights={"exact": 1.0},
        rights_class_uses={},
        dense_backend="exact_cosine",
        fusion_algorithm="weighted_sum_v1",
        lexical_weight=1.0 - weight_dense,
        dense_weight=weight_dense,
        candidate_limit=10,
        per_requirement_limit=3,
        max_query_characters=512,
        sqlite_timeout_seconds=1.0,
        sqlite_policy=TEST_SQLITE_POLICY,
    )


def _score(
    root: Path,
    texts: list[str],
    vectors: Any,
    *,
    images: Any | None = None,
    name: str = "arm",
) -> list[tuple[Any, ...]]:
    return asyncio.run(
        sc.score_hybrid(
            _settings(root),
            snapshot_path=root / "index" / f"{name}.sqlite3",
            model="test/model",
            revision=name,
            assets=ASSETS,
            documents=DOCUMENTS,
            images=images,
            identity=name,
            query_texts=texts,
            query_vectors=np.asarray(vectors),
        )
    )


def test_the_production_scorer_ranks_by_the_fused_score_then_the_raw_cosine(
    project_tmp: Path,
) -> None:
    scored = _score(project_tmp, ["zzz", "zzz"], [[0.0, 1.0], [1.0, 0.1]])
    ids = [a["asset_id"] for a in ASSETS]
    fused, raw, top = sc.matrices(scored, ids)

    assert [item[0] for item in top] == ["a-east", "a-north"]
    assert top[0][1] == pytest.approx(1.0)
    assert raw[0, 2] == pytest.approx(0.0)
    assert raw[1, 2] == pytest.approx(-1.0 / math.sqrt(1.01), abs=1e-6)
    for row in range(2):
        order = np.argsort(-fused[row], kind="stable")
        assert list(raw[row][order]) == sorted(raw[row], reverse=True)


def test_the_lexical_channel_participates_in_the_production_order(project_tmp: Path) -> None:
    # The dense component alone prefers the north page; the exact words name the east one.
    query = [[1.0, 0.0]]
    plain = _score(project_tmp, ["zzz"], query, name="plain")
    worded = _score(project_tmp, ["east bridge market"], query, name="worded")
    ids = [a["asset_id"] for a in ASSETS]
    assert sc.matrices(plain, ids)[2][0][0] == "a-north"
    fused, raw, top = sc.matrices(worded, ids)
    assert fused[0, 1] > 0.0
    assert raw[0, 0] > raw[0, 1]
    assert top[0][1] == pytest.approx(raw[0].max())


def test_the_image_channel_lifts_the_best_image_hit_only_with_a_large_weight(
    project_tmp: Path,
) -> None:
    vectors = np.array([[0.2, 1.0]])
    scored = _score(project_tmp, ["zzz"], vectors, images=IMAGES, name="image")
    digest = sc.channel_digest("image", ASSETS)
    ids = [a["asset_id"] for a in ASSETS]
    base = sc.matrices(scored, ids)[2][0][0]

    small = sc.with_image_channel(
        scored, vectors, top_k=1, rrf_k=60, image_weight=1e-9, digest=digest
    )
    large = sc.with_image_channel(
        scored, vectors, top_k=1, rrf_k=60, image_weight=100.0, digest=digest
    )

    assert sc.matrices(small, ids)[2][0][0] == base == "a-east"
    # The asset without an image never joins the image order and its raw cosine is untouched.
    fused_large, raw_large, top_large = sc.matrices(large, ids)
    assert top_large[0][0] == "a-east"
    # Text term only (third in the text order), scaled by the channel's ceiling.
    assert fused_large[0, 2] == pytest.approx((1 / 63) / (101 / 61))
    assert raw_large[0, 2] == pytest.approx(sc.matrices(scored, ids)[1][0, 2])


def test_the_channel_digest_follows_the_identity_and_the_permitted_assets() -> None:
    assert sc.channel_digest("a", ASSETS) != sc.channel_digest("b", ASSETS)
    changed = [dict(ASSETS[0], sha256="9" * 64), *ASSETS[1:]]
    assert sc.channel_digest("a", ASSETS) != sc.channel_digest("a", changed)
    # An asset without image rights is not part of the channel.
    renamed = [*ASSETS[:2], dict(ASSETS[2], sha256="8" * 64)]
    assert sc.channel_digest("a", ASSETS) == sc.channel_digest("a", renamed)


# ---------------------------------------------------------------- N059


def _rows(layout: list[tuple[str, str, float, bool]]) -> tuple[Any, Any, Any, Any]:
    """(kind, side, top cosine, top-1 is the gold concept) -> rows, top, concept map, sides."""

    rows: list[dict[str, Any]] = []
    top: list[tuple[str, float]] = []
    sides: list[str] = []
    for kind, side, cosine, correct in layout:
        rows.append({"kind": kind, "concept_id": "c-gold" if kind == "positive" else None})
        top.append(("asset-gold" if correct else "asset-other", cosine))
        sides.append(side)
    return rows, top, {"asset-gold": "c-gold", "asset-other": "c-other"}, sides


def _section(layout: list[tuple[str, str, float, bool]], **overrides: Any) -> dict[str, Any]:
    rows, top, concepts, sides = _rows(layout)
    arguments: dict[str, Any] = {
        "confidence": 0.95,
        "bound_target": 0.10,
        "min_no_match": 2,
        "min_near_miss": 1,
        "provisional": 0.75,
    }
    arguments.update(overrides)
    return sc.n059_section(rows, top, concepts, sides, **arguments)


def test_the_gate_is_the_smallest_four_decimal_value_above_every_fit_negative() -> None:
    section = _section(
        [
            ("no_match", "fit", 0.61234, False),
            ("near_miss", "fit", 0.58, False),
            ("no_match", "confirm", 0.70, False),
            ("no_match", "confirm", 0.40, False),
            ("near_miss", "confirm", 0.30, False),
            ("positive", "fit", 0.90, True),
            ("positive", "confirm", 0.90, True),
            ("positive", "confirm", 0.50, True),
        ]
    )
    chosen = section["fit_chosen"]

    assert chosen["gate"] == pytest.approx(0.6124)
    assert chosen["fit_false_accepts"] == 0
    assert chosen["confirm_false_accept"]["count"] == 1
    assert chosen["confirm_false_accept"]["trials"] == 3
    assert chosen["confirm_false_accept_by_kind"]["no_match"]["trials"] == 2
    assert chosen["confirm_positive_retained"]["count"] == 1
    assert chosen["confirm_positive_retained"]["trials"] == 2
    assert not chosen["false_accept_bound_met"]
    assert section["provisional"]["gate"] == 0.75
    assert section["provisional"]["confirm_false_accept"]["count"] == 0
    assert section["counts"]["fit_negatives"] == 2
    assert section["counts"]["confirm_negatives"] == 3


def test_an_exact_four_decimal_maximum_is_stepped_over_not_equalled() -> None:
    section = _section(
        [
            ("no_match", "fit", 0.6, False),
            ("no_match", "confirm", 0.6, False),
            ("near_miss", "confirm", 0.1, False),
        ]
    )
    gate = section["fit_chosen"]["gate"]
    assert gate > 0.6
    assert gate == pytest.approx(0.6001)
    assert section["fit_chosen"]["confirm_false_accept"]["count"] == 0


def test_a_wrong_positive_does_not_count_as_retained() -> None:
    section = _section(
        [
            ("no_match", "fit", 0.2, False),
            ("positive", "confirm", 0.9, False),
            ("positive", "confirm", 0.9, True),
        ]
    )
    retained = section["fit_chosen"]["confirm_positive_retained"]
    assert (retained["count"], retained["trials"]) == (1, 2)


def test_the_bound_is_met_only_with_enough_independent_confirm_negatives() -> None:
    needed = sc.minimum_trials(0.10, 0.95)
    assert (
        clopper_pearson_upper(0, needed, 0.95) <= 0.10 < clopper_pearson_upper(0, needed - 1, 0.95)
    )
    layout = [("no_match", "fit", 0.5, False)]
    few = _section(layout + [("no_match", "confirm", 0.1, False)] * (needed - 1))
    many = _section(layout + [("no_match", "confirm", 0.1, False)] * needed)
    assert not few["fit_chosen"]["false_accept_bound_met"]
    assert not few["powered"]["confirm_negatives_for_bound"]
    assert many["fit_chosen"]["false_accept_bound_met"]
    assert many["powered"]["confirm_negatives_for_bound"]


def test_the_minimum_counts_are_reported_not_assumed() -> None:
    layout = [("no_match", "fit", 0.5, False), ("no_match", "confirm", 0.1, False)]
    section = _section(layout, min_no_match=3, min_near_miss=1)
    assert section["powered"]["no_match_at_least_minimum"] is False
    assert section["powered"]["near_miss_at_least_minimum"] is False


def test_a_confirm_negative_exactly_at_the_gate_is_a_false_accept() -> None:
    section = _section(
        [
            ("no_match", "fit", 0.6, False),
            ("no_match", "confirm", 0.6001, False),
            ("near_miss", "confirm", 0.6, False),
        ]
    )
    chosen = section["fit_chosen"]
    assert chosen["gate"] == pytest.approx(0.6001)
    assert chosen["confirm_false_accept"]["count"] == 1
    assert chosen["confirm_false_accept_by_kind"]["no_match"]["count"] == 1
    assert chosen["confirm_false_accept_by_kind"]["near_miss"]["count"] == 0


def test_a_fit_side_without_a_negative_is_refused() -> None:
    with pytest.raises(ValueError, match="fit side holds no negative"):
        _section([("no_match", "confirm", 0.1, False), ("positive", "fit", 0.9, True)])
